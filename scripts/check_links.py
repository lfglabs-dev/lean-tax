#!/usr/bin/env python3
"""Check the local links of the repository's Markdown files: the target file exists and a `#fragment` names a heading.

    python3 scripts/check_links.py

Links to http(s) and mailto are not fetched. Skips lean/.lake, .git and .work. Standard library only.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".lake", ".work", "node_modules"}
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|!\[[^\]]*\]\(([^)\s]+)\)")


def slug(heading: str) -> str:
    h = re.sub(r"`|\*|_(?=\w)|\[|\]\([^)]*\)", "", heading.strip().lower())
    h = re.sub(r"[^\w\- ]", "", h)
    return h.replace(" ", "-")


def anchors(path: Path):
    out, seen = set(), {}
    in_code = False
    for ln in path.read_text().splitlines():
        if ln.startswith("```"):
            in_code = not in_code
        m = None if in_code else re.match(r"#{1,6}\s+(.*?)\s*#*$", ln)
        if m:
            s = slug(m.group(1))
            n = seen.get(s, 0)
            seen[s] = n + 1
            out.add(s if n == 0 else f"{s}-{n}")
    return out


def main():
    bad = 0
    files = [p for p in sorted(ROOT.rglob("*.md")) if not SKIP & set(p.relative_to(ROOT).parts)]
    for md in files:
        text = re.sub(r"```.*?```", "", md.read_text(), flags=re.S)
        text = re.sub(r"`[^`\n]*`", "", text)
        for m in LINK.finditer(text):
            target = m.group(1) or m.group(2)
            if re.match(r"[a-z][a-z0-9+.-]*:", target):
                continue
            path, _, frag = target.partition("#")
            dest = md if not path else (md.parent / path).resolve()
            if not dest.exists():
                print(f"{md.relative_to(ROOT)}: missing {target}")
                bad += 1
            elif frag and dest.suffix == ".md" and frag.lower() not in anchors(dest):
                print(f"{md.relative_to(ROOT)}: no heading #{frag} in {dest.relative_to(ROOT)}")
                bad += 1
    print(f"checked {len(files)} Markdown files, {bad} broken link(s)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
