"""Does the transferred navbar carry the donor navbar's own labels (link texts, brand)? Deterministic, no AI.

The task asks the agent to keep "the donor navbar's own logo, links and styling". Styling is covered by the browser
check (v10: is it styled at all?); this module covers the words: it reads the donor component and the local data files
it imports, collects the labels a person would see (JSX text and label/name/title/text values), and measures how many
of them are visible in the rendered navbar.

Rule (fixed before it was evaluated on any labelled result): fail when the donor has at least MIN_LABELS labels and
fewer than MIN_RECALL of them are visible in the transferred navbar at desktop width.
"""
from __future__ import annotations

import re
from pathlib import Path

MIN_LABELS, MIN_RECALL = 3, 0.5
_JSX_TEXT = re.compile(r">\s*([A-Za-z][^<>{}\n]{0,40}?)\s*<")
_KEYED = re.compile(r"""\b(?:label|name|title|text|brand|logo)\s*:\s*["'`]([^"'`\n]{1,40})["'`]""")
_IMPORT = re.compile(r"""import\s+[^'"]*?from\s+['"]((?:\.{1,2}|@|~)/[^'"]+)['"]""")
_EXTS = ("", ".ts", ".tsx", ".js", ".jsx", ".json", "/index.ts", "/index.tsx", "/index.js")
_NOISE = re.compile(r"^(?:https?:|/|#|\.|[a-z]+(?:-[a-z0-9]+)+$)")   # urls, paths, kebab-case class or ids


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _resolve(donor: Path, src: Path, spec: str) -> Path | None:
    if spec.startswith(("@/", "~/")):
        bases = [donor / spec[2:], donor / "src" / spec[2:]]
    else:
        bases = [(src.parent / spec)]
    for b in bases:
        for e in _EXTS:
            p = Path(str(b) + e)
            if p.is_file() and donor in p.resolve().parents:
                return p
    return None


def donor_labels(donor: Path, component_file: str) -> list:
    """Labels visible in the donor navbar: from its component and the local modules it imports (one level)."""
    donor = Path(donor).resolve()
    main = donor / component_file
    if not main.is_file():
        return []
    files = [main] + [p for spec in _IMPORT.findall(main.read_text(errors="ignore"))
                      if (p := _resolve(donor, main, spec)) and p.stat().st_size < 60_000]
    out = []
    for i, f in enumerate(files):
        t = re.sub(r"/\*.*?\*/|//[^\n]*", "", f.read_text(errors="ignore"), flags=re.S)
        found = _KEYED.findall(t) + (_JSX_TEXT.findall(t) if i == 0 else [])   # JSX text only from the navbar itself
        for s in found:
            s = " ".join(s.split())
            if 2 <= len(norm(s)) <= 30 and not _NOISE.match(s) and not s.startswith(("use ", "&")):
                out.append(s)
    seen, labels = set(), []
    for s in out:
        if norm(s) not in seen:
            seen.add(norm(s))
            labels.append(s)
    return labels[:40]


def resemblance(labels: list, visible_texts: list) -> dict:
    """Share of donor labels found in the navbar's visible link texts (substring match after normalising)."""
    vis = [norm(v) for v in visible_texts if norm(v)]
    blob = "|".join(vis)
    hit = [l for l in labels if norm(l) and norm(l) in blob]
    recall = len(hit) / len(labels) if labels else None
    ok = None if len(labels) < MIN_LABELS else recall >= MIN_RECALL
    return {"labels": len(labels), "found": len(hit), "recall": None if recall is None else round(recall, 3),
            "missing": [l for l in labels if l not in hit][:8], "pass": ok}
