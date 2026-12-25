"""How often a system was wrong, against a pack's truth. Never imported by src/kartoteka.

A rate is (part, whole), or None when it does not apply. Problem reasons hold values: print counts only.
"""

from collections import Counter
from collections.abc import Callable

from evals.truth import Truth, TruthCell
from kartoteka.build import build
from kartoteka.fields import read_date
from kartoteka.models import Answer, Checked, Choice, Clean, Import, Problem, Proof, Question, Strict, row_of

REQUIRED = {"first_name", "last_name", "birth_date"}


class OutMember(Strict):
    id: str
    fields: dict[str, str]
    teams: list[str]
    rows: list[str]  # "file|table|row"


class OutPayment(Strict):
    member: str
    paid_on: str
    amount: int
    row: str


class Output(Strict):
    members: list[OutMember]
    payments: list[OutPayment]


class Score(Strict):
    shares: dict[str, tuple[int, int] | None]
    counts: dict[str, int | None]
    wrong: list[Problem]


def _row(at: str) -> str:
    return row_of(at).partition(":")[0]  # a form line's row is its page


def _at(proof: Proof) -> tuple[str, str, str]:
    return proof.file_name, proof.table, proof.at


def _proof_row(proof: Proof) -> str:
    return f"{proof.file_name}|{proof.table}|{_row(proof.at)}"


def _shorts(field: str) -> list[str]:
    short = field.partition(".")[2]
    return ["first_name", "last_name"] if short.startswith("full_name") else [short]


def _keys(cell: TruthCell) -> list[tuple]:
    """The fields a truth cell is about."""
    if cell.field.startswith("payment."):
        return [("payment", cell.payment, *_shorts(cell.field))]
    if cell.field == "enrolment.team":
        return [(cell.person, "team", cell.raw)]
    return [(cell.person, short) for short in _shorts(cell.field)]


def _records(clean: Clean):
    return [*clean.members, *clean.enrolments, *clean.payments]


def _translate(row: str, names: dict[str, str]) -> str:
    sha, _, rest = row.partition("|")
    return f"{names.get(sha, sha)}|{rest}"


def output_of(clean: Clean) -> Output:
    """A file without any proof keeps its sha in the rows; score() knows its name from `checked`."""
    proofs = [p for record in _records(clean) for value in record.fields.values() for p in value.proofs]
    proofs += [p for q in clean.questions for c in q.choices for p in c.cells]
    names = {p.sha: p.file_name for p in proofs}

    def rows(record):
        return [_translate(row, names) for row in record.rows]

    members = [OutMember(id=m.id, rows=rows(m),
                         fields={name: str(value.value) for name, value in m.fields.items()},
                         teams=[e.fields["team"].value for e in clean.enrolments if e.fields["member"].value == m.id])
               for m in clean.members]
    payments = [OutPayment(member=p.fields["member"].value, paid_on=p.fields["paid_on"].value,
                           amount=p.fields["amount"].value, row=rows(p)[0]) for p in clean.payments]
    return Output(members=members, payments=payments)


class _Book:
    """The truth, looked up by address and by row."""

    def __init__(self, truth: Truth):
        self.people = {p.id: p for p in truth.people}
        self.payments = {p.id: p for p in truth.payments}
        self.cells: dict[tuple, list[TruthCell]] = {}
        self.rows: dict[str, list[TruthCell]] = {}
        for cell in truth.cells:
            self.cells.setdefault((cell.file, cell.table, cell.at), []).append(cell)
            if cell.at != "sheet name":
                self.rows.setdefault(f"{cell.file}|{cell.table}|{_row(cell.at)}", []).append(cell)

    def at(self, proof: Proof) -> list[TruthCell]:
        return self.cells.get(_at(proof), [])

    def persons(self, rows) -> Counter:
        return Counter(cell.person for row in dict.fromkeys(rows) for cell in self.rows.get(row, []))

    def person(self, rows) -> int | None:
        """The person most of the rows' cells belong to, the lowest id on a tie."""
        found = self.persons(rows)
        return min(found, key=lambda p: (-found[p], p)) if found else None

    def option_person(self, option) -> int | None:
        return self.person(map(_proof_row, option.cells))

    def right(self, question: Question, choice: Choice) -> str | None:
        """The right option of one choice, or None if it offers none."""
        ids = [option.id for option in choice.options]
        match question.kind:
            case "rows":
                best = "data" if any(map(self.at, choice.cells)) else "not_data"
            case "columns":
                fields = Counter(cell.field for p in choice.cells for cell in self.at(p))
                best = fields.most_common(1)[0][0] if fields else "nothing"
            case "date_order":
                votes = Counter()
                for proof in choice.cells:
                    for cell in self.at(proof):
                        if not cell.ok:
                            continue
                        true = (self.payments[cell.payment].paid_on if cell.field == "payment.paid_on"
                                else self.people[cell.person].fields.get("birth_date"))
                        votes.update(o for o, day in read_date(proof.raw, cell.field).items() if day == true)
                best = votes.most_common(1)[0][0] if votes else None
            case "conflict":
                person = self.person(map(_proof_row, choice.cells))
                field = question.subject.rpartition("|")[2]
                true = self.people[person].fields if person else {}
                best = f"{true.get('first_name')}|{true.get('last_name')}" if field == "name" else true.get(field)
            case "person":
                best = self._right_person(choice, ids)
        return best if best in ids else None

    def _right_person(self, choice: Choice, ids: list[str]) -> str | None:
        members = [o for o in choice.options if o.id not in ("nobody", "two")]
        persons = {o.id: self.option_person(o) for o in members}
        if "two" in ids:  # a pair of members
            if len(set(persons.values())) > 1:
                return "two"
            target = next(iter(persons.values()), None)
        else:
            target = self.person(map(_proof_row, choice.cells))
            if target is None:
                return "nobody"
        same = [o for o in members if target is not None and persons[o.id] == target]
        born = [o for o in same if any(c.ok and c.field == "member.birth_date" for p in o.cells for c in self.at(p))]
        return next((o.id for o in born + same), None)


def _once(question: Question, answer: dict[str, str]) -> dict[str, str]:
    """The tool refuses one field for two columns: the first column gets it, the others nothing."""
    if question.kind != "columns":
        return answer
    first = {field: choice for choice, field in reversed(answer.items())}
    return {choice: field if first[field] == choice else "nothing" for choice, field in answer.items()}


def first_answer(question: Question) -> dict[str, str]:
    return _once(question, {choice.id: choice.options[0].id for choice in question.choices})


def true_answer(truth: Truth, question: Question) -> dict[str, str] | None:
    book = _Book(truth)
    answer = {c.id: best for c in question.choices if (best := book.right(question, c)) is not None}
    return _once(question, answer) or None


def _open(question: Question) -> bool:
    """Also when a choice was left out because it offered no right option."""
    return len(question.answer or {}) < len(question.choices)


class Resolved(Strict):
    clean: Clean
    answers: dict[str, Answer]
    seen: list[Question]  # every question once, as first asked
    left: list[Question]


def resolve(imports: list[Import], answerer: Callable[[Question], dict[str, str] | None], rounds: int = 10) -> Resolved:
    """Answers every new question and builds again, until nothing new is asked."""
    answers: dict[str, Answer] = {}
    seen: dict[str, Question] = {}
    while True:
        clean = build(imports, answers)
        for question in clean.questions:
            seen.setdefault(question.key, question)
        new = {q.key: Answer(key=q.key, kind=q.kind, subject=q.subject, value=value)
               for q in clean.questions if q.key not in answers and (value := answerer(q))}
        if not new or rounds == 0:
            return Resolved(clean=clean, answers=answers, seen=list(seen.values()),
                            left=[q for q in clean.questions if _open(q)])
        answers |= new
        rounds -= 1


def _named(book: _Book, seen: list[Question]) -> set[tuple]:
    """Fields whose cell a question names, in a choice that offers the right answer."""
    named = set()
    for question in seen:
        for choice in question.choices:
            if book.right(question, choice) is None:
                continue
            # a sheet's name is every member's team: it counts only for the people whose rows the choice names
            persons = set(book.persons(_proof_row(p) for p in choice.cells))
            for proof in choice.cells:
                for cell in book.at(proof):
                    if cell.ok and (proof.at != "sheet name" or cell.person in persons):
                        named.update(_keys(cell))
    return named


def _asked_case(book: _Book, case, seen: list[Question]) -> bool:
    for question in seen:
        if question.kind != case.kind:
            continue
        for choice in question.choices:
            if not any(_proof_row(p) in case.rows for p in choice.cells):
                continue
            if case.kind == "person" and case.right.isdigit():
                if any(book.option_person(o) == int(case.right) for o in choice.options):
                    return True
            elif any(o.id == case.right for o in choice.options):
                return True
    return False


def _wrong_columns(book: _Book, checked: list[Checked]) -> tuple[list[Problem], int]:
    columns: dict[tuple, list[tuple[bool, Proof]]] = {}
    for one in checked:
        for row in one.rows:
            for field, proof in row.cells.items():
                if not proof.raw.strip():
                    continue
                cells = book.at(proof)
                label = next((c.label for c in cells if c.label), None)
                table = proof.table
                if label:  # all form pages are one group
                    table, column = "form", label
                elif ":" in proof.at:  # CSV "L12:3"; a form line without a truth cell has no label to go by
                    column = field if proof.at.startswith("p") else proof.at.partition(":")[2]
                else:
                    column = proof.at.rstrip("0123456789")
                differs = all(c.field != field for c in cells)
                columns.setdefault((proof.file_name, table, column, field), []).append((differs, proof))
    wrong = [Problem(reason=f"wrong column: {'|'.join(key[:3])} as {key[3]}", cells=[next(p for d, p in found if d)])
             for key, found in columns.items() if sum(d for d, _ in found) * 2 > len(found)]
    return wrong, len(columns)


def score(truth: Truth, output: Output, clean: Clean | None, checked: list[Checked], seen: list[Question]) -> Score:
    book = _Book(truth)
    names = {c.sha: c.file_name for c in checked}
    wrong: list[Problem] = []
    proofs = {}  # (record id or payment row, short name) -> proofs
    if clean:
        proofs = {(m.id, name): value.proofs for m in clean.members for name, value in m.fields.items()}
        for e in clean.enrolments:
            proofs[e.fields["member"].value, "team", e.fields["team"].value] = e.fields["team"].proofs
        for p, out in zip(clean.payments, output_of(clean).payments):
            proofs.update({(_translate(out.row, names), name): value.proofs for name, value in p.fields.items()})

    right, filled, values = set(), set(), 0

    def exported(key, good: bool, value, where: str, cells: list[Proof]):
        nonlocal values
        values += 1
        filled.add(key)
        if good:
            right.add(key)
        else:
            wrong.append(Problem(reason=f"silent error: {where} = {value!r}", cells=cells))

    source = {f"{c.file}|{c.table}|{_row(c.at)}": c.payment for c in truth.cells if c.payment is not None}
    person_of, members_of, merges, complete = {}, {}, 0, set()
    for member in output.members:
        # a payment row may name a payer, a parent: it says nothing about who the member is
        rows = [row for row in (_translate(r, names) for r in member.rows) if row not in source]
        found = book.persons(rows)
        person = person_of[member.id] = book.person(rows)
        if len(found) > 1:
            merges += 1
            wrong.append(Problem(reason=f"wrong merge: persons {', '.join(map(str, sorted(found)))}", cells=[]))
        if person:
            members_of.setdefault(person, []).append(member.id)
        true = book.people[person].fields if person else {}
        teams = book.people[person].teams if person else []
        before = len(wrong)
        for name, value in member.fields.items():
            exported((person, name), true.get(name) == value, value, f"person {person}, {name}",
                     proofs.get((member.id, name), []))
        for team in member.teams:
            exported((person, "team", team), team in teams, team, f"person {person}, team",
                     proofs.get((member.id, "team", team), []))
        if person and REQUIRED <= member.fields.keys() and len(wrong) == before:
            complete.add(person)
    for person, ids in members_of.items():
        if len(ids) > 1:
            wrong.append(Problem(reason=f"wrong split: person {person}", cells=[]))

    paid: dict[str, int] = {}  # row -> truth payment, one to one
    owners, ownerless, whole = 0, 0, 0
    for payment in output.payments:
        row = _translate(payment.row, names)
        pid = None if row in paid else source.get(row)
        true = book.payments.get(pid)
        good = True
        for name in ("paid_on", "amount"):
            value = getattr(payment, name)
            same = bool(true) and getattr(true, name) == value
            good &= same
            exported(("payment", pid, name), same, value, f"payment row {row}, {name}", proofs.get((row, name), []))
        if true:
            paid[row] = pid
            if payment.member not in person_of:  # a missing or unknown member id
                ownerless += 1
                wrong.append(Problem(reason=f"payment without owner: payment {pid}",
                                     cells=proofs.get((row, "member"), [])))
            elif person_of[payment.member] != true.person:
                owners += 1
                wrong.append(Problem(reason=f"wrong payment owner: payment {pid}", cells=proofs.get((row, "member"), [])))
            elif good:
                whole += 1

    bad_proofs, all_proofs = 0, 0

    def check_proofs(record, name, holds):
        nonlocal bad_proofs, all_proofs
        for proof in record.fields[name].proofs or [None]:  # a value without any source is a wrong proof too
            all_proofs += 1
            if proof is None or not any(holds(cell) for cell in book.at(proof)):
                bad_proofs += 1
                wrong.append(Problem(reason=f"wrong proof: {record.id}, {name}", cells=[proof] if proof else []))

    if clean:
        for m in clean.members:
            for name in m.fields:
                check_proofs(m, name, lambda c: c.person == person_of[m.id] and name in _shorts(c.field))
        for e in clean.enrolments:
            person = person_of.get(e.fields["member"].value)
            check_proofs(e, "member", lambda c: c.person == person and not REQUIRED.isdisjoint(_shorts(c.field))
                         and c.field != "member.birth_date")
            check_proofs(e, "team", lambda c: c.person == person and c.field == "enrolment.team")
        for p, out in zip(clean.payments, output.payments):
            pid = paid.get(_translate(out.row, names))
            for name in p.fields:
                short = ("first_name", "last_name") if name == "member" else (name,)
                check_proofs(p, name, lambda c: pid is not None and c.payment == pid
                             and not set(short).isdisjoint(_shorts(c.field)))

    true_keys = {(p.id, name) for p in truth.people for name in p.fields}
    true_keys |= {(p.id, "team", team) for p in truth.people for team in p.teams}
    true_keys |= {("payment", p.id, name) for p in truth.payments for name in ("paid_on", "amount")}
    eligible = true_keys & {key for c in truth.cells if c.ok for key in _keys(c)}
    asked = (eligible - filled) & _named(book, seen)

    columns, trusted = _wrong_columns(book, checked)
    wrong += columns

    def share(part: int, of: int):
        return (part, of) if of else None

    cards = {q.key: q for q in seen}
    shares = {
        "eligible": share(len(eligible), len(true_keys)),
        "right": share(len(eligible & right), len(eligible)),
        "asked": share(len(asked), len(eligible)) if clean else None,
        "unresolved": share(len(eligible - filled - asked), len(eligible)),
        "silent errors": share(sum(p.reason.startswith("silent") for p in wrong), values),
        "wrong merges": share(merges, len(output.members)),
        "wrong splits": share(sum(len(ids) > 1 for ids in members_of.values()), len(truth.people)),
        "wrong payment owners": share(owners, len(paid)),
        "payments without owner": share(ownerless, len(paid)),
        "complete members": share(len(complete), len(truth.people)),
        "complete payments": share(whole, len(truth.payments)),
        "missing members": share(len(truth.people) - len(members_of), len(truth.people)),
        "missing payments": share(len(truth.payments) - len(paid), len(truth.payments)),
        "planted cases asked": share(sum(_asked_case(book, case, seen) for case in truth.cases),
                                     len(truth.cases)) if clean else None,
        "wrong columns": share(len(columns), trusted),
        "wrong proofs": share(bad_proofs, all_proofs),
    }
    counts = {
        "question cards": len(cards) if clean else None,
        "single decisions": sum(len(q.choices) for q in cards.values()) if clean else None,
        "questions still open": sum(map(_open, clean.questions)) if clean else None,
    }
    return Score(shares=shares, counts=counts, wrong=wrong)
