"""What each target field looks like: header words, names, dates, phones and money."""

import re
import unicodedata
from datetime import date

from rapidfuzz import fuzz

from kartoteka.models import Field, Order

# Czech and English only. A label that names a parent is scored by label_scores, not listed here.
HEADERS: dict[Field, list[str]] = {
    "member.first_name": ["jméno", "křestní jméno", "first name", "given name"],
    "member.last_name": ["příjmení", "last name", "surname", "family name"],
    "member.full_name": ["jméno a příjmení", "jméno příjmení", "celé jméno", "full name", "name",
                         "plátce", "jméno plátce", "payer", "člen", "jméno a příjmení člena", "hráč",
                         "member", "member name", "player"],
    "member.full_name_reversed": ["příjmení a jméno", "příjmení jméno", "příjmení a jméno člena", "surname and name",
                                  "last name first name"],
    "member.birth_date": ["datum narození", "datum nar.", "narození", "narozen", "nar.", "date of birth", "birth date",
                          "birthday", "born", "dob"],
    "member.email": ["e-mail", "email", "mail", "e-mailová adresa", "kontaktní e-mail", "email address"],
    "member.phone": ["telefon", "tel.", "mobil", "telefonní číslo", "mobilní telefon", "kontaktní telefon",
                     "číslo telefonu", "tel. číslo", "telefon člena", "phone", "phone number", "mobile", "mobile phone"],
    "enrolment.team": ["tým", "družstvo", "oddíl", "skupina", "tréninková skupina", "sekce", "název týmu",
                       "název oddílu", "team", "squad", "group"],
    "payment.paid_on": ["datum platby", "datum úhrady", "datum zaplacení", "zaplaceno dne", "uhrazeno dne",
                        "payment date", "date of payment", "date paid", "paid on"],
    "payment.amount": ["částka", "částka Kč", "výše platby", "zaplaceno", "uhrazeno", "zaplacená částka", "uhrazená částka",
                       "částka platby", "platba", "amount", "amount CZK", "paid"],
}
PARENT_WORDS: set[str] = {
    "rodic", "rodice", "rodicu", "matka", "matky", "otec", "otce", "maminka", "tatinek",
    "zakonny", "zakonneho", "zakonni", "zakonnych", "zastupce", "zastupci", "zastupcu",
    "parent", "parents", "guardian", "guardians", "mother", "father", "mum", "mom", "dad",
}
# money that is not crowns, and money given back: neither is an amount received
FOREIGN = re.compile(r"[€$£]|(?<![^\W\d_])(?:eur(?:o|a|u|os|ech|ům)?|usd|gbp|pln|chf|huf|zł)(?![^\W\d_])", re.IGNORECASE)
_GIVEN_BACK = re.compile(r"\b(?:vrac(?:en|i\b|im)|vratk|vratit|vratil|vratim(?!ov)|storn|refund)")  # folded; not the towns Vracov, Vratimov
HEADER_LIMIT = 90
NAME_LIMIT = 85

_BIRTH_YEARS = (1930, 2022)
_PAYMENT_YEARS = (2025, 2027)
_EMAIL = re.compile(r"[^@\s,;]+@[^@\s,;]+\.[^\W\d_]{2,}")
_PHONE = re.compile(r"\+420[1-9]\d{8}|\+(?!420)\d{8,15}")
_AMOUNT = re.compile(r"(\d{1,3}(?: \d{3})+|\d+)(?:[.,](\d{1,2})|,[-–—]{1,2})?(?: ?(?:K[čc]|CZK))?", re.IGNORECASE)
WHOLE_NAMES = ("member.full_name", "member.full_name_reversed")
_TITLES = re.compile(r"(?<!\w)(?:ing|mgr|mga|bca?|mudr|mvdr|mddr|judr|phdr|rndr|paeddr|dr|prof|doc|ph\. ?d|csc|dis)\.",
                     re.IGNORECASE)
YOUNGER_OLDER = {"ml", "st", "jr", "sr", "mladsi", "starsi"}  # kept with the last name: it tells father and son apart


def fold(text: str) -> str:
    """No accents, lower case, letters and digits, single spaces."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in plain.lower()).split())


def _bare(text: str) -> str:
    return _TITLES.sub(" ", unicodedata.normalize("NFC", text)).strip(" ,")


def _words(text: str) -> list[str] | None:
    """The words of a name (titles and the comma of "Novák, Jan" dropped), or None if the text is not a name."""
    text = _bare(text)
    words = text.replace(",", " ", 1).split()
    if not 1 <= len(words) <= 4 or len(text) > 40:
        return None
    for word in words:
        if not any(c.isalpha() for c in word) or not all(c.isalpha() or c in "-'’." for c in word):
            return None
    return words


def _in_capitals(word: str) -> bool:
    return word.isupper() and sum(c.isalpha() for c in word) > 1


def _last_in_capitals(words: list[str]) -> bool:
    """Some words in capitals, but not all: they are the last name."""
    return 0 < sum(map(_in_capitals, words)) < len(words)


def _without_suffix(words: list[str]) -> list[str]:
    return [word for word in words if fold(word) not in YOUNGER_OLDER]


def _cased(words: list[str]) -> str:
    return " ".join(word.title() if _in_capitals(word) else word for word in words)


def is_name(text: str) -> bool:
    return _words(text) is not None


def split_name(text: str, field: Field) -> tuple[str, str] | None:
    """(first, last) of a whole name; None for one word or for text that is not a name."""
    found = _words(text)
    if found is None:
        return None
    words = _without_suffix(found)
    before, comma, _ = _bare(text).partition(",")
    if comma:
        cut = len(_without_suffix(before.split()))
        first, last = words[cut:], words[:cut]
    elif _last_in_capitals(words):
        first = [word for word in words if not _in_capitals(word)]
        last = [word for word in words if _in_capitals(word)]
    elif field == "member.full_name_reversed":
        first, last = words[1:], words[:1]
    else:
        first, last = words[:-1], words[-1:]
    if not first or not last:
        return None
    return _cased(first), _cased(last + [word for word in found if word not in words])


def read_date(text: str, field: Field) -> dict[Order, str]:
    """{} = unreadable; two different values = unclear; ISO and dotted dates: one value under both orders."""
    text = text.strip()
    if m := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", text):
        y, mo, d = m.groups()
        guesses = {"DMY": (y, mo, d), "MDY": (y, mo, d)}
    elif m := re.fullmatch(r"(\d{1,2})\. ?(\d{1,2})\. ?(\d{4})", text):
        d, mo, y = m.groups()
        guesses = {"DMY": (y, mo, d), "MDY": (y, mo, d)}
    elif m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text):
        a, b, y = m.groups()
        guesses = {"DMY": (y, b, a), "MDY": (y, a, b)}
    else:
        return {}
    low, high = _PAYMENT_YEARS if field == "payment.paid_on" else _BIRTH_YEARS
    found: dict[Order, str] = {}
    for order, parts in guesses.items():
        try:
            day = date(*map(int, parts))
        except ValueError:
            continue
        if low <= day.year <= high:
            found[order] = day.isoformat()
    return found


def fitting(texts: list[str], field: Field) -> set[Order]:
    """The orders that read every readable slash date."""
    orders: set[Order] = {"DMY", "MDY"}
    for text in texts:
        if "/" in text and (found := read_date(text, field)):
            orders &= found.keys()
    return orders


def parse(field: Field, text: str, order: Order = "DMY") -> str | int | None:
    """The normalized value, or None if the text cannot be read as this field. Amounts are in haléře."""
    text = text.strip()
    if not text:
        return None
    match field:
        case "member.birth_date" | "payment.paid_on":
            return read_date(text, field).get(order)
        case "member.email":
            return text.lower() if _EMAIL.fullmatch(text) else None
        case "member.phone" | "member.guardian_phone":
            number = re.sub(r"[\s()-]", "", text)
            if number.startswith("00"):
                number = "+" + number[2:]
            elif len(number) == 9 and number[0] != "+":
                number = "+420" + number
            elif len(number) == 12 and number.startswith("420"):
                number = "+" + number
            return number if _PHONE.fullmatch(number) else None
        case "payment.amount":
            m = _AMOUNT.fullmatch(text.replace("\u00a0", " ").replace("\u202f", " "))
            return int(m[1].replace(" ", "")) * 100 + int((m[2] or "").ljust(2, "0")) if m else None
        case "member.first_name" | "member.last_name":
            words = _words(text)
            return _cased(words) if words else None
        case "member.full_name" | "member.full_name_reversed":
            parts = split_name(text, field)
            return " ".join(parts) if parts else None
        case "member.guardian_name":
            before, comma, _ = _bare(text).partition(",")
            if comma and len(before.split()) > 1:  # "Petr Dvořák, Eva" is two parents, not one name turned round
                return None
            parts, words = split_name(text, "member.full_name"), _words(text)
            return " ".join(parts) if parts else _cased(words) if words else None
        case "enrolment.team":
            return text


def proves(field: Field, text: str) -> bool:
    """Column rule 4: the value can only be this field. Never true for phones."""
    if field in ("member.birth_date", "payment.paid_on", "member.email"):
        return any(parse(field, text, order) is not None for order in ("DMY", "MDY"))
    if field in WHOLE_NAMES and split_name(text, field):
        return "," in _bare(text) or _last_in_capitals(_without_suffix(_words(text)))
    return False


def not_crowns(texts: list[str]) -> str | None:
    """Why an amount with these words around it is not money received in crowns."""
    if any(FOREIGN.search(unicodedata.normalize("NFC", text)) for text in texts):
        return "the amount is in another currency, not in crowns"
    if any(_GIVEN_BACK.search(fold(text)) for text in texts):
        return "the words around the amount speak of money given back"
    return None


def names_parent(label: str) -> bool:
    return not PARENT_WORDS.isdisjoint(fold(label).split())


def _best(text: str, field: Field) -> float:
    return max(fuzz.ratio(text, fold(header)) for header in HEADERS[field])


def label_scores(parts: list[str]) -> dict[Field, float]:
    """Score per field for one column's header cells, top to bottom: all together or the lowest alone."""
    if not parts:
        return {}
    if names_parent(" ".join(parts)):
        words = fold(" ".join(parts).replace("'s", "").replace("’s", "")).split()
        rest = " ".join(word for word in words if word not in PARENT_WORDS and word != "na")
        if not rest:
            return {"member.guardian_name": 100.0}
        names = ("member.first_name", "member.last_name", *WHOLE_NAMES)
        for field, score in (("member.guardian_phone", _best(rest, "member.phone")),
                             ("member.guardian_name", max(_best(rest, name) for name in names))):
            if score >= HEADER_LIMIT:
                return {field: score}
        return {}
    texts = (fold(" ".join(parts)), fold(parts[-1]))
    return {field: max(_best(text, field) for text in texts) for field in HEADERS}


def known_field(parts: list[str]) -> Field | None:
    """The one field the header is known for; a tie is not known."""
    scores = label_scores(parts)
    best = max(scores.values(), default=0)
    winners = [field for field, score in scores.items() if score == best]
    return winners[0] if best >= HEADER_LIMIT and len(winners) == 1 else None


def name_score(a: str, b: str) -> float:
    return fuzz.token_sort_ratio(fold(a), fold(b))


def looks_like_data(text: str, amounts: bool) -> bool:
    """A cell that reads as a date, e-mail, phone or (if asked) amount, so it is no header."""
    fields = ["member.birth_date", "payment.paid_on", "member.email", "member.phone"]
    if amounts:
        fields.append("payment.amount")
    return any(parse(field, text, order) is not None for field in fields for order in ("DMY", "MDY"))
