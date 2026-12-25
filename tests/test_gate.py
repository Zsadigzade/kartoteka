"""All parts together on the development clubs, with the true plans of evals.truth."""

from evals.score import resolve
from kartoteka.models import ColumnPlan, Import, TablePlan
from kartoteka.read import read


def one_date() -> Import:
    """A list whose only birth date can be read two ways: one date_order question."""
    tables, _ = read("a.csv", "Jméno;Příjmení;Datum narození\nJan;Novák;03/04/2014\n".encode("utf-8"))
    fields = ["member.first_name", "member.last_name", "member.birth_date"]
    plan = TablePlan(header_rows=[0], columns=[ColumnPlan(column=i, field=f) for i, f in enumerate(fields)],
                     team_from_name=False)
    return Import(sha="a", file_name="a.csv", tables=tables, plans=[plan], not_read=[], replayed=True)


def test_resolve_answers_until_nothing_new_is_asked():
    done = resolve([one_date()], lambda question: {"order": "MDY"})
    assert [q.kind for q in done.seen] == ["date_order"] and done.seen[0].answer is None
    assert list(done.answers) == [done.seen[0].key] and done.left == []
    assert done.clean.members[0].fields["birth_date"].value == "2014-03-04"


def test_resolve_leaves_open_what_nobody_answers():
    for done in (resolve([one_date()], lambda question: None),
                 resolve([one_date()], lambda question: {"order": "MDY"}, rounds=0)):
        assert done.answers == {} and [q.kind for q in done.left] == ["date_order"] and done.clean.members == []
