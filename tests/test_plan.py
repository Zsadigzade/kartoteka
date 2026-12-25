import hashlib
import io

import openpyxl
import pytest

from kartoteka import plan
from kartoteka.model import MissingRecording, Recorded
from kartoteka.models import Cell, ColumnPlan, FormAnswer, FormItem, Table, TablePlan


class Fake:
    def __init__(self, *answers, live=False):
        self.answers, self.live, self.live_calls, self.seen = list(answers), live, 0, []

    def ask(self, task, text, answer):
        self.seen.append((task, text, answer))
        self.live_calls += self.live
        return self.answers.pop(0)


def grid(name, rows):
    return Table(name=name, kind="grid", rows=[
        [Cell(at=f"{'ABCD'[c]}{r}", text=text) for c, text in enumerate(row)] for r, row in enumerate(rows, 1)])


def page(lines):
    return Table(name="page 1", kind="form", rows=[[Cell(at=f"p1:L{i}", text=t, page=1)] for i, t in enumerate(lines, 1)])


def nothing(team=False):
    return TablePlan(header_rows=[], columns=[], team_from_name=team)


def test_plan_text():
    model = Fake(nothing())
    plan.plan_file("a.xlsx", [grid("Žáci", [[f"row {i}", "x|y\nz"] for i in range(20)])], model)
    _, text, answer = model.seen[0]
    assert answer is TablePlan
    assert text.splitlines()[:3] == ["File: a.xlsx", "Table: Žáci", "0: row 0 | x/y z"]
    assert len(text.splitlines()) == 2 + 15


def test_form_text_has_all_lines():
    model = Fake(FormAnswer(items=[]))
    plan.plan_file("a.pdf", [page([f"line {i}" for i in range(40)])], model)
    _, text, answer = model.seen[0]
    assert answer is FormAnswer
    assert len(text.splitlines()) == 2 + 40 and text.splitlines()[-1] == "39: line 39"


def test_missing_column_listed():
    given = TablePlan(header_rows=[0], columns=[ColumnPlan(column=0, field="member.first_name"),
                                                ColumnPlan(column=9, field="member.phone")], team_from_name=False)
    [kept], not_read = plan.plan_file("a.xlsx", [grid("S", [["a", "b", "c", "d"]])], Fake(given))
    assert [c.column for c in kept.columns] == [0]
    [dropped] = not_read
    assert dropped.table == "S" and "column" in dropped.reason


def test_missing_row_and_line_listed():
    given = TablePlan(header_rows=[0, 7, -1], columns=[], team_from_name=False)
    [kept], not_read = plan.plan_file("a.xlsx", [grid("S", [["a"]])], Fake(given))
    assert kept.header_rows == [0] and len(not_read) == 2
    form = FormAnswer(items=[FormItem(field="member.phone", label="Tel", value="1", line=line) for line in (0, 5)])
    [kept], not_read = plan.plan_file("a.pdf", [page(["Tel 1"])], Fake(form))
    assert [item.line for item in kept.items] == [0] and len(not_read) == 1


def test_column_named_twice_with_two_fields_has_none():
    given = TablePlan(header_rows=[0], team_from_name=False, columns=[
        ColumnPlan(column=0, field="member.phone"), ColumnPlan(column=0, field="member.guardian_phone"),
        ColumnPlan(column=1, field="member.email"), ColumnPlan(column=1, field="member.email")])
    [kept], not_read = plan.plan_file("a.xlsx", [grid("S", [["a", "b"]])], Fake(given))
    assert [c.field for c in kept.columns] == [None, "member.email"]
    [dropped] = not_read
    assert dropped.table == "S" and "column 1" in dropped.reason


def workbook():
    book = openpyxl.Workbook()
    book.active.title = "Members"
    book.active.append(["Name", "Jan Novák"])
    book.create_sheet("Empty")
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.mark.parametrize("live", [False, True])
def test_import_file(live):
    data = workbook()
    imp = plan.import_file("a.xlsx", data, Fake(nothing(), live=live))
    assert imp.sha == hashlib.sha256(data).hexdigest()
    assert imp.replayed is not live
    assert [t.name for t in imp.tables] == ["Members"] and len(imp.plans) == 1
    assert [n.table for n in imp.not_read] == ["Empty"]


def test_missing_recording_is_an_error(tmp_path):
    with pytest.raises(MissingRecording):
        plan.import_file("a.xlsx", workbook(), Recorded(tmp_path))


def test_main_prints_addresses_and_counts_only(tmp_path, monkeypatch, capsys):
    (tmp_path / "a.xlsx").write_bytes(workbook())
    (tmp_path / "truth.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(plan, "Recorded", lambda folder, live=None, save=None: Fake(nothing()))
    plan.main([str(tmp_path)])
    out = capsys.readouterr().out
    assert "a.xlsx" in out and "Members" in out and "live calls: 0" in out
    assert "Novák" not in out
