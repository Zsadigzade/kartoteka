import hashlib
import random
import re

from rapidfuzz import fuzz

from kartoteka.build import assemble, build, check_answer, person_id
from kartoteka.fields import fold
from kartoteka.models import Answer, Checked, Choice, DataRow, Option, Proof, RowClass, make_question

FIELDS = dict(name="member.full_name", first="member.first_name", last="member.last_name",
              born="member.birth_date", email="member.email", phone="member.phone",
              guardian="member.guardian_name", gphone="member.guardian_phone", team="enrolment.team",
              paid="payment.paid_on", amount="payment.amount")
COLUMN = dict(zip(FIELDS, "ABCDEFGHIJK"))
BORN = "1. 2. 2014"


def sha(name):
    return hashlib.sha256(name.encode("utf-8")).hexdigest()


def row(n, table="T", payment=False, blocked=None, doubtful=(), answers=(), covers=None, **cells):
    return dict(n=str(n), table=table, payment=payment, blocked=blocked, doubtful=dict(doubtful),
                answers=dict(answers), covers=covers or [str(n)], cells=cells)


def pay(n, name, paid="2026-09-15", amount="1 200", **more):
    return row(n, payment=True, name=name, paid=paid, amount=amount, **more)


def file(name, *rows):
    """A Checked as check.py hands it over: every data row is waiting."""
    def proofs(cells, one):
        return {FIELDS[k]: Proof(sha=sha(name), file_name=name, table=one["table"], at=f"{COLUMN[k]}{one['n']}", raw=v)
                for k, v in cells.items()}

    data = [DataRow(sha=sha(name), file_name=name, table=r["table"], group=r["table"], row=r["n"], covers=r["covers"],
                    payment=r["payment"], blocked=r["blocked"], cells=proofs(r["cells"], r),
                    doubtful=proofs(r["doubtful"], r), answers={FIELDS[k]: v for k, v in r["answers"].items()})
            for r in rows]
    classes = [RowClass(table=d.table, row=c, kind="waiting", reason="to be built") for d in data for c in d.covers]
    return Checked(sha=sha(name), file_name=name, classes=classes, rows=data, questions=[], problems=[])


def label(member):
    return f"{member.fields['first_name'].value} {member.fields['last_name'].value}"


def names(clean):
    return sorted(map(label, clean.members))


def member(clean, name):
    [found] = [m for m in clean.members if label(m) == name]
    return found


def kinds(clean, name):
    return {c.row: c.kind for c in clean.rows[sha(name)]}


def asked(clean, kind="person"):
    return [q for q in clean.questions if q.kind == kind]


def offered(question):
    return [o.id for o in question.choices[0].options]


def say(question, option, answers=()):
    value = {question.choices[0].id: option}
    answer = Answer(key=question.key, kind=question.kind, subject=question.subject, value=value)
    return {**dict(answers), question.key: answer}


def paid_for(clean):
    by_id = {m.id: label(m) for m in clean.members}
    return [by_id[p.fields["member"].value] for p in clean.payments]


def pid(name, born="2014-02-01"):
    return person_id(name, born)


# --- ids and dates

def test_person_id():
    assert re.fullmatch("[0-9a-f]{12}", pid("Jan Novák"))
    assert pid("Jan Novák") == pid("NOVAK jan") != pid("Jan Novák", "2014-01-02")


def test_dates():
    one = file("a.csv", row(1, name="Jan Novák", born="03/04/2014"), row(2, name="Eva Malá", born="25/06/2013"))
    clean = assemble([one], {})
    assert clean.questions == [] and member(clean, "Jan Novák").fields["birth_date"].value == "2014-04-03"

    two = file("a.csv", row(1, name="Jan Novák", born="03/04/2014"), row(2, name="Eva Malá", born="05/06/2013"))
    clean = assemble([two], {})
    [question] = clean.questions
    assert (question.kind, question.subject, question.rows) == ("date_order", f"{sha('a.csv')}|T|member.birth_date", 2)
    assert offered(question) == ["DMY", "MDY"] and len(question.choices[0].cells) == 2
    assert clean.members == [] and kinds(clean, "a.csv") == {"1": "waiting", "2": "waiting"}
    clean = assemble([two], say(question, "MDY"))
    born = member(clean, "Jan Novák").fields["birth_date"]
    assert born.value == "2014-03-04" and born.answers == [question.key]
    assert clean.questions[0].answer == {"order": "MDY"}

    mixed = file("a.csv", row(1, name="Jan Novák", born="13/01/2014"), row(2, name="Eva Malá", born="01/13/2014"),
                 row(3, name="Ota Bílý", born="03/04/2014"))
    clean = assemble([mixed], {})
    [question] = clean.questions
    assert question.subject == f"{sha('a.csv')}|T|D3" and [c.raw for c in question.choices[0].cells] == ["03/04/2014"]
    assert names(clean) == ["Eva Malá", "Jan Novák"] and kinds(clean, "a.csv")["3"] == "waiting"


def test_dates_outside_the_years_are_unreadable():
    clean = assemble([file("a.csv", row(1, name="Jan Novák", born="1. 2. 1900"))], {})
    assert clean.members == [] and kinds(clean, "a.csv") == {"1": "waiting"}
    assert [p.cells[0].raw for p in clean.problems] == ["1. 2. 1900"]


# --- people who look for their person

def office():
    return file("clenove.xlsx", row(1, name="Petr Dvořák", born="1. 5. 1985"),
                row(2, name="Ema Dvořáková", born="3. 4. 2014", guardian="Petr Dvořák"))


PETR, EMA = pid("Petr Dvořák", "1985-05-01"), pid("Ema Dvořáková", "2014-04-03")


def test_parent_pays():
    payments = file("platby.xlsx", pay(1, "Petr Dvořák", born="1. 5. 1985"))
    clean = assemble([office(), payments], {})
    [question] = asked(clean)
    assert offered(question) == [PETR, EMA, "nobody"] and "parent" in question.text
    assert clean.payments == [] and kinds(clean, "platby.xlsx") == {"1": "waiting"}
    answers = say(question, EMA)
    clean = assemble([office(), payments], answers)
    [payment] = clean.payments
    assert payment.fields["member"].value == EMA and payment.fields["member"].answers == [question.key]
    assert payment.fields["paid_on"].answers == [] and payment.fields["amount"].value == 120000
    assert kinds(clean, "platby.xlsx") == {"1": "used"}

    without = assemble([payments], answers)
    assert without.payments == [] and kinds(without, "platby.xlsx") == {"1": "waiting"}
    forms = file("prihlasky.pdf", row("p1", name="Ema Dvořáková", born="3. 4. 2014", guardian="Petr Dvořák"))
    changed = assemble([forms, payments], answers)
    assert changed.payments == [] and offered(asked(changed)[0]) == [EMA, "nobody"]
    assert assemble([office(), payments], answers).payments == [payment]


def test_one_candidate_left():
    first = file("a.csv", row(1, name="Petr Dvořák", born="1. 5. 1985"))
    second = file("b.csv", row(1, name="Ema Dvořáková", born="3. 4. 2014", guardian="Petr Dvořák"))
    payments = file("p.csv", pay(1, "Petr Dvořák"))
    [question] = asked(assemble([first, second, payments], {}))
    answers = say(question, PETR)
    assert paid_for(assemble([first, second, payments], answers)) == ["Petr Dvořák"]
    clean = assemble([first, payments], answers)  # code alone would take Petr now
    [again] = asked(clean)
    assert offered(again) == [PETR, "nobody"] and again.key != question.key and clean.payments == []
    assert paid_for(assemble([first, payments], say(again, PETR, answers))) == ["Petr Dvořák"]


def test_similar_guardian():
    clean = assemble([office(), file("p.csv", pay(1, "Petr Dvořk"))], {})
    [question] = asked(clean)
    assert offered(question) == [PETR, EMA, "nobody"] and clean.payments == []


def test_guardian_with_a_title_or_a_second_parent():
    for written in ("Ing. Petr Dvořák", "Petr Dvořák, Jana Dvořáková"):
        clubs = file("a.csv", row(1, name="Petr Dvořák", born="1. 5. 1985"),
                     row(2, name="Ema Dvořáková", born="3. 4. 2014", guardian=written))
        clean = assemble([clubs, file("p.csv", pay(1, "Petr Dvořák"))], {})
        assert offered(asked(clean)[0]) == [PETR, EMA, "nobody"] and clean.payments == []


def test_guardian_in_a_doubtful_column_still_counts():
    club = file("a.csv", row(1, name="Petr Dvořák", born="1. 5. 1985"),
                row(2, name="Ema Dvořáková", born="3. 4. 2014", doubtful={"guardian": "Petr Dvořák"}))
    clean = assemble([club, file("p.csv", pay(1, "Petr Dvořák"))], {})
    assert offered(asked(clean)[0]) == [PETR, EMA, "nobody"]


def test_waiting_child_of_a_guardian_holds_the_parent():
    club = file("a.csv", row(1, name="Petr Dvořák", born="1. 5. 1985"))
    child = file("b.csv", row(1, name="Ema Dvořáková", guardian="Petr Dvořák", team="Žáci"))
    clean = assemble([club, child, file("p.csv", pay(1, "Petr Dvořák"))], {})
    assert clean.payments == [] and clean.questions == []
    assert [c.reason for c in clean.rows[sha("p.csv")]] == ["somebody with this name is not settled yet"]


def test_blocked_row_holds_its_name_and_is_never_offered():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN))
    held = file("b.csv", row(1, blocked="a column is not decided yet", doubtful={"name": "Jan Novák"}))
    clean = assemble([club, held, file("p.csv", pay(1, "Jan Novák"))], {})
    assert clean.payments == [] and clean.questions == []
    assert kinds(clean, "p.csv") == {"1": "waiting"}
    assert clean.rows[sha("b.csv")][0].reason == "a column is not decided yet"


def test_a_blocked_row_holds_the_members_with_its_name():
    """The office list waits for a columns answer: what a form says alone about its people is not exported yet."""
    form = file("form.pdf", row("p1", name="Jan Novák", born="22. 1. 1995", phone="777 000 002"),
                row("p2", name="Eva Malá", born="3. 4. 2001"))
    held = {"name": "Jan Novak", "phone": "777 000 001"}
    for more in ({"doubtful": held, "born": BORN}, {**held, "born": BORN}):
        clean = assemble([file("office.xlsx", row(2, blocked="waits", **more)), form], {})
        assert names(clean) == ["Eva Malá"] and asked(clean) == []
        assert [(c.row, c.kind) for c in clean.rows[sha("form.pdf")]] == [("p1", "waiting"), ("p2", "used")]
    # a payment list says nothing about its people that could be against the form
    waiting = file("pay.xlsx", pay(2, "Jan Novák", blocked="waits"))
    assert names(assemble([waiting, form], {})) == ["Eva Malá", "Jan Novák"]


def test_a_column_in_question_that_says_something_else_keeps_the_field_blank():
    def told(*rows):
        clean = assemble([file("office.xlsx", row(2, name="Jan Novák", born=BORN, doubtful={"phone": "777 000 001"})),
                          *(file(f"{i}.pdf", row("p1", name="Jan Novák", born=BORN, phone=phone))
                            for i, phone in enumerate(rows))], {})
        assert clean.questions == []  # the columns question comes from check; a second one now would change after it
        return member(clean, "Jan Novák").fields.get("phone")

    assert told("777 000 002") is None and told("777 000 002", "777 000 003") is None
    assert told("+420 777 000 001").value == "+420777000001"


def test_homonym_behind_a_date():
    father = row(1, name="Jan Novák", born="12. 5. 1985")
    son = row(2, name="Jan Novák", born="03/04/2014")
    clubs = [file("a.csv", father), file("b.csv", father, son, row(3, name="Eva Malá", born="05/06/2013")),
             file("p.csv", pay(1, "Jan Novák"))]
    clean = assemble(clubs, {})
    [question] = clean.questions
    assert question.kind == "date_order" and clean.payments == [] and kinds(clean, "p.csv") == {"1": "waiting"}
    clean = assemble(clubs, say(question, "DMY"))
    [who] = asked(clean)
    assert offered(who) == [pid("Jan Novák", "1985-05-12"), pid("Jan Novák", "2014-04-03"), "nobody"]

    # the father only in the office list: after the date comes the question about the two birth dates
    clubs[1] = file("b.csv", son, row(3, name="Eva Malá", born="05/06/2013"))
    answers = say(question, "DMY")
    clean = assemble(clubs, answers)
    [pair] = asked(clean)
    assert pair.subject.startswith("pair|") and clean.payments == [] and kinds(clean, "p.csv") == {"1": "waiting"}
    clean = assemble(clubs, say(pair, "two", answers))
    assert [q.subject for q in asked(clean) if q.answer is None] == [f"{sha('p.csv')}|T|1"]


def test_birth_date_of_a_payment_narrows():
    club = file("a.csv", row(1, name="Jan Novák", born="12. 5. 1985"), row(2, name="Jan Novák", born=BORN))
    clean = assemble([club, file("p.csv", pay(1, "Jan Novák", born=BORN))], {})
    assert asked(clean) == [] and clean.payments[0].fields["member"].value == pid("Jan Novák")
    clean = assemble([club, file("p.csv", pay(1, "Jan Novák", born="9. 9. 2010"))], {})
    assert len(offered(asked(clean)[0])) == 3 and clean.payments == []
    one = file("a.csv", row(1, name="Jan Novák", born=BORN))
    clean = assemble([one, file("p.csv", pay(1, "Jan Novák", born="9. 9. 2010"))], {})
    assert offered(asked(clean)[0]) == [pid("Jan Novák"), "nobody"] and clean.payments == []


def test_a_name_that_starts_to_ask_holds_back_what_code_would_take_alone():
    father = row(1, name="Jan Novák", born="1. 2. 1980")
    both = file("a.csv", father, row(2, name="Jan Novák", born=BORN))
    section = file("c.csv", row(1, name="Jan Novák", team="A"))
    [who] = asked(assemble([both, section], {}))
    answers = say(who, pid("Jan Novák"))  # the son
    later = [file("a.csv", father), section, file("d.csv", row(1, name="Jan Novák", team="B")),
             file("p.csv", pay(1, "Jan Novák"))]
    clean = assemble(later, answers)
    assert clean.payments == [] and clean.enrolments == []
    assert kinds(clean, "p.csv") == kinds(clean, "d.csv") == {"1": "waiting"}
    [again] = asked(clean)  # only the row a person decided asks
    clean = assemble(later, say(again, pid("Jan Novák", "1980-02-01"), answers))
    assert len(clean.payments) == 1 and len(clean.enrolments) == 2

    # a payment's birth date narrows, but does not pass a row that still asks
    clean = assemble([both, section, file("p.csv", pay(1, "Jan Novák", born=BORN))], {})
    assert clean.payments == [] and kinds(clean, "p.csv") == {"1": "waiting"}


def test_similar_name_asked():
    club = file("a.csv", row(1, name="Jana Nováková", born=BORN))
    clean = assemble([club, file("p.csv", pay(1, "Jana Novkova"))], {})
    [question] = asked(clean)
    assert offered(question) == [pid("Jana Nováková"), "nobody"] and clean.payments == []


def test_junior_and_senior_are_never_told_apart_by_code_alone():
    both = file("office.xlsx", row(2, name="Jan Novák", born="1. 2. 1978"), row(3, name="Jan Novák ml.", born=BORN))
    for name in ("Jan Novák", "Novák Jan st."):
        [question] = asked(assemble([both, file("pay.xlsx", pay(2, name))], {}))
        assert len(offered(question)) == 3 and question.choices[0].options[-1].id == "nobody"
    assert question.rows == 1
    assert paid_for(assemble([both, file("pay.xlsx", pay(2, "Jan Novák ml."))], {})) == ["Jan Novák ml."]
    # the son's row waits for a date answer: the father is not taken for him
    late = file("section.csv", row(2, name="Jan Novák ml.", born="03/04/2014"))
    father = file("office.xlsx", row(2, name="Jan Novák", born="1. 2. 1978"))
    clean = assemble([father, late, file("pay.xlsx", pay(2, "Jan Novák"))], {})
    assert clean.payments == [] and asked(clean) == []


def test_two_rows_of_one_list_are_not_joined_by_name_alone():
    """The second Jan Novák of the list has a birth date nobody can read: he may be the father."""
    clean = assemble([file("office.xlsx", row(2, name="Jan Novák", born=BORN),
                           row(3, name="Jan Novák", born="12. 13. 1980", phone="777 000 001"))], {})
    [question] = asked(clean)
    assert "phone" not in member(clean, "Jan Novák").fields and len(offered(question)) == 2
    other = assemble([file("office.xlsx", row(2, name="Jan Novák", born=BORN)),
                      file("coach.xlsx", row(2, name="Jan Novák", phone="777 000 001"))], {})
    assert asked(other) == [] and member(other, "Jan Novák").fields["phone"].value == "+420777000001"


def test_no_name_or_nobody_waits():
    club = file("a.csv", row(1, born=BORN), row(2, name="Karel Čech", team="A"), row(3, name="Novák", born=BORN))
    clean = assemble([club], {})
    assert clean.members == [] and clean.enrolments == [] and clean.questions == []
    assert set(kinds(clean, "a.csv").values()) == {"waiting"}


def test_only_amount():
    clean = assemble([file("p.csv", row(1, payment=True, amount="500"))], {})
    assert clean.payments == [] and clean.members == [] and kinds(clean, "p.csv") == {"1": "waiting"}


def test_shared_phone_or_e_mail_joins_nobody():
    one = dict(born=BORN, phone="777 123 456", email="rodina@x.example")
    clean = assemble([file("a.csv", row(1, name="Jan Novák", **one)), file("b.csv", row(1, name="Eva Malá", **one))], {})
    assert len(clean.members) == 2 and clean.questions == []


# --- pairs

def test_same_name_two_dates():
    one = file("a.csv", row(1, name="Jan Novák", born=BORN), row(2, name="Jan Novák", born="2. 2. 2014"))
    clean = assemble([one], {})
    assert len(clean.members) == 2 and clean.questions == [] and len(clean.problems) == 1

    two = [file("a.csv", row(1, name="Jan Novák", born=BORN)), file("b.csv", row(1, name="Jan Novák", born="2. 2. 2014")),
           file("p.csv", pay(1, "Jan Novák"))]
    clean = assemble(two, {})
    [question] = clean.questions
    assert question.subject == "pair|" + "|".join(sorted([pid("Jan Novák"), pid("Jan Novák", "2014-02-02")]))
    assert offered(question)[-1] == "two" and question.rows == 2
    assert clean.members == [] and clean.payments == [] and kinds(clean, "p.csv") == {"1": "waiting"}


A, B, C = "Jana Nováková", "Jana Novkova", "Jana Novakovaa"


def similar_three():
    return [file("a.csv", row(1, name=A, born=BORN, team="X")), file("b.csv", row(1, name=B, born=BORN)),
            file("c.csv", row(1, name=C, born=BORN))]


def pair_answers(clean, choices, answers=()):
    answers = dict(answers)
    for (one, other), winner in choices.items():
        subject = "pair|" + "|".join(sorted([pid(one), pid(other)]))
        [question] = [q for q in clean.questions if q.subject == subject]
        answers = say(question, winner if winner == "two" else pid(winner), answers)
    return answers


def test_pair_groups():
    clubs = similar_three()
    first = assemble(clubs, {})
    assert len(asked(first)) == 3 and first.members == []

    answers = pair_answers(first, {(A, B): A, (A, C): A})
    clean = assemble(clubs, answers)
    [one] = clean.members
    assert label(one) == A and one.id == pid(A) and len(one.rows) == 3
    assert one.fields["last_name"].answers == sorted(answers) and len(one.fields["birth_date"].proofs) == 3
    assert len(one.fields["last_name"].proofs) == 1  # the other spellings are no source of this value
    assert len(asked(clean)) == 2 and all(set(kinds(clean, f).values()) == {"used"} for f in ("a.csv", "c.csv"))

    clean = assemble(clubs, pair_answers(first, {(A, B): A, (B, C): C, (A, C): "two"}))
    assert clean.members == [] and clean.enrolments == [] and len(clean.problems) == 1
    assert all(kinds(clean, f) == {"1": "waiting"} for f in ("a.csv", "b.csv", "c.csv"))

    clean = assemble(clubs, pair_answers(first, {(A, B): A, (B, C): C, (A, C): A}))
    assert names(clean) == [A]
    clean = assemble(clubs, pair_answers(first, {(A, B): A, (B, C): B, (A, C): C}))  # a circle
    assert clean.members == [] and len(clean.problems) == 1


def test_one_open_pair_holds_the_group():
    first = assemble(similar_three(), {})
    clean = assemble(similar_three(), pair_answers(first, {(A, B): A}))
    assert clean.members == [] and clean.problems == []


def test_two_answers_two_people():
    clubs = similar_three()[:2]
    [question] = asked(assemble(clubs, {}))
    clean = assemble(clubs, say(question, "two"))
    assert names(clean) == sorted([A, B])
    assert member(clean, A).fields["first_name"].answers == [question.key]


def test_joined_people_who_stand_in_one_file_wait():
    clubs = [file("a.csv", row(1, name=A, born=BORN), row(2, name=C, born=BORN)), file("b.csv", row(1, name=B, born=BORN))]
    first = assemble(clubs, {})
    clean = assemble(clubs, pair_answers(first, {(A, B): A, (B, C): B}))
    assert clean.members == [] and len(clean.problems) == 1


def test_one_side_of_a_pair_is_gone():
    clubs = similar_three()[:2]
    [question] = asked(assemble(clubs, {}))
    answers = say(question, pid(B))
    assert names(assemble(clubs, answers)) == [B]
    clean = assemble(clubs[:1], answers)
    [again] = asked(clean)
    assert again.subject == question.subject and offered(again) == [pid(A), "nobody"]
    assert clean.members == [] and kinds(clean, "a.csv") == {"1": "waiting"}
    assert names(assemble(clubs[:1], say(again, pid(A), answers))) == [A]
    left_out = assemble(clubs[:1], say(again, "nobody", answers))
    assert left_out.members == [] and left_out.enrolments == [] and kinds(left_out, "a.csv") == {"1": "skipped"}
    assert names(assemble(clubs, say(again, "nobody", answers))) == [B]  # the old answer is back


def test_an_open_side_of_a_pair_outweighs_nobody_on_the_other():
    clubs = similar_three()
    answers = pair_answers(assemble(clubs, {}), {(A, B): A, (A, C): A})
    one, two = asked(assemble(clubs[:1], answers))
    answers = say(one, "nobody", answers)
    clean = assemble(clubs[:1], answers)
    assert kinds(clean, "a.csv") == {"1": "waiting"} and two.key in [q.key for q in asked(clean)]
    assert kinds(assemble(clubs[:1], say(two, pid(A), answers)), "a.csv") == {"1": "skipped"}


def test_an_answer_about_a_gone_side_marks_every_row_of_the_group():
    clubs = similar_three()
    clubs[1] = file("b.csv", row(1, name=B, born=BORN, email="b@x.example"))
    answers = pair_answers(assemble(clubs, {}), {(A, B): A, (A, C): A})
    [again] = [q for q in asked(assemble(clubs[:2], answers)) if q.answer is None]
    assert again.rows == 2  # both rows wait for it
    [found] = assemble(clubs[:2], say(again, pid(A), answers)).members
    assert again.key in found.fields["email"].answers


def test_a_row_a_person_decided_that_now_has_a_birth_date():
    club = file("a.csv", row(1, name=A, born=BORN))
    before = file("b.csv", row(1, name=B))
    [question] = asked(assemble([club, before], {}))
    answers = say(question, "nobody")
    after = file("b.csv", row(1, name=B, born="2. 2. 2014"))
    clean = assemble([club, after], answers)
    [again] = asked(clean)
    assert again.subject == question.subject and offered(again) == [pid(B, "2014-02-02"), "nobody"]
    assert names(clean) == [A]


def test_nobody():
    club = file("a.csv", row(1, name=A, born=BORN))
    section = file("b.csv", row(1, name=B, team="Stolní tenis"))
    payments = file("p.csv", pay(1, B))
    clean = assemble([club, section, payments], {})
    by_file = {q.subject.split("|")[0]: q for q in asked(clean)}
    answers = say(by_file[sha("b.csv")], "nobody", say(by_file[sha("p.csv")], "nobody"))
    clean = assemble([club, section, payments], answers)
    assert kinds(clean, "b.csv") == {"1": "skipped"} and kinds(clean, "p.csv") == {"1": "skipped"}
    assert clean.payments == [] and clean.enrolments == [] and names(clean) == [A]


# --- values

def test_agreeing_cells():
    spellings = ["Jan Novak", "Jan Novák", "Jan Novak"]
    clubs = [file(f"{n}.csv", row(1, name=s, born=BORN, email="Jan@X.example")) for n, s in enumerate(spellings)]
    [one] = assemble(clubs, {}).members
    assert label(one) == "Jan Novák" and len(one.fields["last_name"].proofs) == 3
    assert one.fields["email"].value == "jan@x.example" and len(one.fields["email"].proofs) == 3
    assert one.rows == sorted(f"{sha(f'{n}.csv')}|T|1" for n in range(3))


def test_conflict():
    clubs = [file("a.csv", row(1, name="Jan Novák", born=BORN, phone="777 123 456")),
             file("b.csv", row(1, name="Jan Novák", born=BORN, phone="608 111 222"))]
    clean = assemble(clubs, {})
    [question] = clean.questions
    assert (question.kind, question.subject) == ("conflict", f"{pid('Jan Novák')}|phone")
    assert offered(question) == ["+420608111222", "+420777123456"] and len(question.choices[0].cells) == 2
    assert "phone" not in clean.members[0].fields and kinds(clean, "a.csv") == {"1": "used"}
    phone = assemble(clubs, say(question, "+420777123456")).members[0].fields["phone"]
    assert phone.value == "+420777123456" and phone.answers == [question.key]
    assert [p.raw for p in phone.proofs] == ["777 123 456"]


def test_first_and_last_name_swapped_between_sources():
    clubs = [file("a.csv", row(1, first="Jan", last="Novák", born=BORN)),
             file("b.csv", row(1, first="Novák", last="Jan", born=BORN))]
    clean = assemble(clubs, {})
    [question] = clean.questions
    assert question.subject == f"{pid('Jan Novák')}|name" and clean.members == []
    assert set(offered(question)) == {"Jan|Novák", "Novák|Jan"} and question.rows == 2
    [one] = assemble(clubs, say(question, "Jan|Novák")).members
    assert (one.fields["first_name"].value, one.fields["last_name"].value) == ("Jan", "Novák")
    assert len(one.fields["first_name"].proofs) == 1 and one.fields["first_name"].answers == [question.key]


def test_two_splits_of_one_full_name_are_asked():
    split = row(1, first="Jana", last="Nováková Svobodová", born=BORN)
    whole = row(1, name="Jana Nováková Svobodová", born=BORN)
    for one, other in (("a.csv", "b.csv"), ("b.csv", "a.csv")):
        clubs = [file(one, split), file(other, whole)]
        clean = assemble(clubs, {})
        [question] = clean.questions
        assert question.kind == "conflict" and clean.members == []
        assert offered(question) == ["Jana Nováková|Svobodová", "Jana|Nováková Svobodová"]
        [found] = assemble(clubs, say(question, "Jana|Nováková Svobodová")).members
        assert (found.fields["first_name"].value, found.fields["last_name"].value) == ("Jana", "Nováková Svobodová")


def test_the_date_answer_that_chose_whose_payment_it_is():
    club = file("a.csv", row(1, name="Jan Novák", born="3. 4. 2014", team="A"),
                row(2, name="Jan Novák", born="4. 3. 2014"))
    payments = file("p.csv", pay(1, "Jan Novák", born="03/04/2014", team="B", answers={"born": ["cols1"]}))
    [question] = assemble([club, payments], {}).questions
    clean = assemble([club, payments], say(question, "MDY"))
    expected = sorted([question.key, "cols1"])
    assert clean.payments[0].fields["member"].answers == expected
    teams = {e.fields["team"].value: e.fields["member"].answers for e in clean.enrolments}
    assert teams == {"A": [], "B": expected}


def test_answers_in_values():
    marked = file("a.csv", row(1, name="Jan Novák", born=BORN, phone="777 123 456",
                               answers={"name": ["rows1"], "born": ["rows1"], "phone": ["cols1", "rows1"]}))
    [one] = assemble([marked], {}).members
    assert one.fields["first_name"].answers == ["rows1"] and one.fields["phone"].answers == ["cols1", "rows1"]

    dated = file("a.csv", row(1, name="Jan Novák", born="03/04/2014", email="a@x.example"))
    payments = file("p.csv", pay(1, "Jan Novak", paid="03/04/2026"), pay(2, "Jan Novk"))
    other = file("b.csv", row(1, name="Jan Novák", born="03/04/2014", email="b@x.example"))
    clubs, answers = [dated, other, payments], {}
    for wanted, option in (("date_order", "DMY"), ("person", None), ("conflict", "a@x.example")):
        for question in assemble(clubs, answers).questions:
            if question.kind == wanted and question.answer is None:
                answers = say(question, option or offered(question)[0], answers)
    clean = assemble(clubs, answers)
    keys = {(q.kind, q.subject.rpartition("|")[2]): q.key for q in clean.questions}
    [one] = clean.members
    assert one.fields["first_name"].answers == []
    assert one.fields["email"].answers == [keys["conflict", "email"]]
    assert len(one.fields["birth_date"].answers) == 2  # one column in each file
    exact, typo = clean.payments
    assert exact.fields["paid_on"].answers == [keys["date_order", "payment.paid_on"]]
    assert exact.fields["member"].answers == []
    assert typo.fields["member"].answers == [keys["person", "2"]] and typo.fields["amount"].answers == []


def test_unreadable_cells():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN, phone="7.77E+08"))
    clean = assemble([club, file("p.csv", pay(1, "Jan Novák", amount="-500"))], {})
    assert "phone" not in clean.members[0].fields and kinds(clean, "a.csv") == {"1": "used"}
    assert clean.payments == [] and clean.rows[sha("p.csv")][0].reason == "the amount cannot be read: -500"
    assert sorted(p.cells[0].raw for p in clean.problems) == ["-500", "7.77E+08"]


def test_payment_needs_date_and_amount():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN))
    clean = assemble([club, file("p.csv", row(1, payment=True, name="Jan Novák", amount="5"),
                                 row(2, payment=True, name="Jan Novák", paid="2026-09-01"),
                                 pay(3, "Jan Novák", paid="1. 2. 2014"))], {})
    assert clean.payments == [] and [c.reason for c in clean.rows[sha("p.csv")]] == [
        "no payment date", "no amount", "the payment date cannot be read: 1. 2. 2014"]


def test_same_payment_in_two_files():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN))
    clean = assemble([club, file("p.csv", pay(1, "Jan Novák")), file("q.csv", pay(1, "NOVÁK Jan"))], {})
    assert len(clean.payments) == 2 and len(clean.problems) == 1 and len(clean.problems[0].cells) == 6
    clean = assemble([club, file("p.csv", pay(1, "Jan Novák"), pay(2, "Jan Novák"))], {})
    assert len(clean.payments) == 2 and clean.problems == []


def test_doubtful_team_or_payment_cell_keeps_the_row_waiting():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN, doubtful={"team": "A"}))
    payments = file("p.csv", row(1, payment=True, name="Jan Novák", paid="2026-09-01", doubtful={"amount": "5"}),
                    pay(2, "Jan Novák", doubtful={"team": "A"}))
    clean = assemble([club, payments], {})
    assert names(clean) == ["Jan Novák"] and clean.enrolments == [] and len(clean.payments) == 1
    assert kinds(clean, "a.csv") == {"1": "waiting"} and kinds(clean, "p.csv") == {"1": "waiting", "2": "waiting"}


def test_teams():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN, team="Žáci"))
    coach = file("t.xlsx", row(2, table="Dorost", name="NOVÁK Jan", team="Dorost"),
                 row(3, table="Žáci", name="NOVÁK Jan", team="žáci"))  # two rows of one list would be asked
    clean = assemble([club, coach], {})
    teams = {e.fields["team"].value: e for e in clean.enrolments}
    assert sorted(teams) == ["Dorost", "Žáci"] and len(teams["Žáci"].fields["team"].proofs) == 2
    assert teams["Dorost"].fields["member"].value == pid("Jan Novák")
    assert [p.raw for p in teams["Dorost"].fields["member"].proofs] == ["NOVÁK Jan"]


def test_form_lines():
    one = file("f.pdf", row("p3", table="page 3", covers=["p3:L2", "p3:L4"], name="Jan Novák", born=BORN))
    one.classes.insert(0, RowClass(table="page 3", row="p3:L1", kind="note", reason=""))
    clean = assemble([one], {})
    assert kinds(clean, "f.pdf") == {"p3:L1": "note", "p3:L2": "used", "p3:L4": "used"}
    assert clean.members[0].rows == [f"{sha('f.pdf')}|page 3|p3"]


def test_questions_and_problems_of_check_are_kept_and_sorted():
    choice = Choice(id="9", label="Row 9", options=[Option(id="data", label="Data")], cells=[])
    one = file("a.csv", row(1, name="Jan Novák", born="03/04/2014"))
    one.questions.append(make_question("rows", "s|T", "Is this data?", [choice], 7, {}))
    clean = assemble([one], {})
    assert [q.kind for q in clean.questions] == ["rows", "date_order"]


def test_build_without_files():
    assert build([], {}).members == []


def test_check_answer():
    options = [Option(id=i, label=i) for i in ("nothing", "member.phone")]
    choices = [Choice(id=i, label=i, options=options, cells=[]) for i in ("1", "2")]
    question = make_question("columns", "s|T", "What is in these columns?", choices, 1, {})
    message = check_answer(question, {"1": "member.phone", "2": "member.phone"})
    assert message and "phone" in message and "member." not in message
    assert check_answer(question, {"1": "nothing", "2": "nothing"}) is None
    assert check_answer(question, {"1": "member.phone", "2": "nothing"}) is None
    assert check_answer(question, {"1": "nothing"}) == "Pick an option for every line, then save."
    for wrong in ({}, {"3": "nothing"}, {"1": "member.email"}):
        assert check_answer(question, wrong)


# --- two properties, on random small inputs

WRITTEN = ["Jan Novák", "Jan Novak", "NOVÁK Jan", "Novák Jan", "Jana Nováková", "Jana Novkova", "Petr Dvořák",
           "Petr Dvořk", "Ema Dvořáková", "Dvořák"]


def random_files(rng):
    files = []
    for f in range(rng.randint(1, 4)):
        rows = []
        for n in range(1, rng.randint(1, 7)):
            cells, doubtful, payment = {}, {}, rng.random() < 0.3
            if rng.random() < 0.9:
                cells["name"] = rng.choice(WRITTEN)
            if rng.random() < 0.6:
                cells["born"] = rng.choice([BORN, BORN, "2. 2. 2014", "03/04/2014", "25/06/2013", "05/06/2013", "x"])
            if payment:
                if rng.random() < 0.8:
                    cells["paid"] = rng.choice(["2026-09-15", "03/04/2026"])
                if rng.random() < 0.8:
                    cells["amount"] = rng.choice(["500", "-5"])
            else:
                for key, values in (("phone", ["777 123 456", "608 111 222"]), ("team", ["A", "B"]),
                                    ("guardian", ["Petr Dvořák", "Jan Novak"])):
                    if rng.random() < 0.3:
                        cells[key] = rng.choice(values)
            if rng.random() < 0.05:
                doubtful["team"] = "C"
            blocked = "a question is open" if rng.random() < 0.06 else None
            covers = [f"{n}:a", f"{n}:b"] if rng.random() < 0.1 else None
            rows.append(row(n, payment=payment, blocked=blocked, doubtful=doubtful, covers=covers, **cells))
        files.append(file(f"{f}.csv", *rows))
    return files


def shuffled(rng, items):
    return rng.sample(list(items), len(items))


def test_random_inputs():
    rng = random.Random(1)
    for _ in range(600):
        files, answers = random_files(rng), {}
        for _ in range(3):
            for question in assemble(files, answers).questions:
                if question.answer is None and rng.random() < 0.8:
                    answers = say(question, rng.choice(offered(question)), answers)
        if rng.random() < 0.4 and len(files) > 1:
            files = shuffled(rng, files)[1:]  # a file is undone, the answers stay
        clean = assemble(files, answers)

        assert sorted(clean.rows) == sorted(one.sha for one in files)
        for one in files:
            given = [(c.table, c.row) for c in one.classes]
            assert [(c.table, c.row) for c in clean.rows[one.sha]] == given
            assert all(c.kind in ("used", "waiting", "skipped") for c in clean.rows[one.sha])
            assert all(c.reason != "to be built" and bool(c.reason) == (c.kind != "used") for c in clean.rows[one.sha])
        ids = {m.id for m in clean.members}
        assert len(ids) == len(clean.members) and len({q.key for q in clean.questions}) == len(clean.questions)
        assert all({"first_name", "last_name", "birth_date"} <= m.fields.keys() for m in clean.members)
        assert all(r.fields["member"].value in ids for r in clean.payments + clean.enrolments)
        records = clean.members + clean.enrolments + clean.payments
        assert all(value.proofs for r in records for value in r.fields.values())

        mixed = shuffled(rng, [one.model_copy(update={"rows": shuffled(rng, one.rows)}) for one in files])
        assert assemble(mixed, dict(shuffled(rng, answers.items()))) == clean


def test_a_suffix_after_the_payers_name_never_hides_that_they_are_a_parent():
    # random spellings of one father, in his own row, his child's guardian cell and the payment
    pick = random.Random(4)
    suffixes = ["", " st.", " ml.", " jr.", " sr.", ", Ph.D.", " PhD", " Ph.D", " st., Ph.D.", " starší", ", MBA", " CSc."]
    for _ in range(60):
        own, held, paying = (pick.choice(["", "Ing. "]) + "Petr Dvořák" + pick.choice(suffixes) for _ in range(3))
        club = file("a.csv", row(1, name=own, born="1. 5. 1985"),
                    row(2, name="Ema Dvořáková", born="3. 4. 2014", guardian=held))
        clean = assemble([club, file("p.csv", pay(1, paying))], {})
        assert clean.payments == [], (own, held, paying)
        [question] = asked(clean)
        assert any("Dvořáková" in option.label for option in question.choices[0].options), (own, held, paying)


def test_two_undated_rows_of_one_list_are_never_both_taken():
    # random lists of one or two undated rows each: a member's row is taken alone only if its list has no second one
    pick = random.Random(6)
    spellings = ["Jan Novák", "Novák Jan", "Jan Novak", "Jan Novák st."]
    for _ in range(60):
        lists = [(f"{kind}{i}", pick.randint(1, 2), kind) for i, kind in enumerate(pick.choices(["T", "p"], k=3))]
        rows = [row(f"{n}", table=table, team=f"Tým {table} {n}",
                    name=pick.choice(spellings[:3]) if kind == "T" else "Jan Novák")
                for table, count, kind in lists for n in range(count)]
        random.Random(_).shuffle(rows)
        clean = assemble([file("a.csv", row(9, name="Jan Novák", born=BORN)), file("b.csv", *rows)], {})
        teams = {e.fields["team"].value for e in clean.enrolments}
        twice = any(count == 2 for _, count, _ in lists)  # then the name waits everywhere until somebody answers
        assert teams == (set() if twice else {r["cells"]["team"] for r in rows}), (lists, teams)


def test_two_undated_rows_ask_and_follow_the_answers():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN))
    coach = file("b.csv", row(1, name="Jan Novák", team="Žáci"), row(2, name="Jan Novák", team="Dospělí"))
    clean = assemble([club, coach], {})
    first, second = asked(clean)
    assert clean.enrolments == [] and offered(first) == offered(second) == [pid("Jan Novák"), "nobody"]
    assert "same name" in first.text
    clean = assemble([club, coach], say(first, pid("Jan Novák")))
    assert [e.fields["team"].value for e in clean.enrolments] == ["Žáci"] and kinds(clean, "b.csv")["2"] == "waiting"
    clean = assemble([club, coach], say(second, "nobody", say(first, pid("Jan Novák"))))
    assert [e.fields["team"].value for e in clean.enrolments] == ["Žáci"] and kinds(clean, "b.csv")["2"] == "skipped"


def test_two_undated_forms_of_one_pdf_are_a_list_too():
    club = file("a.csv", row(1, name="Jan Novák", born=BORN))
    forms = file("f.pdf", row("p1", table="page 1", name="Jan Novák", team="Žáci"),
                 row("p2", table="page 2", name="Jan Novák", team="Dospělí"))
    for data in forms.rows:  # a form line's address, and one group for all pages
        data.group = "page 1"
        for proof in data.cells.values():
            proof.at = f"{data.row}:L1"
    clean = assemble([club, forms], {})
    assert len(asked(clean)) == 2 and clean.enrolments == []


def test_one_sheets_dates_never_decide_another_sheets():
    # random sheets, each written in its own order; the rule: a sheet's own dates fit one order, or it is asked
    pick = random.Random(5)
    for _ in range(60):
        rows, expected, unsure = [], {}, set()
        for sheet, last in (("A", "Malá"), ("B", "Černá"), ("C", "Bílá")):
            month_first = pick.random() < 0.5
            days = [(pick.randint(1, 28), pick.randint(1, 12)) for _ in range(pick.randint(1, 3))]
            fits = [first for first in (False, True) if all((d if first == month_first else m) <= 12 for d, m in days)]
            unclear = any(d <= 12 and d != m for d, m in days)
            for i, (d, m) in enumerate(days):
                name = f"{'Eva Iva Ota'.split()[i]} {last}"
                written = f"{m:02d}/{d:02d}/2014" if month_first else f"{d:02d}/{m:02d}/2014"
                rows.append(row(len(rows), table=sheet, name=name, born=written))
                if len(fits) == 1 or d > 12 or d == m:
                    expected[name] = f"2014-{m:02d}-{d:02d}"
            if unclear and len(fits) == 2:
                unsure.add(sheet)
        club = file("a.xlsx", *rows)
        for data in club.rows:
            data.group = "A"  # the sheets have the same headers
        clean = assemble([club], {})
        assert {label(m): m.fields["birth_date"].value for m in clean.members} == expected, rows
        assert {q.subject.split("|")[1] for q in asked(clean, "date_order")} == unsure, rows


def test_two_sheets_two_date_orders():
    clubs = file("a.xlsx", row(1, table="Czech", name="Jan Novák", born="25/06/2013"),
                 row(2, table="American", name="Eva Malá", born="03/04/2014"))
    for data in clubs.rows:
        data.group = "Czech"  # the two sheets have the same headers
    clean = assemble([clubs], {})
    [question] = asked(clean, "date_order")
    assert names(clean) == ["Jan Novák"] and "American" in question.text


def test_only_a_question_about_a_payment_suggests_nobody():
    two = file("a.csv", row(1, name="Jan Novák", born=BORN), row(2, name="Jan Novák", born="3. 4. 1985"))
    coach = file("b.csv", row(1, name="Jan Novák", team="Žáci"))
    for one, expected in ((coach, True), (file("p.csv", pay(1, "Jan Novák")), False)):
        asked_about = [q for q in asked(assemble([two, one], {})) if not q.subject.startswith("pair|")]
        assert [q.suggest for q in asked_about] == [expected]


def test_a_misspelled_guardian_still_stops_the_payment():
    clean = assemble([file("office.xlsx", row(2, name="Petr Dvořák", born="1. 5. 1985"),
                           row(3, name="Ema Dvořáková", born="3. 4. 2014", guardian="Petr Dvořk")),
                      file("platby.xlsx", pay(2, "Petr Dvořák"))], {})
    [question] = asked(clean)
    assert paid_for(clean) == [] and "parent" in question.text
    assert offered(question) == [pid("Petr Dvořák", "1985-05-01"), pid("Ema Dvořáková", "2014-04-03"), "nobody"]


FIRST = ["Jan", "Jana", "Petr", "Petra", "Michal", "Michaela", "Ema", "Karel"]
LAST = ["Novák", "Nováková", "Nováček", "Dvořák", "Dvořáková", "Svoboda", "Svobodová", "Horák"]


def guardian_cell(rng, first, last):
    """The ways a list may write one parent."""
    cut = rng.randrange(1, len(last) - 1)
    return rng.choice([f"{first} {last}", f"{last} {first}", f"{first} {last[:cut]}{last[cut + 1:]}",
                       f"{first[0]}. {last}", f"Ing. {first} {last}", f"{first} {last}, Eva Malá",
                       f"Eva Malá a {first} {last}"])


def test_a_parent_written_on_the_payment_list_counts_for_every_row_of_it():
    office = file("office.xlsx", row(2, name="Petr Dvořák", born="1. 5. 1985"),
                  row(3, name="Ema Dvořáková", born="3. 4. 2014"))
    paid = file("platby.xlsx", pay(2, "Petr Dvořák"), pay(3, "Ema Dvořáková", guardian="Petr Dvořák"))
    clean = assemble([office, paid], {})
    assert paid_for(clean) == ["Ema Dvořáková"] and [q.rows for q in asked(clean)] == [1]


def test_a_payer_with_two_surnames_may_be_the_parent_written_with_one():
    clean = assemble([file("office.xlsx", row(2, name="Jana Nováková Svobodová", born="1. 5. 1985"),
                           row(3, name="Ema Horáková", born="3. 4. 2014", guardian="Eva Malá a Jana Nováková")),
                      file("platby.xlsx", pay(2, "Jana Nováková Svobodová"))], {})
    assert paid_for(clean) == [] and len(asked(clean)) == 1


def test_the_child_of_two_parents_is_offered_to_a_misspelled_payer():
    clean = assemble([file("office.xlsx", row(3, name="Ema Horáková", born="3. 4. 2014",
                                              guardian="Eva Malá a Petr Dvořk")),
                      file("platby.xlsx", pay(2, "Petr Dvořák"))], {})
    [question] = asked(clean)
    assert offered(question) == [pid("Ema Horáková", "2014-04-03"), "nobody"]


def test_a_payment_is_given_alone_only_when_no_other_member_could_be_meant():
    def alike(a, b):
        return fuzz.token_sort_ratio(fold(" ".join(a)), fold(" ".join(b))) >= 85

    rng, alone = random.Random(1), 0
    pool = [(first, last) for first in FIRST for last in LAST] + [("Jan Pavel", "Novák"), ("Jana", "Nováková Svobodová")] * 9
    for club in range(1500):
        people = list(dict.fromkeys(rng.sample(pool, rng.randint(2, 6))))
        parents = {child: rng.choice(people + [("Olga", "Krátká")]) for child in people if rng.random() < 0.5}
        parents = {child: parent for child, parent in parents.items() if parent != child}
        office, coach, team, paid = [], [], [], []
        for n, person in enumerate(people):
            # the parent stands in the office list, in a section list without births, or on the payment list
            here, more = rng.choice(["office", "team", "payment"]), {}
            if person in parents:  # who has two surnames may be written with the first one alone
                more = {"guardian": guardian_cell(rng, parents[person][0], parents[person][1].split()[0])}
            office.append(row(n, name=" ".join(person), born=f"{n + 1}. 1. 2014", **(more if here == "office" else {})))
            if rng.random() < 0.15:  # a second date of birth: this member waits for an answer
                coach.append(row(n, name=" ".join(person), born=f"{n + 1}. 2. 2014"))
            if more and here == "team":
                team.append(row(n, name=" ".join(person), team="A", **more))
            paid.append(pay(n, " ".join(person), **(more if here == "payment" else {})))
        rng.shuffle(paid)
        paid = [{**one, "n": str(k), "covers": [str(k)]} for k, one in enumerate(paid)]
        clean = assemble([file("office.xlsx", *office), file("coach.xlsx", *coach), file("team.xlsx", *team),
                          file("platby.xlsx", *paid)], {})
        for payment in clean.payments:
            payer = tuple(payment.fields["member"].proofs[0].raw.rsplit(" ", 1))
            payer = next(person for person in people if " ".join(person) == " ".join(payer))
            others = [person for person in people if person != payer
                      and (alike(payer, person) or person in parents and alike(payer, parents[person]))]
            assert not others, f"club {club}: paid {payer} alone, also possible: {others}"
            alone += 1
    assert alone > 200  # the rule does not simply ask about everything


def test_a_parent_on_the_payment_row_of_a_child_who_still_waits():
    office = file("office.xlsx", row(1, name="Jana Svobodová", born="2. 1. 2014"),
                  row(2, name="Jana Nováček", born="3. 1. 2014"))
    coach = file("coach.xlsx", row(1, name="Jana Svobodová", born="2. 2. 2014"))  # two dates of birth: she waits
    paid = file("platby.xlsx", pay(1, "Jana Nováček", guardian="Eva Malá a Jana Svobodová"),
                pay(2, "Jana Svobodová", guardian="J. Nováček"))
    assert paid_for(assemble([office, coach, paid], {})) == []


def test_given_name_and_surname_the_other_way_round_are_asked():
    office = file("office.xlsx", row(2, first="Martin", last="Jakub", born="1. 2. 1980"))

    def paid(**name):
        return assemble([office, file("platby.xlsx", row(2, payment=True, paid="2026-09-15", amount="800", **name))], {})

    # the file shows which word is which, and it is not what the member list says
    for swapped in (dict(first="Jakub", last="Martin"), dict(name="Martin, Jakub"), dict(name="MARTIN Jakub")):
        clean = paid(**swapped)
        assert paid_for(clean) == [] and len(asked(clean)) == 1, swapped
        assert offered(asked(clean)[0]) == [pid("Martin Jakub", "1980-02-01"), "nobody"]
    # the same order, or one cell that does not show its order (a name is the same in both, SPEC "Matching people")
    for same in (dict(first="Martin", last="Jakub"), dict(name="Jakub, Martin"), dict(name="Martin Jakub"),
                 dict(name="Jakub Martin")):
        assert paid_for(paid(**same)) == ["Martin Jakub"], same


def test_a_section_row_with_the_names_the_other_way_round_is_asked():
    office = file("office.xlsx", row(2, first="Martin", last="Jakub", born="1. 2. 1980"))
    clean = assemble([office, file("coach.xlsx", row(2, first="Jakub", last="Martin", team="A"))], {})
    assert len(asked(clean)) == 1 and clean.enrolments == []
