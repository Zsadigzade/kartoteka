import pytest

from kartoteka.fields import (HEADERS, fitting, is_name, known_field, label_scores, looks_like_data, name_score,
                              names_parent, parse, proves, read_date, split_name)


@pytest.mark.parametrize("field, text, order, result", [
    ("member.birth_date", "3. 4. 2014", "MDY", "2014-04-03"),
    ("member.birth_date", "03/04/2014", "MDY", "2014-03-04"),
    ("member.birth_date", "2014-04-03", "DMY", "2014-04-03"),
    ("member.birth_date", "2014-04-03", "MDY", "2014-04-03"),
    ("member.birth_date", "31/04/2014", "DMY", None),
    ("member.birth_date", "3.4.14", "DMY", None),
    ("member.email", "Jan@X.example", "DMY", "jan@x.example"),
    ("payment.amount", "1 200,00", "DMY", 120000),
    ("payment.amount", "1200", "DMY", 120000),
    ("payment.amount", "1200.0", "DMY", 120000),
    ("payment.amount", "1 200 Kč", "DMY", 120000),
    ("payment.amount", "1200.5", "DMY", 120050),
    ("payment.amount", "1.200", "DMY", None),
    ("payment.amount", "-500", "DMY", None),
    ("payment.amount", "20 EUR", "DMY", None),
    ("payment.amount", "1 200,- Kč", "DMY", 120000),
    ("payment.amount", "1200 Kc", "DMY", 120000),
    ("member.first_name", "Ing. Petr", "DMY", "Petr"),
    ("member.guardian_name", "Dvořák, Petr", "DMY", "Petr Dvořák"),
    ("member.guardian_name", "Petr Dvořák, Eva", "DMY", None),  # two parents, not a name written the other way round
    ("member.guardian_name", "Petr Dvořák, Eva Dvořáková", "DMY", None),
    ("member.phone", "777 123 456", "DMY", "+420777123456"),
    ("member.phone", "00420777123456", "DMY", "+420777123456"),
    ("member.phone", "7.77E+08", "DMY", None),
    ("member.last_name", "NOVÁK", "DMY", "Novák"),
    ("member.last_name", "Celkem 48", "DMY", None),
])
def test_parse(field, text, order, result):
    assert parse(field, text, order) == result


def test_fitting():
    texts = ["03/04/2014", "05/06/2013"]
    assert fitting(texts, "member.birth_date") == {"DMY", "MDY"}
    assert fitting(texts + ["25/06/2013"], "member.birth_date") == {"DMY"}
    assert fitting(texts + ["25/06/2013", "06/25/2013"], "member.birth_date") == set()
    assert fitting(["3. 4. 2014", "06/25/2013"], "member.birth_date") == {"MDY"}


def test_split_name():
    for field in ("member.full_name", "member.full_name_reversed"):
        assert split_name("NOVÁK Jan", field) == ("Jan", "Novák")
        assert split_name("Nováková, Jana", field) == ("Jana", "Nováková")
    assert split_name("Novák Jan", "member.full_name_reversed") == ("Jan", "Novák")
    assert split_name("Novák Jan", "member.full_name") == ("Novák", "Jan")


@pytest.mark.parametrize("text, field, name", [
    ("Ing. Petr Dvořák", "member.full_name", ("Petr", "Dvořák")),
    ("Jan Novák, Ph.D.", "member.full_name", ("Jan", "Novák")),
    ("Dvořák Petr, Ing.", "member.full_name_reversed", ("Petr", "Dvořák")),
    ("Jan Novák ml.", "member.full_name", ("Jan", "Novák ml.")),
    ("Novák Jan st.", "member.full_name_reversed", ("Jan", "Novák st.")),
    ("Novák ml., Jan", "member.full_name", ("Jan", "Novák ml.")),
    ("NOVÁKOVÁ SVOBODOVÁ Jana", "member.full_name", ("Jana", "Nováková Svobodová")),
    ("Jana NOVÁKOVÁ SVOBODOVÁ", "member.full_name_reversed", ("Jana", "Nováková Svobodová")),
    ("Novák ml.", "member.full_name", None),
    ("Ing. Dvořák", "member.full_name", None),
])
def test_titles_and_several_last_names(text, field, name):
    assert split_name(text, field) == name


@pytest.mark.parametrize("parts, field", [
    (["Datum narození"], "member.birth_date"),
    (["Kontakt", "E-mail"], "member.email"),
    (["Zákonný zástupce", "Telefon"], "member.guardian_phone"),
    (["E-mail rodiče"], None),
    (["Nachname"], None),
    (["Příjmení a jméno"], "member.full_name_reversed"),
    (["Částka platby"], "payment.amount"),
    (["Mobilní telefon"], "member.phone"),
    (["Telefon na rodiče"], "member.guardian_phone"),
    (["Jméno", "Příjmení"], None),  # a tie: both rows together and the lower one alone score 100
])
def test_known_field(parts, field):
    assert known_field(parts) == field


def test_flags():
    """The helpers the PLAN names no test for."""
    assert proves("member.email", "a@b.example") and proves("payment.paid_on", "3. 4. 2026")
    assert proves("member.full_name", "NOVÁK Jan") and proves("member.full_name_reversed", "Nováková, Jana")
    assert proves("member.full_name", "NOVÁKOVÁ SVOBODOVÁ Jana") and not proves("member.full_name", "Jan Novák ML.")
    assert not proves("member.full_name", "Jan Novák") and not proves("member.phone", "777 123 456")
    assert not proves("member.birth_date", "3. 4. 2026")
    assert is_name("Novák, Jan") and not is_name("Celkem 48") and not is_name("a b c d e") and not is_name("-")
    assert names_parent("Telefon rodiče") and names_parent("Parent's name") and not names_parent("Telefon")
    assert looks_like_data("777 123 456", False) and looks_like_data("1200", True)
    assert not looks_like_data("1200", False) and not looks_like_data("Sezona 2026", True)
    assert read_date("5/5/2014", "member.birth_date") == {"DMY": "2014-05-05", "MDY": "2014-05-05"}
    assert name_score("Novák Jan", "jan novak") == 100
    assert label_scores(["Jméno zákonného zástupce"]) == {"member.guardian_name": 100}
    assert all(field in HEADERS for field in label_scores(["x"]))
    for field, headers in HEADERS.items():
        assert all(known_field([header]) == field for header in headers), field
