"""Small opt-in grammar for class names in complete, flat CSS rule groups."""

import re

from .storage import ID, require

NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,47}")
ATOM = re.compile(
    r"""(?P<cls>\.[a-zA-Z][\w-]*)|\#[a-zA-Z][\w-]*"""
    r"""|\[[a-zA-Z][\w-]*(?:=(?:[\w-]+|"[^"\\\r\n]*"|'[^'\\\r\n]*'))?\]"""
    r"""|:(?:active|enabled|disabled|after|before)\b"""
    r"""|:not\((?P<neg>\.[a-zA-Z][\w-]*|\[hidden\])\)""",
    re.ASCII,
)
SEPARATOR = re.compile(r"\s*[,>+~]\s*|\s+")
# Quoted text and comments are opaque even if they contain braces.
BLOCK_TOKEN = re.compile(
    r"""/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\\.|/\*|[{}()"']""", re.DOTALL
)


def selector(head, aliases, names):
    """Parse compound selectors one token at a time, without replacement in values."""
    require(0 < len(head) <= 1024, "Ungültige Selektorlänge")
    start = pos = 0
    pieces = []
    while pos < len(head):
        mark = pos
        tag = NAME.match(head, pos)
        if tag:
            pos = tag.end()
        while token := ATOM.match(head, pos):
            group = token.lastgroup
            if group and token[group].startswith("."):
                name = token[group][1:]
                names.add(name)
                if name in aliases:
                    pieces.extend((head[start : token.start(group) + 1], aliases[name]))
                    start = token.end(group)
            pos = token.end()
        require(pos > mark, "Nicht unterstützter Alias-Selektor")
        if pos < len(head):
            sep = SEPARATOR.match(head, pos)
            require(sep and sep.end() < len(head), "Ungültige Selektorverknüpfung")
            pos = sep.end()
    pieces.append(head[start:])
    return "".join(pieces)


def render(css, aliases, names):
    require(len(css.encode()) <= 65536, "CSS-Aliasfragment zu groß")
    count = start = parens = 0
    inside = False
    parts = []
    for token in BLOCK_TOKEN.finditer(css):
        t = token[0]
        require(t not in ('"', "'", "/*"), "Unvollständiger CSS-Text")
        if t == "(":
            parens += 1
        elif t == ")":
            parens -= 1
            require(parens >= 0, "Ungültige CSS-Klammer")
        elif t == "{":
            require(
                not parens and not inside and count < 128,
                "Nur flache CSS-Regelgruppen erlaubt",
            )
            parts.append(selector(css[start : token.start()].strip(), aliases, names))
            # Retain exact whitespace on both sides of the selector.
            head = css[start : token.start()]
            parts[-1] = (
                head[: len(head) - len(head.lstrip())]
                + parts[-1]
                + head[len(head.rstrip()) :]
            )
            inside = True
            start = token.start()
            count += 1
        elif t == "}":
            require(inside and not parens, "Fehlender Regelanfang")
            parts.append(css[start : token.end()])
            start = token.end()
            inside = False
    require(
        count and not parens and not inside and not css[start:].strip(),
        "Unvollständige CSS-Regelgruppe",
    )
    return "".join(parts) + css[start:]


def validate(profiles, fragments):
    require(
        isinstance(profiles, dict)
        and 1 <= len(profiles) <= 8
        and len(fragments) == 1
        and next(iter(fragments)).endswith(".css"),
        "Klassenaliase benötigen ein CSS-Fragment",
    )
    names = set()
    render(next(iter(fragments.values())), {}, names)
    for profile, mapping in profiles.items():
        require(
            isinstance(profile, str)
            and ID.fullmatch(profile)
            and isinstance(mapping, dict)
            and 1 <= len(mapping) <= 32
            and all(
                isinstance(s, str) and NAME.fullmatch(s)
                for s in (*mapping, *mapping.values())
            ),
            "Ungültige Selektorzuordnung",
        )
        targets = set(mapping.values())
        require(
            mapping.keys() <= names
            and len(targets) == len(mapping)
            and not targets & names,
            "Fehlende oder kollidierende CSS-Klasse",
        )
