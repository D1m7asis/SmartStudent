"""Import stable files from Материалы/<subject>/ using the API's isolated worker."""

import asyncio
import hashlib
import logging
import shutil
import time
from pathlib import Path

from .config import Settings
from .index_worker import index_document
from .materials import SUPPORTED
from .store import Store, new_id

log = logging.getLogger(__name__)


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


class Library:
    def __init__(self, settings: Settings, store: Store, slots: asyncio.Semaphore):
        self.settings = settings
        self.store = store
        self.slots = slots
        self.root = settings.data_dir / "Материалы"
        self.seen: dict[Path, tuple[int, int]] = {}
        self.done: dict[Path, tuple[int, int]] = {}

    def files(self) -> dict[Path, tuple[int, int]]:
        result = {}
        for folder, dirs, names in self.root.walk():
            dirs[:] = [d for d in dirs if not d.startswith(".") and not (folder / d).is_junction()]
            if folder == self.root:
                continue
            for name in names:
                path = folder / name
                if name.startswith((".", "~")) or path.suffix.lower() not in SUPPORTED:
                    continue
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if 0 < stat.st_size <= self.settings.max_upload_bytes:
                    result[path] = (stat.st_size, stat.st_mtime_ns)
        return result

    def prepare(self, path: Path) -> tuple[str, str, Path, bool] | None:
        relative = path.relative_to(self.root)
        subject = relative.parts[0]
        key = relative.as_posix().casefold()
        checksum = digest(path)
        db = self.store
        course = next(
            (
                c
                for c in db.rows("SELECT id,name FROM courses")
                if c["name"].casefold() == subject.casefold()
            ),
            None,
        )
        cid = course["id"] if course else new_id()
        if not course:
            db.execute("INSERT INTO courses VALUES(?,?)", (cid, subject))
        # Reuse matching uploads, including files present before folder import existed.
        matches = db.rows(
            """SELECT d.id,d.status,l.digest,l.path FROM documents d
               LEFT JOIN library_files l ON l.document_id=d.id
               WHERE d.course_id=? AND (l.path=? OR (l.path IS NULL AND d.name=?))
               ORDER BY d.status='ready' DESC, d.created""",
            (cid, key, path.name),
        )
        ready = None
        for row in matches:
            original = (
                self.settings.data_dir
                / "documents"
                / row["id"]
                / ("original" + path.suffix.lower())
            )
            if not original.is_file() or (row["digest"] or digest(original)) != checksum:
                continue
            did = row["id"]
            if ready and row["status"] != "ready":
                break
            if row["status"] == "processing":
                return None
            if not row["path"]:
                db.execute(
                    "INSERT INTO library_files(document_id,path,digest) VALUES(?,?,?)",
                    (did, key, checksum),
                )
            if row["status"] == "ready":
                # Associate every historical copy with this path. Only one is searchable.
                if ready is None:
                    ready = (did, key, original, False)
                continue
            db.execute("UPDATE documents SET status='processing',error='' WHERE id=?", (did,))
            return did, key, original, True
        if ready:
            return ready
        did = new_id()
        original = self.settings.data_dir / "documents" / did / ("original" + path.suffix.lower())
        original.parent.mkdir(parents=True)
        try:
            shutil.copyfile(path, original)
            if digest(original) != checksum:
                raise OSError("File changed while copying")
            with db.lock, db.db:
                db.db.execute(
                    "INSERT INTO documents VALUES(?,?,?,?,?,?)",
                    (did, cid, path.name, "processing", "", time.time()),
                )
                db.db.execute(
                    "INSERT INTO library_files(document_id,path,digest) VALUES(?,?,?)",
                    (did, key, checksum),
                )
        except Exception:
            original.unlink(missing_ok=True)
            original.parent.rmdir()
            raise
        return did, key, original, True

    async def scan(self) -> None:
        files = await asyncio.to_thread(self.files)
        previous, self.seen = self.seen, files
        self.done = {p: s for p, s in self.done.items() if p in files}
        for path, stamp in files.items():
            if previous.get(path) != stamp or self.done.get(path) == stamp:
                continue
            async with self.slots:
                try:
                    job = await asyncio.to_thread(self.prepare, path)
                except OSError as exc:
                    log.warning("Will retry a subject file (%s)", type(exc).__name__)
                    continue
                if not job:
                    continue
                did, key, original, index = job
                if index:
                    await index_document(self.settings, self.store, did, original)
                row = self.store.one("SELECT status FROM documents WHERE id=?", (did,))
                if row and row["status"] == "ready":
                    self.store.execute(
                        "UPDATE library_files SET active=(document_id=?) WHERE path=?", (did, key)
                    )
                else:
                    log.warning("Subject file indexing failed (%s)", did)
                self.done[path] = stamp
        # Removing a file stops retrieval but leaves original uploads and old citations intact.
        present = {
            p.relative_to(self.root).as_posix().casefold() for p in files.keys() | previous.keys()
        }
        for row in self.store.rows("SELECT path FROM library_files WHERE active=1"):
            if row["path"] not in present:
                self.store.execute("UPDATE library_files SET active=0 WHERE path=?", (row["path"],))

    async def watch(self) -> None:
        while True:
            try:
                await self.scan()
            except OSError as exc:
                log.warning("Subject folder unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(5)
