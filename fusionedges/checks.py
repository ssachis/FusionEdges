"""Static checks of a migration result (no browser needed).

pages     every source page has a page/route in the output
text      share of the source's visible text blocks found in the output code
links     internal ".html" links left in the output (should be 0 after a migration)
assets    images/icons/fonts the source uses that are missing from the output
styles    style transfer: source CSS rules carried over (should be low) and donor style files kept;
          migration only: source CSS rules carried over (should be high)
build     output builds (when a build is available)
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from pathlib import Path

from .analyzer import parse_css
from .scanner import read, walk

CODE = {".html", ".htm", ".js", ".jsx", ".ts", ".tsx", ".mdx", ".md", ".vue", ".svelte", ".astro", ".json"}
STYLE = {".css", ".scss", ".sass", ".less"}
IMG = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".avif", ".woff", ".woff2", ".ttf", ".otf", ".mp4"}


class _Text(HTMLParser):
    BLOCK_SKIP = {"script", "style", "head", "noscript", "svg", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip, self.parts = 0, []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCK_SKIP:
            self.skip += 1
        for k, v in attrs:
            if k in ("alt", "placeholder", "title", "aria-label") and v and not self.skip:
                self.parts.append(v)

    def handle_endtag(self, tag):
        if tag in self.BLOCK_SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data)


def _norm(s: str) -> str:
    s = html.unescape(s)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def source_pages(source: Path) -> list:
    return sorted(p.relative_to(source).as_posix() for p in walk(source, {".html", ".htm"})
                  if not p.name.startswith(("_", ".")) and "node_modules" not in p.parts)


def expected_route(page: str) -> str:
    r = re.sub(r"\.html?$", "", page)
    r = re.sub(r"(^|/)index$", "", r)
    return "/" + r.strip("/")


def output_routes(out: Path) -> set:
    routes = set()
    for app in ("app", "src/app"):
        base = out / app
        if base.is_dir():
            for p in base.rglob("page.*"):
                if p.suffix in (".tsx", ".jsx", ".ts", ".js", ".mdx"):
                    segs = [s for s in p.parent.relative_to(base).parts if not (s.startswith("(") and s.endswith(")"))]
                    routes.add("/" + "/".join(segs))
    for pages in ("pages", "src/pages"):
        base = out / pages
        if base.is_dir():
            for p in base.rglob("*"):
                if p.suffix in (".tsx", ".jsx", ".ts", ".js", ".mdx", ".astro", ".vue") and \
                        not p.name.startswith("_") and "api" not in p.relative_to(base).parts:
                    r = p.relative_to(base).with_suffix("").as_posix()
                    r = re.sub(r"(^|/)index$", "", r)
                    routes.add("/" + r.strip("/"))
    for p in walk(out, {".html", ".htm"}):  # static html output
        if "public" not in p.relative_to(out).parts and not (out / "package.json").exists():
            routes.add(expected_route(p.relative_to(out).as_posix()))
    # client-side routers: <Route path="/about"> or { path: "/about" }
    for p in walk(out, {".jsx", ".tsx", ".js", ".ts"}):
        for m in re.finditer(r"""path\s*[:=]\s*\{?\s*["'](/[^"']*)["']""", read(p)):
            routes.add(m.group(1).rstrip("/") or "/")
    return routes


def _corpus(out: Path) -> str:
    parts = []
    for p in walk(out, CODE):
        if p.name in ("package.json", "package-lock.json", "tsconfig.json"):
            continue
        parts.append(read(p))
    return _norm(" ".join(parts))


def _source_refs(source: Path) -> set:
    refs = set()
    for p in walk(source, {".html", ".htm"}):
        t = read(p)
        refs |= set(re.findall(r"""<(?:img|source|video|link)[^>]+(?:src|href|srcset)=["']([^"' ]+)""", t, re.I))
        refs |= set(re.findall(r"""url\(\s*['"]?([^'")]+)""", t))
    for p in walk(source, STYLE):
        refs |= set(re.findall(r"""url\(\s*['"]?([^'")]+)""", read(p)))
    names = set()
    for r in refs:
        if r.startswith(("http:", "https:", "//", "data:", "#")):
            continue
        name = r.split("?")[0].split("#")[0].rstrip("/").split("/")[-1]
        if Path(name).suffix.lower() in IMG and (any(source.rglob(name))):
            names.add(name)
    return names


def _class_rules(root: Path, exclude_dirs=("node_modules",)) -> set:
    sels = set()
    for p in walk(root, STYLE):
        rules, _ = parse_css(read(p))
        sels |= {r["selector"] for r in rules if r["classes"]}
    return sels


def run_checks(source: Path, donor: Path, out: Path, migration: bool, style: bool, build: dict,
               donor_style_files: list) -> dict:
    source, donor, out = Path(source), Path(donor), Path(out)
    res = {}

    pages = source_pages(source)
    routes = output_routes(out)
    missing = []
    for pg in pages:
        r = expected_route(pg)
        if r not in routes and not any(x.rsplit("/", 1)[-1] == r.rsplit("/", 1)[-1] and r != "/" for x in routes):
            missing.append(f"{pg} -> {r}")
    res["pages"] = {"label": "Every source page has a route", "total": len(pages), "missing": missing,
                    "value": f"{len(pages) - len(missing)}/{len(pages)}",
                    "pass": None if not pages else not missing}

    corpus = _corpus(out)
    blocks, seen = [], set()
    for pg in pages:
        tp = _Text()
        try:
            tp.feed(read(source / pg))
        except Exception:
            continue
        for part in tp.parts:
            n = _norm(part)
            if len(n.split()) >= 2 and n not in seen:
                seen.add(n)
                blocks.append((pg, part.strip()[:120], n))
    found = [b for b in blocks if b[2] in corpus]
    lost = [f"{b[0]}: “{b[1]}”" for b in blocks if b[2] not in corpus]
    pct = round(100 * len(found) / len(blocks)) if blocks else None
    res["text"] = {"label": "Source text kept", "value": f"{pct}%" if pct is not None else "n/a",
                   "percent": pct, "missing": lost[:40], "missing_count": len(lost),
                   "pass": None if pct is None else pct >= 90}

    if migration:
        left = []
        for p in walk(out, CODE - {".html", ".htm", ".md", ".json"}):
            for m in re.finditer(r"""href\s*=\s*\{?\s*["'`]((?!https?:|//|mailto:|tel:)[^"'`]*\.html?)(?:#[^"'`]*)?["'`]""", read(p)):
                left.append(f"{p.relative_to(out).as_posix()}: {m.group(1)}")
        res["links"] = {"label": "No .html links left", "value": str(len(left)), "missing": left[:30], "pass": not left}

    want = _source_refs(source)
    have = {p.name for p in out.rglob("*") if p.is_file() and "node_modules" not in p.parts}
    gone = sorted(n for n in want if n not in have)
    res["assets"] = {"label": "Source images/fonts present", "value": f"{len(want) - len(gone)}/{len(want)}",
                     "missing": gone, "pass": None if not want else not gone}

    src_rules = _class_rules(source)
    out_rules = _class_rules(out)
    carried = sorted(src_rules & out_rules)
    frac = round(100 * len(carried) / len(src_rules)) if src_rules else None
    if style:
        kept = [f for f in donor_style_files if (out / f).exists()]
        res["style"] = {"label": "Uses donor styles, not source CSS",
                        "value": (f"{frac}% of source CSS rules copied" if frac is not None else "no source CSS")
                                 + (f"; donor style files kept {len(kept)}/{len(donor_style_files)}" if donor_style_files else ""),
                        "missing": carried[:20], "percent_copied": frac,
                        "pass": (frac is None or frac <= 25) and (not donor_style_files or len(kept) == len(donor_style_files))}
    elif migration and frac is not None:
        res["style"] = {"label": "Source look kept (CSS ported)", "value": f"{frac}% of source CSS rules ported",
                        "missing": sorted(src_rules - out_rules)[:20], "percent_copied": frac, "pass": frac >= 75}

    b = build or {}
    res["build"] = {"label": "Builds", "value": "passes" if b.get("ok") else (("fails" if b.get("reason") in (None, "", "build failed")
                                                                               else b.get("reason")) if b.get("ok") is False
                                                                              else b.get("reason") or "not run"),
                    "pass": b.get("ok")}

    applicable = [v["pass"] for v in res.values() if v["pass"] is not None]
    if b.get("ok") is False or (res["pages"]["pass"] is False and len(res["pages"]["missing"]) > len(pages) / 2):
        outcome = "failed"
    elif applicable and all(applicable):
        outcome = "passed" if b.get("ok") else "passed-unbuilt"
    else:
        outcome = "partial"
    passed = sum(1 for v in applicable if v)
    return {"checks": res, "outcome": outcome, "score": f"{passed}/{len(applicable)}"}


# ------------------------------------------------------------------ component checks
_HOOKS = re.compile(r"\b(useState|useEffect|useRef|useContext|useReducer|useLayoutEffect|usePathname|useRouter|"
                    r"useSearchParams)\s*\(|\bon[A-Z][a-zA-Z]+\s*=\s*\{")
_BROWSER = re.compile(r"\b(window\.|document\.|localStorage\b|sessionStorage\b|navigator\.)")
_IMPORT_PKG = re.compile(r"""^\s*import\s[^'"]*?['"]([^'"./][^'"]*)['"]|^\s*import\s+['"]([^'"./][^'"]*)['"]""", re.M)
# Node's built-in modules (node:module builtinModules, Node 22) never appear in package.json.
NODE_BUILTINS = {
    "assert", "async_hooks", "buffer", "child_process", "cluster", "console", "constants", "crypto", "dgram",
    "diagnostics_channel", "dns", "domain", "events", "fs", "http", "http2", "https", "inspector", "module", "net",
    "os", "path", "perf_hooks", "process", "punycode", "querystring", "readline", "repl", "stream", "string_decoder",
    "sys", "timers", "tls", "trace_events", "tty", "url", "util", "v8", "vm", "wasi", "worker_threads", "zlib",
}
BUILTIN_PKGS = {"react", "react-dom", "next"} | NODE_BUILTINS


def _pkg_name(spec: str) -> str:
    parts = spec.split("/")
    return "/".join(parts[:2]) if spec.startswith("@") else parts[0]


def _deps(root: Path) -> dict:
    import json as _j
    try:
        d = _j.loads(read(root / "package.json") or "{}")
    except ValueError:
        return {}
    return {**d.get("devDependencies", {}), **d.get("dependencies", {})}


_EXPORTED = re.compile(r"""export\s+(?:default\s+)?(?:async\s+)?(?:function|const|class)\s+([A-Z]\w*)|"""
                       r"""export\s+default\s+([A-Z]\w*)\s*;?\s*$|^(?:function|class)\s+([A-Z]\w*)""", re.M)


def donor_identifiers(donor: Path, component: str, source: Path) -> list:
    """Names (components, hooks) defined by the donor's component files and what they import, that the source's own
    code does not already define. Seeing one of them in the output is the sign the donor's code came over,
    as opposed to the agent re-creating something the source already had."""
    from . import rag
    donor, source = Path(donor), Path(source)
    mains = rag.find_component_files(donor, component)
    if not mains:
        return []
    files = [rel for rel, _, _ in rag.import_closure(donor, mains, max_files=10, max_depth=1)[0]]
    names = set()
    for rel in files:
        if Path(rel).suffix not in {".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte"}:
            continue
        here = {next(g for g in m.groups() if g) for m in _EXPORTED.finditer(read(donor / rel))}
        if len(here) <= 4 or rel in mains:  # skip icon bundles and barrel files: their names are generic words
            names |= here
        if rel in mains and Path(rel).stem[:1].isalpha():
            names.add(re.sub(r"[-_ ](\w)", lambda x: x.group(1).upper(), Path(rel).stem[:1].upper() + Path(rel).stem[1:]))
    own = " ".join(read(p) for p in walk(source, {".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte"}))
    return sorted(n for n in names if not re.search(r"\b%s\b" % re.escape(n), own))


CHECKS_VERSION = 9   # v2 (2026-10-27 pilot review): reachability for 'rendered', camelCase words for 'single',
                     # adapted donor code (its distinctive strings) counts for 'donor_code'
                     # v3: the site's own scripts still find the classes/ids they look up (host-script-coupling)
                     # v4: optional 'browser' check (browser.py) when Playwright is available
                     # v6: Node built-in modules (path, fs, url, ...) are not missing dependencies
                     # v7: 'single' also fails when the root AND a page it renders both render the component
                     # v8: 'kept': other host pages/components must not lose over half their code or be deleted
                     # v9: 'kept' also fails when host CSS (keyframes, classes, --vars) still used by the site is removed
ENTRIES = ("src/index.js", "src/index.jsx", "src/index.tsx", "src/main.jsx", "src/main.tsx", "src/main.js",
           "app/layout.tsx", "app/layout.jsx", "app/layout.js", "src/app/layout.tsx", "src/app/layout.jsx",
           "src/app/layout.js", "pages/_app.tsx", "pages/_app.jsx", "pages/_app.js", "src/pages/_app.tsx",
           "src/pages/_app.jsx", "src/pages/_app.js", "app/page.tsx", "src/app/page.tsx", "pages/index.tsx",
           "pages/index.js", "src/App.js", "src/App.jsx", "src/App.tsx")


def reachable(out: Path) -> set:
    """Files imported, directly or through other files, from the app's entry points."""
    from . import rag
    starts = [e for e in ENTRIES if (Path(out) / e).is_file()]
    if not starts:
        return set()
    return {rel for rel, _, _ in rag.import_closure(Path(out), starts, max_files=2000, max_depth=40)[0]}


def _is_role(name: str, words: set) -> bool:
    """NavBar, Navbar, SiteHeader, MobileNav count as a navbar; Navigate, NavLink, HeaderLink do not."""
    w = _camel_words(name)
    return bool(w) and (name.lower() in words or w[-1] in words or "".join(w[-2:]) in words)


def _strip_comments(src: str) -> str:
    return re.sub(r"\{/\*.*?\*/\}|/\*.*?\*/|//[^\n]*", "", src or "", flags=re.S)


def _rendered_imports(files: dict, path: str) -> list:
    """(ComponentName, file) for each local import of `path` that `path` renders as JSX (<Home/>, element={<Home />})."""
    src = _strip_comments(files.get(path, ""))
    used = set(re.findall(r"<([A-Z]\w*)", src))
    out = []
    for m in re.finditer(r"""import\s+([A-Z]\w*)\s+from\s+['"](\.{1,2}/[^'"]+)['"]""", src):
        name, spec = m.group(1), m.group(2)
        if name not in used:
            continue
        base = str((Path(path).parent / spec)).replace("\\", "/")
        base = "/".join(x for x in __import__("posixpath").normpath(base).split("/") if x != ".")
        for cand in [base] + [base + e for e in (".jsx", ".tsx", ".js", ".ts")] + [base + "/index" + e for e in (".jsx", ".tsx", ".js", ".ts")]:
            if cand in files:
                out.append((name, cand))
                break
    return out


def _camel_words(name: str) -> list:
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", name)]


_STRING = re.compile(r"""(?:["'`])([A-Za-z][^"'`\n{}<>$]{3,40})(?:["'`])|>\s*([A-Za-z][^<>{}\n]{3,40}?)\s*<""")
_COMMON = {"button", "submit", "menu", "home", "about", "blog", "contact", "projects", "close", "open", "true", "false",
           "react", "default", "children", "className", "noopener noreferrer", "_blank", "button", "light", "dark",
           "system", "toggle menu", "github", "linkedin", "twitter", "currentColor", "none", "auto", "center"}


def donor_strings(donor: Path, component: str, source: Path) -> list:
    """Distinctive text from the donor component's files (labels, aria-labels, data, class names) that the source
    does not contain. Finding several in the output means the donor component came over even if it was renamed."""
    from . import rag
    donor, source = Path(donor), Path(source)
    mains = rag.find_component_files(donor, component)
    if not mains:
        return []
    files = [rel for rel, _, _ in rag.import_closure(donor, mains, max_files=10, max_depth=1)[0]]
    own = " ".join(read(p) for p in walk(source, {".js", ".jsx", ".ts", ".tsx", ".html", ".css"})).lower()
    found = []
    for rel in files:
        for m in _STRING.finditer(read(donor / rel)):
            t = (m.group(1) or m.group(2) or "").strip()
            low = t.lower()
            if (len(t) < 4 or low in _COMMON or low in own or t.startswith(("./", "../", "@/", "http", "/"))
                    or re.fullmatch(r"[\w-]+/[\w/-]+", t) or "." in t and " " not in t):
                continue
            if t not in found:
                found.append(t)
    return found[:60]


def component_checks(source: Path, out: Path, component: str, build: dict, framework: str,
                     donor: Path | None = None, facts: list | None = None, browser: dict | None = None) -> dict:
    """Checks for 'add the <component> from the donor to my site'. `source` is the user's site before the change."""
    source, out = Path(source), Path(out)
    kw = (component or "").strip().lower()
    code_exts = {".js", ".jsx", ".ts", ".tsx"}
    before = {p.relative_to(source).as_posix(): read(p) for p in walk(source, code_exts | STYLE)}
    after = {p.relative_to(out).as_posix(): read(p) for p in walk(out, code_exts | STYLE)}
    touched = sorted(p for p in after if before.get(p) != after[p])
    added_code = [p for p in touched if p not in before and Path(p).suffix in code_exts]
    touched_code = [p for p in touched if Path(p).suffix in code_exts]
    res = {}

    res["changed"] = {"label": "Something was added", "value": f"{len(added_code)} new, {len(touched) - len(added_code)} changed files",
                      "missing": [], "pass": bool(touched)}

    # v8: the rest of the site survives. Replacing a navbar must not gut or delete the host's other pages/components
    # (seen 2026-11-11: an agent "fixed" a doubled navbar by replacing every page with a placeholder, and passed).
    if kw:
        _roles = [{"nav", "navbar", "navigation", "header", "topbar", "appbar", "menubar", "menu"},
                  {"footer", "bottombar"}, {"sidebar", "drawer", "sidenav"}, {"hero", "banner", "jumbotron"}]
        _words = next((r for r in _roles if kw.replace(" ", "") in r), {kw.replace(" ", "")})
        def _own_component(rel):
            stem = Path(rel).name.split(".")[0]
            camel = "".join(w[:1].upper() + w[1:] for w in re.split(r"[-_ ]+", stem) if w)
            return _is_role(camel, _words)
        lines = lambda t: sum(1 for l in (t or "").splitlines() if l.strip())
        lost = []
        for rel, old in before.items():
            if Path(rel).suffix not in code_exts or _own_component(rel) or lines(old) < 30:
                continue
            new = after.get(rel)
            if new is None:
                lost.append(f"{rel}: deleted ({lines(old)} lines)")
            elif lines(new) < 0.5 * lines(old):
                lost.append(f"{rel}: {lines(old)} -> {lines(new)} lines")
        # CSS the site defines and still uses must survive: keyframes, classes and custom properties that disappear
        # from every stylesheet while the site's own code still names them (seen 2026-11-11: index.css rewritten,
        # Home.jsx's fadeIn/fadeInUp/float animations silently dead; a still screenshot looks fine).
        def _css_names(texts):
            names = set()
            for t in texts:
                t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)
                names |= {("keyframes", n) for n in re.findall(r"@keyframes\s+([\w-]+)", t)}
                names |= {("var", n) for n in re.findall(r"(--[\w-]+)\s*:", t)}
                names |= {("class", n) for n in re.findall(r"(?<![\w-])\.([A-Za-z_][\w-]*)(?=[^{}]*\{)", t)}
            return names
        style_before = [t for r, t in before.items() if Path(r).suffix in STYLE]
        style_after = [t for r, t in after.items() if Path(r).suffix in STYLE]
        host_code = " ".join(t for r, t in after.items() if Path(r).suffix in code_exts and r in before)
        class_tokens = set()   # tokens inside className="..." / class='...' / className={`...`} / cn(...) / clsx(...)
        for m in re.finditer(r"""class(?:Name)?\s*=\s*(?:"([^"]*)"|'([^']*)'|\{\s*`([^`]*)`)|\b(?:clsx|cn|classNames|twMerge)\(([^)]*)\)""", host_code):
            for t in re.split(r"[\s'\"`,]+", next(g for g in m.groups() if g is not None)):
                class_tokens.add(t)
        for kind, n in sorted(_css_names(style_before) - _css_names(style_after)):
            if kind == "class":
                used = n in class_tokens
            else:   # keyframes: animate-[fadeIn_...], animation: fadeIn ...; vars: var(--x)
                used = bool(re.search(r"(?<![A-Za-z0-9-])%s(?![A-Za-z0-9-])" % re.escape(n), host_code))   # '_' ends a name in animate-[fadeIn_1s]
            if used:
                lost.append(f"CSS {'animation' if kind == 'keyframes' else kind} '{n}' removed but still used by the site")
        # stray copies: a new file whose path ENDS with an existing site file's path (path/relative/to/output/src/Home.jsx,
        # output:src/App.jsx) duplicates the site somewhere it is never used; it pollutes the PR.
        existing = [r for r in before if "/" in r]
        for r in after:
            if r not in before and any(r.endswith("/" + e) or r.endswith(":" + e) for e in existing):
                lost.append(f"stray copy of a site file: {r}")
        res["kept"] = {"label": "The rest of the site is kept", "value": f"{len(lost)} page(s)/component(s) gutted or deleted" if lost else "intact",
                       "missing": lost, "pass": not lost}

    # the donor's own component (by name) must be in the output, not just any change that makes the build pass
    idents = donor_identifiers(donor, component, source) if donor else []
    def _name_in(n, t):   # Header or header (a data file such as headerNavLinks.ts imported as headerNavLinks)
        return re.search(r"\b(?:%s|%s)\b" % (re.escape(n), re.escape(n[:1].lower() + n[1:])), t)
    found = [n for n in idents if any(_name_in(n, after[p]) for p in touched_code)]
    strings = donor_strings(donor, component, source) if donor else []
    new_text = " ".join(after[p] for p in touched_code + [q for q in touched if q not in touched_code])
    carried = [t for t in strings if t in new_text]
    if donor and (idents or strings):
        ok = bool(found) or len(carried) >= 3
        res["donor_code"] = {"label": f"The donor's {component or 'component'} code is in the result",
                             "value": (", ".join(found[:4]) if found else "") + (
                                 (("; " if found else "") + f"{len(carried)} of its distinctive strings (adapted)") if carried else "")
                                      or "none of its parts found",
                             "missing": [] if ok else (idents[:6] or strings[:6]), "pass": ok}

    # mounted: the new code is reachable from the app's entry through imports. This counts an in-place rewrite of the
    # site's existing component (still imported by App) and catches new files that nothing imports.
    live = reachable(out)
    # the app's entry files are not UI; a component folder's index.jsx (components/NavBar/index.jsx) is (checks v5)
    new_ui = [p for p in touched_code if not (Path(p).name.split(".")[0] in ("index", "main", "reportWebVitals", "setupTests")
                                              and len(Path(p).parts) <= 2)]
    has_evidence = bool(donor and (idents or strings))
    carriers = [p for p in new_ui if (found and any(_name_in(n, after[p]) for n in found))
                or (carried and any(t in after[p] for t in carried))]
    if not has_evidence:      # nothing to recognise the donor's code by: any new UI code that is reachable
        carriers = new_ui
    mounted = [p for p in carriers if p in live]
    dead = [p for p in added_code if p not in live and Path(p).suffix in code_exts]
    res["mounted"] = {"label": f"The {component or 'component'} is rendered",
                      "value": (", ".join(Path(p).name for p in mounted[:4]) or
                                ("not reachable from the app's entry" if carriers else "none of the donor's code to render"))
                               + (f"; {len(dead)} new file(s) imported by nothing" if dead else ""),
                      "missing": dead or carriers, "pass": bool(mounted) if (carriers or has_evidence) else None}

    is_next = framework == "next"
    out_deps = _deps(out)
    # foreign router left over
    if "react-router-dom" not in out_deps and "react-router" not in out_deps:
        left = [f"{p}: {m.group(0).strip()[:80]}" for p in touched_code
                for m in re.finditer(r"""from\s+['"]react-router(-dom)?['"]""", after[p])]
        res["router"] = {"label": "No foreign router code left", "value": str(len(left)), "missing": left, "pass": not left}

    if is_next:
        need = [p for p in touched_code if _HOOKS.search(after[p]) and not re.match(r"""\s*(['"])use client\1""", after[p])
                and (p.startswith(("app/", "src/app/", "components/", "src/components/")) or p in added_code)]
        res["use_client"] = {"label": '"use client" where hooks/handlers are used', "value": f"{len(need)} file(s) missing it",
                             "missing": need, "pass": not need}
        bad = []
        for p in touched_code:
            t = after[p]
            if _BROWSER.search(t) and not re.search(r"\buseEffect\s*\(|typeof\s+window", t):
                bad.append(p)
        res["browser_api"] = {"label": "No window/document use while rendering", "value": f"{len(bad)} file(s)",
                              "missing": bad, "pass": not bad}
        glob = []
        for p in touched_code:
            if re.search(r"(^|/)(layout|_app)\.(t|j)sx?$", p):
                continue
            for m in re.finditer(r"""import\s+['"]([^'"]+\.(?:css|scss|sass))['"]""", after[p]):
                if ".module." not in m.group(1):
                    glob.append(f"{p}: {m.group(1)}")
        res["css_import"] = {"label": "Global CSS imported only from the root layout", "value": str(len(glob)),
                             "missing": glob, "pass": not glob}

    # dependencies used by touched code exist
    missing_pkgs = sorted({_pkg_name(m.group(1) or m.group(2)) for p in touched_code for m in _IMPORT_PKG.finditer(after[p])}
                          - set(out_deps) - BUILTIN_PKGS - {"@"})
    missing_pkgs = [m for m in missing_pkgs if not m.startswith(("@/", "~/", "node:")) and m not in ("@",)]
    res["deps"] = {"label": "Imported packages are in package.json", "value": ", ".join(missing_pkgs) or "all present",
                   "missing": missing_pkgs, "pass": not missing_pkgs}

    # assets referenced by new code exist
    gone = []
    for p in touched_code:
        for m in re.finditer(r"""(?:src|href)\s*=\s*\{?\s*["'](/[^"'#?]+\.(?:png|jpe?g|svg|gif|webp|ico|avif))["']""", after[p]):
            if not ((out / "public" / m.group(1).lstrip("/")).exists() or (out / m.group(1).lstrip("/")).exists()):
                gone.append(f"{p}: {m.group(1)}")
        for m in re.finditer(r"""import\s+\w+\s+from\s+['"](\.{1,2}/[^'"]+\.(?:png|jpe?g|svg|gif|webp))['"]""", after[p]):
            if not (out / Path(p).parent / m.group(1)).resolve().exists():
                gone.append(f"{p}: {m.group(1)}")
    res["assets"] = {"label": "Images it uses exist", "value": f"{len(gone)} missing", "missing": gone, "pass": not gone}

    # exactly one: count components named like the keyword rendered in shared layout + home page
    if kw:
        roots_files = [p for p in after if re.search(r"(^|/)(app|src/app)/(layout|page)\.(t|j)sx?$", p)
                       or re.search(r"(^|/)(pages|src/pages)/(_app|index)\.(t|j)sx?$", p)
                       or re.search(r"(^|/)src/(App|main)\.(t|j)sx?$", p)]
        roles = [{"nav", "navbar", "navigation", "header", "topbar", "appbar", "menubar", "menu"},
                 {"footer", "bottombar"}, {"sidebar", "drawer", "sidenav"}, {"hero", "banner", "jumbotron"}]
        words = next((r for r in roles if kw.replace(" ", "") in r), {kw.replace(" ", "")})
        tags = set()
        for p in roots_files:
            tags |= {m.group(1) for m in re.finditer(r"<([A-Z]\w*)", after[p])
                     if _is_role(m.group(1), words)}
        # v7: also count render SITES. A root (App.jsx, layout) that renders the navbar AND a page it renders
        # (Home.jsx via <Route element={<Home/>}>) that renders it again shows two navbars on one page.
        tag_re = lambda src: [m.group(1) for m in re.finditer(r"<([A-Z]\w*)", _strip_comments(src)) if _is_role(m.group(1), words)]
        in_roots = sum(len(tag_re(after[p])) for p in roots_files)
        doubled = []
        for p in roots_files:
            for page, rel in _rendered_imports(after, p):
                if _is_role(page, words) or rel in roots_files:
                    continue
                same = sorted(set(tag_re(after.get(rel, ""))) & tags)   # the SAME component, not e.g. SectionHeader
                if same and in_roots >= 1:
                    doubled.append(f"{rel} renders {', '.join(same)} and {p} renders it too")
        missing = sorted(tags) if len(tags) > 1 else []
        missing += sorted(set(doubled))
        value = ", ".join(sorted(tags)) or "none in layout/home"
        if doubled:
            value += f"; rendered twice on {len(set(doubled))} page(s)"
        res["single"] = {"label": f"Only one {component} on the page", "value": value,
                         "missing": missing, "pass": None if not (tags or doubled) else not missing}

    # the site's own scripts (e.g. jQuery in public/) look up classes/ids; losing them breaks the page at runtime,
    # which the build cannot see. The scanner found these selectors before the run, for both conditions alike.
    need = []
    for f in facts or []:
        if f.get("kind") == "host-script-coupling":
            m = re.search(r"class or id:\s*(.+?)\.\s", f.get("text", ""))
            need += [x for x in re.findall(r"[.#][\w-]+", m.group(1) if m else "") if x not in need]
    if need:
        markup = " ".join(after[p] for p in after if Path(p).suffix in code_exts and (p in live or not live))
        markup += " ".join(read(p) for p in walk(out, {".html", ".htm"}) if "public" in p.parts)
        attrs = re.findall(r"""\b(className|class|id)\s*=\s*\{?\s*(?:[\w.]+\s*\(\s*)?["'`]([^"'`]*)["'`]""", markup)
        have = {("#" if k == "id" else ".") + tok for k, v in attrs for tok in re.split(r"[\s${}]+", v) if tok}
        lost = [x for x in need if x not in have]
        res["host_scripts"] = {"label": "The site's own scripts still find their elements",
                               "value": "all kept" if not lost else "lost " + ", ".join(lost),
                               "missing": lost, "pass": not lost}

    if browser is not None:     # what a user sees: browser.check() result (None when the check was not run)
        if browser.get("skipped"):
            res["browser"] = {"label": "Works in the browser (desktop + phone)", "value": "not checked: " + browser.get("reason", ""),
                              "missing": [], "pass": None}
        else:
            probs = browser.get("problems", [])
            res["browser"] = {"label": "Works in the browser (desktop + phone)",
                              "value": "no problems at 1280px and 390px" if not probs else probs[0],
                              "missing": probs, "pass": not probs}

    b = build or {}
    res["build"] = {"label": "Builds", "value": "passes" if b.get("ok") else (
        ("fails" if b.get("reason") in (None, "", "build failed") else b.get("reason")) if b.get("ok") is False
        else b.get("reason") or "not run"), "pass": b.get("ok")}
    applicable = [v["pass"] for v in res.values() if v["pass"] is not None]
    if b.get("ok") is False or not touched or res.get("donor_code", {}).get("pass") is False:
        outcome = "failed"
    elif applicable and all(applicable):
        outcome = "passed" if b.get("ok") else "passed-unbuilt"
    else:
        outcome = "partial"
    return {"checks": res, "outcome": outcome, "score": f"{sum(1 for v in applicable if v)}/{len(applicable)}",
            "touched": touched}
