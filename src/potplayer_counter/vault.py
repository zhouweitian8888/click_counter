from __future__ import annotations

from dataclasses import dataclass
from dataclasses import asdict
from pathlib import Path
import base64
import json

from .database import Database
from .security import decrypt_blob, encrypt_blob, random_salt
from .utils import ensure_dir, mark_hidden, normalize_path, utc_iso


VAULT_DIR_NAME = ".potplayer_counter"
VAULT_FILE_NAME = "records.vault"


@dataclass(slots=True)
class VaultPayload:
    version: int
    salt: str
    ciphertext: str
    updated_at: str


class LibraryVault:
    def __init__(self, root_path: str) -> None:
        self.root_path = normalize_path(root_path)
        self.root_dir = Path(self.root_path)
        self.vault_dir = self.root_dir / VAULT_DIR_NAME
        self.vault_file = self.vault_dir / VAULT_FILE_NAME
        self.database = Database()
        self.loaded = False
        self.dirty = False
        self._salt = random_salt()

    def unlock(self, password: str) -> None:
        ensure_dir(self.vault_dir)
        mark_hidden(self.vault_dir)
        if self.vault_file.exists():
            payload = json.loads(self.vault_file.read_text(encoding="utf-8"))
            self._salt = base64.b64decode(payload["salt"].encode("ascii"))
            blob = decrypt_blob(password, self._salt, payload["ciphertext"])
            self.database.close()
            self.database = Database.from_bytes(blob)
        self.loaded = True
        self.flush(password, force=not self.vault_file.exists())

    def flush(self, password: str, *, force: bool = False) -> None:
        if not self.loaded or (not self.dirty and not force):
            return
        ensure_dir(self.vault_dir)
        mark_hidden(self.vault_dir)
        blob = self.database.serialize()
        payload = VaultPayload(
            version=1,
            salt=base64.b64encode(self._salt).decode("ascii"),
            ciphertext=encrypt_blob(password, self._salt, blob),
            updated_at=utc_iso(),
        )
        self.vault_file.write_text(json.dumps(asdict(payload), ensure_ascii=False, indent=2), encoding="utf-8")
        self.dirty = False

    def close(self, password: str | None = None) -> None:
        if password:
            self.flush(password)
        self.database.close()
        self.loaded = False

    def mark_dirty(self) -> None:
        self.dirty = True
