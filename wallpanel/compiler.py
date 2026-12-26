"""Static, bounded compiler. No template evaluation, I/O or client-side interpreter."""

import gzip
import hashlib
import html
import json
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from html.parser import HTMLParser

from . import selector_aliases, storage
from .storage import MB, decode, encode, require
from .stream import NAME

VERSION = "3.0.0"
ID = storage.ID
SEMVER = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
PIN = re.compile(f"({ID.pattern})@({SEMVER.pattern})")
RESERVED = {"dashboard", "slot", "fill", "if", "repeat"}
REPEAT_NAMES = {"index", "item", "item-alias", "item-icon", "item-label", "item-aria"}
BUILTINS = {"version", "variant", "instance"} | REPEAT_NAMES
OPTIONAL_ATTRIBUTES = {
    "wp-class": "class",
    "wp-id": "id",
    "wp-aria-label": "aria-label",
    "wp-aria-pressed": "aria-pressed",
    "wp-use-id": "href",
}
VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
EXPR = re.compile(r"{{([a-z][a-z0-9-]{0,47})}}")
ATTR = re.compile(r"""\s+([^\s/>'"=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?""")
SAFE_ATTR = re.compile(
    r"(?:data-[a-z0-9_-]+|aria-[a-z0-9-]+|id|class|title|alt|role|placeholder|for|value|name|lang|step|max|min)"
)
TOKEN = re.compile(r"--[a-z][a-z0-9-]{0,47}")
# No escapes, arbitrary functions, URLs, declaration separators or comments.
TOKEN_VALUE = re.compile(
    r"""(?:[a-zA-Z0-9#.,% _'"+-]|(?:rgb|rgba|hsl|hsla|var)\([a-zA-Z0-9#.,% _-]+\))+"""
)


def _identifier(name):
    require(isinstance(name, str) and ID.fullmatch(name), "Ungültiger Bezeichner")


def _list(values, pattern=ID):
    require(
        isinstance(values, list)
        and len(values) <= 256
        and all(isinstance(v, str) and pattern.fullmatch(v) for v in values)
        and len(set(values)) == len(values),
        "Ungültige oder doppelte Listeneinträge",
    )


def _tokens(values):
    require(isinstance(values, dict) and len(values) <= 128, "Ungültige Theme-Werte")
    for key, value in values.items():
        require(
            isinstance(key, str)
            and TOKEN.fullmatch(key)
            and isinstance(value, str)
            and 0 < len(value) <= 256
            and TOKEN_VALUE.fullmatch(value)
            and not any(c in value for c in "'\""),
            "Ungültige CSS-Variable",
        )
    return values


def _number(value):
    return (
        type(value) in (float, int) and -1e12 <= value <= 1e12 and math.isfinite(value)
    )


def _value(value, spec, *, from_html=False):
    kind = spec["type"]
    if kind in ("integer", "number"):
        if from_html:
            require(
                re.fullmatch(r"-?[0-9]{1,14}(?:\.[0-9]{1,12})?", value), "Zahl erwartet"
            )
            value = float(value) if "." in value else int(value)
        require(
            _number(value)
            and (kind == "number" or type(value) is int)
            and spec.get("min", -1e12) <= value <= spec.get("max", 1e12),
            "Zahl außerhalb des Bereichs",
        )
    elif kind == "boolean":
        if from_html:
            require(value in ("true", "false"), "true oder false erwartet")
            value = value == "true"
        require(type(value) is bool, "Boolescher Wert erwartet")
    else:
        require(
            isinstance(value, str) and len(value) <= 1024 and "\0" not in value,
            "Ungültiger Text",
        )
        if kind in ("alias", "action"):
            require(NAME.fullmatch(value), "Ungültige Bindung")
    require("enum" not in spec or value in spec["enum"], "Wert nicht freigegeben")
    return value


def _options(definition):
    options = definition.get("options", {})
    require(isinstance(options, dict) and len(options) <= 64, "Ungültige Optionen")
    options = options.copy()
    for field_name, kind in (("bindings", "alias"), ("actions", "action")):
        for name in definition.get(field_name, []):
            value = options.setdefault(name, {"type": kind, "required": True})
            require(
                isinstance(value, dict) and value.get("type") == kind,
                "Bindungstyp widersprüchlich",
            )
    for name, spec in options.items():
        _identifier(name)
        require(
            name not in BUILTINS
            and isinstance(spec, dict)
            and spec.keys() <= {"type", "default", "enum", "required", "min", "max"}
            and spec.get("type")
            in ("number", "integer", "string", "boolean", "alias", "action")
            and type(spec.get("required", False)) is bool,
            "Ungültige Optionsdefinition",
        )
        for bound in ("min", "max"):
            if bound in spec:
                require(
                    spec["type"] in ("integer", "number") and _number(spec[bound]),
                    "Unzulässige Grenze",
                )
        require(spec.get("min", -1e12) <= spec.get("max", 1e12), "Grenzen vertauscht")
        if "enum" in spec:
            choices = spec["enum"]
            require(
                isinstance(choices, list) and 0 < len(choices) <= 128,
                "Ungültige Auswahl",
            )
            for value in choices:
                _value(value, spec)
            require(len(choices) == len(set(choices)), "Doppelte Auswahl")
        if "default" in spec:
            _value(spec["default"], spec)
    return options


@dataclass(slots=True)
class Node:
    name: str
    attrs: dict
    children: list = field(default_factory=list)


def _directive(name, args):
    if name == "dashboard":
        require(args.keys() <= {"theme", "profile"}, "Unbekannte Dashboard-Option")
    elif name == "if":
        require(
            "test" in args and args.keys() <= {"test", "equals"},
            "Bedingung benötigt test",
        )
    elif name == "repeat":
        require(
            args.keys() in ({"items"}, {"count"}),
            "Wiederholung benötigt count oder items",
        )
    else:
        require(
            args.keys() == {"name"} or (name == "slot" and not args),
            "Ungültige Slot-Angaben",
        )


class Template(HTMLParser):
    """Keep original byte ranges, including whitespace, SVG case and character refs."""

    def __init__(self, source, names):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.names = names
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.pos = 0
        self.root = []
        self.levels = [self.root]
        self.stack = []
        self.count = 0
        try:
            self.feed(source)
            self.close()
        except (AssertionError, RecursionError) as error:
            raise ValueError("Fehlerhafte HTML-Syntax") from error
        require(not self.stack, "Nicht geschlossenes HTML-Element")
        self.flush(len(source))

    def source_offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def flush(self, end):
        if self.pos < end:
            static = self.source[self.pos : end]
            require("{{" not in static, "Ausdruck in unzulässigem Kontext")
            self.levels[-1].append(static)
        self.pos = end

    def expressions(self, raw):
        require("{{" not in EXPR.sub("", raw), "Ungültiger Template-Ausdruck")
        for match in EXPR.finditer(raw):
            require(match[1] in self.names, "Unbekannter Parameter " + match[1])

    def dynamic(self, raw, start):
        self.expressions(raw)
        for match in EXPR.finditer(raw):
            self.flush(start + match.start())
            self.levels[-1].append((match[1],))
            self.pos = start + match.end()

    def handle_data(self, data):
        if "{{" in data:
            require(
                self.cdata_elem in (None, "title", "textarea"),
                "Keine Parameter in Skript oder Stil",
            )
            self.dynamic(data, self.source_offset())

    def start(self, tag, attrs, closed):
        require(
            not closed or tag not in ("script", "style"),
            "Skript oder Stil benötigt ein End-Tag",
        )
        self.count += 1
        require(
            self.count <= 30000 and len(self.stack) < 96 and len(attrs) <= 128,
            "HTML-Limit erreicht",
        )
        raw = self.get_starttag_text()
        start = self.source_offset()
        args = dict(attrs)
        require(len(args) == len(attrs), "Doppeltes HTML-Attribut")
        if tag.startswith("wp-"):
            self.flush(start)
            self.pos = start + len(raw)
            name = tag[3:]
            _identifier(name)
            for key, value in attrs:
                _identifier(key)
                require(
                    value is not None and len(value) <= 1024,
                    "Attributwert fehlt oder zu lang",
                )
                self.expressions(value)
            if name in RESERVED:
                _directive(name, args)
            node = Node(name, args)
            self.levels[-1].append(node)
            if not closed:
                self.levels.append(node.children)
        elif "{{" in raw or not OPTIONAL_ATTRIBUTES.keys().isdisjoint(args):
            # Only inspect attributes of a tag already tokenized by HTMLParser.
            # Check its interpretation agrees before substituting into quoted values.
            pos = len(tag) + 1
            for key, value in attrs:
                match = ATTR.match(raw, pos)
                require(match and match[1].lower() == key, "Mehrdeutige Attributsyntax")
                pos = match.end()
                if key in OPTIONAL_ATTRIBUTES:
                    target = OPTIONAL_ATTRIBUTES[key]
                    if target == "href":
                        # Only local fragments in an SVG use element. Do not
                        # generalize SAFE_ATTR to dynamic URLs or HTML links.
                        require(
                            tag == "use"
                            and "svg" in self.stack
                            and "xlink:href" not in args
                            and all(
                                ancestor
                                in {"svg", "g", "symbol", "defs", "wp-if", "wp-repeat"}
                                for ancestor in self.stack[self.stack.index("svg") :]
                            ),
                            "Symbolverweis benötigt ein SVG-use ohne weiteren Verweis",
                        )
                    literal = match[2] or match[3] or ""
                    expr = EXPR.fullmatch(literal)
                    require(
                        expr and expr[1] in self.names and target not in args,
                        "Attribut benötigt einen einzelnen Parameter und ein eindeutiges Ziel",
                    )
                    self.flush(start + match.start())
                    self.levels[-1].append((expr[1], target))
                    self.pos = start + pos
                    continue
                for group in (2, 3):
                    literal = match[group]
                    if literal and "{{" in literal:
                        require(
                            SAFE_ATTR.fullmatch(key), "Parameter in unsicherem Attribut"
                        )
                        self.dynamic(literal, start + match.start(group))
        if not closed and tag not in VOID:
            self.stack.append(tag)

    def handle_starttag(self, tag, attrs):
        self.start(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self.start(tag, attrs, True)

    def handle_endtag(self, tag):
        require(self.stack and self.stack.pop() == tag, "Unerwartetes End-Tag " + tag)
        if tag.startswith("wp-"):
            start = self.source_offset()
            self.flush(start)
            self.pos = self.source.index(">", start) + 1
            self.levels.pop()


def _validate(d):
    require(
        isinstance(d, dict)
        and d.keys()
        <= {
            "id",
            "version",
            "name",
            "category",
            "template",
            "options",
            "bindings",
            "actions",
            "dependencies",
            "profiles",
            "variants",
            "files",
            "fragments",
            "selectorAliases",
            "lazy",
            "css",
            "js",
            "description",
            "documentation",
            "changelog",
            "tokens",
            "variantTokens",
        },
        "Unbekannte Komponenteneigenschaft",
    )
    for key in ("id", "category"):
        _identifier(d.get(key))
    require(
        d["id"] not in RESERVED
        and isinstance(d.get("version"), str)
        and SEMVER.fullmatch(d["version"])
        and isinstance(d.get("name"), str)
        and d["name"].strip()
        and len(d["name"]) <= 128,
        "Ungültige Komponentenkennung",
    )
    require(isinstance(d.get("template"), str), "HTML-Template fehlt")
    for key in ("description", "documentation", "changelog", "template", "css", "js"):
        value = d.get(key, "")
        require(
            isinstance(value, str) and len(value.encode()) <= MB,
            "Ungültiges Textfeld " + key,
        )
    for key in ("profiles", "variants", "bindings", "actions"):
        _list(d.get(key, []))
    _list(d.get("dependencies", []), PIN)
    _tokens(d.get("tokens", {}))
    variants = d.get("variantTokens", {})
    require(
        isinstance(variants, dict) and variants.keys() <= set(d.get("variants", [])),
        "Unbekannte Variante",
    )
    for values in variants.values():
        _tokens(values)
    files = d.get("files", {})
    require(
        isinstance(files, dict)
        and all(isinstance(k, str) and not k.endswith(".html") for k in files),
        "Ungültige Ressourcendatei",
    )
    storage.validate_files({"index.html": "", **files})
    fragments = d.get("fragments", {})
    require(
        isinstance(fragments, dict)
        and len(fragments) <= 256
        and not files.keys() & fragments.keys(),
        "Ungültige Fragmente",
    )
    size = 0
    for path, data in fragments.items():
        require(
            isinstance(path, str)
            and len(path) <= 180
            and storage.SOURCE.fullmatch(path)
            and path.endswith((".js", ".css"))
            and isinstance(data, str),
            "Ungültiger Fragmentpfad",
        )
        size += len(data.encode())
        require(size <= 16 * MB and len(data.encode()) <= MB, "Fragmentlimit erreicht")
    if "selectorAliases" in d:
        selector_aliases.validate(d["selectorAliases"], fragments)
    lazy = d.get("lazy", [])
    require(
        isinstance(lazy, list)
        and all(isinstance(k, str) and (k in files or k in fragments) for k in lazy)
        and len(lazy) == len(set(lazy)),
        "Lazy-Datei fehlt",
    )
    options = _options(d)
    tree = Template(d["template"], options.keys() | BUILTINS).root
    return options, tree


def validate_component(definition):
    """Validate a library record without resolving a specific dashboard's permissions."""
    _validate(definition)


def _string(value):
    return str(value).lower() if type(value) is bool else str(value)


def _substitute(value, scope):
    # Forward a parameter once. Never parse parameter data as source code.
    def replace(match):
        require(match[1] in scope, "Fehlende Option " + match[1])
        return _string(scope[match[1]])

    result = EXPR.sub(replace, value)
    require(len(result) <= 1024, "Attributwert zu lang")
    return result


def _rule(selector, values):
    if not values:
        return ""
    pairs = ";".join(k + ":" + v for k, v in sorted(values.items()))
    return selector + "{" + pairs + "}"


class ElementIndex(HTMLParser):
    """Match literal element IDs to the innermost emitting component at build time."""

    def __init__(self, source, boundaries, targets):
        super().__init__(convert_charrefs=False)
        self.starts = [0] + [m.end() for m in re.finditer("\n", source)]
        self.boundaries = iter(boundaries)
        self.next = next(self.boundaries, None)
        self.targets = targets
        self.owner = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        row, col = self.getpos()
        pos = self.starts[row - 1] + col
        while self.next and self.next[0] <= pos:
            self.owner = self.next[1]
            self.next = next(self.boundaries, None)
        ident = dict(attrs).get("id")
        if self.owner and ident and NAME.fullmatch(ident) and len(self.targets) < 4096:
            self.targets[ident] = self.owner if ident not in self.targets else None


STATIC_VALUE = re.compile(
    r"""(?:/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|url\([^)]*\))"""
    r"|(?<=[{;])[-a-z]+:(?P<call>var\((?P<token>--[a-z][a-z0-9-]{0,47})\))(?=[;}])",
    re.DOTALL,
)


class Build:
    def __init__(self, manifest, sources, library):
        self.manifest = manifest
        self.library = library
        self.pins = manifest.get("components", {})
        require(
            isinstance(self.pins, dict) and len(self.pins) <= 512,
            "Ungültige Versionsliste",
        )
        for key, version in self.pins.items():
            _identifier(key)
            require(
                isinstance(version, str) and SEMVER.fullmatch(version),
                "Ungültige Version",
            )
        self.readable = {
            r["alias"] for r in manifest.get("entities", []) if r.get("read")
        }
        self.readable.update(r["alias"] for r in manifest.get("aggregates", []))
        self.actions = {
            a["id"]
            for r in manifest.get("entities", [])
            if r.get("control")
            for a in r.get("actions", [])
        }
        self.links = manifest.get("instance_links", {})
        require(
            isinstance(self.links, dict) and len(self.links) <= 2048,
            "Ungültige Instanzbezüge",
        )
        for instance, link in self.links.items():
            require(
                isinstance(instance, str)
                and NAME.fullmatch(instance)
                and isinstance(link, dict)
                and link.keys() <= {"bindings", "actions"},
                "Ungültiger Instanzbezug",
            )
            for kind, allowed in (
                ("bindings", self.readable),
                ("actions", self.actions),
            ):
                entries = link.get(kind, [])
                _list(entries, NAME)
                require(
                    set(entries) <= allowed,
                    "Fehlende Freigabe für " + instance + "." + kind,
                )
        self.outputs = manifest.get("outputs", {})
        require(isinstance(self.outputs, dict), "Ungültige Fragmentziele")
        for name, mapping in self.outputs.items():
            _identifier(name)
            require(
                isinstance(mapping, dict) and 0 < len(mapping) <= 256,
                "Ungültige Pfadzuordnung",
            )
            for old, new in mapping.items():
                require(
                    all(
                        isinstance(path, str)
                        and len(path) <= 180
                        and storage.SOURCE.fullmatch(path)
                        and path.endswith((".js", ".css"))
                        for path in (old, new)
                    )
                    and old.rsplit(".", 1)[1] == new.rsplit(".", 1)[1],
                    "Unzulässiges Fragmentziel",
                )
        self.files = dict(sources)
        self.fragments = defaultdict(list)
        self.size = sum(len(decode(v)) for v in sources.values())
        self.versions = {}
        self.templates = {}
        self.dependencies = defaultdict(list)
        self.instances = []
        self.names = set()
        self.instance_bindings = {}
        self.lazy = set()
        self.scripts = []
        self.styles = []
        self.global_tokens = {}
        self.tokens = []
        self.overrides = manifest.get("instanceTokens", {})
        require(isinstance(self.overrides, dict), "Ungültige Instanzwerte")
        self.chunks = []
        self.length = 0
        self.work = 0
        self.removed = 0
        self.theme = self.profile = ""
        self.active = []
        self.owners = []
        self.targets = {}
        self.checked = set()
        self.source_bytes = 0

    def charge(self, length):
        self.size += length
        require(self.size <= 16 * MB, "Gesamtlimit überschritten")

    def include(self, name, version="", stack=()):
        _identifier(name)
        require(
            name not in stack and len(stack) < 32,
            "Zyklische oder zu tiefe Abhängigkeit " + name,
        )
        selected = self.pins.get(name) or self.versions.get(name)
        require(
            not version or not selected or selected == version,
            "Versionskonflikt " + name,
        )
        if not version and not selected:
            candidates = [
                k.split("@", 1)[1] for k in self.library if k.startswith(name + "@")
            ]
            require(
                len(candidates) == 1,
                "Komponente fehlt oder Version erforderlich: " + name,
            )
            selected = candidates[0]
        version = version or selected
        key = name + "@" + version
        require(key in self.library, "Fehlende Komponente " + key)
        if name in self.versions:
            require(self.versions[name] == version, "Versionskonflikt " + name)
            self.removed += 1
            return self.library[key]
        require(len(self.versions) < 512, "Komponentenlimit überschritten")
        d = self.library[key]
        options, tree = _validate(d)
        self.source_bytes += len(d["template"].encode())
        require(self.source_bytes <= 4 * MB, "Templates zu umfangreich")
        require(
            d["id"] == name and d["version"] == version, "Falscher Bibliotheksschlüssel"
        )
        require(
            not d.get("profiles") or self.profile in d["profiles"],
            "Inkompatibles Geräteprofil " + name,
        )
        self.versions[name] = version
        self.templates[name] = options, tree
        self.dependencies[name] = d.get("dependencies", []).copy()
        for pin in self.dependencies[name]:
            self.include(*pin.split("@"), (*stack, name))
        for path, data in d.get("files", {}).items():
            require(
                path not in self.fragments and self.files.get(path, data) == data,
                "Dateikonflikt " + path,
            )
            if path in self.files:
                self.removed += 1
            else:
                self.charge(len(decode(data)))
                self.files[path] = data
        remap = self.outputs.get(name, {})
        fragments = d.get("fragments", {})
        require(remap.keys() <= fragments.keys(), "Zuordnung ohne Fragment")
        require(
            len({remap.get(p, p) for p in fragments}) == len(fragments),
            "Mehrdeutige Fragmentzuordnung",
        )
        for original, code in fragments.items():
            path = remap.get(original, original)
            require(path not in self.files, "Fragmentkonflikt " + path)
            if aliases := d.get("selectorAliases", {}).get(self.profile):
                code = selector_aliases.render(code, aliases, set())
            self.charge(len(code.encode()))
            self.fragments[path].append(code)
        self.lazy.update(remap.get(p, p) for p in d.get("lazy", []))
        for key, target in (("js", self.scripts), ("css", self.styles)):
            if d.get(key):
                self.charge(len(d[key].encode()))
                target.append(d[key])
        return d

    def setup(self, wrapper):
        require(wrapper.keys() <= {"theme", "profile"}, "Unbekannte Dashboard-Option")
        for field_name in ("profile", "theme"):
            chosen = self.manifest.get(field_name, wrapper.get(field_name))
            if chosen is not None:
                _identifier(chosen)
                require(
                    wrapper.get(field_name, chosen) == chosen,
                    "Dashboard-Option widersprüchlich",
                )
                setattr(self, field_name, chosen)
        for field_name in ("theme", "profile"):
            chosen = getattr(self, field_name)
            if chosen:
                definition = self.include(chosen)
                require(
                    definition["category"] == field_name, "Unpassender Definitionstyp"
                )
                self.global_tokens.update(definition.get("tokens", {}))
        self.global_tokens.update(_tokens(self.manifest.get("tokens", {})))

    def write(self, text):
        self.length += len(text)
        require(self.length <= MB, "HTML-Ausgabe zu groß")
        self.chunks.append(text)

    def spend(self, count=1):
        self.work += count
        require(self.work <= 100000, "Expansionslimit erreicht")

    def render(self, nodes, scope, slots, depth=0):
        require(depth <= 48, "Verschachtelung zu tief")
        for node in nodes:
            self.spend()
            if isinstance(node, str):
                self.write(node)
                continue
            if isinstance(node, tuple):
                key = node[0]
                require(key in scope, "Fehlende Option " + key)
                value = html.escape(_string(scope[key]))
                if len(node) == 2:
                    target = node[1]
                    if target == "href":
                        require(NAME.fullmatch(value), "Ungültige Symbol-ID")
                        value = "#" + value
                    if value:
                        if target == "id":
                            require(NAME.fullmatch(value), "Ungültige Element-ID")
                        elif target == "aria-pressed":
                            require(
                                value in ("true", "false", "mixed", "undefined"),
                                "Ungültiger Tastenzustand",
                            )
                        self.write(f' {target}="{value}"')
                else:
                    self.write(value)
                continue
            self.spend(len(node.attrs))
            args = {k: _substitute(v, scope) for k, v in node.attrs.items()}
            if node.name == "if":
                test = args.get("test")
                require(
                    args.keys() <= {"test", "equals"} and test in scope,
                    "Ungültige Bedingung",
                )
                if _string(scope[test]) == args.get("equals", "true"):
                    self.render(node.children, scope, slots, depth + 1)
            elif node.name == "repeat":
                if args.keys() == {"count"}:
                    require(
                        re.fullmatch(r"[0-9]{1,3}", args["count"]), "Anzahl erwartet"
                    )
                    rows = range(int(args["count"]))
                else:
                    require(
                        args.keys() == {"items"},
                        "Wiederholung benötigt count oder items",
                    )
                    repeats = self.manifest.get("repeats", {})
                    require(isinstance(repeats, dict), "Ungültige Listen")
                    rows = repeats.get(args["items"])
                    require(isinstance(rows, list), "Ungültige Liste")
                require(len(rows) <= 256, "Zu viele Wiederholungen")
                self.spend(len(rows))
                records = bool(rows) and isinstance(rows[0], dict)
                seen = set()
                for i, item in enumerate(rows):
                    local = dict(scope, index=i)
                    if records:
                        self.record(item, local, seen)
                    else:
                        require(
                            isinstance(rows, range)
                            or isinstance(item, str)
                            and len(item) <= 1024,
                            "Ungültige Liste",
                        )
                        local["item"] = item
                    self.render(node.children, local, slots, depth + 1)
            elif node.name == "slot":
                require(args.keys() <= {"name"}, "Ungültiger Slot")
                key = args.get("name", "")
                if key in slots:
                    content, owner_scope, owner_slots = slots.pop(key)
                    self.render(content, owner_scope, owner_slots, depth + 1)
                else:
                    self.render(node.children, scope, slots, depth + 1)
            else:
                require(node.name not in RESERVED, "Unerwartete Anweisung " + node.name)
                self.component(node, args, scope, slots, depth)

    def record(self, item, scope, seen):
        """Expand one bounded, readable target. Never interpret record data as markup."""
        require(
            isinstance(item, dict)
            and {"alias", "icon", "label"}
            <= item.keys()
            <= {"alias", "icon", "label", "aria"}
            and all(
                isinstance(v, str) and len(v) <= 256 and "\0" not in v
                for v in item.values()
            ),
            "Ungültiger Listeneintrag",
        )
        key = item["alias"]
        require(
            key in self.readable and key not in seen,
            "Unbekanntes oder doppeltes Listenziel",
        )
        require(
            NAME.fullmatch(item["icon"]) and item["label"].strip(),
            "Symbol oder Beschriftung fehlt",
        )
        seen.add(key)
        scope.update({"item": key, "item-aria": ""})
        scope.update({"item-" + k: v for k, v in item.items()})
        if self.owners:
            owner = self.owners[-1]
            bindings = self.instance_bindings[owner]
            if key not in bindings:
                require(len(bindings) < 256, "Zu viele Bindungen")
                bindings.append(key)

    def component(self, node, args, scope, slots, depth):
        name = node.name
        require(name not in self.active, "Rekursive Komponente " + name)
        d = self.include(name, args.pop("version", ""))
        if self.active:
            deps = self.dependencies[self.active[-1]]
            pin = name + "@" + d["version"]
            if pin not in deps:
                deps.append(pin)
        options, tree = self.templates[name]
        instance = args.pop("instance", f"i{len(self.instances) + 1}")
        variants = d.get("variants", [])
        variant = args.pop("variant", variants[0] if variants else "")
        require(not variant or variant in variants, "Unbekannte Variante " + name)
        require(
            NAME.fullmatch(instance) and instance not in self.names,
            "Ungültige oder doppelte Instanz",
        )
        require(len(self.instances) < 2048, "Instanzlimit überschritten")
        self.names.add(instance)
        require(args.keys() <= options.keys(), "Unbekannte Option für " + name)
        values = {"instance": instance, "variant": variant, "version": d["version"]}
        bindings, actions = [], []
        for key, spec in options.items():
            if key in args:
                values[key] = _value(args[key], spec, from_html=True)
            elif "default" in spec:
                values[key] = spec["default"]
            else:
                require(not spec.get("required"), "Fehlende Option " + name + "." + key)
                continue
            if spec["type"] == "alias":
                require(
                    values[key] in self.readable,
                    "Lesefreigabe fehlt für " + name + "." + key,
                )
                bindings.append(values[key])
            if spec["type"] == "action":
                require(
                    values[key] in self.actions,
                    "Aktionsfreigabe fehlt für " + name + "." + key,
                )
                actions.append(values[key])
        tokens = {
            **d.get("tokens", {}),
            **d.get("variantTokens", {}).get(variant, {}),
            **_tokens(self.overrides.get(instance, {})),
        }
        if tokens:
            rule = _rule('[data-wp="' + instance + '"]', tokens)
            self.charge(len(rule))
            self.tokens.append(rule)
        link = self.links.get(instance, {})
        bindings = list(dict.fromkeys(bindings + link.get("bindings", [])))
        actions = list(dict.fromkeys(actions + link.get("actions", [])))
        self.instances.append(
            {
                "id": name,
                "version": d["version"],
                "instance": instance,
                "variant": variant,
                "bindings": bindings,
                "actions": actions,
                "overrides": sorted(args),
                "tokens": sorted(self.overrides.get(instance, {})),
            }
        )
        self.instance_bindings[instance] = bindings
        assigned = {}
        default = []
        for child in node.children:
            if isinstance(child, Node) and child.name == "fill":
                key = child.attrs.get("name")
                _identifier(key)
                require(
                    child.attrs.keys() == {"name"} and key not in assigned,
                    "Doppelter Slot",
                )
                assigned[key] = (child.children, scope, slots)
            else:
                default.append(child)
        if default:
            assigned[""] = (default, scope, slots)
        self.owners.append(instance)
        self.boundaries.append((self.length, instance))
        self.active.append(name)
        self.render(tree, values, assigned, depth + 1)
        self.active.pop()
        self.owners.pop()
        self.boundaries.append((self.length, self.owners[-1] if self.owners else None))
        require(
            not (assigned.keys() - {""})
            and (
                "" not in assigned
                or all(isinstance(c, str) and not c.strip() for c in default)
            ),
            "Unbenutzter Slot " + name,
        )

    def run(self):
        pages = [p for p in sorted(self.files) if p.endswith(".html")]
        pages.remove("index.html")
        for path in ["index.html", *pages]:
            raw = decode(self.files[path]).decode()
            nodes = Template(raw, {"profile", "theme"} | REPEAT_NAMES).root
            wrappers = [
                n for n in nodes if isinstance(n, Node) and n.name == "dashboard"
            ]
            require(
                len(wrappers) <= 1 and (not wrappers or path == "index.html"),
                "Mehrere Dashboard-Wurzeln",
            )
            if path == "index.html":
                self.setup(wrappers[0].attrs if wrappers else {})
            self.boundaries = []
            self.length = 0
            self.chunks = []
            for node in nodes:
                self.render(
                    node.children
                    if isinstance(node, Node) and node.name == "dashboard"
                    else [node],
                    {"profile": self.profile, "theme": self.theme},
                    {},
                )
            data = "".join(self.chunks).encode()
            if self.boundaries:
                ElementIndex(data.decode(), self.boundaries, self.targets)
            if path == "index.html" and "markup_format" in self.manifest:
                from .component_markup import restore

                recipe = self.manifest["markup_format"]
                restored = restore(data.decode(), recipe)
                self.format_changed = (
                    hashlib.sha256(data).hexdigest() != recipe["sha256"]
                )
                data = restored.encode()
            self.charge(len(data) - len(raw.encode()))
            self.files[path] = encode(data)
        require(
            (self.overrides.keys() | self.links.keys()) <= self.names,
            "Unbekannte Instanz für Theme-Werte oder Bezüge",
        )
        require(
            self.outputs.keys() <= self.versions.keys(),
            "Zuordnung ohne aktive Komponente",
        )
        for path, fragments in self.fragments.items():
            self.files[path] = encode("".join(fragments).encode())
        self.bundle(pages)
        self.check_cycles()
        require(self.lazy <= self.files.keys(), "Lazy-Paket fehlt")
        return self.files

    def check_cycles(self):
        def visit(name, path):
            require(name not in path and len(path) < 48, "Abhängigkeitszyklus " + name)
            if name in self.checked:
                return
            for dep in self.dependencies[name]:
                visit(dep.split("@")[0], path + (name,))
            self.checked.add(name)

        for name in self.versions:
            visit(name, ())

    def fold_theme(self):
        # Explicitly opt in only for literal, global, whole-declaration tokens.
        # Fail closed on local variables, fallbacks and computed references.
        require(
            not self.tokens and not self.styles,
            "Statisches Theme benötigt globale Dateiregeln",
        )
        values = self.global_tokens
        require(
            values
            and all(
                k.startswith("--wp-") and "var(" not in v.lower()
                for k, v in values.items()
            ),
            "Statisches Theme benötigt direkte Werte",
        )
        for path, data in list(self.files.items()):
            if not path.endswith(".css"):
                continue
            css = decode(data).decode()
            result = []
            offset = 0
            remaining = MB
            for match in STATIC_VALUE.finditer(css):
                key = match["token"]
                if key is None or not key.startswith("--wp-"):
                    continue
                require(key in values, "Fehlender statischer Wert " + key)
                remaining -= match.start("call") - offset + len(values[key])
                require(remaining >= 0, "Statisches Stylesheet zu groß")
                result.extend((css[offset : match.start("call")], values[key]))
                offset = match.end("call")
            result.append(css[offset:])
            output = "".join(result)
            require(
                "--wp-" not in re.sub(r"/\*.*?\*/", "", output, flags=re.DOTALL),
                "Dynamische CSS-Referenz im statischen Theme",
            )
            self.files[path] = encode(output.encode())

    def bundle(self, pages):
        tags = ""
        mini = self.manifest.get("minify", False)
        require(type(mini) is bool, "minify muss boolesch sein")
        if mini:
            for index, code in enumerate(self.styles):
                self.styles[index], count = _deduplicate(code)
                self.removed += count
        static = self.manifest.get("static_theme", False)
        require(type(static) is bool, "static_theme muss boolesch sein")
        if static:
            self.fold_theme()
        variables = (
            "" if static else _rule(":root", self.global_tokens) + "".join(self.tokens)
        )
        if variables and "style.css" in self.fragments:
            # Merge into the existing initial stylesheet without another network request.
            self.files["style.css"] = encode(
                variables.encode() + decode(self.files["style.css"])
            )
            variables = ""
        styles = variables + "\n".join(self.styles)
        for path, code, tag in (
            ("wp-bundle.css", styles, '<link rel="stylesheet" href="wp-bundle.css">'),
            (
                "wp-bundle.js",
                "\n;\n".join(self.scripts),
                '<script defer src="wp-bundle.js"></script>',
            ),
        ):
            if code:
                require(path not in self.files, "Reservierter Dateiname " + path)
                require(len(code.encode()) <= MB, "Komponentenpaket zu groß")
                self.files[path] = encode(code.encode())
                tags += tag
        if tags:
            for path in ["index.html", *pages]:
                source = decode(self.files[path]).decode()
                finder = Head()
                finder.feed(source)
                finder.close()
                if finder.position:
                    line, col = finder.position
                    offset = (
                        sum(len(s) + 1 for s in source.split("\n")[: line - 1]) + col
                    )
                else:
                    # Keep standards mode even in documents without a head.
                    offset = 0
                    if finder.root is not None:
                        line, col, width = finder.root
                        offset = (
                            sum(len(s) + 1 for s in source.split("\n")[: line - 1])
                            + col
                            + width
                        )
                self.files[path] = encode(
                    (source[:offset] + tags + source[offset:]).encode()
                )
        if mini:
            for path, data in self.files.items():
                if path.endswith((".css", ".js", ".html")):
                    source = _minimize(path, decode(data).decode())
                    if path.endswith(".css"):
                        source, count = _deduplicate(source)
                        self.removed += count
                    self.files[path] = encode(source.encode())


class Head(HTMLParser):
    position = None
    root = None

    def handle_starttag(self, tag, attrs):
        if tag == "html":
            self.root = (*self.getpos(), len(self.get_starttag_text()))

    def handle_endtag(self, tag):
        if tag == "head":
            self.position = self.getpos()


def _minimize(path, source):
    """Conservative opt-in. Preserve line breaks (ASI), template strings and selectors."""
    if path.endswith(".html"):
        # Whitespace after the document is also a DOM node. Only shorten the
        # declaration and the whitespace immediately before the root element.
        return re.sub(
            r"\A\s*<!doctype\s+html\s*>\s*(?=<html\b)",
            "<!doctype html>",
            source,
            flags=re.IGNORECASE,
        )
    if path.endswith(".js") and "`" not in source and "\\" not in source:
        return re.sub(r"^[ \t]+", "", source, flags=re.MULTILINE).strip(" \r\n\t")
    if path.endswith(".css") and "\\" not in source:
        # Keep newlines and space in selectors, functions and declaration values.
        source = re.sub(r"^([ \t]+)(?=[.#@:a-zA-Z])", "", source, flags=re.MULTILINE)
    return source.strip(" \r\n\t")


def _deduplicate(source):
    # Only ordinary top-level style rules in an unambiguous CSS subset.
    # Do not move declarations, combine selectors or enter @-rule contexts.
    if any(ch in source for ch in """@/'"\\"""):
        return source, 0
    rules = []
    pos = count = 0
    previous = None
    for match in re.finditer(r"[{}]", source):
        if match[0] == "{":
            if previous == "{":
                return source, 0
        else:
            if previous != "{":
                return source, 0
            rule = source[pos : match.end()]
            if rules and rules[-1].strip() == rule.strip():
                count += 1
            else:
                rules.append(rule)
            pos = match.end()
        previous = match[0]
    if previous == "{" or source[pos:].strip():
        return source, 0
    return "".join(rules) + source[pos:], count


def _sizes(files, lazy):
    sizes = {
        "html": 0,
        "js": 0,
        "css": 0,
        "assets": 0,
        "total": 0,
        "gzip": 0,
        "initial": 0,
        "initial_gzip": 0,
    }
    assets = {}
    seen = {}
    warnings = []
    hashes = {}
    for path in sorted(files):
        data = decode(files[path])
        digest = hashlib.sha256(data).hexdigest()
        hashes[path] = digest
        kind = path.split(".")[-1] if storage.SOURCE.fullmatch(path) else "assets"
        size = len(data)
        transfer = (
            len(gzip.compress(data, compresslevel=5, mtime=0))
            if kind != "assets" and size > 512
            else size
        )
        sizes[kind] += size
        sizes["total"] += size
        sizes["gzip"] += transfer
        if path not in lazy:
            sizes["initial"] += size
            sizes["initial_gzip"] += transfer
        if kind == "assets":
            assets[path] = size
            if digest in seen:
                warnings.append(
                    "Identischer Inhalt unter verschiedenen Pfaden: "
                    + path
                    + " / "
                    + seen[digest]
                )
            seen[digest] = path
    return sizes, assets, hashes, warnings


def compile_dashboard(manifest, files, library, revision=0):
    """Compile a snapshot. All inputs are read-only. Errors abort before publication."""
    start = time.perf_counter()
    timestamp = int(time.time())
    storage.validate(manifest, files)
    build = Build(manifest, files, library)
    output = build.run()
    storage.validate_files(output)
    sizes, assets, hashes, warnings = _sizes(output, build.lazy)
    if getattr(build, "format_changed", False):
        warnings.append("HTML geändert. Historische Formatierung nicht übernommen.")
    report = {
        "dashboard": manifest["id"],
        "revision": revision,
        "compiler": VERSION,
        "timestamp": timestamp,
        "theme": build.theme,
        "static_theme": manifest.get("static_theme", False),
        "profile": build.profile,
        "versions": build.versions,
        "outputs": build.outputs,
        "instances": build.instances,
        "elements": build.targets,
        "dependencies": dict(build.dependencies),
        "assets": assets,
        "hashes": hashes,
        "removed": build.removed,
        "unused": sorted(
            set(library) - {k + "@" + v for k, v in build.versions.items()}
        ),
        "sizes": sizes,
        "lazy": sorted(build.lazy),
        "warnings": warnings,
        "errors": [],
        "digest": hashlib.sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest(),
        "duration_ms": round((time.perf_counter() - start) * 1000, 3),
    }
    return output, report


class Layout(Template):
    """Edit complete calls in the dashboard source, never the expanded file."""

    def __init__(self, source):
        self.parents = []
        self.calls = []
        super().__init__(source, {"profile", "theme"} | REPEAT_NAMES)

    def start(self, tag, attrs, closed):
        start = self.source_offset()
        super().start(tag, attrs, closed)
        call = None
        if tag.startswith("wp-") and tag[3:] not in RESERVED:
            require(len(self.calls) < 2048, "Zu viele Aufrufe")
            call = {
                "id": tag[3:],
                "instance": dict(attrs).get("instance", ""),
                "start": start,
                "end": self.pos,
                "parent": self.parents[-1][0] if self.parents else -1,
            }
            self.calls.append(call)
        if not closed and tag not in VOID:
            self.parents.append((start, call))

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        _, call = self.parents.pop()
        if call is not None:
            call["end"] = self.pos

    def change(self, index, action):
        require(type(index) is int and 0 <= index < len(self.calls))
        call = self.calls[index]
        s = self.source
        if action == "remove":
            return s[: call["start"]] + s[call["end"] :]
        require(action in ("up", "down"))
        siblings = [c for c in self.calls if c["parent"] == call["parent"]]
        target = siblings.index(call) + (-1 if action == "up" else 1)
        require(0 <= target < len(siblings), "Kein benachbarter Aufruf")
        a, b = sorted((call, siblings[target]), key=lambda c: c["start"])
        return (
            s[: a["start"]]
            + s[b["start"] : b["end"]]
            + s[a["end"] : b["start"]]
            + s[a["start"] : a["end"]]
            + s[b["end"] :]
        )


def edit_layout(data, action, index):
    raw = decode(data)
    require(len(raw) <= MB, "HTML zu groß")
    layout = Layout(raw.decode())
    if action != "list":
        layout = Layout(layout.change(index, action))
    return {"source": encode(layout.source.encode()), "calls": layout.calls}
