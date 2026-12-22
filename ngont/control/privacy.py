"""Local check for patient data. It runs on this server, before any text is stored or sent to a model.

It catches labelled and well-shaped identifiers. A bare name in a sentence is not caught here;
chat adds a second check by a model for that.
"""
import re

PATTERNS = {
    "Social Security number": r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b",
    "medical record number": r"\b(?:MRN|medical record (?:number|no\.?|#))\s*[:#]?\s*(?=[A-Z-]*\d)[A-Z0-9-]{5,}",
    "member ID": r"\b(?:member|subscriber|patient|beneficiary)(?:'s)?\s*(?:id|identifier|number|no\.?|#)\s*(?:is|=|:|#)?\s*(?=[A-Z-]*\d{3})[A-Z0-9-]{6,}",
    "Medicare number": r"\b[1-9][AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y]{2}\d{2}\b",
    "date of birth": r"\b(?:DOB|date of birth|born(?: on)?)\s*(?:is|:|=)?\s*(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2},? \d{4})",
}
_compiled = {k: re.compile(v, re.I) for k, v in PATTERNS.items()}


def scan(text: str) -> list[str]:
    return [name for name, p in _compiled.items() if p.search(text)]
