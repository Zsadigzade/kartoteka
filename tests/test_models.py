from pathlib import Path

import pytest
from pydantic import ValidationError

from kartoteka.models import Answer, Choice, Option, State, make_question, row_of

FIXTURE = Path(__file__).parent / "fixtures" / "state.json"


def fixture():
    return State.model_validate_json(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_is_a_state():
    state = fixture()
    assert [f.active for f in state.files] == [True, True, False]
    assert any(f.replayed for f in state.files)
    assert any(p.box for m in state.clean.members for v in m.fields.values() for p in v.proofs)
    assert {q.kind for q in state.clean.questions} == {"rows", "columns", "date_order", "person", "conflict"}
    assert sum(q.answer is not None for q in state.clean.questions) == 1
    for q in state.clean.questions:
        answers = {q.key: Answer(key=q.key, kind=q.kind, subject=q.subject, value=q.answer)} if q.answer else {}
        assert make_question(q.kind, q.subject, q.text, q.choices, q.rows, answers) == q


def test_unknown_key_refused():
    data = fixture().model_dump()
    data["clean"]["members"][0]["extra"] = 1
    with pytest.raises(ValidationError, match="extra"):
        State.model_validate(data)


def test_row_of():
    assert [row_of(at) for at in ("C7", "L12:3", "p3:L7")] == ["7", "12", "p3"]


def test_key():
    def key(*ids):
        choice = Choice(id="person", label="x", options=[Option(id=i, label=i) for i in ids], cells=[])
        return make_question("person", "s|t|5", "Who?", [choice], 1, {}).key

    assert key("a", "nobody") == key("nobody", "a")
    assert key("a", "nobody") != key("a", "b", "nobody")
    assert len(key("a")) == 12
