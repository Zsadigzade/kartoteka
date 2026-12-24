"""A SQLite list of events that only grows: import, answer, undo."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from kartoteka.models import Answer, Event, FileSummary, Import
from kartoteka.read import Refused

_SCHEMA = """
CREATE TABLE IF NOT EXISTS file (sha TEXT PRIMARY KEY, name TEXT NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS event (id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,
    kind TEXT NOT NULL, sha TEXT, payload TEXT NOT NULL);
""" + "".join(
    f"CREATE TRIGGER IF NOT EXISTS {table}_{verb} BEFORE {verb} ON {table} "
    "BEGIN SELECT RAISE(ABORT, 'history only grows'); END;\n"
    for table in ("file", "event") for verb in ("UPDATE", "DELETE"))


def _append(db, actor: str, kind: str, sha: str | None, payload: str) -> None:
    db.execute("INSERT INTO event (at, actor, kind, sha, payload) VALUES (?, ?, ?, ?, ?)",
               (datetime.now(timezone.utc).isoformat(timespec="seconds"), actor, kind, sha, payload))


def _active(db) -> dict[str, Import]:
    """sha -> import, in the order the active imports were made."""
    found = {}
    for kind, sha, payload in db.execute("SELECT kind, sha, payload FROM event WHERE kind != 'answer' ORDER BY id"):
        if kind == "import":
            found[sha] = Import.model_validate(json.loads(payload)["import"])
        else:
            del found[sha]
    return found


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        with self._connect() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _connect(self):
        """One connection per call, in one transaction."""
        db = sqlite3.connect(self.path)
        try:
            db.execute("PRAGMA recursive_triggers = ON")  # without it INSERT OR REPLACE gets past the triggers
            with db:
                yield db
        finally:
            db.close()

    def add_import(self, imp: Import, data: bytes, actor: str, returned: int = 0) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")  # two uploads of one file must not both pass the check
            if imp.sha in _active(db):
                raise Refused(f"{imp.file_name}: this file is already imported")
            if not db.execute("SELECT 1 FROM file WHERE sha = ?", (imp.sha,)).fetchone():
                db.execute("INSERT INTO file (sha, name, data) VALUES (?, ?, ?)", (imp.sha, imp.file_name, data))
            payload = {"returned": returned, "import": imp.model_dump(mode="json")}
            _append(db, actor, "import", imp.sha, json.dumps(payload, ensure_ascii=False))

    def add_answer(self, answer: Answer, actor: str) -> None:
        with self._connect() as db:
            _append(db, actor, "answer", None, answer.model_dump_json())

    def undo(self, sha: str, actor: str) -> None:
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            imp = _active(db)[sha]  # KeyError: not active
            _append(db, actor, "undo", sha, json.dumps({"file_name": imp.file_name}, ensure_ascii=False))

    def active(self) -> tuple[list[Import], dict[str, Answer]]:
        with self._connect() as db:
            imports = list(_active(db).values())
            answers = [Answer.model_validate_json(payload) for (payload,) in
                       db.execute("SELECT payload FROM event WHERE kind = 'answer' ORDER BY id")]
        return imports, {answer.key: answer for answer in answers}

    def summaries(self) -> list[FileSummary]:
        """Every file ever imported, as its last import read it."""
        with self._connect() as db:
            active = _active(db)
            last = {sha: Import.model_validate(json.loads(payload)["import"]) for sha, payload in
                    db.execute("SELECT sha, payload FROM event WHERE kind = 'import' ORDER BY id")}
        return [FileSummary(sha=sha, name=imp.file_name, active=sha in active, replayed=imp.replayed,
                            rows_read=sum(len(table.rows) for table in imp.tables), not_read=imp.not_read)
                for sha, imp in last.items()]

    def history(self) -> list[Event]:
        with self._connect() as db:
            rows = db.execute("SELECT id, at, actor, kind, payload FROM event ORDER BY id").fetchall()
        events = []
        for number, at, actor, kind, raw in rows:
            payload = json.loads(raw)
            if kind == "import":
                text = f"Imported {payload['import']['file_name']}"
                if payload["import"]["replayed"]:
                    text += " (replay)"
                if payload["returned"]:
                    text += f", answers brought back: {payload['returned']}"
            elif kind == "undo":
                text = f"Undid {payload['file_name']}"
            else:
                text = f"Answered a {payload['kind']} question: {payload['subject']}"
            events.append(Event(id=number, at=at, actor=actor, kind=kind, text=text))
        return events

    def file_bytes(self, sha: str) -> bytes:
        with self._connect() as db:
            row = db.execute("SELECT data FROM file WHERE sha = ?", (sha,)).fetchone()
        if row is None:
            raise KeyError(sha)
        return row[0]
