"""Whose foot a capture is: its ``person`` in capture.json. Missing or blank is the studio's owner.

The studio was made for one person, so every check that compares one scan with another assumed they were the same
person's feet: a second person's smaller foot was refused on arrival as "25 mm shorter than your right foot's scan"
(SYNTHETIC shaped_foot at 90% beside one at 100%, 30 Nov 2026), and the review would pair their left insole with the
owner's right and hold it to the owner's shoe. So those comparisons (server.other_scans, server.compare_captures,
review._other_foot) and the owner's own choices (the default saved shoe, review-spec.json's shoe) stay within one
person's captures.
"""

from __future__ import annotations

import re

PERSON_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.'-]{0,39}$")  # letters, digits, spaces, - _ ' and ., up to 40


def clean(value) -> str:
    """A name as typed: spaces round it dropped, runs of spaces made one; "" for the owner. ValueError if it isn't
    a plain name (PERSON_RE)."""
    person = " ".join(str(value or "").split())
    if person and not PERSON_RE.match(person):
        raise ValueError("person: up to 40 letters, digits, spaces, - _ ' or . (blank for you)")
    return person


def person_of(meta: dict) -> str:
    """Whose foot a capture is, for comparing: "" for the owner, else the name with its spaces tidied, in lower case.
    A byte-order mark (\\ufeff) counts as a space, as it does in the studio pages' personOf (JS splits at it, Python
    doesn't)."""
    return " ".join(str(meta.get("person") or "").replace("\ufeff", " ").split()).casefold()
