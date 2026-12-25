"""The two simpler systems the tool is measured against."""

from evals.score import Output
from kartoteka.fields import label_scores
from kartoteka.models import ColumnPlan, FormAnswer, FormItem, Table, TablePlan, row_of

LIMIT = 60

TASK = """These are all rows of a sports club's files, one per line as "file|table|row: cell | cell".
Return the final tables.
members: every person once. id: any unique text. fields, only those you know: first_name, last_name,
birth_date (2014-04-03), email (lower case), phone (+420777123456), guardian_name, guardian_phone.
teams: the person's teams. rows: the "file|table|row" of every line about this person.
payments: one per payment line. member: the id of the member it is for, not the payer. paid_on (2014-04-03).
amount: whole haléře. row: the line's "file|table|row"."""


def _field(label: str):
    scores = label_scores([label]) if label.strip() else {}
    best = max(scores, key=scores.get, default=None)
    return best if best and scores[best] >= LIMIT else None


def _form(table: Table) -> FormAnswer:
    lines = iter((row[0].text, i) for i, row in enumerate(table.rows))  # a plan counts lines from 0
    items = []
    for text, line in lines:
        label, colon, value = text.partition(":")
        field = _field(label)
        if field and not colon:  # the label stands above its value
            value, line = next(lines, ("", line))
        if field and value.strip():
            items.append(FormItem(field=field, label=label.strip(), value=value.strip(), line=line))
    return FormAnswer(items=items)


def _grid(table: Table) -> TablePlan:
    # shortcut: one header row only, the one among the first 15 with most cells that look like a header
    found = [[_field(cell.text) for cell in row] for row in table.rows[:15]]
    header = max(range(len(found)), key=lambda i: sum(map(bool, found[i])), default=None)
    fields = found[header] if header is not None and any(found[header]) else []
    width = max(map(len, table.rows), default=0)
    fields += [None] * (width - len(fields))
    return TablePlan(header_rows=[header] if any(fields) else [],
                     columns=[ColumnPlan(column=i, field=f) for i, f in enumerate(fields)],
                     team_from_name="enrolment.team" not in fields)


def guess(file_name: str, tables: list[Table]) -> list[TablePlan | FormAnswer]:
    """Fuzzy header matching instead of the model's plan."""
    return [_form(table) if table.kind == "form" else _grid(table) for table in tables]


def one_prompt(files: dict[str, list[Table]], model) -> Output:
    """One prompt with all rows; no code checks what comes back."""
    lines = [f"{name}|{table.name}|{row_of(row[0].at).partition(':')[0]}: {' | '.join(c.text for c in row)}"
             for name, tables in files.items() for table in tables for row in table.rows if row]
    return model.ask(TASK, "\n".join(lines), Output)
