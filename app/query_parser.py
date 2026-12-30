"""Parse free-text search queries into structured filters."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BOARD_ALIASES = [
    (r"\bcbse\b", "CBSE"),
    (r"\bgseb\b|gujarat secondary", "GSEB"),
    (r"\bcisce\b|\bis[cx]e\b|\bicse\b|\bisc\b", "CISCE"),
    (r"\bnta\b|\bjee\b|\bneet\b|\bcuet\b", "NTA"),
    (r"\bgujcet\b", "GSEB"),
]

ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7,
         "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}

SUBJECTS = [
    "mathematics standard", "mathematics basic", "applied mathematics",
    "social science", "business studies", "computer science",
    "political science", "physical education",
    "mathematics", "maths", "math", "physics", "chemistry", "biology",
    "english", "hindi", "gujarati", "sanskrit", "science", "accountancy",
    "economics", "history", "geography", "urdu", "civics",
    "information technology", "artificial intelligence",
]

MEDIUMS = ["hindi", "english", "gujarati", "urdu", "marathi", "tamil", "telugu"]


@dataclass
class ParsedQuery:
    raw: str
    board: str | None = None
    class_level: int | None = None
    subject: str | None = None
    year: int | None = None
    examination: str | None = None
    examination_type: str | None = None
    medium: str | None = None
    document_type: str | None = None
    keywords: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


def _norm_subject(s: str) -> str:
    s = s.lower()
    if s in ("maths", "math"):
        return "Mathematics"
    return s.title()


def parse_query(q: str) -> ParsedQuery:
    low = " " + q.lower().strip() + " "
    p = ParsedQuery(raw=q)

    for pat, board in BOARD_ALIASES:
        if re.search(pat, low):
            p.board = board
            break
    if "jee advanced" in low or "joint entrance examination advanced" in low:
        p.examination = "JEE Advanced"; p.board = "NTA"; p.examination_type = "competitive"
    elif re.search(r"\bjee\b.*(main|advanced)?", low) or "jee main" in low:
        p.examination = "JEE Main"; p.board = "NTA"; p.examination_type = "competitive"
    elif re.search(r"\bjee\b", low):
        p.examination = "JEE"; p.board = "NTA"; p.examination_type = "competitive"
    if "neet" in low:
        p.examination = "NEET"; p.board = "NTA"; p.examination_type = "competitive"
    if "cuet" in low:
        p.examination = "CUET"; p.board = "NTA"; p.examination_type = "competitive"
    if "gujcet" in low:
        p.examination = "GUJCET"; p.board = "GSEB"; p.examination_type = "competitive"
    if p.board == "CISCE":
        if re.search(r"\bicse\b|class x\b", low):
            p.examination = "ICSE"
        elif re.search(r"\bisc\b|class xii\b", low):
            p.examination = "ISC"
    if p.board in ("CBSE", "GSEB") and not p.examination:
        p.examination = f"{p.board} Board Examination"
    if p.board and not p.examination_type:
        p.examination_type = "board" if p.board != "NTA" else "competitive"
    if "compartment" in low or "comptt" in low:
        p.examination_type = "compartment"

    # class: "class 10", "10th", "class x", bare roman after class only
    m = re.search(r"class\s*(10|12|11|9|[1-8])\b", low) or re.search(r"\b(10|12|11|9)th\b", low)
    if m and p.examination_type != "competitive":
        p.class_level = int(m.group(1))
    else:
        m = re.search(r"class\s+(xii|xi|ix|x|viii|vii|vi|iv|v|iii|ii|i)\b", low)
        if m:
            p.class_level = ROMAN[m.group(1)]

    m = re.search(r"\b(20[0-2][0-9]|2030)\b", low)
    if m:
        p.year = int(m.group(1))

    padded = low
    for subj in sorted(SUBJECTS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(subj)}\b", padded):
            p.subject = _norm_subject(subj)
            padded = padded.replace(subj, " ")
            break

    m = re.search(r"\b(hindi|english|gujarati|urdu|marathi|tamil|telugu) medium\b", low)
    if m:
        p.medium = m.group(1).title()

    if "sample paper" in low or "specimen" in low or re.search(r"\bsqp\b", low):
        p.document_type = "sample_paper"
    elif "question bank" in low:
        p.document_type = "question_bank"
    elif "answer key" in low:
        p.document_type = "answer_key"
    elif "marking scheme" in low:
        p.document_type = "marking_scheme"
    elif "previous" in low or "question paper" in low:
        p.document_type = "previous_year_question_paper"

    stop = {"class", "cbse", "gseb", "cisce", "icse", "isc", "nta", "the", "paper", "papers",
            "question", "previous", "year", "years", "for", "and", "of"}
    p.keywords = [w for w in re.findall(r"[a-z0-9]+", low) if len(w) > 2 and w not in stop]
    return p
