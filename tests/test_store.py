import sqlite3

import pytest

from kartoteka.models import Answer, Cell, Import, NotRead, Table
from kartoteka.read import Refused
from kartoteka.store import Store

ANSWER = Answer(key="k1", kind="person", subject="s", value={"c": "o"})


def one_import(sha="a1", name="platby.csv") -> Import:
    table = Table(name="csv", kind="grid", rows=[[Cell(at="L1:1", text="Šimek")]])
    return Import(sha=sha, file_name=name, tables=[table], plans=[],
                  not_read=[NotRead(table="csv", at="", reason="r")], replayed=True)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "k.db")


def test_history_refuses(store):
    store.add_import(one_import(), b"data", "Eva")
    store.add_answer(ANSWER, "Eva")
    before = store.history()
    for sql in ["UPDATE event SET actor = 'x'", "DELETE FROM event", "UPDATE file SET name = 'x'", "DELETE FROM file",
                "INSERT OR REPLACE INTO event (id, at, actor, kind, sha, payload) VALUES (1, '', '', 'undo', '', '{}')",
                "INSERT OR REPLACE INTO file (sha, name, data) VALUES ('a1', 'x', x'00')"]:
        with pytest.raises(sqlite3.IntegrityError, match="only grows"), store._connect() as db:
            db.execute(sql)
    assert store.history() == before and store.file_bytes("a1") == b"data"


def test_undo_then_import_again(store, tmp_path):
    store.add_import(one_import(), b"data", "Eva")
    store.add_answer(ANSWER.model_copy(update={"value": {"c": "first"}}), "Eva")
    store.add_answer(ANSWER, "Eva")
    store.undo("a1", "Eva")
    assert store.active() == ([], {"k1": ANSWER})
    assert [(f.sha, f.active) for f in store.summaries()] == [("a1", False)]
    with pytest.raises(KeyError):
        store.undo("a1", "Eva")

    store.add_import(one_import(), b"data", "Eva", returned=1)
    again = Store(tmp_path / "k.db")
    assert again.active() == ([one_import()], {"k1": ANSWER})
    [summary] = again.summaries()
    assert (summary.name, summary.active, summary.replayed, summary.rows_read) == ("platby.csv", True, True, 1)
    assert summary.not_read == one_import().not_read
    events = again.history()
    assert [e.kind for e in events] == ["import", "answer", "answer", "undo", "import"]
    assert [e.id for e in events] == [1, 2, 3, 4, 5] and events[0].actor == "Eva"
    assert "platby.csv" in events[0].text and "replay" in events[0].text and "1" in events[4].text


def test_same_file_twice(store):
    store.add_import(one_import(), b"data", "Eva")
    with pytest.raises(Refused):
        store.add_import(one_import(name="copy.csv"), b"data", "Eva")
    assert len(store.history()) == 1
