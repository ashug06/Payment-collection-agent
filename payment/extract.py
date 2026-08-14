from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from typing import Optional

from .state import Phase, Session
from .validate import normalize_account_id


DIGIT_WORDS = {
    "zero": "0", "oh": "0",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9",
}

SMALL = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

MONTH_ALT = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)

CANCEL_RE = re.compile(
    r"\b(cancel|stop|never mind|nevermind|quit|abort|forget it|not now)\b", re.I
)
FULL_PAY_RE = re.compile(
    r"\b(full amount|pay in full|entire (balance|amount)|outstanding|"
    r"clear (it|the (full )?amount|the balance)|all of it|pay it off|"
    r"settle( the)? (account|balance)|the whole (thing|amount|balance))\b",
    re.I,
)
PINCODE_OFFER_RE = re.compile(
    r"\b(pincode|pin code)\b.*\binstead\b|\binstead\b.*\b(pincode|pin code)\b", re.I
)
SAME_NAME_RE = re.compile(
    r"\b(same as (above|before|account|my name)|use my name|same name)\b", re.I
)
FILLER_RE = re.compile(
    r"^(?:yes[,.]?|yeah[,.]?|yep[,.]?|ok[,.]?|okay[,.]?|sure[,.]?|"
    r"here(?: you go)?[,.]?|it'?s|i am|i'm|this is)\s+",
    re.I,
)

# grouped 4s (visa/mc) or contiguous 13-19. Do not use optional whitespace
# between arbitrary digits — that glues "4111...1111 12/27" into one PAN.
PAN_GROUPED = re.compile(r"\b(?:\d{4}[\s-]+){3}\d{4}(?:[\s-]+\d{1,3})?\b")
PAN_CONTIG = re.compile(r"\b\d{13,19}\b")
PAN_AMEX = re.compile(r"\b\d{4}[\s-]\d{6}[\s-]\d{5}\b")

# MM/YY or MM/YYYY — slash only. Hyphens are dates (14-05-1990).
EXPIRY_NUM = re.compile(r"\b(0?[1-9]|1[0-2])/((?:20)?\d{2})\b")
AMOUNT_NUM = re.compile(r"(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d{1,2}))?")


@dataclass
class Slots:
    account_id: Optional[str] = None
    full_name: Optional[str] = None
    dob: Optional[str] = None
    aadhaar_last4: Optional[str] = None
    pincode: Optional[str] = None
    amount: Optional[float] = None
    amount_full: bool = False
    card_number: Optional[str] = None
    cvv: Optional[str] = None
    expiry_month: Optional[int] = None
    expiry_year: Optional[int] = None
    cardholder_name: Optional[str] = None
    intent: Optional[str] = None


def extract(text: str, session: Optional[Session] = None) -> Slots:
    raw = (text or "").strip()
    slots = Slots()
    if not raw:
        return slots

    phase = session.phase if session else None
    low = raw.lower()

    if CANCEL_RE.search(raw) and not re.search(r"\b(don't|do not|dont) (cancel|stop)\b", low):
        if not FULL_PAY_RE.search(raw) and len(raw.split()) <= 8:
            slots.intent = "cancel"
            return slots

    if PINCODE_OFFER_RE.search(raw):
        slots.intent = "pincode_instead"

    slots.account_id = normalize_account_id(raw)
    slots.dob = _dob(raw)
    slots.aadhaar_last4 = _aadhaar(raw, phase)
    slots.pincode = _pincode(raw, phase)
    slots.full_name = _name(raw, phase, slots)

    if FULL_PAY_RE.search(raw) or (
        phase == Phase.AMOUNT and re.fullmatch(r"(yes|yeah|yep|ok|okay|sure|full|all)", low)
    ):
        slots.amount_full = True
    slots.amount = _amount(raw, phase)

    slots.card_number = _card_number(raw)
    exp = _expiry(raw, phase)
    if exp:
        slots.expiry_month, slots.expiry_year = exp
    slots.cvv = _cvv(raw, phase, slots.card_number)
    slots.cardholder_name = _holder(raw, phase)
    if SAME_NAME_RE.search(raw) and phase == Phase.CARD:
        slots.intent = slots.intent or "same_holder"

    if slots.intent is None and _looks_like_question(raw, slots):
        slots.intent = "question"
    return slots


def _looks_like_question(text: str, slots: Slots) -> bool:
    if not text.endswith("?") and not re.match(
        r"^(why|what|how|when|where|can i|do i|is this)\b", text, re.I
    ):
        return False
    data = any([
        slots.account_id, slots.full_name, slots.dob, slots.aadhaar_last4,
        slots.pincode, slots.amount is not None, slots.amount_full,
        slots.card_number, slots.cvv, slots.expiry_month,
    ])
    return not data


def _name(text: str, phase: Optional[Phase], slots: Slots) -> Optional[str]:
    m = re.search(r"\bfull name is\s+(.+)$", text, re.I | re.S)
    if m:
        return _clean_name(m.group(1))

    m = re.search(r"\b(?:my name is|name is)\s+(.+)$", text, re.I | re.S)
    if m:
        picked = _pick_name_from_tail(m.group(1))
        if picked:
            return picked

    m = re.search(r"\b(?:i am|i'm)\s+([A-Za-z][A-Za-z .'-]{1,80})$", text, re.I)
    if m and phase in (None, Phase.NAME, Phase.ACCOUNT, Phase.FACTOR):
        return _pick_name_from_tail(m.group(1))

    m = re.search(r"\bit'?s\s+(.+)$", text, re.I)
    if m and phase in (Phase.NAME, Phase.ACCOUNT, None):
        tail = m.group(1)
        if not normalize_account_id(tail) and not _dob(tail):
            picked = _pick_name_from_tail(tail)
            if picked:
                return picked

    # dumps like "ACC1001, Nithin Jain, dob 1990-05-14"
    for chunk in re.split(r"[,]", text):
        chunk = re.sub(r"\b(dob|date of birth|card|cvv|expiry|pay)\b.*", "", chunk, flags=re.I)
        chunk = chunk.strip()
        if _looks_like_plain_name(chunk) and len(chunk.split()) >= 2:
            return _clean_name(chunk)

    if phase == Phase.NAME:
        stripped = FILLER_RE.sub("", text).strip()
        if slots.dob:
            stripped = re.sub(r"\b(dob|date of birth|born).+$", "", stripped, flags=re.I)
        if _looks_like_plain_name(stripped):
            return _clean_name(stripped)
    return None


def _pick_name_from_tail(tail: str) -> Optional[str]:
    parts = [p.strip(" .") for p in re.split(r"[,;]| but ", tail) if p.strip()]
    candidates = []
    for p in parts:
        p = re.sub(r"\b(here|thanks|thank you|please)\b", "", p, flags=re.I).strip(" .")
        if _looks_like_plain_name(p):
            candidates.append(_clean_name(p))
    if not candidates:
        return _clean_name(tail)
    return max(candidates, key=lambda x: len(x or ""))


def _looks_like_plain_name(text: str) -> bool:
    text = text.strip(" .")
    if not text or len(text) > 80:
        return False
    if any(ch.isdigit() for ch in text):
        return False
    if normalize_account_id(text):
        return False
    if re.search(r"\b(card|cvv|expir|pincode|aadhaar|adhaar|balance|rupee|pay)\b", text, re.I):
        return False
    words = [w for w in re.split(r"\s+", text) if w]
    if not (1 <= len(words) <= 5):
        return False
    return all(re.fullmatch(r"[A-Za-z][A-Za-z.'-]*", w) for w in words)


def _clean_name(text: str) -> Optional[str]:
    text = text.strip(" \t.\"'")
    text = re.sub(r"\s+", " ", text)
    text = re.split(
        r"\b(and my|please|thanks|thank you|here you go)\b", text, maxsplit=1, flags=re.I
    )[0]
    text = text.strip(" ,.")
    if not _looks_like_plain_name(text):
        return None
    return text


def _dob(text: str) -> Optional[str]:
    m = re.search(r"\b((?:19|20)\d{2}-\d{2}-\d{2})\b", text)
    if m:
        return _valid_iso(m.group(1))

    m = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b", text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return _ymd(y, mo, d) or _ymd(y, d, mo)

    m = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2})\b", text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), _century(int(m.group(3)))
        return _ymd(y, mo, d)

    m = re.search(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({MONTH_ALT})\s*,?\s*(\d{{2,4}})\b",
        text,
        re.I,
    )
    if m:
        y = int(m.group(3))
        if y < 100:
            y = _century(y)
        return _ymd(y, _month(m.group(2)), int(m.group(1)))

    m = re.search(
        rf"\b({MONTH_ALT})\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*,?\s*(\d{{2,4}})\b",
        text,
        re.I,
    )
    if m:
        y = int(m.group(3))
        if y < 100:
            y = _century(y)
        return _ymd(y, _month(m.group(1)), int(m.group(2)))
    return None


def _month(token: str) -> int:
    t = token.lower()
    if t in MONTHS:
        return MONTHS[t]
    if t.startswith("sept"):
        return 9
    return MONTHS.get(t[:3], 0)


def _century(yy: int) -> int:
    return 1900 + yy if yy >= 30 else 2000 + yy


def _ymd(y: int, m: int, d: int) -> Optional[str]:
    try:
        if m < 1 or m > 12 or d < 1 or d > calendar.monthrange(y, m)[1]:
            return None
        if y < 1900 or y > 2100:
            return None
        return f"{y:04d}-{m:02d}-{d:02d}"
    except Exception:
        return None


def _valid_iso(s: str) -> Optional[str]:
    try:
        y, m, d = [int(p) for p in s.split("-")]
        return _ymd(y, m, d)
    except Exception:
        return None


def _aadhaar(text: str, phase: Optional[Phase]) -> Optional[str]:
    m = re.search(
        r"\b(?:aadhaar|adhaar|aadhar|uid)\b[^0-9]{0,24}"
        r"(?:ends? with|last\s*4|last four|last 4 digits?|is|:)?\s*(\d[\d\s]{2,8}\d)",
        text,
        re.I,
    )
    if m:
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) >= 4:
            return digits[-4:]

    m = re.search(
        r"\blast\s*(?:four|4)(?:\s*digits?)?\s+(?:of\s+)?(?:my\s+)?"
        r"(?:aadhaar|adhaar|aadhar)\s+is\s+(\d{4})\b",
        text,
        re.I,
    )
    if m:
        return m.group(1)

    m = re.search(r"\b(?:aadhaar|adhaar|aadhar).{0,40}?(\d(?:\s+\d){3})\b", text, re.I)
    if m:
        return re.sub(r"\D", "", m.group(1))

    if phase == Phase.FACTOR:
        m = re.search(r"\b(\d{4})\b", text)
        if m and not re.search(r"pin", text, re.I):
            if not re.search(r"\b\d{6}\b", text) and not re.search(r"\b(?:\d\s*){6}\b", text):
                return m.group(1)
    return None


def _pincode(text: str, phase: Optional[Phase]) -> Optional[str]:
    m = re.search(r"\b(?:pincode|pin code|pin)\b[^0-9]{0,20}(\d[\d\s]{4,14}\d)", text, re.I)
    if m:
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) == 6:
            return digits

    m = re.search(r"\b(\d(?:\s+\d){5})\b", text)
    if m and ("pin" in text.lower() or phase == Phase.FACTOR):
        return re.sub(r"\D", "", m.group(1))

    if phase == Phase.FACTOR:
        m = re.search(r"\b(\d{6})\b", text)
        if m:
            return m.group(1)
    return None


def _card_number(text: str) -> Optional[str]:
    for rx in (PAN_AMEX, PAN_GROUPED, PAN_CONTIG):
        m = rx.search(text)
        if m:
            digits = re.sub(r"\D", "", m.group(0))
            if 13 <= len(digits) <= 19:
                return digits
    return None


def _expiry(text: str, phase: Optional[Phase] = None) -> Optional[tuple[int, int]]:
    m = re.search(
        rf"\b(?:expir(?:es|y|ing)?(?:\s+on)?|valid (?:thru|until))\s+"
        rf"({MONTH_ALT})\s*,?\s*((?:20)?\d{{2}})\b",
        text,
        re.I,
    )
    if m:
        year = int(m.group(2))
        if year < 100:
            year += 2000
        return _month(m.group(1)), year

    m = EXPIRY_NUM.search(text)
    if m:
        month = int(m.group(1))
        year = int(m.group(2))
        if year < 100:
            year += 2000
        return month, year

    if phase == Phase.CARD or re.search(r"expir", text, re.I):
        m = re.search(rf"\b({MONTH_ALT})\s*,?\s*((?:20)\d{{2}})\b", text, re.I)
        if m:
            return _month(m.group(1)), int(m.group(2))
    return None


def _cvv(text: str, phase: Optional[Phase], pan: Optional[str]) -> Optional[str]:
    m = re.search(r"\b(?:cvv|cvc|security code)\b[^0-9a-z]{0,8}(\d{3,4})\b", text, re.I)
    if m:
        return m.group(1)

    spoken = _spoken_digits(text)
    if spoken and 3 <= len(spoken) <= 4 and (
        re.search(r"\b(cvv|cvc)\b", text, re.I) or (phase == Phase.CARD and len(text.split()) <= 6)
    ):
        return spoken

    reserved = set()
    if pan:
        reserved.add(pan)
    exp = EXPIRY_NUM.search(text)
    if exp:
        reserved.add(exp.group(1).lstrip("0") or exp.group(1))
        reserved.add(exp.group(2))
        reserved.add("20" + exp.group(2) if len(exp.group(2)) == 2 else exp.group(2))

    if phase in (Phase.CARD, None) or pan:
        for m in re.finditer(r"\b(\d{3,4})\b", text):
            tok = m.group(1)
            if tok in reserved:
                continue
            if pan and tok in pan:
                continue
            if tok.startswith("20") and len(tok) == 4:
                continue
            return tok
    return None


def _spoken_digits(text: str) -> Optional[str]:
    words = re.findall(r"[a-z]+", text.lower())
    seq = [DIGIT_WORDS[w] for w in words if w in DIGIT_WORDS]
    if 3 <= len(seq) <= 4:
        return "".join(seq)
    return None


def _holder(text: str, phase: Optional[Phase]) -> Optional[str]:
    m = re.search(
        r"\b(?:name on (?:the )?card|cardholder(?: name)?|card holder)\s*(?:is|:)\s*(.+)$",
        text,
        re.I | re.S,
    )
    if m:
        return _clean_name(m.group(1))
    return None


def _scrub_for_amount(text: str) -> str:
    out = PAN_AMEX.sub(" ", text)
    out = PAN_GROUPED.sub(" ", out)
    out = PAN_CONTIG.sub(" ", out)
    out = EXPIRY_NUM.sub(" ", out)
    out = re.sub(r"\b(?:cvv|cvc)\b[^0-9a-z]{0,8}\d{3,4}\b", " ", out, flags=re.I)
    return out


def _amount(text: str, phase: Optional[Phase] = None) -> Optional[float]:
    labelled = re.search(r"\b(pay|amount|rupee|rs|inr|do)\b", text, re.I)
    if phase == Phase.CARD and not labelled:
        return _spoken_amount(text)
    if phase not in (Phase.AMOUNT, Phase.CARD) and not labelled:
        return _spoken_amount(text)

    scrubbed = _scrub_for_amount(text)
    for m in AMOUNT_NUM.finditer(scrubbed):
        start = m.start()
        ctx = scrubbed[max(0, start - 14):start].lower()
        nxt = scrubbed[m.end():m.end() + 1]
        if nxt in ("/", "-"):
            continue
        raw_num = m.group(1).replace(",", "")
        if any(k in ctx for k in ("acc", "card", "cvv", "cvc", "aadhaar", "adhaar")):
            continue
        if len(raw_num) > 7:
            continue
        frac = m.group(2)
        val = float(raw_num) + (float("0." + frac) if frac else 0.0)
        if 1900 <= val <= 2100 and not frac:
            continue
        if val > 0:
            return round(val, 2)
    return _spoken_amount(scrubbed)


def _spoken_amount(text: str) -> Optional[float]:
    t = text.lower()
    t = re.sub(r"[^a-z\s-]", " ", t).replace("-", " ")
    t = re.sub(
        r"\b(rupees|rupee|rs|inr|only|just|want to pay|can i do|for now|please)\b", " ", t
    )
    tokens = re.sub(r"\s+", " ", t).strip().split()
    if not tokens:
        return None
    if "hundred" not in tokens and "thousand" not in tokens:
        return None

    total = 0
    current = 0
    saw = False
    i = 0
    while i < len(tokens):
        w = tokens[i]
        if w in ("a", "an") and i + 1 < len(tokens) and tokens[i + 1] in ("hundred", "thousand"):
            current += 1
            saw = True
            i += 1
            continue
        if w in SMALL:
            current += SMALL[w]
            saw = True
        elif w == "hundred":
            current = (current or 1) * 100
            saw = True
        elif w == "thousand":
            current = (current or 1) * 1000
            total += current
            current = 0
            saw = True
        i += 1
    total += current
    if saw and total > 0:
        return float(total)
    return None
