"""Reversible lexical formatting for legacy HTML, never a source of markup.

Both directions use parser offsets. A recipe only records which *simple* double
quotes were absent and where indentation occurred between tags or before a label after an SVG.
It is valid for one exact expanded document. Edits use the canonical document.
"""

import hashlib
import json
import re
from html.parser import HTMLParser

from .storage import MB, require

TAG = re.compile(r"<[a-zA-Z][^\s/>]*")
ATTRIBUTE = re.compile(
    r"""\s+[^\s/>'"=]+(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?"""
)
# No whitespace, slashes, escapes, entities, quotes or HTML delimiters.
SIMPLE = re.compile(r"[a-zA-Z0-9_#%:.-]+")
INDENT = re.compile(r"[ \t\r\n]{1,128}")
LIMIT = 4096
MAX_HTML = 256 * 1024


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _validate(recipe):
    require(
        isinstance(recipe, dict)
        and recipe.keys() == {"sha256", "unquoted", "gaps"}
        and isinstance(recipe["sha256"], str)
        and re.fullmatch("[0-9a-f]{64}", recipe["sha256"])
    )
    for key in ("unquoted", "gaps"):
        items = recipe[key]
        require(isinstance(items, list) and len(items) <= LIMIT)
        previous = -1
        for item in items:
            if key == "gaps":
                require(
                    isinstance(item, list)
                    and len(item) == 2
                    and isinstance(item[1], str)
                    and INDENT.fullmatch(item[1])
                )
                item = item[0]
            require(type(item) is int and previous < item < 65536)
            previous = item
    require(len(json.dumps(recipe)) <= 32768, "Formatangaben zu groß")


class _Layout(HTMLParser):
    def __init__(self, source, recipe=None):
        require(
            isinstance(source, str) and len(source.encode()) <= MAX_HTML,
            "HTML-Formatierung zu groß",
        )
        super().__init__(convert_charrefs=False)
        self.source = source
        self.starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.edits = []
        self.normalizing = recipe is None
        self.gaps = {} if self.normalizing else dict(recipe["gaps"])
        self.unquoted = set() if self.normalizing else set(recipe["unquoted"])
        self.previous = None
        self.after_svg = False
        self.tag_no = 0
        self.attr_no = 0
        try:
            self.feed(source)
            self.close()
        except (AssertionError, RecursionError) as error:
            raise ValueError("Fehlerhafte HTML-Syntax") from error

    def _boundary(self):
        row, col = self.getpos()
        pos = self.starts[row - 1] + col
        self.tag_no += 1
        require(self.tag_no < 65536)
        if self.previous is not None:
            gap = self.source[self.previous : pos]
            # Preserve the newline separating a label from its SVG icon.
            # Only indentation following the newline is a formatting choice.
            if self.after_svg and re.match(r"\n[ \t]*\S", gap):
                indent = re.match(r"\n([ \t]*)", gap)[1]
                start = self.previous + 1
                if self.normalizing and indent and len(indent) <= 128:
                    self.gaps[self.tag_no] = indent
                    self.edits.append((start, start + len(indent), ""))
                elif not self.normalizing and self.tag_no in self.gaps:
                    inserted = self.gaps.pop(self.tag_no)
                    require(not indent and re.fullmatch(r"[ \t]+", inserted))
                    self.edits.append((start, start, inserted))
            elif self.normalizing:
                if "\n" in gap and INDENT.fullmatch(gap):
                    self.gaps[self.tag_no] = gap
                    self.edits.append((self.previous, pos, ""))
            elif self.tag_no in self.gaps:
                require(not gap, "Einrückung nur zwischen Tags möglich")
                self.edits.append((pos, pos, self.gaps.pop(self.tag_no)))
        return pos

    def handle_endtag(self, tag):
        pos = self._boundary()
        self.previous = self.source.index(">", pos) + 1
        self.after_svg = tag == "svg"

    def handle_starttag(self, tag, attrs):
        pos = self._boundary()
        self.after_svg = False
        raw = self.get_starttag_text()
        self.previous = pos + len(raw)
        match = TAG.match(raw)
        require(match is not None)
        for _ in attrs:
            match = ATTRIBUTE.match(raw, match.end())
            require(match is not None, "Attribut nicht eindeutig")
            self.attr_no += 1
            require(self.attr_no < 65536)
            if self.normalizing:
                value = match[3]
                if value and SIMPLE.fullmatch(value):
                    self.unquoted.add(self.attr_no)
                    self.edits.append(
                        (pos + match.start(3), pos + match.end(3), '"' + value + '"')
                    )
            elif self.attr_no in self.unquoted:
                value = match[1]
                require(
                    value
                    and SIMPLE.fullmatch(value)
                    and raw[match.end() : match.end() + 1]
                    in (" ", "\t", "\n", "\r", ">"),
                    "Attribut muss zitiert bleiben",
                )
                self.unquoted.remove(self.attr_no)
                self.edits.append(
                    (pos + match.start(1) - 1, pos + match.end(1) + 1, value)
                )

    handle_startendtag = handle_starttag

    def apply(self):
        chunks = []
        cursor = 0
        for start, end, value in self.edits:
            require(cursor <= start <= end)
            chunks.extend((self.source[cursor:start], value))
            cursor = end
        chunks.append(self.source[cursor:])
        result = "".join(chunks)
        require(len(result.encode()) <= MB, "Ausgabe zu groß")
        return result


def normalize(texts):
    pages, recipes = [], []
    for text in texts:
        parser = _Layout(text)
        page = parser.apply()
        recipe = {
            "sha256": _digest(page),
            "unquoted": sorted(parser.unquoted),
            "gaps": [list(pair) for pair in parser.gaps.items()],
        }
        require(restore(page, recipe) == text, "HTML nicht verlustfrei normalisierbar")
        pages.append(page)
        recipes.append(recipe)
    return pages, recipes


def restore(canonical, format_map):
    _validate(format_map)
    if format_map["sha256"] != _digest(canonical):
        return canonical
    parser = _Layout(canonical, format_map)
    require(not parser.gaps and not parser.unquoted, "Unbekannte Formatposition")
    return parser.apply()
