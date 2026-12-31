"""Work out which Bible chapters a typed or plan reference covers."""
import re

from .bible_data import BIBLE_BOOKS

_ALIASES = {"psalm": "Psalms", "song of songs": "Song of Solomon"}
_BY_NAME = {b["name"].lower(): b for b in BIBLE_BOOKS}
_BY_NAME.update({alias: _BY_NAME[name.lower()] for alias, name in _ALIASES.items()})

# Longest first, so "1 John" isn't read as "John" and "Psalms" isn't "Psalm".
_BOOK = re.compile(
    r"(?<!\w)(" + "|".join(
        re.escape(n).replace(r"\ ", r"\s*") for n in sorted(_BY_NAME, key=len, reverse=True)
    ) + r")(?![A-Za-z])", re.IGNORECASE)
# "3", "3:16", "3-5", "3:16-21" or "3:16-4:2"
_PART = re.compile(r"(\d+)(?:\s*:\s*(\d+))?(?:\s*[-–—]\s*(\d+)(?:\s*:\s*(\d+))?)?")


def _book(name):
    name = re.sub(r"\s+", " ", re.sub(r"^(\d)\s*", r"\1 ", name.lower()))
    return _BY_NAME.get(name)


def chapters_in(ref, whole_books=False):
    """
    [(book_id, chapter), ...] touched by a reference, in order, no repeats.

    Handles several passages at once ("Genesis 1-3; John 1:1-5"), chapter
    lists ("Psalm 41, 42") and verses that cross chapters ("Exodus 11:1-12:20").
    A chapter counts even when only some of its verses are named. A book with
    no number ("Ruth") counts only with whole_books, as reading plans mean it.
    """
    ref   = ref or ""
    found = []
    names = list(_BOOK.finditer(ref))
    for i, match in enumerate(names):
        book = _book(match.group(1))
        if book is None:
            continue
        last = len(book["verses"])
        text = ref[match.end():names[i + 1].start() if i + 1 < len(names) else len(ref)]

        if last == 1:  # "Jude", "Jude 3" and "Jude 1:3" are all chapter 1
            chapters = [1]
        elif whole_books and not re.search(r"\d", text):
            chapters = range(1, last + 1)
        else:
            chapters, in_verses = [], False
            for part in _PART.finditer(text):
                start, verse, end, end_verse = part.groups()
                if in_verses and not verse and not end_verse:
                    continue  # the 18 in "John 3:16, 18" is a verse
                in_verses = bool(verse or end_verse)
                start = int(start)
                stop  = int(end) if end and (end_verse or not verse) else start
                chapters += range(start, min(stop, last) + 1)
        for chapter in chapters:
            if 1 <= chapter <= last and (book["id"], chapter) not in found:
                found.append((book["id"], chapter))
    return found
