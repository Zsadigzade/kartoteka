"""Joins the data rows of all files into people, and asks where the files leave a choice."""

import hashlib
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations, permutations
from typing import get_args

from kartoteka.check import WORDS, check
from kartoteka.fields import (NAME_LIMIT, WHOLE_NAMES, YOUNGER_OLDER, fitting, fold, name_score, parse, proves,
                              read_date, split_name)
from kartoteka.models import (Answer, Checked, Choice, Clean, DataRow, Import, Kind, Option, Problem, Proof, Question,
                              Record, Value, make_question)

NAMES = (*WHOLE_NAMES, "member.first_name", "member.last_name")
DATES = ("member.birth_date", "payment.paid_on")
PAYMENT = ("payment.paid_on", "payment.amount")
CONTACTS = ("member.email", "member.phone", "member.guardian_name", "member.guardian_phone")
SUFFIXES = YOUNGER_OLDER | {"phd", "ph", "d", "mba", "csc", "drsc", "dis"}  # degrees also without their dots
NOBODY = Option(id="nobody", label="Nobody, leave it out")
TWO = Option(id="two", label="They are two different people")
ANSWER = "waits for your answer"
HELD = "somebody with this name is not settled yet"


@dataclass(eq=False)  # compared by identity, so rows can stand in sets
class _Row:
    data: DataRow
    name: tuple[str, str] | None  # (first, last)
    key: str  # the name as _same writes it
    ordered: bool = False  # the file shows which word is the first name: two columns, a comma or capitals
    born: str | None = None
    paid: str | None = None
    wait: str | None = None  # why the whole row waits
    skipped: bool = False
    member: "_Member | None" = None
    keys: list[str] = field(default_factory=list)  # person answers that decided this row
    date_keys: dict[str, list[str]] = field(default_factory=dict)


@dataclass(eq=False)
class _Member:
    id: str
    born: str
    variant: tuple[str, str]  # folded (first, last)
    name: str
    option: Option
    pool: list[_Row]  # the rows of the chosen member, whose spellings compete
    rows: list[_Row]  # every row of this person
    names: set[str]  # every way a member row writes the name
    guardians: list[set[str]]  # the words of each guardian cell
    orders: set[tuple[str, str]]  # (first, last) as _order writes them
    keys: list[str]  # person and name answers that decided who this is
    name_keys: list[str]


def _hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _same(name: str) -> str:
    """Equal for two names exactly when they are the same: accents, case and word order do not count."""
    return " ".join(sorted(fold(name).split()))


def _plain(key: str) -> str:
    """Without "ml.", "st." and degrees: other files often leave them out, so they never decide alone who is meant."""
    return " ".join(word for word in key.split() if word not in SUFFIXES)


def _order(name: tuple[str, str]) -> tuple[str, str]:
    """(first, last) for comparing: which words are which, without "ml.", "st." and degrees."""
    return _plain(_same(name[0])), _plain(_same(name[1]))


def _similar(a: str, b: str) -> bool:
    return name_score(_plain(a), _plain(b)) >= NAME_LIMIT


def _may_be(words: set[str], held: set[str]) -> bool:
    """A payer of these words may be who this guardian cell names: any two of the words alike (a spelling slip, two
    parents, one of two surnames), or "P. Dvořák"."""
    if words <= held or any(name_score(" ".join(a), " ".join(b)) >= NAME_LIMIT
                            for a in combinations(words, 2) for b in combinations(held, 2)):
        return True
    return any(first[0] in held and any(name_score(last, other) >= NAME_LIMIT for other in held if len(other) > 1)
               for first, last in permutations(words, 2))


def person_id(name: str, birth_date: str) -> str:
    return _hex(f"{_same(name)}|{birth_date}")


def _accents(text: str) -> int:
    return sum(map(bool, map(unicodedata.combining, unicodedata.normalize("NFKD", text))))


def _spelling(texts: list[str]) -> str:
    """The spelling with the most accents, then the most frequent, then A-Z."""
    count = Counter(texts)
    return min(count, key=lambda text: (-_accents(text), -count[text], text))


def _place(proof: Proof) -> tuple:
    return proof.file_name, proof.sha, proof.table, len(proof.at), proof.at, proof.raw


def _ordered(proofs) -> list[Proof]:
    """Each cell once, in reading order."""
    return sorted({_place(proof): proof for proof in proofs}.values(), key=_place)


def _sources(rows: list[_Row], names) -> list[tuple[_Row, str]]:
    return [(row, name) for row in rows for name in names if name in row.data.cells]


def _proofs(rows: list[_Row], names) -> list[Proof]:
    return _ordered(row.data.cells[name] for row, name in _sources(rows, names))


def _at(row: _Row) -> str:
    return f"{row.data.sha}|{row.data.table}|{row.data.row}"


def _said(day: str) -> str:
    year, month, date = day.split("-")
    return f"{int(date)}. {int(month)}. {year}"


def _amount(row: _Row) -> int | None:
    proof = row.data.cells.get("payment.amount")
    return None if proof is None or row.data.not_paid else parse("payment.amount", proof.raw)


def _option(mine: str, rows: list[_Row]) -> Option:
    name = _spelling([" ".join(row.name) for row in rows])
    return Option(id=mine, label=f"{name}, born {_said(rows[0].born)}",
                  cells=_proofs(rows, (*NAMES, "member.birth_date")))


def _name_keys(data: DataRow) -> set[str]:
    """Every name a waiting row may stand for, also from columns still in question."""
    found = set()
    for cells in (data.cells, data.doubtful, {**data.doubtful, **data.cells}):
        texts = [cells[name].raw for name in NAMES if name in cells]
        found |= {_same(text) for text in texts} | {_same(" ".join(texts))}
    return {_plain(name) for name in found} - {""}


def _guardians(data: DataRow) -> list[set[str]]:
    """Words, not names: a cell may hold a title or two parents."""
    return [set(fold(cells["member.guardian_name"].raw).split()) for cells in (data.cells, data.doubtful)
            if "member.guardian_name" in cells]


class _Cards:
    """The questions and problems found so far, and the answers."""

    def __init__(self, answers: dict[str, Answer]):
        self.answers = answers
        self.decided = {answer.subject for answer in answers.values() if answer.kind == "person"}
        self.questions: dict[str, Question] = {}
        self.problems: list[Problem] = []

    def add(self, question: Question) -> None:
        self.questions[question.key] = question

    def problem(self, reason: str, cells: list[Proof]) -> None:
        self.problems.append(Problem(reason=reason, cells=_ordered(cells)))

    def person(self, subject: str, text: str, label: str, options: list[Option],
               rows: list[_Row]) -> tuple[Question, str | None]:
        """A question about who somebody is, not added yet, and the chosen option."""
        cells = _ordered(proof for row in rows for found in (row.data.cells, row.data.doubtful)
                         for proof in found.values())
        choice = Choice(id="person", label=label, options=options, cells=cells)
        question = make_question("person", subject, text, [choice], len(rows), self.answers)
        question.suggest = not any(row.data.payment for row in rows)  # who was paid for is not known here
        chosen = (question.answer or {}).get("person")
        return question, chosen if chosen in [option.id for option in options] else None

    def again(self, subject: str, option: Option, rows: list[_Row]) -> str | None:
        """A person answered here and that question has changed or gone: code does not decide alone."""
        question, chosen = self.person(subject, f"Is this still {option.label}? Something has changed since your answer.",
                                       option.label, [option, NOBODY], rows)
        self.add(question)
        if chosen:
            for row in rows:
                row.keys.append(question.key)
        return chosen

    def conflict(self, subject: str, text: str, label: str, values: dict[str, tuple[str, list[Proof]]],
                 rows: int = 0) -> tuple[Question, str | None]:
        options = [Option(id=value, label=shown, cells=_ordered(cells))
                   for value, (shown, cells) in sorted(values.items())]
        choice = Choice(id="value", label=label, options=options,
                        cells=_ordered(cell for option in options for cell in option.cells))
        question = make_question("conflict", subject, text, [choice], rows, self.answers)
        self.add(question)
        chosen = (question.answer or {}).get("value")
        return question, chosen if chosen in values else None


def _read(data: DataRow) -> _Row:
    found = [split_name(data.cells[name].raw, name) for name in WHOLE_NAMES if name in data.cells]
    if "member.first_name" in data.cells and "member.last_name" in data.cells:
        parts = tuple(parse(name, data.cells[name].raw) for name in ("member.first_name", "member.last_name"))
        found.append(parts if all(parts) else None)
    if not found or None in found or len({_same(" ".join(name)) for name in found}) > 1:
        return _Row(data, None, "")
    ordered = "member.first_name" in data.cells and "member.last_name" in data.cells or any(
        proves(name, data.cells[name].raw) for name in WHOLE_NAMES if name in data.cells)
    return _Row(data, found[0], _same(" ".join(found[0])), ordered)


def _list(row: _Row) -> tuple[str, str]:
    """One sheet or CSV; all the form pages of a PDF are one list."""
    form = any(proof.at.startswith("p") for proof in row.data.cells.values())  # "p3:L7"; a cell address is "C7"
    return row.data.sha, row.data.group if form else row.data.table


def _set_date(row: _Row, name: str, day: str) -> None:
    if name == "member.birth_date":
        row.born = day
    else:
        row.paid = day


def _dates(cards: _Cards, rows: list[_Row]) -> None:
    """The order of day and month, per file, sheet and field: one sheet's dates never decide another's."""
    columns: dict[tuple, list[tuple[_Row, str]]] = {}
    for row, name in _sources(rows, DATES):
        columns.setdefault((*_list(row), name), []).append((row, name))
    for (sha, table, name), column in sorted(columns.items()):
        unclear = []
        for row, _ in column:
            days = read_date(row.data.cells[name].raw, name)
            if len(set(days.values())) == 1:
                _set_date(row, name, min(days.values()))
            elif days:
                unclear.append((row, days))
        if not unclear:
            continue
        fit = fitting([row.data.cells[name].raw for row, _ in column], name)
        if len(fit) == 1:
            for row, days in unclear:
                _set_date(row, name, days[min(fit)])
            continue
        first = unclear[0][0].data
        several = sum((file, field) == (sha, name) for file, _, field in columns) > 1
        where = f"{first.file_name}, {table}" if several and table != "csv" else first.file_name
        if fit:
            asks = [(f"{sha}|{table}|{name}",
                     f"In {where}, is the day or the month written first? ({WORDS[name]})", unclear)]
        else:
            asks = [(f"{sha}|{row.data.table}|{row.data.cells[name].at}",
                     f"In {where}, is the day or the month written first in {row.data.cells[name].raw}?",
                     [(row, days)]) for row, days in unclear]
        for subject, text, found in asks:
            options = [Option(id="DMY", label="Day first"), Option(id="MDY", label="Month first")]
            choice = Choice(id="order", label=WORDS[name], options=options,
                            cells=_proofs([row for row, _ in found], [name]))
            question = make_question("date_order", subject, text, [choice], len(found), cards.answers)
            cards.add(question)
            order = (question.answer or {}).get("order")
            for row, days in found:
                if order in days:
                    _set_date(row, name, days[order])
                    row.date_keys[name] = [question.key]
                elif name == "member.birth_date":
                    row.wait = "the date of birth can be read two ways"


def _wait(rows: list[_Row], reason: str) -> None:
    for row in rows:
        row.wait = reason


def _people(cards: _Cards, rows: list[_Row]) -> list[_Member]:
    """Members from the rows with a name and a birth date that are not payments."""
    people: dict[str, list[_Row]] = {}
    for row in rows:
        if row.wait or row.data.payment or not row.born:
            continue
        mine = person_id(" ".join(row.name), row.born)
        if _at(row) in cards.decided:
            chosen = cards.again(_at(row), _option(mine, [row]), [row])
            if chosen is None:
                row.wait = ANSWER
                continue
            if chosen == "nobody":
                row.skipped = True
                continue
        people.setdefault(mine, []).append(row)

    files = {mine: {row.data.sha for row in found} for mine, found in people.items()}
    options = {mine: _option(mine, found) for mine, found in people.items()}
    names = {mine: _spelling([" ".join(row.name) for row in found]) for mine, found in people.items()}
    pairs: dict[tuple[str, str], tuple[Question, str | None]] = {}
    for a, b in combinations(sorted(people), 2):
        x, y = people[a][0], people[b][0]
        if x.key != y.key and (x.born != y.born or name_score(x.key, y.key) < NAME_LIMIT):
            continue
        shared, subject = files[a] & files[b], f"pair|{a}|{b}"
        if shared and x.key == y.key:
            cards.problem(f"One name with two dates of birth in one file: {names[a]}.",
                          options[a].cells + options[b].cells)
        if shared and subject not in cards.decided:
            continue
        first, second = sorted((a, b), key=lambda p: (-_accents(names[p]), -len(people[p]), options[p].label, p))
        if x.key == y.key:
            text = f"Two dates of birth for {names[first]}. Which is right, or are these two people?"
        else:
            text = (f"{names[first]} and {names[second]} have the same date of birth. "
                    "Which is right, or are these two people?")
        pairs[a, b] = cards.person(subject, text, f"{names[first]} / {names[second]}",
                                   [options[first], options[second], TWO], people[a] + people[b])

    group = {mine: {mine} for mine in people}  # answered pairs join into groups
    losers = set()
    for (a, b), (_, chosen) in pairs.items():
        if chosen in (a, b):
            losers.add(b if chosen == a else a)
            joined = group[a] | group[b]
            for mine in joined:
                group[mine] = joined
    for (a, b), (question, chosen) in list(pairs.items()):
        if chosen is None and group[a] is group[b] and {a, b} <= losers:
            del pairs[a, b]  # both lost to somebody already, so no answer would change anything
        else:
            cards.add(question)

    stale: dict[str, list[str | None]] = {}  # one side of an answered pair is gone
    for subject in sorted(cards.decided):
        if subject.startswith("pair|"):
            here = [mine for mine in subject.split("|")[1:] if mine in people]
            if len(here) == 1:  # the answer decides for every row joined to the one side that is left
                joined = [row for mine in sorted(group[here[0]]) for row in people[mine]]
                stale.setdefault(here[0], []).append(cards.again(subject, options[here[0]], joined))

    unsure = {mine for pair, (_, chosen) in pairs.items() if chosen is None for mine in pair}
    unsure |= {mine for mine, found in stale.items() if None in found}
    members = []
    for ids in sorted({tuple(sorted(joined)) for joined in group.values()}):
        found = [row for mine in ids for row in people[mine]]
        inside = {pair: chosen for pair, (_, chosen) in pairs.items() if set(pair) <= set(ids)}
        winners = [p for p in ids if all(chosen == p for pair, chosen in inside.items() if p in pair)]
        if unsure & set(ids):  # an open question outweighs "nobody" on another one
            _wait(found, ANSWER)
        elif any("nobody" in stale.get(mine, ()) for mine in ids):
            for row in found:
                row.skipped = True
        elif len(ids) > 1 and (len(winners) != 1 or "two" in inside.values()
                               or any(files[a] & files[b] for a, b in combinations(ids, 2))):
            cards.problem(f"{names[ids[0]]}: your answers contradict each other, or one file lists two people, "
                          "so these rows wait.", [cell for mine in ids for cell in options[mine].cells])
            _wait(found, "your answers about this person contradict each other")
        else:
            keys = [question.key for pair, (question, chosen) in pairs.items() if chosen and set(pair) & set(ids)]
            for row in found:
                row.keys += keys
            if member := _member(cards, winners[0], people[winners[0]], found):
                members.append(member)
    return sorted(members, key=lambda m: (m.variant[::-1], m.born, m.id))


def _member(cards: _Cards, mine: str, pool: list[_Row], found: list[_Row]) -> _Member | None:
    """None while the files do not agree which word is the first name."""
    variants: dict[tuple[str, str], list[_Row]] = {}
    for row in pool:
        variants.setdefault(tuple(map(fold, row.name)), []).append(row)
    spelled = {}  # option id "First|Last" -> (first, last, variant); the split counts, not only the full name
    for variant, rows in variants.items():
        first, last = (_spelling([row.name[i] for row in rows]) for i in (0, 1))
        spelled[f"{first}|{last}"] = first, last, variant
    split, name_keys = next(iter(spelled)), []
    if len(spelled) > 1:
        name = " ".join(spelled[split][:2])
        values = {option: (f"First name {first}, last name {last}", _proofs(variants[variant], NAMES))
                  for option, (first, last, variant) in spelled.items()}
        question, split = cards.conflict(f"{mine}|name", f"Which is the first name and which the last name of {name}?",
                                        f"Name of {name}", values, len(found))
        if split is None:
            _wait(found, ANSWER)
            return None
        name_keys = [question.key]
    first, last, variant = spelled[split]
    name = f"{first} {last}"
    orders = {_order(row.name) for row in found} - {_order((last, first))} | {_order((first, last))}
    member = _Member(id=mine, born=pool[0].born, variant=variant, name=name,
                     option=Option(id=mine, label=f"{name}, born {_said(pool[0].born)}",
                                   cells=_proofs(found, (*NAMES, "member.birth_date"))),
                     pool=pool, rows=list(found), names={row.key for row in found},
                     guardians=[words for row in found for words in _guardians(row.data)],
                     orders=orders, keys=[key for row in found for key in row.keys] + name_keys, name_keys=name_keys)
    for row in found:
        row.member = member
    return member


def _who(row: _Row, members: list[_Member], names: dict, guards: list) -> tuple[list[_Member], str, bool]:
    """Whom the row may mean, why that is a question (or why it waits), and if code may take the only one."""
    words = set(_plain(row.key).split())  # a suffix on the payer's name must not hide a listed guardian
    exact = [m for m in members if row.key in m.names]
    if not exact or row.key == _plain(row.key):
        exact += [m for m in members if m not in exact and _plain(row.key) in map(_plain, m.names)]
    payment, parents, alike = row.data.payment, [], []
    if payment:  # it is given alone only when no other member could be meant
        children = [m for m in members if any(words <= guardian for guardian in m.guardians)]
        parents = [m for m in members if any(_may_be(words, guardian) for guardian in m.guardians)]
        if children:
            return list(dict.fromkeys(exact + parents)), f"{' '.join(row.name)} is named as a parent.", False
    if names.get(_plain(row.key), set()) - {row} or any(words <= held and other is not row for held, other in guards):
        return [], HELD, False
    if payment and exact and (
            any(_similar(row.key, key) and held - {row} for key, held in names.items())
            or any(_may_be(words, held) and other is not row for held, other in guards)):
        return [], HELD, False
    if exact:
        born = [m for m in exact if m.born == row.born]  # a birth date only narrows
        found = born or exact
        if payment:  # names that differ only in "ml." or "st." are told apart above
            alike = [m for m in members if m not in exact and (not born or m.born == row.born) and any(
                _similar(row.key, other) and _plain(other) != _plain(row.key) for other in m.names)]
        others = [m for m in dict.fromkeys(parents + alike) if m not in found]
        if len(found) > 1:
            return found + others, "More than one member has this name.", False
        if others:
            why = (f"{' '.join(row.name)} is like the name of a parent." if parents
                   else "Another member has a similar name.")
            return found + others, why, False
        if row.born and not born:
            return found, "The date of birth does not match.", False
        if _same(found[0].name) != row.key:
            return found, "No member is written exactly like this.", False
        if row.ordered and _order(row.name) not in found[0].orders:
            return found, "The first and last name are the other way round in the member's record.", False
        if not row.data.payment and any(_list(other) == _list(row) for other in found[0].rows):
            return found, "Another row of this list has the same name.", False
        return found, "Something has changed since your answer.", True
    score = {m: max(name_score(row.key, other) for other in m.names) for m in members}
    close = sorted((m for m in members if score[m] >= NAME_LIMIT), key=lambda m: -score[m])
    close += [m for m in members if any(_may_be(words, held) for held in m.guardians)]
    if close:
        return list(dict.fromkeys(close)), "No member is written exactly like this.", False
    return [], "no member has this name", False


def _look(cards: _Cards, row: _Row, members: list[_Member], names: dict, guards: list,
          asking: set[str], crowded: set[_Row] = frozenset()) -> tuple[_Member | None, Question | None, str | None]:
    """(member, question, why it waits); no member and no reason means a person left it out."""
    found, why, sure = _who(row, members, names, guards)
    if row in crowded:
        why, sure = "Another row of this list has the same name.", False
    if not found:
        return None, None, why
    if sure and _at(row) not in cards.decided:
        if _plain(row.key) in asking:
            return None, None, HELD
        return found[0], None, None
    what = "payment" if row.data.payment else "row"
    question, chosen = cards.person(_at(row), f"Whose {what} is this? {why}", " ".join(row.name),
                                    [*(m.option for m in found), NOBODY], [row])
    if chosen is None:
        return None, question, ANSWER
    return next((m for m in found if m.id == chosen), None), question, None


def _take(cards: _Cards, row: _Row, member: _Member | None, question: Question | None, wait: str | None) -> None:
    if question:
        cards.add(question)
        if not wait:
            row.keys.append(question.key)
    row.wait, row.member, row.skipped = wait, member, not (wait or member)
    if member:
        if row.born:  # only a payment has one here, and it chose between the members
            row.keys += row.data.answers.get("member.birth_date", []) + row.date_keys.get("member.birth_date", [])
        member.rows.append(row)
        member.guardians += _guardians(row.data)


def _find(cards: _Cards, rows: list[_Row], members: list[_Member]) -> None:
    """Payments and rows without a birth date look for their person."""
    names: dict[str, set[_Row]] = {}  # held by somebody who still waits
    guards: list[tuple[set[str], _Row]] = []  # held as the guardian of a waiting row
    for row in rows:
        if row.wait:
            if row.data.blocked or not row.data.payment:
                for key in _name_keys(row.data):
                    names.setdefault(key, set()).add(row)
            guards += [(words, row) for words in _guardians(row.data)]
    looking = [row for row in rows if not (row.wait or row.skipped or row.member)]
    others = [row for row in looking if not row.data.payment]
    asking: set[str] = set()  # names of rows that start to wait here: code takes nobody of that name alone
    crowded: set[_Row] = set()  # rows of one list that would all be the same member: code takes none of them
    while True:  # a row that starts to wait holds its name and guardian, whatever the order of the rows
        found = {row: _look(cards, row, members, names, guards, asking, crowded) for row in others}
        lists = Counter((member, _list(row)) for row, (member, _, _) in found.items() if member)
        twice = {row for row, (member, question, _) in found.items()
                 if member and not question and lists[member, _list(row)] > 1}
        waiting = [row for row, (_, _, wait) in found.items() if wait]
        more = [(words, row) for row in waiting for words in _guardians(row.data) if (words, row) not in guards]
        keys = {key for row in waiting for key in _name_keys(row.data)} - asking
        if not (more or keys or twice):
            break
        guards += more
        asking |= keys
        crowded |= twice
    for row in others:
        _take(cards, row, *found[row])
    payments = [row for row in looking if row.data.payment]
    for row in payments:  # a parent written on one payment row counts for all of them, whatever their order
        if held := _guardians(row.data):
            found = [m for m in members if any(_similar(row.key, other) for other in m.names)]
            for member in found:
                member.guardians += held
            if not found:
                guards += [(words, row) for words in held]
    for row in payments:  # payments last: the guardians of the rows above count
        _take(cards, row, *_look(cards, row, members, names, guards, asking))


def _value(value: str | int, sources: list[tuple[_Row, str]], extra=()) -> Value:
    answers = set(extra)
    for row, name in sources:
        answers.update(row.data.answers.get(name, []), row.date_keys.get(name, []))
        if name not in PAYMENT:  # who a payment is for does not decide its date or amount
            answers.update(row.keys)
    return Value(value=value, proofs=_ordered(row.data.cells[name] for row, name in sources), answers=sorted(answers))


def _record(cards: _Cards, member: _Member) -> Record:
    own = [row for row in member.rows if not row.data.payment]
    named = [row for row in own if tuple(map(fold, row.name)) == member.variant]
    competing = [row for row in named if row in member.pool or not row.born]
    first, last = (_spelling([row.name[i] for row in competing]) for i in (0, 1))
    born = [row for row in own if row.born == member.born]
    fields = {
        "first_name": _value(first, _sources(named, (*WHOLE_NAMES, "member.first_name")), member.name_keys),
        "last_name": _value(last, _sources(named, (*WHOLE_NAMES, "member.last_name")), member.name_keys),
        "birth_date": _value(member.born, _sources(born, ["member.birth_date"])),
    }
    for name in CONTACTS:
        def key(value: str) -> str:
            return _same(value) if name == "member.guardian_name" else value

        said: dict[str, list[tuple[_Row, str]]] = {}
        for row, _ in _sources(own, [name]):
            if value := parse(name, row.data.cells[name].raw):
                said.setdefault(key(value), []).append((row, value))
        asked = {key(value) for row in own if name in row.data.doubtful
                 and (value := parse(name, row.data.doubtful[name].raw))}
        if asked - said.keys():
            continue  # a column still in question says something else: blank until it is answered
        values = {_spelling([value for _, value in found]): [(row, name) for row, _ in found]
                  for found in said.values()}
        short, word = name.partition(".")[2], WORDS[name]
        if len(values) == 1:
            [(value, sources)] = values.items()
            fields[short] = _value(value, sources)
        elif values:
            question, chosen = cards.conflict(
                f"{member.id}|{short}", f"Which {word.lower()} is right for {member.name}?", f"{word} of {member.name}",
                {value: (value, [row.data.cells[name] for row, _ in found]) for value, found in values.items()})
            if chosen:
                fields[short] = _value(chosen, values[chosen], [question.key])
    return Record(id=member.id, rows=sorted(map(_at, own)), fields=fields)


def _enrolments(member: _Member) -> list[Record]:
    teams: dict[str, list[_Row]] = {}
    for row, name in _sources(member.rows, ["enrolment.team"]):
        teams.setdefault(fold(row.data.cells[name].raw), []).append(row)
    return [Record(id=_hex(f"{member.id}|{team}"), rows=sorted(map(_at, rows)), fields={
        "member": _value(member.id, _sources(rows, NAMES), member.keys),
        "team": _value(_spelling([row.data.cells["enrolment.team"].raw.strip() for row in rows]),
                       _sources(rows, ["enrolment.team"])),
    }) for team, rows in sorted(teams.items())]


def _payments(rows: list[_Row]) -> list[Record]:
    return [Record(id=_hex(_at(row)), rows=[_at(row)], fields={
        "member": _value(row.member.id, _sources([row], NAMES), row.member.keys),
        "paid_on": _value(row.paid, [(row, "payment.paid_on")]),
        "amount": _value(_amount(row), [(row, "payment.amount")]),
    }) for row in rows
        if row.data.payment and row.member and row.paid and _amount(row) is not None
        and not set(PAYMENT) & row.data.doubtful.keys()]


def _list_problems(cards: _Cards, rows: list[_Row]) -> None:
    """Cells that cannot be read, and payments that stand in two files."""
    paid: dict[tuple, list[_Row]] = {}
    for row in rows:
        if row.data.blocked:
            continue
        for name, proof in row.data.cells.items():
            if name == "payment.amount" and row.data.not_paid:
                cards.problem(f"“{proof.raw}” is not taken: {row.data.not_paid}.", [proof])
            elif not (read_date(proof.raw, name) if name in DATES else parse(name, proof.raw) is not None):
                cards.problem(f"“{proof.raw}” cannot be read as: {WORDS[name].lower()}.", [proof])
        if row.data.payment and row.name and row.paid and _amount(row) is not None:
            paid.setdefault((row.key, row.paid, _amount(row)), []).append(row)
    for (_, day, amount), found in paid.items():
        if len({row.data.sha for row in found}) > 1:
            cards.problem(f"The same payment stands in more than one file: {' '.join(found[0].name)}, {_said(day)}, "
                          f"{amount / 100:.2f} Kč.", _proofs(found, (*NAMES, *PAYMENT)))


def _class(row: _Row) -> tuple[str, str]:
    if row.skipped:
        return "skipped", "left out by your answer"
    if row.wait:
        return "waiting", row.wait
    for name in ("enrolment.team", *PAYMENT):
        if name in row.data.doubtful:
            return "waiting", f"the column for the {WORDS[name].lower()} is not decided yet"
    if row.data.payment:
        day, amount = (row.data.cells.get(name) for name in PAYMENT)
        if day is None:
            return "waiting", "no payment date"
        if not row.paid:
            why = "can be read two ways" if read_date(day.raw, "payment.paid_on") else f"cannot be read: {day.raw}"
            return "waiting", f"the payment date {why}"
        if amount is None:
            return "waiting", "no amount"
        if _amount(row) is None:
            return "waiting", row.data.not_paid or f"the amount cannot be read: {amount.raw}"
    return "used", ""


def assemble(checked: list[Checked], answers: dict[str, Answer]) -> Clean:
    checked = sorted(checked, key=lambda one: (one.file_name, one.sha))
    cards = _Cards(answers)
    for one in checked:
        for question in one.questions:
            cards.add(question)
    rows = sorted((_read(data) for one in checked for data in one.rows), key=lambda row: (
        row.data.file_name, row.data.sha, row.data.table, len(row.data.row), row.data.row))

    _dates(cards, rows)
    for row in rows:
        unnamed = "the name cannot be read" if _sources([row], NAMES) else "no name in this row"
        row.wait = row.data.blocked or row.wait or (None if row.name else unnamed)
    # what one file says alone about a person is not sure while another file's row with that name is held back
    held = {key for row in rows if row.data.blocked and not row.data.payment for key in _name_keys(row.data)}
    for row in rows:
        if not row.wait and row.born and not row.data.payment and any(
                name_score(row.key, key) >= NAME_LIMIT for key in held):
            row.wait = HELD
    members = _people(cards, rows)
    _find(cards, rows, members)
    records = [_record(cards, member) for member in members]
    _list_problems(cards, rows)

    final = {(row.data.sha, row.data.table, covered): _class(row) for row in rows for covered in row.data.covers}
    classes = {}
    for one in checked:
        classes[one.sha] = [
            given.model_copy(update=dict(zip(("kind", "reason"), final[at])))
            if (at := (one.sha, given.table, given.row)) in final else given for given in one.classes]

    kinds = get_args(Kind)
    return Clean(
        members=records,
        enrolments=[record for member in members for record in _enrolments(member)],
        payments=_payments(rows),
        questions=sorted(cards.questions.values(), key=lambda q: (-q.rows, kinds.index(q.kind), q.subject, q.key)),
        problems=[problem for one in checked for problem in one.problems]
        + sorted(cards.problems, key=lambda p: (p.reason, [_place(cell) for cell in p.cells])),
        rows=classes)


def build(imports: list[Import], answers: dict[str, Answer]) -> Clean:
    clean = assemble([check(imp, answers) for imp in imports], answers)
    clean.problems += _computed(imports, clean)
    return clean


def _computed(imports: list[Import], clean: Clean) -> list[Problem]:
    """Formula cells whose stored value is in a table: the value may be old, so a person sees each one."""
    formulas = {(imp.sha, table.name, cell.at) for imp in imports for table in imp.tables
                for row in table.rows for cell in row if cell.formula}
    used = {(p.sha, p.table, p.at): p for record in (*clean.members, *clean.enrolments, *clean.payments)
            for value in record.fields.values() for p in value.proofs}
    return [Problem(reason=f"A formula in sheet {table}: the value the file stored for it was used, and it may be old.",
                    cells=[used[sha, table, at]]) for sha, table, at in sorted(formulas & used.keys())]


def check_answer(question: Question, value: dict[str, str]) -> str | None:
    """A message when the answer is refused."""
    offered = {choice.id: {option.id for option in choice.options} for choice in question.choices}
    if not value or any(option not in offered.get(choice, ()) for choice, option in value.items()):
        return "This answer does not fit the question. Choose from what is offered."
    if len(value) < len(offered):  # a choice left out would count as decided
        return "Pick an option for every line, then save."
    if question.kind == "columns":
        for name, count in Counter(value.values()).items():
            if count > 1 and name != "nothing":
                return f"Two columns cannot both hold the {WORDS[name].lower()}. Choose it for one of them only."
    return None
