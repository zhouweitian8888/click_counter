const state = {
  authenticated: false,
  passwordConfigured: false,
  config: null,
  summary: null,
  selectedRoot: "",
  libraryRoots: [],
};

const els = {
  authView: document.getElementById("authView"),
  dashboardView: document.getElementById("dashboardView"),
  authHint: document.getElementById("authHint"),
  passwordInput: document.getElementById("passwordInput"),
  setupPasswordButton: document.getElementById("setupPasswordButton"),
  loginButton: document.getElementById("loginButton"),
  logoutButton: document.getElementById("logoutButton"),
  libraryRootInput: document.getElementById("libraryRootInput"),
  addLibraryButton: document.getElementById("addLibraryButton"),
  libraryList: document.getElementById("libraryList"),
  selectedLibraryText: document.getElementById("selectedLibraryText"),
  statusText: document.getElementById("statusText"),
  activeHint: document.getElementById("activeHint"),
  metricKnownVideos: document.getElementById("metricKnownVideos"),
  metricWatchedVideos: document.getElementById("metricWatchedVideos"),
  metricUnwatchedVideos: document.getElementById("metricUnwatchedVideos"),
  metricPlayCount: document.getElementById("metricPlayCount"),
  metricWatchSeconds: document.getElementById("metricWatchSeconds"),
  metricIndexedFiles: document.getElementById("metricIndexedFiles"),
  resultCountText: document.getElementById("resultCountText"),
  videoTableBody: document.getElementById("videoTableBody"),
  sortableHeaders: document.querySelectorAll("th[data-sort]"),
  directorySelect: document.getElementById("directorySelect"),
  searchInput: document.getElementById("searchInput"),
  filterSelect: document.getElementById("filterSelect"),
  sortSelect: document.getElementById("sortSelect"),
  dirSelect: document.getElementById("dirSelect"),
  thresholdInput: document.getElementById("thresholdInput"),
  pollInput: document.getElementById("pollInput"),
  idleInput: document.getElementById("idleInput"),
  refreshButton: document.getElementById("refreshButton"),
  rescanButton: document.getElementById("rescanButton"),
  saveConfigButton: document.getElementById("saveConfigButton"),
};

const SORT_DEFAULT_DIR = {
  file_name: "asc",
  path: "asc",
  play_count: "desc",
  watch_seconds: "desc",
  media_progress_seconds: "desc",
  duration_seconds: "desc",
  completion: "desc",
  last_watched_at: "desc",
};

function formatSeconds(totalSeconds) {
  if (totalSeconds == null) return "--";
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = seconds % 60;
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}` : `${minutes}:${String(secs).padStart(2, "0")}`;
}

function formatRatio(ratio) {
  if (ratio == null || Number.isNaN(ratio)) return "未知";
  return `${Math.round(ratio * 100)}%`;
}

function formatDate(value) {
  if (!value) return "未观看";
  try {
    return new Date(value).toLocaleString("zh-CN", { hour12: false });
  } catch {
    return value;
  }
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...options,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `HTTP ${response.status}`);
  }
  return response.json();
}

function setView() {
  els.authView.classList.toggle("hidden", state.authenticated);
  els.dashboardView.classList.toggle("hidden", !state.authenticated);
  els.setupPasswordButton.classList.toggle("hidden", state.passwordConfigured);
  els.loginButton.classList.toggle("hidden", !state.passwordConfigured);
  els.authHint.textContent = state.passwordConfigured
    ? "请输入密码后才能查看任何统计内容。"
    : "这是第一次使用，请先设置一个访问密码。";
}

function resetMetrics() {
  els.metricKnownVideos.textContent = "--";
  els.metricWatchedVideos.textContent = "--";
  els.metricUnwatchedVideos.textContent = "--";
  els.metricPlayCount.textContent = "--";
  els.metricWatchSeconds.textContent = "--";
  els.metricIndexedFiles.textContent = "--";
  els.resultCountText.textContent = "未选择视频库";
  els.selectedLibraryText.textContent = "请先选择一个视频库。";
  els.videoTableBody.innerHTML = "";
  els.directorySelect.innerHTML = '<option value="">全部目录</option>';
  updateSortHeaders();
}

function renderLibraryList() {
  els.libraryList.innerHTML = "";
  if (!state.libraryRoots.length) {
    const empty = document.createElement("div");
    empty.className = "library-empty";
    empty.textContent = "还没有跟踪任何视频库路径。";
    els.libraryList.appendChild(empty);
    return;
  }

  state.libraryRoots.forEach((root) => {
    const item = document.createElement("div");
    item.className = `library-item${state.selectedRoot === root ? " selected" : ""}`;
    item.innerHTML = `
      <button class="library-select" data-root="${escapeHtml(root)}" type="button">${escapeHtml(root)}</button>
      <button class="library-remove" data-root="${escapeHtml(root)}" type="button">删除</button>
    `;
    els.libraryList.appendChild(item);
  });

  els.libraryList.querySelectorAll(".library-select").forEach((button) => {
    button.addEventListener("click", async () => {
      state.selectedRoot = button.dataset.root || "";
      renderLibraryList();
      await refreshSelectedLibrary();
    });
  });

  els.libraryList.querySelectorAll(".library-remove").forEach((button) => {
    button.addEventListener("click", async () => {
      const root = button.dataset.root || "";
      await api("/api/library/remove", {
        method: "POST",
        body: JSON.stringify({ root }),
      });
      if (state.selectedRoot === root) {
        state.selectedRoot = "";
        resetMetrics();
      }
      await bootstrap();
    });
  });
}

function updateConfig(config) {
  state.config = config;
  state.libraryRoots = config.resolved_library_roots || [];
  els.thresholdInput.value = config.watch_threshold_seconds;
  els.pollInput.value = config.poll_interval_seconds;
  els.idleInput.value = config.idle_timeout_seconds;
  renderLibraryList();
}

function updateSummary(summary) {
  state.summary = summary;
  els.metricKnownVideos.textContent = summary.library_videos ?? 0;
  els.metricWatchedVideos.textContent = summary.watched_videos ?? 0;
  els.metricUnwatchedVideos.textContent = summary.unwatched_library_videos ?? 0;
  els.metricPlayCount.textContent = summary.total_play_count ?? 0;
  els.metricWatchSeconds.textContent = formatSeconds(summary.total_watch_seconds ?? 0);
  els.metricIndexedFiles.textContent = summary.scan_status?.indexed_files ?? 0;
  els.selectedLibraryText.textContent = `当前视频库：${summary.library_root}`;

  const active = summary.active_session || {};
  if (active.current_path && active.current_path.startsWith(summary.library_root || "")) {
    els.statusText.textContent = "正在监听播放";
    els.activeHint.textContent = `${active.current_path} · 已计入 ${formatSeconds(active.watched_seconds || 0)}`;
  } else if (summary.scan_status?.running) {
    els.statusText.textContent = "正在重扫视频库";
    els.activeHint.textContent = `已索引 ${summary.scan_status.indexed_files || 0} 个文件`;
  } else {
    els.statusText.textContent = "静默运行中";
    els.activeHint.textContent = "当前只显示选中视频库的统计";
  }

  const previous = els.directorySelect.value;
  els.directorySelect.innerHTML = '<option value="">全部目录</option>';
  (summary.directories || []).forEach((directory) => {
    const option = document.createElement("option");
    option.value = directory;
    option.textContent = directory;
    els.directorySelect.appendChild(option);
  });
  if ([...els.directorySelect.options].some((opt) => opt.value === previous)) {
    els.directorySelect.value = previous;
  }
}

function renderRows(items) {
  els.videoTableBody.innerHTML = "";
  if (!items.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 8;
    cell.className = "empty-state";
    cell.textContent = "当前视频库在这个筛选条件下没有统计结果。";
    row.appendChild(cell);
    els.videoTableBody.appendChild(row);
    return;
  }

  items.forEach((item) => {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>
        <div class="video-name">
          <strong>${escapeHtml(item.file_name)}</strong>
          ${item.in_library ? '<span class="badge">当前库内文件</span>' : '<span class="badge">历史播放记录</span>'}
        </div>
      </td>
      <td>${item.play_count}</td>
      <td>${formatSeconds(item.total_watch_seconds)}</td>
      <td>${formatSeconds(item.total_media_progress_seconds ?? 0)}</td>
      <td>${item.duration_seconds == null ? "未知" : formatSeconds(item.duration_seconds)}</td>
      <td>${formatRatio(item.best_completion_ratio)}</td>
      <td>${formatDate(item.last_watched_at)}</td>
      <td class="muted">${escapeHtml(item.path)}</td>
    `;
    els.videoTableBody.appendChild(row);
  });
}

async function loadVideos() {
  if (!state.selectedRoot) {
    resetMetrics();
    return;
  }
  updateSortHeaders();
  const params = new URLSearchParams({
    root: state.selectedRoot,
    search: els.searchInput.value.trim(),
    directory: els.directorySelect.value,
    filter: els.filterSelect.value,
    sort: els.sortSelect.value,
    dir: els.dirSelect.value,
  });
  const data = await api(`/api/videos?${params.toString()}`);
  els.resultCountText.textContent = `当前视频库共 ${data.count} 条结果`;
  renderRows(data.items || []);
}

function updateSortHeaders() {
  els.sortableHeaders.forEach((header) => {
    const sortKey = header.dataset.sort || "";
    const active = sortKey === els.sortSelect.value;
    const direction = active ? els.dirSelect.value : "";
    header.classList.toggle("sorted", active);
    header.dataset.direction = direction;
    header.setAttribute("aria-sort", active ? (direction === "asc" ? "ascending" : "descending") : "none");
    header.title = active ? "点击切换升序/降序" : "点击按此列排序";
  });
}

function chooseTableSort(sortKey) {
  if (!sortKey) return;
  if (els.sortSelect.value === sortKey) {
    els.dirSelect.value = els.dirSelect.value === "asc" ? "desc" : "asc";
  } else {
    els.sortSelect.value = sortKey;
    els.dirSelect.value = SORT_DEFAULT_DIR[sortKey] || "desc";
  }
  updateSortHeaders();
  loadVideos().catch(showError);
}

async function refreshSelectedLibrary() {
  if (!state.selectedRoot) {
    resetMetrics();
    return;
  }
  const summary = await api(`/api/summary?root=${encodeURIComponent(state.selectedRoot)}`);
  updateSummary(summary);
  await loadVideos();
}

async function bootstrap() {
  const data = await api("/api/bootstrap");
  state.authenticated = data.authenticated;
  state.passwordConfigured = data.password_configured;
  state.libraryRoots = data.library_roots || [];
  setView();

  if (!state.authenticated) {
    return;
  }

  const config = await api("/api/config");
  updateConfig(config);
  if (!state.selectedRoot || !state.libraryRoots.includes(state.selectedRoot)) {
    state.selectedRoot = state.libraryRoots[0] || "";
  }
  await refreshSelectedLibrary();
}

async function setupPassword() {
  const password = els.passwordInput.value.trim();
  await api("/api/auth/setup", {
    method: "POST",
    body: JSON.stringify({ password }),
  });
  els.passwordInput.value = "";
  await bootstrap();
}

async function login() {
  const password = els.passwordInput.value.trim();
  await api("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ password }),
  });
  els.passwordInput.value = "";
  await bootstrap();
}

async function logout() {
  await api("/api/auth/logout", {
    method: "POST",
    body: JSON.stringify({}),
  });
  state.authenticated = false;
  state.selectedRoot = "";
  resetMetrics();
  await bootstrap();
}

async function saveConfig() {
  await api("/api/config", {
    method: "POST",
    body: JSON.stringify({
      watch_threshold_seconds: Number(els.thresholdInput.value || 20),
      poll_interval_seconds: Number(els.pollInput.value || 3),
      idle_timeout_seconds: Number(els.idleInput.value || 30),
    }),
  });
  await bootstrap();
}

async function addLibrary() {
  const root = els.libraryRootInput.value.trim();
  if (!root) return;
  await api("/api/library/add", {
    method: "POST",
    body: JSON.stringify({ root }),
  });
  els.libraryRootInput.value = "";
  await bootstrap();
}

async function rescanCurrentLibrary() {
  if (!state.selectedRoot) return;
  els.statusText.textContent = "正在提交重扫任务";
  els.activeHint.textContent = "当前视频库会在后台重新扫描";
  await api("/api/library/rescan", {
    method: "POST",
    body: JSON.stringify({ root: state.selectedRoot }),
  });
  await refreshSelectedLibrary();
}

function wireEvents() {
  els.setupPasswordButton.addEventListener("click", () => setupPassword().catch(showError));
  els.loginButton.addEventListener("click", () => login().catch(showError));
  els.logoutButton.addEventListener("click", () => logout().catch(showError));
  els.addLibraryButton.addEventListener("click", () => addLibrary().catch(showError));
  els.refreshButton.addEventListener("click", () => refreshSelectedLibrary().catch(showError));
  els.rescanButton.addEventListener("click", () => rescanCurrentLibrary().catch(showError));
  els.saveConfigButton.addEventListener("click", () => saveConfig().catch(showError));

  const refreshList = () => loadVideos().catch(showError);
  els.searchInput.addEventListener("input", debounce(refreshList, 200));
  els.filterSelect.addEventListener("change", refreshList);
  els.sortSelect.addEventListener("change", refreshList);
  els.dirSelect.addEventListener("change", refreshList);
  els.directorySelect.addEventListener("change", refreshList);
  els.sortableHeaders.forEach((header) => {
    header.addEventListener("click", () => chooseTableSort(header.dataset.sort || ""));
    header.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        chooseTableSort(header.dataset.sort || "");
      }
    });
  });
}

function showError(error) {
  const message = error?.message || String(error);
  if (!state.authenticated) {
    els.authHint.textContent = message;
  } else {
    els.statusText.textContent = "操作失败";
    els.activeHint.textContent = message;
  }
}

function debounce(fn, wait) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

async function boot() {
  wireEvents();
  await bootstrap();
  setInterval(() => {
    if (state.authenticated && state.selectedRoot) {
      refreshSelectedLibrary().catch(showError);
    }
  }, 5000);
}

boot().catch(showError);
