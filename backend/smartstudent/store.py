import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any


def new_id() -> str:
    return uuid.uuid4().hex


class Store:
    def __init__(self, root: Path, *, recover: bool = True):
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.lock = threading.RLock()
        self.db = sqlite3.connect(root / "student.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS courses(id TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
              id TEXT PRIMARY KEY, course_id TEXT REFERENCES courses(id) ON DELETE CASCADE,
              title TEXT, started REAL, ended REAL, last_seq INTEGER DEFAULT -1,
              summary TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS documents(
              id TEXT PRIMARY KEY, course_id TEXT REFERENCES courses(id) ON DELETE CASCADE,
              name TEXT, status TEXT, error TEXT DEFAULT '', created REAL);
            CREATE TABLE IF NOT EXISTS library_files(
              document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
              path TEXT NOT NULL, digest TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS chunks(
              id TEXT PRIMARY KEY, document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
              page INTEGER, text TEXT, image TEXT DEFAULT '', vector TEXT);
            CREATE TABLE IF NOT EXISTS events(
              seq INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT REFERENCES sessions(id)
              ON DELETE CASCADE, id TEXT, type TEXT, at REAL, payload TEXT);
            CREATE INDEX IF NOT EXISTS event_session ON events(session_id, seq);
            CREATE TABLE IF NOT EXISTS answer_images(
              session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
              question_id TEXT NOT NULL, jpeg BLOB NOT NULL, PRIMARY KEY(session_id,question_id));
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(id UNINDEXED, text);
            CREATE TRIGGER IF NOT EXISTS chunks_delete AFTER DELETE ON chunks BEGIN
              DELETE FROM chunks_fts WHERE id=old.id;
            END;
        """)
        # No audio survives a server restart. Expose interrupted runs rather than resuming silently.
        if recover:
            self.execute("UPDATE sessions SET ended=? WHERE ended IS NULL", (time.time(),))
            self.execute(
                "UPDATE documents SET status='error', error='Индексация прервана; загрузите файл повторно' WHERE status='processing'"
            )

    def execute(self, sql: str, args: tuple = ()) -> None:
        with self.lock, self.db:
            self.db.execute(sql, args)

    def rows(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        result = self.rows(sql, args)
        return result[0] if result else None

    def event(self, session: str, kind: str, payload: dict, event_id: str | None = None) -> dict:
        event = {"id": event_id or new_id(), "type": kind, "at": time.time(), "payload": payload}
        with self.lock, self.db:
            cursor = self.db.execute(
                "INSERT INTO events(session_id,id,type,at,payload) VALUES(?,?,?,?,?)",
                (session, event["id"], kind, event["at"], json.dumps(payload, ensure_ascii=False)),
            )
            event["seq"] = cursor.lastrowid
        return event

    def events(self, session: str, after: int = 0) -> list[dict]:
        rows = self.rows(
            "SELECT seq,id,type,at,payload FROM events WHERE session_id=? AND seq>? ORDER BY seq LIMIT 10000",
            (session, after),
        )
        for row in rows:
            row["payload"] = json.loads(row["payload"])
        return rows

    def add_chunks(self, document: str, chunks: list[dict], *, publish_ready: bool = True) -> None:
        with self.lock, self.db:
            # A worker can finish writing its chunks just before a server restart.
            if not publish_ready:
                self.db.execute("DELETE FROM chunks WHERE document_id=?", (document,))
            for chunk in chunks:
                cid = new_id()
                self.db.execute(
                    "INSERT INTO chunks VALUES(?,?,?,?,?,?)",
                    (
                        cid,
                        document,
                        chunk["page"],
                        chunk["text"],
                        chunk.get("image", ""),
                        json.dumps(chunk["vector"]) if chunk.get("vector") is not None else None,
                    ),
                )
                self.db.execute("INSERT INTO chunks_fts(id,text) VALUES(?,?)", (cid, chunk["text"]))
            if publish_ready:
                self.db.execute(
                    "UPDATE documents SET status='ready',error='' WHERE id=?", (document,)
                )

    def close(self) -> None:
        self.db.close()
