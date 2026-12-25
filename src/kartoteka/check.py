"""Decides which parts of a plan to trust: one class per row, the data rows, and what to ask."""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import get_args

from kartoteka.fields import (WHOLE_NAMES, fold, is_name, known_field, looks_like_data, names_parent, not_crowns,
                              parse, proves)
from kartoteka.models import (Answer, Checked, Choice, DataRow, Field, FormAnswer, Import, Option, Problem, Proof,
                              Question, RowClass, Table, TablePlan, make_question, row_of)

# The words a person reads for a field.
WORDS: dict[Field, str] = {
    "member.first_name": "First name", "member.last_name": "Last name",
    "member.full_name": "Full name, first name first", "member.full_name_reversed": "Full name, last name first",
    "member.birth_date": "Date of birth", "member.email": "E-mail", "member.phone": "Phone",
    "member.guardian_name": "Parent's name", "member.guardian_phone": "Parent's phone", "enrolment.team": "Team",
    "payment.paid_on": "Payment date", "payment.amount": "Amount paid",
}
NAME_FIELDS = ("member.first_name", "member.last_name", "member.full_name", "member.full_name_reversed",
               "member.birth_date")
GUARDIAN_FIELDS = ("member.guardian_name", "member.guardian_phone")
PHONES = ("member.phone", "member.guardian_phone")
CONTACT_FIELDS = ("member.email", "member.phone", *GUARDIAN_FIELDS)
PAYMENT_TABLE_FIELDS = (*NAME_FIELDS, "enrolment.team", "payment.paid_on", "payment.amount")
TOTAL_WORDS = {"celkem", "soucet", "mezisoucet", "total", "subtotal"}
DEFAULT_NAME = re.compile(r"(list|sheet|tabelle)\s?\d*|csv|page \d+", re.IGNORECASE)
REASONS = {"header": "column header", "total": "a total", "title": "title above the header",
           "note": "no data in this row", "skipped": "you said this is not data", "waiting": "not matched yet"}
TWO_OF_A_KIND = {
    "phone numbers": re.compile(r"(?<![\d+])(?:(?:(?:\+|00)420[\s-]?)?[1-9](?:[\s-]?\d){8}"
                                r"|(?:\+|00)(?!420)\d(?:[\s-]?\d){7,14})(?!\d)"),
    "dates": re.compile(r"(?<!\d)(?:\d{4}-\d\d-\d\d|\d{1,2}([./]) ?\d{1,2}\1 ?(?:\d{4}|\d\d))(?!\d)"),
    "e-mail addresses": re.compile(r"[^@\s,;]+@[^@\s,;]+\.\w+"),
}

# a whole amount as it stands on a line, with its minus sign and currency: a part of it is never the amount
_CURRENCY = r"(?:K[čc]|CZK|EUR|USD|GBP|PLN|CHF|HUF|€|\$|£)"
AMOUNT_ON_LINE = re.compile(rf"(?:[-−]|{_CURRENCY} ?)?\d+(?:[ \u00a0\u202f.,']\d+)*(?:,[-–—]{{1,2}})?(?: ?{_CURRENCY})?",
                            re.IGNORECASE)
# a minus before or after it, or brackets, however far apart: "- 800 Kč", "800 Kč -", "(800)"
_MINUS_BEFORE = re.compile(rf"[-−–—(]\s*(?:{_CURRENCY}\s*)?$", re.IGNORECASE)
_MINUS_AFTER = re.compile(rf"\s*(?:{_CURRENCY}\s*)?(?:[-−–—](?!\s*\w)|\))", re.IGNORECASE)

WORD_EDGES = r"(?<!\w)", r"(?!\w)"
# a value is not cut out of "jan.novak@x" or "Novák-Dvořák"; dot leaders and a full stop are no part of it
VALUE_EDGES = r"(?:(?<![^\s:;,()…])|(?<=\.\.))", r"(?=$|[\s:;,()…]|\.(?![\w@-]))"

Key = int | str  # a column number, or the label of a form line


def _is_payment(fields) -> bool:
    fields = set(fields)
    return "payment.amount" in fields and ("payment.paid_on" in fields or not fields & set(CONTACT_FIELDS))


def _keeps(name: Field, payment: bool) -> bool:
    return name in PAYMENT_TABLE_FIELDS if payment else not name.startswith("payment.")


def _pruned(given: dict, payment: bool) -> dict:
    return {key: name if name and _keeps(name, payment) else None for key, name in given.items()}


def _could_hold(sheet) -> set:
    """What the plan or a header says the columns hold."""
    return {*sheet.given.values(), *map(known_field, sheet.parts.values())}


def _judged(sheet) -> dict:
    """The plan's fields that the column rules look at. No answer may bring another one into use."""
    payment = _is_payment(sheet.given.values())
    if not payment and {"payment.amount", "payment.paid_on"} <= _could_hold(sheet):
        return sheet.given  # an answer about the date can still make it a payment table: look at every column
    return _pruned(sheet.given, payment)


@dataclass
class _Sheet:
    """One table: a sheet, a CSV or a form page."""
    table: Table
    parts: dict[Key, list[str]]  # header cells of each column, top to bottom
    given: dict[Key, Field | None]  # the plan's fields
    proof: Callable  # cell -> Proof
    values: dict[Key, Proof] = field(default_factory=dict)  # form page only
    team_from_name: bool = False
    headers: list[int] = field(default_factory=list)
    decided: dict[int, str | None] = field(default_factory=dict)  # disputed row -> "data", "not_data" or open
    question: Question | None = None  # the rows question
    kinds: list[str] = field(default_factory=list)

    def data(self, fields: dict) -> list[tuple[str, dict[Key, Proof]]]:
        """The data rows: (row, column -> proof of a filled cell)."""
        if self.table.kind == "form":
            return [(row_of(self.table.rows[0][0].at), self.values)] if self.values else []
        self.kinds = _classify(self, fields)
        return self.filled("waiting")

    def filled(self, wanted: str) -> list[tuple[str, dict[Key, Proof]]]:
        """The filled cells of every row of one kind, as data() classed them."""
        return [(row_of(row[0].at), {i: self.proof(cell) for i, cell in enumerate(row)
                                     if cell.text and not cell.unstored})
                for row, kind in zip(self.table.rows, self.kinds) if kind == wanted]


def _reads(name: Field | None, text: str) -> bool:
    return bool(name and name != "enrolment.team" and text
                and any(parse(name, text, order) is not None for order in ("DMY", "MDY")))


def _classify(sheet: _Sheet, fields: dict) -> list[str]:
    rows = sheet.table.rows
    headers = [h for h in sheet.headers if sheet.decided.get(h) != "data"]
    repeated = {tuple(fold(cell.text) for cell in rows[h]) for h in headers}
    labels = {i: {fold(part) for part in parts} - {""} for i, parts in sheet.parts.items()}
    amount_at = next((i for i, name in fields.items() if name == "payment.amount"), None)
    since: list[int] = []  # amounts of the data rows since the last total
    kinds = []
    for i, row in enumerate(rows):
        texts = [cell.text for cell in row]
        amount = None if amount_at is None else parse("payment.amount", texts[amount_at])
        if i in sheet.decided:  # a person decides; until then it counts as data
            kind = "skipped" if sheet.decided[i] == "not_data" else "waiting"
        elif i in headers:
            kind = "header"
        elif headers and i > headers[-1] and (
                tuple(map(fold, texts)) in repeated or sum(fold(t) in labels[c] for c, t in enumerate(texts)) >= 2):
            kind = "header"
        elif (any(fold(t).partition(" ")[0] in TOTAL_WORDS for t in texts)
              or amount is not None and len(since) >= 2 and amount == sum(since) and not any(map(is_name, texts))):
            kind, since = "total", []
        elif headers and i < headers[0]:
            kind = "title"
        elif not any(_reads(fields.get(c), t) for c, t in enumerate(texts)):
            kind = "note"
        else:
            kind = "waiting"
        if kind == "waiting" and amount is not None:
            since.append(amount)
        kinds.append(kind)
    return kinds


def _disputed(table: Table, headers: list[int]) -> list[int]:
    """Rows the plan calls header or title that look like data."""
    if not headers:
        return []
    filled = [[cell.text for cell in row if cell.text] for row in table.rows]
    width = max(len(filled[h]) for h in headers)
    return [i for i, texts in enumerate(filled)
            if i in headers and any(looks_like_data(t, amounts=True) for t in texts)
            or i < headers[0] and (len(texts) >= width > 1 or width == 1 and is_name(texts[0])
                                   or any(looks_like_data(t, amounts=False) for t in texts))]


def _grid_sheet(imp: Import, table: Table, plan: TablePlan, where: str, answers: dict[str, Answer]) -> _Sheet:
    def proof(cell):
        return Proof(sha=imp.sha, file_name=imp.file_name, table=table.name, at=cell.at, raw=cell.text)

    width = max(map(len, table.rows), default=0)
    planned = {column.column: column.field for column in plan.columns}
    sheet = _Sheet(table=table, parts={}, given={i: planned.get(i) for i in range(width)}, proof=proof,
                   team_from_name=plan.team_from_name, headers=sorted(plan.header_rows))
    if disputed := _disputed(table, sheet.headers):
        options = [Option(id="not_data", label="Not a person or a payment"),
                   Option(id="data", label="A person or a payment")]
        choices = []
        for i in disputed:
            cells = [proof(cell) for cell in table.rows[i] if cell.text]
            row = row_of(table.rows[i][0].at)
            text = " | ".join(cell.raw for cell in cells)[:80]
            choices.append(Choice(id=row, label=f"Row {row}: {text}", options=options, cells=cells))
        sheet.question = make_question("rows", f"{imp.sha}|{table.name}", f"What are these rows of {where}?", choices,
                                       0, answers)
        given = sheet.question.answer or {}
        sheet.decided = {i: given[c.id] if given.get(c.id) in ("data", "not_data") else None
                         for i, c in zip(disputed, choices)}
    grid = [[cell.text for cell in table.rows[h]] for h in sheet.headers if sheet.decided.get(h) != "data"]
    for upper in grid[:-1]:  # a blank cell of an upper header row is merged with the one on its left
        for i in range(1, width):
            upper[i] = upper[i] or upper[i - 1]
    sheet.parts = {i: [row[i] for row in grid if row[i]] for i in range(width)}
    return sheet


def _stands(needle: str, line: str, edges: tuple[str, str] = WORD_EDGES, flags: int = 0) -> bool:
    """Whole words of the line."""
    needle = " ".join(needle.split())
    before, after = edges
    return bool(needle) and bool(re.search(before + re.escape(needle) + after, " ".join(line.split()), flags))


def _form_sheets(imp: Import, pages: list[tuple[Table, FormAnswer]], problems: list[Problem]) -> list[_Sheet]:
    """Keeps the values that stand on their line under their label. The labels are the columns."""
    labels: dict[str, str] = {}  # folded label -> as first written
    sheets = []
    for table, plan in pages:
        def proof(cell, raw, table=table):
            return Proof(sha=imp.sha, file_name=imp.file_name, table=table.name, at=cell.at, raw=raw, page=cell.page,
                         box=cell.box)

        sheet = _Sheet(table=table, parts={}, given={}, proof=proof)
        lines = [row[0] for row in table.rows]
        unread = set()
        for i, cell in enumerate(lines):
            for kind, pattern in TWO_OF_A_KIND.items():
                if len(list(pattern.finditer(cell.text))) > 1:
                    unread.add(i)
                    problems.append(Problem(reason=f"Two {kind} on one line, so the line is not read.",
                                            cells=[proof(cell, cell.text)]))
                    break
        items = {(i.line, i.field, i.value): i for i in sorted(plan.items, key=lambda i: i.line)}.values()
        for item in items:
            if item.line in unread:
                continue
            cell, above = lines[item.line], lines[item.line - 1].text if item.line else ""
            label = item.label.strip().rstrip(":").strip()
            if not (_stands(item.value, cell.text, VALUE_EDGES)
                    and any(_stands(label, text, flags=re.IGNORECASE) for text in (cell.text, above))):
                problems.append(Problem(reason="A value and its label do not stand on this line, so it is not used.",
                                        cells=[proof(cell, cell.text)]))
                continue
            phone = TWO_OF_A_KIND["phone numbers"].search(cell.text) if item.field in PHONES else None
            if phone and parse(item.field, phone.group()) != parse(item.field, item.value):
                problems.append(Problem(reason="Only a part of the phone number was found, so it is not used.",
                                        cells=[proof(cell, cell.text)]))
                continue
            source = cell.text if _stands(label, cell.text, flags=re.IGNORECASE) else above
            if item.field == "payment.amount":
                there = [found for found in AMOUNT_ON_LINE.finditer(cell.text)
                         if parse(item.field, found.group()) == parse(item.field, item.value)]
                why = "only a part of an amount was found" if not there else not_crowns([cell.text, source]) or (
                    "the amount stands with a minus sign or in brackets" if any(
                        _MINUS_BEFORE.search(cell.text[:found.start()]) or _MINUS_AFTER.match(cell.text[found.end():])
                        for found in there) else None)
                if why:
                    problems.append(Problem(reason=f"{why[0].upper()}{why[1:]}, so it is not used.",
                                            cells=[proof(cell, cell.text)]))
                    continue
            # "Telefon matky: ..." with the label "Telefon": the words before the value say whose it is
            head = " ".join(source.split()).partition(" ".join(item.value.split()))[0] or source
            if item.field not in GUARDIAN_FIELDS and names_parent(head) and not names_parent(label):
                label += " (parent)"
            key = first = labels.setdefault(fold(label), label)
            number = 1
            while key in sheet.values:  # one label twice on a page: two columns
                number += 1
                key = f"{first} {number}"
            sheet.values[key] = proof(cell, item.value)
            sheet.given[key], sheet.parts[key] = item.field, [first]
        sheets.append(sheet)
    return sheets


def _not_paid(sheet: _Sheet, values: dict[Key, Proof], fields: dict) -> str | None:
    """Looks at the sheet's name, the header and titles above the amount, its cell and the rest of its row."""
    foreign = {cell.at for row in sheet.table.rows for cell in row if cell.foreign}
    for key, name in fields.items():
        if name != "payment.amount" or key not in values:
            continue
        if values[key].at in foreign:
            return "the amount is in another currency, not in crowns"
        titles = sheet.table.rows[:sheet.headers[0] if sheet.headers else 0]  # a title runs to the right from its cell
        above = [sheet.table.name, *sheet.parts[key],
                 *(next((c.text for c in reversed(row[:key + 1]) if c.text), "") for row in titles)]
        return not_crowns(above + [proof.raw for other, proof in values.items() if fields.get(other) not in NAME_FIELDS])
    return None


def _columns(imp: Import, sheets: list[_Sheet], data: list, where: str, answers: dict[str, Answer]):
    """Column rules of one group. Returns the question (or None), the asked columns and which of them are names."""
    keys = list(dict.fromkeys(key for sheet in sheets for key in sheet.given))
    cells = {key: [values[key] for rows in data for _, values in rows if key in values] for key in keys}
    parts = {key: next(s.parts[key] for s in sheets if key in s.parts) for key in keys}
    plans = {key: [_judged(s).get(key)
                   for s, rows in zip(sheets, data) if any(key in values for _, values in rows)]
             for key in keys if cells[key]}
    fields = {key: next((name for name, _ in Counter(filter(None, found)).most_common(1)), None)
              for key, found in plans.items()}
    claims = Counter(filter(None, fields.values()))
    asked: dict[Key, Field | None] = {}  # column -> the suggestion
    trusted = set()
    for key, name in fields.items():
        known, texts = known_field(parts[key]), [proof.raw for proof in cells[key]]
        # "Plátce" over "Nováková, Jana": the header is known for the other order, but every name shows its own
        shown = {known, name} == set(WHOLE_NAMES) and all(proves(name, t) for t in texts if _readable(name, t))
        if len(set(plans[key])) > 1:
            asked[key] = name
        elif name is None:
            askable = known and not claims[known] and all(
                _keeps(known, True) if _is_payment(s.given.values()) else
                known != "payment.amount" or "payment.paid_on" in _could_hold(s)
                or not set(s.given.values()) & set(CONTACT_FIELDS) for s in sheets)
            if askable:
                asked[key] = known
        elif (claims[name] > 1
              or len(texts) >= 10 and sum(not _readable(name, t) for t in texts) * 10 > len(texts)
              or names_parent(" ".join(parts[key])) and name not in GUARDIAN_FIELDS
              or known and known != name and not shown):
            asked[key] = name
        elif len(texts) >= 3 and sum(proves(name, t) for t in texts) * 10 >= len(texts) * 9 or known == name:
            trusted.add(name)
        else:
            asked[key] = name
    if not asked:
        return None, asked, set()

    choices = []
    for key, suggestion in asked.items():
        free = [name for name in get_args(Field) if name not in trusted]
        options = [Option(id=name, label=WORDS[name]) for name in free]
        nothing = Option(id="nothing", label="Nothing, leave it out")
        first = [o for o in options if o.id == suggestion]
        options = first + [o for o in options if o.id != suggestion] + [nothing] if first else [nothing, *options]
        choices.append(Choice(id=str(key), label=_column_name(key, parts[key]), options=options, cells=cells[key]))
    names = {key for key in asked if {asked[key], *plans[key]} & set(NAME_FIELDS)}
    waiting = sum(bool(names) or any(key in values for key in asked) for rows in data for _, values in rows)
    what = "fields" if sheets[0].table.kind == "form" else "columns"
    question = make_question("columns", f"{imp.sha}|{sheets[0].table.name}", f"What is in these {what} of {where}?",
                             choices, waiting, answers)
    return question, asked, names


def _readable(name: Field, text: str) -> bool:
    return any(parse(name, text, order) is not None for order in ("DMY", "MDY"))


def _column_name(key: Key, parts: list[str]) -> str:
    if isinstance(key, str):
        return f'Form field "{key}"'
    return f'Column "{" / ".join(parts)}"' if parts else f"Column {key + 1}"


def _where(imp: Import, kind: str, tables: list[str]) -> str:
    if kind == "form":
        return f"the forms in {imp.file_name}"
    names = ", ".join(name for name in tables if name != "csv")
    return f"{imp.file_name}, {names}" if names else imp.file_name


def check(imp: Import, answers: dict[str, Answer]) -> Checked:
    problems: list[Problem] = []
    questions: list[Question] = []
    pairs = list(zip(imp.tables, imp.plans))
    forms = _form_sheets(imp, [(t, p) for t, p in pairs if t.kind == "form"], problems)
    sheets = [_grid_sheet(imp, t, p, _where(imp, t.kind, [t.name]), answers) for t, p in pairs if t.kind == "grid"]
    sheets += forms

    groups: dict = {}  # sheets with the same labels; all form pages
    for sheet in sheets:
        labels = [fold(" ".join(parts)) for parts in sheet.parts.values()] if sheet.table.kind == "grid" else []
        while labels and not labels[-1]:
            labels.pop()
        # sheets without any label may hold anything, so each is its own group
        alone = sheet.table.kind == "grid" and not labels
        groups.setdefault(("alone", sheet.table.name) if alone else (sheet.table.kind, *labels), []).append(sheet)
    questions += [sheet.question for sheet in sheets if sheet.question]

    classes: dict[str, list[RowClass]] = {}
    rows: dict[str, list[DataRow]] = {}
    for members in groups.values():
        group = members[0].table.name
        where = _where(imp, members[0].table.kind, [s.table.name for s in members])
        # the question comes from the plan alone, so its own answer never changes it
        # a sheet without one data row still has columns to ask about or list
        data = [s.data(_judged(s)) or s.filled("note") for s in members]
        question, asked, names = _columns(imp, members, data, where, answers)
        chosen: dict[Key, Field | None] = {}
        if question:
            questions.append(question)
            offered = {c.id: {o.id for o in c.options} for c in question.choices}
            for key in asked:
                if (option := (question.answer or {}).get(str(key))) in offered[str(key)]:
                    chosen[key] = None if option == "nothing" else option
        open_keys = asked.keys() - chosen.keys()
        blocked = bool(names & open_keys)

        unused: dict[Key, list[Proof]] = {}
        parts = {key: found for s in members for key, found in s.parts.items()}
        for sheet in members:
            # a contact column that was left out is still a contact column of the table
            payment = _is_payment([chosen.get(key, name) for key, name in sheet.given.items()]
                                  + [name for name in sheet.given.values() if name in CONTACT_FIELDS])
            plan = _pruned(_judged(sheet), payment)
            fields = {key: chosen.get(key, name) for key, name in plan.items()}
            name = sheet.table.name
            open_rows = None in sheet.decided.values()
            reason = ("waits for your answer about some rows of this table" if open_rows else
                      "waits until you say what some columns hold" if blocked else None)
            found = sheet.data(fields)
            team_column = any(known_field(parts[key]) == "enrolment.team"
                              or key in open_keys and asked[key] == "enrolment.team"
                              for key in asked.keys() & sheet.given.keys())
            disputed = {row_of(sheet.table.rows[i][0].at): answer for i, answer in sheet.decided.items()}
            out = rows[name] = []
            for row, values in found:
                cells, doubtful, from_answers = {}, {}, {}
                for key, proof in values.items():
                    if key in open_keys:
                        # a name the plan missed must still hold other rows back: take the suggested field
                        suggested = asked[key] if asked[key] in (*NAME_FIELDS, "member.guardian_name") else None
                        if target := plan[key] or suggested:
                            doubtful.setdefault(target, proof)
                    elif target := fields[key]:
                        cells.setdefault(target, proof)
                        if key in chosen:
                            from_answers[target] = [question.key]
                    else:
                        unused.setdefault(key, []).append(proof)
                if (sheet.team_from_name and not DEFAULT_NAME.fullmatch(name) and not team_column
                        and "enrolment.team" not in [*fields.values(), *doubtful]):
                    cells["enrolment.team"] = Proof(sha=imp.sha, file_name=imp.file_name, table=name, at="sheet name",
                                                    raw=name)
                if disputed.get(row) == "data":
                    for target in (*cells, *doubtful):
                        from_answers.setdefault(target, []).append(sheet.question.key)
                covers = [row]
                if sheet.table.kind == "form":
                    in_question = [values[key] for key in open_keys & values.keys()]
                    taken = {proof.at for proof in (*cells.values(), *doubtful.values(), *in_question)}
                    covers = [line[0].at for line in sheet.table.rows if line[0].at in taken]
                if covers:
                    out.append(DataRow(sha=imp.sha, file_name=imp.file_name, table=name, group=group, row=row,
                                       covers=covers, payment=payment, blocked=reason, cells=cells,
                                       doubtful=doubtful, answers=from_answers,
                                       not_paid=_not_paid(sheet, values, fields) if payment else None))
            if sheet.question:
                sheet.question.rows = len(out)
            if not found:
                for _, values in sheet.filled("note"):
                    for key, proof in values.items():
                        if key not in open_keys:
                            unused.setdefault(key, []).append(proof)

            if sheet.table.kind == "form":
                taken = {at for row in out for at in row.covers}
                kinds = [(line[0].at, "waiting" if line[0].at in taken else "note") for line in sheet.table.rows]
            else:
                kinds = [(row_of(line[0].at), kind) for line, kind in zip(sheet.table.rows, sheet.kinds)]
            classes[name] = [RowClass(table=name, row=row, kind=kind,
                                      reason=reason if reason and kind == "waiting" else REASONS[kind])
                             for row, kind in kinds]
        for key, proofs in unused.items():
            column = _column_name(key, parts[key])
            problems.append(Problem(reason=f"{column} of {where} is not used. Filled rows: {len(proofs)}.",
                                    cells=proofs[:2]))

    return Checked(sha=imp.sha, file_name=imp.file_name, questions=questions, problems=problems,
                   classes=[c for table in imp.tables for c in classes[table.name]],
                   rows=[row for table in imp.tables for row in rows[table.name]])
