from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
import json
import threading
import sys
import traceback

from PySide6.QtCore import QPoint, QSizeF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QMouseEvent, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QStatusBar,
    QStyle,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .config import AppConfig, ConfigManager, DEFAULT_VIDEO_EXTENSIONS
from .library import DurationProbe
from .playlist import (
    PLAYBACK_MODES,
    SORT_COMPLETION,
    SORT_DOWNLOAD_TIME,
    SORT_DURATION,
    SORT_LAST_WATCHED_AT,
    SORT_MANUAL,
    SORT_MEDIA_PROGRESS_SECONDS,
    SORT_NAME,
    SORT_PLAY_COUNT,
    SORT_WATCH_SECONDS,
    ShuffleQueue,
    playlist_item_matches,
    sort_playlist_paths,
)
from .player_session import PlayerSessionRecord, PlayerSessionTracker
from .security import PasswordMaterial, verify_password
from .store import LibraryStoreCollection
from .subtitle_translate import (
    OpenAITranslationClient,
    SubtitleTranslationError,
    read_srt_entries,
    srt_entries_look_chinese,
    translate_srt_file,
)
from .subtitles import SubtitleCue, cue_at, find_sidecar_subtitle, find_translated_sidecar_subtitle, load_subtitle_file
from .utils import ensure_dir, normalize_path


class SeekSlider(QSlider):
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._set_value_from_event(event)
            self.sliderPressed.emit()
            self.sliderMoved.emit(self.value())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.buttons() & Qt.LeftButton:
            self._set_value_from_event(event)
            self.sliderMoved.emit(self.value())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._set_value_from_event(event)
            self.sliderMoved.emit(self.value())
            self.sliderReleased.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _set_value_from_event(self, event: QMouseEvent) -> None:
        if self.maximum() <= self.minimum() or self.width() <= 0:
            return
        ratio = max(0.0, min(1.0, event.position().x() / max(1, self.width())))
        value = self.minimum() + round((self.maximum() - self.minimum()) * ratio)
        self.setValue(value)


class PlayerVideoView(QGraphicsView):
    doubleClicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.video_scene = QGraphicsScene(self)
        self.video_item = QGraphicsVideoItem()
        self.video_item.setAspectRatioMode(Qt.KeepAspectRatio)
        self.video_scene.addItem(self.video_item)
        self.setScene(self.video_scene)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setBackgroundBrush(Qt.black)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        size = self.viewport().size()
        self.video_scene.setSceneRect(0, 0, size.width(), size.height())
        self.video_item.setSize(QSizeF(size.width(), size.height()))

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.doubleClicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


@dataclass(slots=True)
class PlayerState:
    playlist: list[str] = field(default_factory=list)
    current_index: int = -1
    playback_mode: str = "sequence"
    volume: int = 80
    playback_rate: float = 1.0
    last_custom_rate: float = 1.0


class PlayerStateStore:
    def __init__(self, config: AppConfig) -> None:
        self.path = Path(config.resolved_player_state_path)

    def load(self) -> PlayerState:
        if not self.path.exists():
            return PlayerState()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return PlayerState()
        state = PlayerState(
            playlist=[normalize_path(path) for path in data.get("playlist", []) if path],
            current_index=int(data.get("current_index", -1)),
            playback_mode=str(data.get("playback_mode", "sequence")),
            volume=int(data.get("volume", 80)),
            playback_rate=float(data.get("playback_rate", 1.0)),
            last_custom_rate=float(data.get("last_custom_rate", 1.0)),
        )
        state.playlist = [path for path in state.playlist if Path(path).exists()]
        if state.current_index >= len(state.playlist):
            state.current_index = -1
        if state.playback_mode not in PLAYBACK_MODES:
            state.playback_mode = "sequence"
        state.volume = max(0, min(100, state.volume))
        state.playback_rate = max(0.1, min(5.0, round(state.playback_rate, 1)))
        state.last_custom_rate = max(0.1, min(5.0, round(state.last_custom_rate, 1)))
        return state

    def save(self, state: PlayerState) -> None:
        ensure_dir(self.path.parent)
        self.path.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8")


class PlayerContext:
    def __init__(self) -> None:
        self.config_manager = ConfigManager()
        self.config = self.config_manager.load()
        self.store = LibraryStoreCollection(self.config)
        self.password: str | None = None

    def unlock_interactively(self, parent: QWidget | None = None) -> bool:
        if self.config.password_salt_b64 and self.config.password_hash_b64:
            return self._login(parent)
        return self._setup_password(parent)

    def ensure_library_for_file(self, path: str) -> None:
        normalized_path = normalize_path(path)
        if self.store.matching_root(normalized_path):
            return
        parent = normalize_path(Path(normalized_path).parent)
        roots = list(self.config.resolved_library_roots)
        if parent not in roots:
            roots.append(parent)
            self.config = self.config_manager.update({"library_roots": roots})
            self.store.update_config(self.config)

    def record_session(self, record: PlayerSessionRecord) -> bool:
        self.ensure_library_for_file(record.path)
        return self.store.record_player_session(
            path=record.path,
            started_at=record.started_at,
            ended_at=record.ended_at,
            watched_seconds=record.watched_seconds,
            media_progress_seconds=record.media_progress_seconds,
            threshold_seconds=self.config.watch_threshold_seconds,
            max_playtime_ms=record.max_playtime_ms,
            last_playtime_ms=record.last_playtime_ms,
            duration_seconds=record.duration_seconds,
            source="self_player",
        )

    def playlist_stats(self, paths: list[str]) -> dict[str, dict[str, object]]:
        return self.store.stats_for_paths(paths)

    def close(self) -> None:
        self.store.flush_all()
        self.store.lock()

    @property
    def unlocked(self) -> bool:
        return self.store.unlocked

    def _setup_password(self, parent: QWidget | None) -> bool:
        while True:
            password, ok = QInputDialog.getText(
                parent,
                "设置访问密码",
                "首次使用请设置至少 4 个字符的访问密码：",
                QLineEdit.Password,
            )
            if not ok:
                return False
            password = password.strip()
            if len(password) < 4:
                QMessageBox.warning(parent, "密码太短", "密码至少需要 4 个字符。")
                continue
            material = PasswordMaterial.from_password(password)
            self.config = self.config_manager.update(
                {
                    "password_salt_b64": material.salt_b64,
                    "password_hash_b64": material.password_hash_b64,
                }
            )
            self.store.update_config(self.config)
            self.store.unlock(password)
            self.password = password
            return True

    def _login(self, parent: QWidget | None) -> bool:
        while True:
            password, ok = QInputDialog.getText(parent, "解锁统计库", "请输入访问密码：", QLineEdit.Password)
            if not ok:
                return False
            if verify_password(password, self.config.password_salt_b64, self.config.password_hash_b64):
                self.store.unlock(password)
                self.password = password
                return True
            QMessageBox.warning(parent, "密码错误", "密码不正确，请重新输入。")


class PlayerWindow(QMainWindow):
    subtitle_translation_finished = Signal(str, str, str, str)

    def __init__(self, context: PlayerContext) -> None:
        super().__init__()
        self.context = context
        self.state_store = PlayerStateStore(context.config)
        self.state = self.state_store.load()
        self.tracker = PlayerSessionTracker()
        self.current_path: str | None = None
        self.user_seeking = False
        self._ending_media = False
        self.last_custom_rate = self.state.last_custom_rate if self.state.last_custom_rate != 1.0 else self.state.playback_rate
        if self.last_custom_rate == 1.0:
            self.last_custom_rate = 1.0
        self.duration_probe = DurationProbe(context.config)
        self.duration_cache: dict[str, float | None] = {}
        self.playlist_stats_cache: dict[str, dict[str, object]] = {}
        self.shuffle_queue = ShuffleQueue()

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.video = PlayerVideoView(self)
        self.video.doubleClicked.connect(self._toggle_fullscreen)
        self.speed_hud = QLabel(self)
        self.speed_hud.setObjectName("speedHud")
        self.speed_hud.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.speed_hud.hide()
        self.subtitle_label = QLabel(self)
        self.subtitle_label.setObjectName("subtitleOverlay")
        self.subtitle_label.setAlignment(Qt.AlignCenter)
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.subtitle_label.hide()
        self.subtitle_cues: list[SubtitleCue] = []
        self.subtitle_path: Path | None = None
        self.active_subtitle_translations: set[str] = set()
        self.subtitle_translation_queue: list[tuple[str, str]] = []
        self.subtitle_translation_running = False
        self.subtitle_translation_finished.connect(self._subtitle_translation_finished)
        self.hud_timer = QTimer(self)
        self.hud_timer.setSingleShot(True)
        self.hud_timer.timeout.connect(self.speed_hud.hide)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video.video_item)

        self.playlist = QListWidget(self)
        self.playlist.setSelectionMode(QAbstractItemView.SingleSelection)
        self.playlist.itemDoubleClicked.connect(self._play_item)
        self.search_input = QLineEdit(self)
        self.search_input.setPlaceholderText("搜索播放列表")
        self.search_input.textChanged.connect(self._filter_playlist)
        self.sort_combo = QComboBox(self)
        self.sort_combo.addItem("手动顺序", SORT_MANUAL)
        self.sort_combo.addItem("文件名称", SORT_NAME)
        self.sort_combo.addItem("下载时间", SORT_DOWNLOAD_TIME)
        self.sort_combo.addItem("视频时长", SORT_DURATION)
        self.sort_combo.addItem("播放次数", SORT_PLAY_COUNT)
        self.sort_combo.addItem("累计观看", SORT_WATCH_SECONDS)
        self.sort_combo.addItem("媒体进度", SORT_MEDIA_PROGRESS_SECONDS)
        self.sort_combo.addItem("完成度", SORT_COMPLETION)
        self.sort_combo.addItem("最近观看", SORT_LAST_WATCHED_AT)
        self.sort_combo.currentIndexChanged.connect(self._sort_playlist_by_selected)

        self.position_slider = SeekSlider(Qt.Horizontal, self)
        self.position_slider.setRange(0, 0)
        self.position_slider.setTracking(True)
        self.position_slider.sliderPressed.connect(self._begin_seek)
        self.position_slider.sliderReleased.connect(self._finish_seek)
        self.position_slider.sliderMoved.connect(self._preview_seek)

        self.time_label = QLabel("00:00 / 00:00", self)
        self.speed_label = QLabel("1.0x", self)
        self.translation_status_label = QLabel("字幕翻译：空闲", self)
        self.translation_status_label.setObjectName("translationStatus")
        self.volume_slider = QSlider(Qt.Horizontal, self)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(120)
        self.volume_slider.valueChanged.connect(self._set_volume)

        self.mode_combo = QComboBox(self)
        for key, label in PLAYBACK_MODES.items():
            self.mode_combo.addItem(label, key)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)

        self.observe_timer = QTimer(self)
        self.observe_timer.setInterval(1000)
        self.observe_timer.timeout.connect(self._observe_session)

        self._build_ui()
        self._wire_player()
        self._restore_state()
        self._install_shortcuts()
        self._apply_modern_style()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.subtitle_translation_running or self.subtitle_translation_queue:
            self._set_translation_status("仍在翻译，请等待完成")
            QMessageBox.information(self, "字幕翻译中", "当前还有字幕翻译任务未完成。请等待翻译完成后再关闭播放器。")
            event.ignore()
            return
        self._finish_session()
        self._capture_state()
        self.state_store.save(self.state)
        self.context.close()
        event.accept()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_overlays()

    def prompt_unlock(self) -> None:
        if self.context.unlocked:
            return
        if self.context.unlock_interactively(self):
            self._refresh_playlist_stats()
            self.statusBar().showMessage("统计库已解锁，播放记录会写入加密统计库。", 5000)
        else:
            self.statusBar().showMessage("统计库未解锁：可以播放视频，但关闭前未解锁的记录不会落盘。", 8000)

    def _build_ui(self) -> None:
        self.setWindowTitle("自研视频播放器")
        self.resize(1180, 720)

        self.toolbar = QToolBar("播放器工具栏", self)
        self.toolbar.setMovable(False)
        self.addToolBar(self.toolbar)

        add_action = QAction("添加文件", self)
        add_action.triggered.connect(self._add_files)
        self.toolbar.addAction(add_action)

        unlock_action = QAction("解锁统计", self)
        unlock_action.triggered.connect(self.prompt_unlock)
        self.toolbar.addAction(unlock_action)

        remove_action = QAction("移除", self)
        remove_action.triggered.connect(self._remove_selected)
        self.toolbar.addAction(remove_action)

        clear_action = QAction("清空", self)
        clear_action.triggered.connect(self._clear_playlist)
        self.toolbar.addAction(clear_action)

        self.toolbar.addSeparator()
        self.toolbar.addWidget(QLabel("播放模式：", self))
        self.toolbar.addWidget(self.mode_combo)

        self.splitter = QSplitter(Qt.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.video)

        self.side_panel = QWidget(self)
        side_layout = QVBoxLayout(self.side_panel)
        side_layout.setContentsMargins(8, 8, 8, 8)
        side_layout.addWidget(QLabel("播放列表", self))
        side_layout.addWidget(self.search_input)
        side_layout.addWidget(self.sort_combo)
        side_layout.addWidget(self.playlist)
        self.splitter.addWidget(self.side_panel)
        self.splitter.setStretchFactor(0, 5)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([900, 280])

        self.controls = QWidget(self)
        self.controls.setObjectName("playerControls")
        self.controls.setMinimumHeight(104)
        self.controls.setMaximumHeight(132)
        controls_layout = QVBoxLayout(self.controls)
        controls_layout.setContentsMargins(8, 8, 8, 8)
        progress_row = QHBoxLayout()
        progress_row.addWidget(self.position_slider, 1)
        progress_row.addWidget(self.time_label, 0)
        controls_layout.addLayout(progress_row)

        row = QHBoxLayout()
        self.previous_button = QPushButton(self.style().standardIcon(QStyle.SP_MediaSkipBackward), "", self)
        self.play_button = QPushButton(self.style().standardIcon(QStyle.SP_MediaPlay), "", self)
        self.stop_button = QPushButton(self.style().standardIcon(QStyle.SP_MediaStop), "", self)
        self.next_button = QPushButton(self.style().standardIcon(QStyle.SP_MediaSkipForward), "", self)
        self.slower_button = QPushButton("X -0.1x", self)
        self.reset_speed_button = QPushButton("Z 1.0x", self)
        self.faster_button = QPushButton("C +0.1x", self)
        self.fullscreen_button = QPushButton("全屏", self)
        self.playlist_button = QPushButton("隐藏列表", self)

        self.previous_button.clicked.connect(self._play_previous)
        self.play_button.clicked.connect(self._toggle_play)
        self.stop_button.clicked.connect(self._stop)
        self.next_button.clicked.connect(self._play_next)
        self.slower_button.clicked.connect(lambda: self._change_speed(-0.1))
        self.reset_speed_button.clicked.connect(self._toggle_speed_reset)
        self.faster_button.clicked.connect(lambda: self._change_speed(0.1))
        self.fullscreen_button.clicked.connect(self._toggle_fullscreen)
        self.playlist_button.clicked.connect(self._toggle_playlist_panel)

        for button in (
            self.previous_button,
            self.play_button,
            self.stop_button,
            self.next_button,
            self.slower_button,
            self.reset_speed_button,
            self.faster_button,
            self.fullscreen_button,
            self.playlist_button,
        ):
            row.addWidget(button)

        for speed in (0.5, 1.25, 1.5, 2.0):
            button = QPushButton(f"{speed:g}x", self)
            button.clicked.connect(lambda _checked=False, value=speed: self._set_speed(value))
            row.addWidget(button)

        row.addWidget(self.speed_label)
        row.addWidget(self.translation_status_label)
        row.addStretch(1)
        row.addWidget(QLabel("音量", self))
        row.addWidget(self.volume_slider)
        controls_layout.addLayout(row)

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(self.controls, 0)
        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar(self))

    def _wire_player(self) -> None:
        self.player.playbackStateChanged.connect(self._playback_state_changed)
        self.player.positionChanged.connect(self._position_changed)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.player.errorOccurred.connect(self._player_error)

    def _restore_state(self) -> None:
        self.volume_slider.setValue(self.state.volume)
        self.audio.setVolume(self.state.volume / 100.0)
        self._set_speed(self.state.playback_rate, remember=False, show_hud=False)
        mode_index = self.mode_combo.findData(self.state.playback_mode)
        self.mode_combo.setCurrentIndex(max(0, mode_index))
        for path in self.state.playlist:
            self._append_playlist_item(path)
        if 0 <= self.state.current_index < self.playlist.count():
            self.playlist.setCurrentRow(self.state.current_index)

    def _install_shortcuts(self) -> None:
        shortcuts = [
            ("Space", self._toggle_play),
            ("X", lambda: self._change_speed(-0.1)),
            ("C", lambda: self._change_speed(0.1)),
            ("Z", self._toggle_speed_reset),
            ("[", lambda: self._change_speed(-0.1)),
            ("]", lambda: self._change_speed(0.1)),
            ("\\", self._toggle_speed_reset),
            ("F", self._toggle_fullscreen),
            ("F11", self._toggle_fullscreen),
            ("Escape", self._exit_fullscreen),
            ("P", self._toggle_playlist_panel),
            ("Left", lambda: self.player.setPosition(max(0, self.player.position() - 5000))),
            ("Right", lambda: self.player.setPosition(self.player.position() + 5000)),
        ]
        for key, callback in shortcuts:
            shortcut = QShortcut(QKeySequence(key), self, activated=callback)
            shortcut.setContext(Qt.ApplicationShortcut)

    def _apply_modern_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background: #101114;
                color: #f1f3f5;
                font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif;
                font-size: 13px;
            }
            QGraphicsView {
                background: #050505;
                border: none;
            }
            QToolBar {
                background: #151821;
                border: none;
                padding: 8px;
                spacing: 8px;
            }
            QToolButton, QPushButton {
                background: #242936;
                border: 1px solid #343b4d;
                border-radius: 6px;
                color: #f4f7fb;
                padding: 7px 11px;
            }
            QToolButton:hover, QPushButton:hover {
                background: #2f3748;
                border-color: #4ea1ff;
            }
            QToolButton:pressed, QPushButton:pressed {
                background: #1e2533;
            }
            #playerControls {
                background: #14171f;
                border-top: 1px solid #252b38;
            }
            QLabel#speedHud {
                background: rgba(0, 0, 0, 170);
                color: #f7c948;
                border: 1px solid rgba(255, 255, 255, 70);
                border-radius: 8px;
                padding: 10px 14px;
                font-size: 28px;
                font-weight: 700;
            }
            QLabel#subtitleOverlay {
                background: rgba(0, 0, 0, 120);
                color: #ffffff;
                border-radius: 8px;
                padding: 8px 14px;
                font-size: 25px;
                font-weight: 650;
            }
            QLabel#translationStatus {
                color: #f7c948;
                padding: 0 8px;
                min-width: 190px;
            }
            QSplitter::handle {
                background: #252b38;
            }
            QSplitter::handle:hover {
                background: #4ea1ff;
            }
            QListWidget {
                background: #151821;
                border: 1px solid #272d3a;
                border-radius: 8px;
                padding: 6px;
                outline: none;
            }
            QListWidget::item {
                border-radius: 6px;
                padding: 8px;
                margin: 2px 0;
            }
            QListWidget::item:selected {
                background: #25466d;
                color: #ffffff;
            }
            QComboBox {
                background: #202634;
                border: 1px solid #343b4d;
                border-radius: 6px;
                padding: 6px 10px;
                min-width: 110px;
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: #2a303d;
                border-radius: 3px;
            }
            QSlider::sub-page:horizontal {
                background: #4ea1ff;
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                width: 16px;
                height: 16px;
                margin: -5px 0;
                border-radius: 8px;
                background: #f7c948;
                border: 1px solid #ffe28a;
            }
            QStatusBar {
                background: #151821;
                color: #b7c0ce;
                border-top: 1px solid #252b38;
            }
            """
        )

    def _add_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in DEFAULT_VIDEO_EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(self, "添加视频文件", "", f"视频文件 ({patterns});;所有文件 (*.*)")
        if not files:
            return
        existing = set(self._playlist_paths())
        added = 0
        for file_path in files:
            normalized = normalize_path(file_path)
            if normalized in existing:
                continue
            self.context.ensure_library_for_file(normalized)
            self._append_playlist_item(normalized)
            existing.add(normalized)
            added += 1
        if added and self.playlist.currentRow() < 0:
            self.playlist.setCurrentRow(0)
        if added:
            self._refresh_playlist_stats()
        self.statusBar().showMessage(f"已添加 {added} 个视频文件", 3000)

    def _append_playlist_item(self, path: str) -> None:
        item = QListWidgetItem(self._playlist_item_text(path))
        item.setData(Qt.UserRole, path)
        item.setToolTip(path)
        self.playlist.addItem(item)
        self._filter_playlist(self.search_input.text())

    def _filter_playlist(self, keyword: str) -> None:
        for index in range(self.playlist.count()):
            item = self.playlist.item(index)
            path = self._path_at(index)
            item.setHidden(not playlist_item_matches(path, keyword))

    def _sort_playlist_by_selected(self) -> None:
        mode = str(self.sort_combo.currentData() or SORT_MANUAL)
        if mode == SORT_MANUAL or self.playlist.count() <= 1:
            return
        if mode in {SORT_PLAY_COUNT, SORT_WATCH_SECONDS, SORT_MEDIA_PROGRESS_SECONDS, SORT_COMPLETION, SORT_LAST_WATCHED_AT}:
            if not self.context.unlocked:
                self.statusBar().showMessage("需要先解锁统计库，才能按播放统计排序。", 5000)
                return
            self._refresh_playlist_stats()
        current_path = self.current_path or self._path_at(self.playlist.currentRow())
        paths = sort_playlist_paths(
            self._playlist_paths(),
            mode,
            get_file_timestamp=self._file_download_time,
            get_duration=self._duration_for_path,
            get_stats=self._stats_for_path,
        )
        self._replace_playlist(paths, current_path)
        self.statusBar().showMessage(f"播放列表已按{self.sort_combo.currentText()}排序", 2500)

    def _replace_playlist(self, paths: list[str], current_path: str) -> None:
        self.playlist.clear()
        for path in paths:
            self._append_playlist_item(path)
        if current_path:
            for index, path in enumerate(paths):
                if path == current_path:
                    self.playlist.setCurrentRow(index)
                    break
        elif self.playlist.count() > 0:
            self.playlist.setCurrentRow(0)
        self._filter_playlist(self.search_input.text())

    def _file_download_time(self, path: str) -> float:
        try:
            return Path(path).stat().st_ctime
        except OSError:
            return 0.0

    def _duration_for_path(self, path: str) -> float | None:
        normalized = normalize_path(path)
        if normalized not in self.duration_cache:
            duration, _status = self.duration_probe.probe_seconds(normalized)
            self.duration_cache[normalized] = duration
        return self.duration_cache[normalized]

    def _refresh_playlist_stats(self) -> None:
        if not self.context.unlocked:
            self.playlist_stats_cache = {}
            return
        paths = self._playlist_paths()
        try:
            self.playlist_stats_cache = self.context.playlist_stats(paths)
        except Exception as exc:  # noqa: BLE001
            self.statusBar().showMessage(f"播放统计读取失败：{exc}", 5000)
            return
        for index in range(self.playlist.count()):
            item = self.playlist.item(index)
            path = self._path_at(index)
            item.setText(self._playlist_item_text(path))
        self._filter_playlist(self.search_input.text())

    def _playlist_item_text(self, path: str) -> str:
        lines = [Path(path).name, path]
        stats = self._stats_for_path(path)
        if stats:
            play_count = int(stats.get("play_count") or 0)
            watch_seconds = float(stats.get("total_watch_seconds") or 0)
            progress_seconds = float(stats.get("total_media_progress_seconds") or 0)
            completion = stats.get("best_completion_ratio")
            detail = f"播放 {play_count} 次 | 观看 {self._format_seconds(watch_seconds)} | 进度 {self._format_seconds(progress_seconds)}"
            if completion is not None:
                detail += f" | 完成 {round(float(completion) * 100)}%"
            lines.append(detail)
        return "\n".join(lines)

    def _stats_for_path(self, path: str) -> dict[str, object]:
        return self.playlist_stats_cache.get(normalize_path(path), {})

    def _remove_selected(self) -> None:
        row = self.playlist.currentRow()
        if row < 0:
            return
        path = self._path_at(row)
        if path == self.current_path:
            self._stop()
            self.current_path = None
        self.playlist.takeItem(row)

    def _clear_playlist(self) -> None:
        self._stop()
        self.playlist.clear()
        self.current_path = None

    def _play_item(self, item: QListWidgetItem) -> None:
        self._play_index(self.playlist.row(item))

    def _toggle_play(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
            return
        if self.current_path:
            self.player.play()
            return
        row = self.playlist.currentRow()
        if row < 0 and self.playlist.count() > 0:
            row = 0
        self._play_index(row)

    def _stop(self) -> None:
        self._finish_session()
        self.player.stop()
        self.observe_timer.stop()
        self.play_button.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))

    def _play_index(self, index: int) -> None:
        if index < 0 or index >= self.playlist.count():
            return
        path = self._path_at(index)
        if not path:
            return
        self._finish_session()
        self.current_path = path
        self.playlist.setCurrentRow(index)
        self.player.setSource(QUrl.fromLocalFile(path))
        self._load_subtitle_for_video(path)
        self.tracker.begin(
            path=path,
            position_ms=0,
            duration_ms=self.player.duration() or None,
            is_playing=False,
            playback_rate=self.player.playbackRate(),
        )
        self.player.play()
        self.observe_timer.start()
        self.statusBar().showMessage(path)

    def _play_previous(self) -> None:
        if self.playlist.count() == 0:
            return
        if self.state.playback_mode == "shuffle":
            previous_path = self.shuffle_queue.previous_path(self._playlist_paths())
            previous_index = self._index_for_path(previous_path)
            if previous_index is not None:
                self._play_index(previous_index)
            else:
                self.statusBar().showMessage("随机播放没有可回退的上一项。", 2500)
            return
        row = self.playlist.currentRow()
        if row <= 0:
            row = self.playlist.count() - 1 if self.state.playback_mode == "repeat_all" else 0
        else:
            row -= 1
        self._play_index(row)

    def _play_next(self) -> None:
        self._play_next_from_current()

    def _play_next_from_current(self) -> None:
        current_path = self.current_path or self._path_at(self.playlist.currentRow())
        next_index = self._next_index()
        if next_index is None:
            self._stop()
            return
        if self.state.playback_mode == "shuffle":
            next_path = self._path_at(next_index)
            if current_path and next_path and current_path != next_path:
                self.shuffle_queue.remember(current_path)
        self._play_index(next_index)

    def _next_index(self) -> int | None:
        if self.playlist.count() == 0:
            return None
        current = self.playlist.currentRow()
        if self.state.playback_mode == "shuffle":
            next_path = self.shuffle_queue.next_path(self._shuffle_candidate_paths(), self._path_at(current))
            return self._index_for_path(next_path) if next_path else None
        if self.state.playback_mode == "repeat_one":
            return max(0, current)
        if current + 1 < self.playlist.count():
            return current + 1
        if self.state.playback_mode == "repeat_all":
            return 0
        return None

    def _playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        is_playing = state == QMediaPlayer.PlayingState
        if is_playing and self.current_path and not self.tracker.active_path:
            self.tracker.begin(
                path=self.current_path,
                position_ms=self.player.position(),
                duration_ms=self.player.duration() or None,
                is_playing=True,
                playback_rate=self.player.playbackRate(),
            )
        self._observe_session(is_playing=is_playing)
        if state == QMediaPlayer.PausedState:
            self._finish_session()
        self.play_button.setIcon(
            self.style().standardIcon(QStyle.SP_MediaPause if is_playing else QStyle.SP_MediaPlay)
        )

    def _position_changed(self, position: int) -> None:
        if not self.user_seeking:
            self.position_slider.setValue(position)
        self._update_time_label(position, self.player.duration())
        self._update_subtitle(position)
        self._observe_session()

    def _duration_changed(self, duration: int) -> None:
        self.position_slider.setRange(0, max(0, duration))
        self._update_time_label(self.player.position(), duration)
        self._observe_session()

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status != QMediaPlayer.EndOfMedia or self._ending_media:
            return
        self._ending_media = True
        try:
            self._finish_session()
            next_index = self._next_index()
            if next_index is not None:
                if self.state.playback_mode == "shuffle" and self.current_path and self._path_at(next_index) != self.current_path:
                    self.shuffle_queue.remember(self.current_path)
                self._play_index(next_index)
        finally:
            self._ending_media = False

    def _player_error(self, error: QMediaPlayer.Error, error_string: str) -> None:
        if error == QMediaPlayer.NoError:
            return
        QMessageBox.warning(self, "播放失败", error_string or "当前文件无法由系统媒体后端解码。")

    def _observe_session(self, *, is_playing: bool | None = None) -> None:
        if not self.tracker.active_path:
            return
        playing = self.player.playbackState() == QMediaPlayer.PlayingState if is_playing is None else is_playing
        self.tracker.observe(
            position_ms=self.player.position(),
            duration_ms=self.player.duration() or None,
            is_playing=playing,
            playback_rate=self.player.playbackRate(),
        )

    def _finish_session(self) -> None:
        record = self.tracker.finish(
            position_ms=self.player.position(),
            duration_ms=self.player.duration() or None,
            is_playing=self.player.playbackState() == QMediaPlayer.PlayingState,
            playback_rate=self.player.playbackRate(),
        )
        if not record:
            return
        if self.context.record_session(record):
            self._refresh_playlist_stats()
            self.statusBar().showMessage(
                f"已记录：实际观看 {self._format_seconds(record.watched_seconds)}，进度 {self._format_seconds(record.media_progress_seconds)}",
                5000,
            )

    def _begin_seek(self) -> None:
        self.user_seeking = True

    def _preview_seek(self, value: int) -> None:
        self._update_time_label(value, self.player.duration())

    def _finish_seek(self) -> None:
        self.user_seeking = False
        self.player.setPosition(self.position_slider.value())

    def _set_volume(self, value: int) -> None:
        self.audio.setVolume(max(0, min(100, value)) / 100.0)

    def _change_speed(self, delta: float) -> None:
        self._set_speed(self.player.playbackRate() + delta)

    def _set_speed(self, value: float, *, remember: bool = True, show_hud: bool = True) -> None:
        speed = max(0.1, min(5.0, round(value, 1)))
        if remember and speed != 1.0:
            self.last_custom_rate = speed
        self.player.setPlaybackRate(speed)
        self.speed_label.setText(f"{speed:.1f}x")
        self.statusBar().showMessage(f"倍速 {speed:.1f}x", 1200)
        if show_hud:
            self._show_speed_hud(speed)

    def _toggle_speed_reset(self) -> None:
        current = round(self.player.playbackRate(), 1)
        if current == 1.0 and self.last_custom_rate != 1.0:
            self._set_speed(self.last_custom_rate, remember=False)
            return
        if current != 1.0:
            self.last_custom_rate = current
        self._set_speed(1.0, remember=False)

    def _show_speed_hud(self, speed: float) -> None:
        self.speed_hud.setText(f"{speed:.1f}x")
        self.speed_hud.adjustSize()
        self.speed_hud.show()
        self._position_overlays()
        self.speed_hud.raise_()
        self.hud_timer.start(1200)

    def _load_subtitle_for_video(self, path: str) -> None:
        self.subtitle_cues = []
        self.subtitle_path = None
        self.subtitle_label.hide()
        subtitle_path = find_sidecar_subtitle(path)
        if not subtitle_path:
            return
        self._load_subtitle_path(subtitle_path)
        self._maybe_auto_translate_subtitle(path, subtitle_path)

    def _load_subtitle_path(self, subtitle_path: Path) -> bool:
        try:
            self.subtitle_cues = load_subtitle_file(subtitle_path)
        except Exception as exc:  # noqa: BLE001
            self.statusBar().showMessage(f"字幕加载失败：{exc}", 5000)
            return False
        self.subtitle_path = subtitle_path
        self.statusBar().showMessage(f"已加载字幕：{subtitle_path.name}", 5000)
        return True

    def _maybe_auto_translate_subtitle(self, video_path: str, subtitle_path: Path) -> None:
        if subtitle_path.suffix.lower() != ".srt":
            return
        if find_translated_sidecar_subtitle(video_path):
            return
        try:
            entries = read_srt_entries(subtitle_path)
        except Exception as exc:  # noqa: BLE001
            self.statusBar().showMessage(f"字幕翻译跳过：SRT 解析失败：{exc}", 5000)
            return
        if not entries or srt_entries_look_chinese(entries):
            return
        source_key = normalize_path(str(subtitle_path))
        if source_key in self.active_subtitle_translations:
            return
        self.active_subtitle_translations.add(source_key)
        self.subtitle_translation_queue.append((normalize_path(video_path), source_key))
        self._set_translation_status(f"已排队 {len(self.subtitle_translation_queue)} 个")
        self._log_subtitle_translation("queued", video_path, subtitle_path, "")
        self._start_next_subtitle_translation()

    def _start_next_subtitle_translation(self) -> None:
        if self.subtitle_translation_running or not self.subtitle_translation_queue:
            return
        video_path, source_path = self.subtitle_translation_queue.pop(0)
        self.subtitle_translation_running = True
        source = Path(source_path)
        self._set_translation_status(f"正在翻译 {source.name}")
        self._log_subtitle_translation("start", video_path, source, "")

        def run_translation() -> None:
            target = ""
            error = ""
            try:
                client = OpenAITranslationClient()
                target = str(translate_srt_file(source, translator=client.translate_batch))
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
            self.subtitle_translation_finished.emit(video_path, source_path, target, error)

        threading.Thread(target=run_translation).start()

    def _subtitle_translation_finished(self, video_path: str, source_path: str, target_path: str, error: str) -> None:
        self.active_subtitle_translations.discard(source_path)
        self.subtitle_translation_running = False
        if error:
            self.statusBar().showMessage(f"字幕自动翻译失败：{error}", 8000)
            self._log_subtitle_translation("failed", video_path, Path(source_path), error)
            self._set_translation_status(f"失败 {Path(source_path).name}")
            self._start_next_subtitle_translation()
            return
        target = Path(target_path)
        self.statusBar().showMessage(f"字幕已翻译：{target.name}", 6000)
        self._log_subtitle_translation("success", video_path, target, "")
        self._set_translation_status(f"完成 {target.name}")
        if self.current_path and normalize_path(self.current_path) == video_path and target.exists():
            self._load_subtitle_path(target)
        self._start_next_subtitle_translation()

    def _set_translation_status(self, message: str) -> None:
        suffix = f"，待翻译 {len(self.subtitle_translation_queue)} 个" if self.subtitle_translation_queue else ""
        self.translation_status_label.setText(f"字幕翻译：{message}{suffix}")

    def _log_subtitle_translation(self, status: str, video_path: str, subtitle_path: Path, message: str) -> None:
        log_path = Path(self.context.config.resolved_player_state_path).parent / "logs" / "subtitle_translation.log"
        ensure_dir(log_path.parent)
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        line = f"{timestamp}\t{status}\tvideo={video_path}\tsubtitle={subtitle_path}"
        if message:
            line += f"\tmessage={message}"
        try:
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            return

    def _update_subtitle(self, position_ms: int) -> None:
        if not self.subtitle_cues:
            self.subtitle_label.hide()
            return
        cue = cue_at(self.subtitle_cues, position_ms)
        if cue is None:
            self.subtitle_label.hide()
            return
        if self.subtitle_label.text() != cue.text:
            self.subtitle_label.setText(cue.text)
        self.subtitle_label.show()
        self._position_overlays()
        self.subtitle_label.raise_()

    def _position_overlays(self) -> None:
        top_left = self.video.mapTo(self, QPoint(0, 0))
        if self.speed_hud.isVisible():
            self.speed_hud.move(top_left + QPoint(18, 18))
        if self.subtitle_label.isVisible():
            video_width = max(1, self.video.width())
            video_height = max(1, self.video.height())
            width = min(max(360, int(video_width * 0.82)), max(1, video_width - 60))
            self.subtitle_label.setFixedWidth(width)
            self.subtitle_label.adjustSize()
            x = top_left.x() + max(0, (video_width - self.subtitle_label.width()) // 2)
            y = top_left.y() + max(0, video_height - self.subtitle_label.height() - 38)
            self.subtitle_label.move(x, y)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self._exit_fullscreen()
            return
        self.toolbar.hide()
        self.statusBar().hide()
        self.fullscreen_button.setText("退出全屏")
        self.showFullScreen()

    def _exit_fullscreen(self) -> None:
        if not self.isFullScreen():
            return
        self.showNormal()
        self.toolbar.show()
        self.statusBar().show()
        self.fullscreen_button.setText("全屏")

    def _toggle_playlist_panel(self) -> None:
        if self.side_panel.isVisible():
            self.side_panel.hide()
            self.playlist_button.setText("显示列表")
            return
        self.side_panel.show()
        self.playlist_button.setText("隐藏列表")
        sizes = self.splitter.sizes()
        total = sum(sizes) or max(1, self.width())
        if len(sizes) >= 2 and sizes[1] <= 1:
            self.splitter.setSizes([max(1, int(total * 0.78)), max(180, int(total * 0.22))])

    def _mode_changed(self) -> None:
        self.state.playback_mode = str(self.mode_combo.currentData() or "sequence")
        if self.state.playback_mode != "shuffle":
            self.shuffle_queue.clear()

    def _capture_state(self) -> None:
        self.state.playlist = self._playlist_paths()
        self.state.current_index = self.playlist.currentRow()
        self.state.playback_mode = str(self.mode_combo.currentData() or "sequence")
        self.state.volume = self.volume_slider.value()
        self.state.playback_rate = self.player.playbackRate()
        self.state.last_custom_rate = self.last_custom_rate

    def _playlist_paths(self) -> list[str]:
        return [self._path_at(index) for index in range(self.playlist.count()) if self._path_at(index)]

    def _shuffle_candidate_paths(self) -> list[str]:
        visible_paths = [
            self._path_at(index)
            for index in range(self.playlist.count())
            if self._path_at(index) and not self.playlist.item(index).isHidden()
        ]
        return visible_paths or self._playlist_paths()

    def _index_for_path(self, target_path: str | None) -> int | None:
        if not target_path:
            return None
        for index in range(self.playlist.count()):
            if self._path_at(index) == target_path:
                return index
        return None

    def _path_at(self, index: int) -> str:
        item = self.playlist.item(index)
        return str(item.data(Qt.UserRole) or "") if item else ""

    def _update_time_label(self, position_ms: int, duration_ms: int) -> None:
        self.time_label.setText(f"{self._format_seconds(position_ms / 1000)} / {self._format_seconds(duration_ms / 1000)}")

    @staticmethod
    def _format_seconds(total_seconds: float | int) -> str:
        seconds = max(0, int(total_seconds))
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"


def main() -> int:
    _write_startup_log("starting player")
    _clear_error_log()
    try:
        app = QApplication(sys.argv)
        context = PlayerContext()
        window = PlayerWindow(context)
        window.show()
        QTimer.singleShot(300, window.prompt_unlock)
        _write_startup_log("window shown")
        return app.exec()
    except Exception:  # noqa: BLE001
        details = traceback.format_exc()
        _write_startup_log(details)
        raise


def _write_startup_log(message: str) -> None:
    log_path = Path(__file__).resolve().parents[2] / "data" / "logs" / "player_startup.log"
    ensure_dir(log_path.parent)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(message.rstrip() + "\n")


def _clear_error_log() -> None:
    log_path = Path(__file__).resolve().parents[2] / "data" / "logs" / "player_error.log"
    if log_path.exists():
        log_path.unlink()
