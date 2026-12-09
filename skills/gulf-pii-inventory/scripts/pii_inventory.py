import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

VOCAB_FILE = Path(__file__).resolve().parent.parent / "vocab" / "entities.json"
EXTENSIONS = {
    ".sql": "database",
    ".prisma": "database",
    ".xml": "database or config",
    ".yaml": "config",
    ".yml": "config",
    ".json": "config or schema",
    ".graphql": "api schema",
    ".proto": "api schema",
    ".kt": "code model",
    ".java": "code model",
    ".py": "code model",
    ".ts": "code model",
    ".js": "code model",
    ".go": "code model",
    ".cs": "code model",
}
DEFAULT_EXCLUDES = {".git", "node_modules", "build", "dist", "target", ".venv", "vendor", "__pycache__", ".gradle", ".idea"}
MAX_BYTES = 1_000_000
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*")
CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
DISCLAIMER = (
    "Name-based inventory of personal-data fields. Not legal advice and not a compliance assessment under the Saudi PDPL, "
    "UAE PDPL or any other law. Values are not inspected."
)


def tokens(identifier):
    parts = []
    for chunk in re.split(r"[_\-]+", identifier):
        parts.extend(t.lower() for t in CAMEL.findall(chunk))
    return parts


def load_vocab(path=VOCAB_FILE):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = []
    for e in data["entries"]:
        seqs = [tuple(tokens(k)) for k in e["keywords"]]
        entries.append((e, seqs))
    return entries


def contains(seq, sub):
    n = len(sub)
    return any(tuple(seq[i : i + n]) == sub for i in range(len(seq) - n + 1))


def classify(identifier, vocab):
    toks = tokens(identifier)
    if not toks:
        return None
    for entry, seqs in vocab:
        for s in seqs:
            if s and contains(toks, s):
                return entry
    return None


def iter_files(root, excludes):
    root = Path(root)
    if root.is_file():
        yield root
        return
    for path in sorted(root.rglob("*")):
        if any(part in excludes for part in path.relative_to(root).parts[:-1]):
            continue
        if path.is_file() and path.suffix.lower() in EXTENSIONS:
            yield path


def scan(root, vocab, entities=None, excludes=DEFAULT_EXCLUDES):
    hits = []
    base = Path(root)
    for path in iter_files(root, excludes):
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        seen = set()
        for lineno, line in enumerate(content.splitlines(), 1):
            for m in IDENT.finditer(line):
                ident = m.group(0)
                entry = classify(ident, vocab)
                if entry is None:
                    continue
                ents = entry["entities"]
                if entities and not set(ents) & entities:
                    continue
                key = (lineno, ident.lower())
                if key in seen:
                    continue
                seen.add(key)
                rel = path.relative_to(base) if base.is_dir() else path.name
                hits.append(
                    {
                        "file": str(rel),
                        "line": lineno,
                        "identifier": ident,
                        "entities": ents,
                        "origin": entry["origin"],
                        "layer": EXTENSIONS[path.suffix.lower()],
                    }
                )
    return hits


def group(hits):
    by_entity = defaultdict(list)
    for h in hits:
        by_entity["/".join(h["entities"])].append(h)
    return dict(sorted(by_entity.items()))


def render_markdown(root, hits):
    lines = ["# Personal data field inventory", "", DISCLAIMER, "", f"Scanned: {root}", f"Matches: {len(hits)}", ""]
    for entity, items in group(hits).items():
        files = sorted({i["file"] for i in items})
        lines.append(f"## {entity}")
        lines.append("")
        lines.append(f"Origin of entity name: {items[0]['origin']}")
        lines.append(f"Matches: {len(items)} in {len(files)} files")
        lines.append("")
        for i in items:
            lines.append(f"- {i['file']}:{i['line']} `{i['identifier']}` ({i['layer']})")
        lines.append("")
    lines.append("## Not checked")
    lines.append("")
    for item in [
        "values stored in data (only declared names are matched)",
        "logs, backups, analytics and third-party systems",
        "data flows, retention, consent and cross-border transfer",
    ]:
        lines.append(f"- {item}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Inventory personal-data field names in a codebase")
    ap.add_argument("path", nargs="?", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--markdown", metavar="FILE")
    ap.add_argument("--entities")
    ap.add_argument("--exclude")
    ap.add_argument("--vocab", default=str(VOCAB_FILE))
    args = ap.parse_args(argv)
    if not Path(args.path).exists():
        print(f"path not found: {args.path}", file=sys.stderr)
        return 2
    try:
        vocab = load_vocab(args.vocab)
    except (OSError, ValueError, KeyError) as exc:
        print(f"cannot read vocabulary: {exc}", file=sys.stderr)
        return 2
    entities = {e.strip() for e in args.entities.split(",") if e.strip()} if args.entities else None
    excludes = set(DEFAULT_EXCLUDES) | ({e.strip() for e in args.exclude.split(",")} if args.exclude else set())
    hits = scan(args.path, vocab, entities, excludes)
    if args.markdown:
        Path(args.markdown).write_text(render_markdown(args.path, hits), encoding="utf-8")
    if args.json:
        print(json.dumps({"disclaimer": DISCLAIMER, "matches": hits}, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(args.path, hits), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
