"""Turn "add the <component> from DONOR to my site" into a precise, file-level instruction, with no AI.

Study 2 used hand-written task prompts ("replace only src/Component/Navbar.jsx ..."). With the generic prompt, the
agent rendered a second navbar in App.jsx and later gutted every page to get rid of it (2026-11-11). This module finds
the same facts automatically:
  * donor_file: the donor's own component file (rag.find_component_files)
  * host_file:  the site's existing component of that role, preferring the one other files import (the one rendered)
  * importers:  where the host renders it, so the instruction can say "keep the file and its export; they stay as is"
"""
from __future__ import annotations

import re
from pathlib import Path

from . import rag
from .checks import _is_role
from .scanner import read, walk

CODE = {".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte"}
ROLES = [{"nav", "navbar", "navigation", "header", "topbar", "appbar", "menubar", "menu"},
         {"footer", "bottombar"}, {"sidebar", "drawer", "sidenav"}, {"hero", "banner", "jumbotron"}]
SKIP_DIRS = {"node_modules", ".git", "dist", "build", ".next", "out", "public", "coverage"}


def _words(component: str) -> set:
    kw = component.strip().lower().replace(" ", "")
    return next((r for r in ROLES if kw in r), {kw})


def _camel(stem: str) -> str:
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[-_ .]+", stem) if w)


def _files(root: Path) -> list:
    return [p for p in walk(root, CODE) if not (set(p.relative_to(root).parts) & SKIP_DIRS)]


def importers(root: Path, rel: str) -> list:
    """Files that import `rel` (by relative path) and render it as JSX."""
    root, target = Path(root), Path(rel)
    stem = target.stem if target.stem != "index" else target.parent.name
    out = []
    for p in _files(root):
        r = p.relative_to(root).as_posix()
        if r == rel:
            continue
        src = read(p, 200_000)
        for m in re.finditer(r"""import\s+(\{?\s*\w[\w\s,{}]*?\}?)\s+from\s+['"](\.{1,2}/[^'"]+)['"]""", src):
            spec = m.group(2)
            resolved = (p.parent / spec).resolve()
            want = (root / target).resolve()
            if resolved in (want, want.with_suffix(""), want.parent) or resolved.name == stem and resolved.parent == want.parent:
                names = re.findall(r"\w+", m.group(1))
                if any(re.search(r"<%s\b" % re.escape(n), src) for n in names):
                    out.append(r)
                break
    return sorted(set(out))


STRONG = {"nav", "navbar", "navigation", "header", "topbar", "appbar", "footer", "sidebar", "hero"}
WEAK_PREFIX = re.compile(r"^(Section|Page|Card|Modal|Dialog|Table|Form|Dropdown|Social|Theme|Mobile|Sub|Mega)")


_IMP = re.compile(r"""import\s+(?:type\s+)?([\w*\s,{}$]+?)\s+from\s+['"]((?:\.{1,2}|@|~)/[^'"]+)['"]""")
EXTS = ("", ".tsx", ".jsx", ".ts", ".js", "/index.tsx", "/index.jsx", "/index.ts", "/index.js")


def _resolve(files: dict, importer: str, spec: str) -> str:
    import posixpath
    if spec.startswith(("@/", "~/")):
        bases = ["src/" + spec[2:], spec[2:]]
    else:
        bases = [posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec))]
    for b in bases:
        for e in EXTS:
            if b + e in files:
                return b + e
    return ""


def _defining(files: dict, rel: str, name: str, seen=None) -> str:
    """Follow re-exports (export * from, export { A as B } from) to the file that defines `name`."""
    seen = seen or set()
    if rel in seen or rel not in files:
        return ""
    seen.add(rel)
    src = files[rel]
    if name == "default" and re.search(r"export\s+default\b(?!\s*\{)", src) and not re.search(r"export\s+\{\s*default\b[^}]*\}\s+from", src):
        return rel
    if name != "default" and (re.search(r"export\s+(?:default\s+)?(?:async\s+)?(?:function|const|let|class)\s+%s\b" % re.escape(name), src)
                              or re.search(r"export\s*\{[^}]*\b%s\b[^}]*\}\s*;?\s*$" % re.escape(name), src, re.M)):
        return rel
    for m in re.finditer(r"""export\s+(\*|\{[^}]*\})\s+from\s+['"]((?:\.{1,2}|@|~)/[^'"]+)['"]""", src):
        target = _resolve(files, rel, m.group(2))
        if not target:
            continue
        if m.group(1) == "*":
            hit = _defining(files, target, name, seen)
            if hit:
                return hit
            continue
        for part in m.group(1).strip("{} ").split(","):
            bits = [b.strip() for b in part.split(" as ")]
            if bits[-1] == name:
                return _defining(files, target, bits[0], seen) or target
    return ""


def _graph(root: Path) -> dict:
    """file -> local files it renders (default or named import, relative or @/ alias, used as <Name>)."""
    root = Path(root)
    files = {f.relative_to(root).as_posix(): read(f, 200_000) for f in _files(root)}
    graph = {}
    for rel, src in files.items():
        src = re.sub(r"/\*.*?\*/|//[^\n]*", "", src, flags=re.S)
        used = set(re.findall(r"<([A-Z][\w.]*)", src))
        used |= {u.split(".")[0] for u in used}
        out = []
        for m in _IMP.finditer(src):
            names = set(re.findall(r"\b([A-Z]\w*)\b", m.group(1).replace(" as ", " ")))
            if names & used:
                target = _resolve(files, rel, m.group(2))
                if target:
                    is_default = not m.group(1).strip().startswith("{")
                    for n in names & used:
                        out.append(_defining(files, target, "default" if is_default and n == m.group(1).split(",")[0].strip() else n) or target)
        graph[rel] = sorted(set(out))
    return graph


def _depths(graph: dict) -> dict:
    """Shortest render distance from a root (layout/App/main/_app) to every file."""
    depth = {r: 0 for r in graph if ROOTS.search(r)}
    for r in graph:   # every page is also an entry point (pages router, app router pages, src/pages in SPAs)
        if re.search(r"^(src/)?(pages|app)/.*\.(t|j)sx?$", r) and not re.search(r"(^|/)(api|_document)(/|\.)", r):
            depth.setdefault(r, 1)
    frontier = list(depth)
    while frontier:
        nxt = []
        for f in frontier:
            for g in graph.get(f, []):
                if g not in depth:
                    depth[g] = depth[f] + 1
                    nxt.append(g)
        frontier = nxt
    return depth


def _pick(root: Path, component: str) -> tuple:
    """(best file, files that render it). Ranking: a strong role word (Navbar, Header, Nav) over a weak one
    (DropdownMenu); not a page/section-level name (PageHeader, SectionHeader); not a ui/ primitive; closest to the
    root layout in the render graph; most places that render it; shallower path."""
    root, words = Path(root), _words(component)
    graph = _graph(root)
    depth = _depths(graph)
    users = {}
    for f, rendered in graph.items():
        for g in rendered:
            users.setdefault(g, []).append(f)
    cands = []
    for rel in graph:
        f = Path(rel)
        stem = f.stem if f.stem != "index" else f.parent.name
        name = _camel(stem)
        if not _is_role(name, words) or re.search(r"(test|spec|stories)\b", rel, re.I) or ROOTS.search(rel):
            continue
        if f.stem == "index" and f.suffix in (".ts", ".js"):   # a barrel re-exports; the real file is the candidate
            continue
        from .checks import _camel_words
        last = (_camel_words(name) or [name.lower()])[-1]
        strong = last in STRONG or name.lower() in STRONG
        weak = bool(WEAK_PREFIX.match(name)) or "/ui/" in f"/{rel}"
        used = sorted(set(users.get(rel, [])))
        cands.append(((strong, not weak, -depth.get(rel, 99), len(used), -len(f.parts)), rel, used))
    if not cands:
        return "", []
    cands.sort(reverse=True)
    return cands[0][1], cands[0][2]


def host_file(source: Path, component: str) -> tuple:
    """(path, files that render it) of the site's existing component of this role, or ("", [])."""
    return _pick(source, component)


ROOTS = re.compile(r"^((src/)?app/(\[[\w-]+\]/)?layout|(src/)?pages/_app|(src/)?App|(src/)?main|(src/)?index|(src/)?(components/)?(layouts?/)?([Ll]ayout|RootLayout|SiteLayout|MainLayout)\w*)\.(t|j)sx?$")


def donor_file(donor: Path, component: str) -> str:
    best, _ = _pick(donor, component)
    if best:
        return best
    files = [f for f in rag.find_component_files(Path(donor), component, limit=5) if Path(f).suffix in CODE]
    return files[0] if files else ""


def plan(source: Path, donor: Path, component: str) -> dict:
    host, used_in = host_file(source, component)
    return {"component": component, "donor_file": donor_file(donor, component), "host_file": host, "rendered_in": used_in}


def instruction(p: dict) -> str:
    c = p["component"].strip() or "navbar"
    lines = [f"Transfer the donor's {c} component into this existing site."]
    if p["donor_file"]:
        lines.append(f"Exact donor implementation: {p['donor_file']} (bring its child components, icons and styles with it).")
    if p["host_file"]:
        where = (f" It is rendered by {', '.join(p['rendered_in'][:6])}" + (" and others" if len(p["rendered_in"]) > 6 else "")
                 + "; leave those files exactly as they are.") if p["rendered_in"] else ""
        lines.append(f"Replace only the site's existing {c}: {p['host_file']}. Keep that file's name and its export so every "
                     f"place that renders it keeps working, and make it render the donor's {c}.{where} "
                     f"Do not render the {c} anywhere else; there must be exactly one on every page.")
    else:
        lines.append(f"The site has no {c} yet: render the donor's {c} exactly once, in the shared layout or root component.")
    lines.append(f"Keep the donor {c}'s own logo, links and styling. Do not port other donor sections.")
    lines.append("Do not edit, shorten, delete or replace any other page or component of the site, and never substitute a "
                 "placeholder for real content. In the site's existing stylesheets, only ADD rules: never remove or rename its "
                 "@keyframes, classes or CSS variables (its pages use them). Keep the host framework and React major version; "
                 "scope donor CSS so the rest of the site looks unchanged. Do not fetch or create backend services.")
    return "\n".join(lines)
