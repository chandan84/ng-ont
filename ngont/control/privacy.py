"""Local check for patient data. It runs on this server, before any text is stored or sent to a model.

It catches labelled and well-shaped identifiers, in sentences and in tables. A bare name in a sentence is not caught here;
chat adds a second check by a model for that.
"""
import csv
import re

GAP = r"(?:[\s|,;:=#*\"'_-]|is\b){0,12}"                     # what may stand between a label and its value, also in a table
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE = (rf"(?:\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}|\d{{4}}[/-]\d{{1,2}}[/-]\d{{1,2}}|{MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}"
        rf"|\d{{1,2}}(?:st|nd|rd|th)?[\s-]+(?:of\s+)?{MONTH}[\s,-]+\d{{2,4}})")
SSN, SSN_LABEL = r"(?!000|666|9\d\d)\d{3}[ -]?(?!00)\d{2}[ -]?(?!0000)\d{4}", r"(?:SSN|social[\s_]+security(?:[\s_]+(?:number|no\.?|#))?)"
MBI = r"[1-9][AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y]{2}\d{2}"
TIGHT = r"(?:[\s:=#*\"']|is\b){0,8}"
NOT_ID = r"(?!\d{4}-\d{2}-\d{2}\b|(?:CPT|HCPCS|CARC|RARC|ICD|NPI|SOP|WIKI)\b|\d{1,2}-(?:digit|char|alpha|numer))"      # a date, a code, or a note like "10-digit"
MRN, MRN_LABEL = NOT_ID + r"(?=[A-Z-]*\d)[A-Z0-9-]{5,}", r"(?:MRN|medical[\s_]+record[\s_]*(?:number|no\.?|#))"
MEMBER = NOT_ID + r"(?=[A-Z-]*\d{3})[A-Z0-9-]{6,}"
MEMBER_LABEL = r"(?:member|subscriber|patient|beneficiary|insured|policy\s?holder)(?:'s)?[\s_]*(?:id|identifier|number|no\.?|#)(?![a-z])"
DOB_LABEL = r"(?:DOB|date[\s_]+of[\s_]+birth|birth[\s_]?date)"

PATTERNS = {
    "Social Security number": rf"\b(?!000|666|9\d\d)\d{{3}}-(?!00)\d{{2}}-(?!0000)\d{{4}}\b|\b{SSN_LABEL}{GAP}{SSN}\b",
    "medical record number": rf"\b{MRN_LABEL}(?:{TIGHT}{MRN}|{GAP}{MRN.replace('{5,}', '{6,}')})",         # behind a comma or in a cell, five digits may be a procedure code
    "member ID": rf"\b{MEMBER_LABEL}{GAP}{MEMBER}",
    "Medicare number": rf"\b{MBI}\b",
    "date of birth": rf"\b(?:{DOB_LABEL}|born(?:\s+on)?){GAP}{DATE}",
}
COLUMNS = {                                                  # a table column with this heading may not hold such values
    "Social Security number": (SSN_LABEL, SSN), "medical record number": (MRN_LABEL, MRN), "member ID": (MEMBER_LABEL, MEMBER),
    "date of birth": (DOB_LABEL, DATE + r"(?:[ T][\d:.]+)?"),
}
_compiled = {k: re.compile(v, re.I) for k, v in PATTERNS.items()}
_columns = {k: (re.compile(rf"(?<![a-z]){a}(?![a-z])", re.I), re.compile(b, re.I)) for k, (a, b) in COLUMNS.items()}


def _cells(line: str, sep: str) -> list[str]:
    try:
        row = next(csv.reader([line], delimiter=sep), [])
    except csv.Error:
        row = line.split(sep)
    return [c.strip(" \t*\"'") for c in row]


def _in_tables(text: str) -> set[str]:
    """A heading such as "Member ID" at the top of a column, with the values rows below it."""
    found: set[str] = set()
    heads: dict[str, dict[int, str]] = {}                    # separator -> column -> kind
    for line in text.splitlines():
        for sep in "|\t,;":
            if sep not in line:
                if sep in heads and line.strip():
                    del heads[sep]                           # the table has ended
                continue
            cells = _cells(line, sep)
            head = {i: k for i, c in enumerate(cells) for k, (label, _) in _columns.items() if label.search(c)}
            if head:
                heads[sep] = head
                continue
            found |= {k for i, k in heads.get(sep, {}).items() if i < len(cells) and _columns[k][1].fullmatch(cells[i])}
    return found


def scan(text: str) -> list[str]:
    tables = _in_tables(text)
    return [name for name, p in _compiled.items() if name in tables or p.search(text)]
