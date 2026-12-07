"""Study 4 fresh tasks (no AI, no tokens): new React hosts and new Next.js donors, chosen by a fixed recorded rule.

    python3 experiments/study4_make_tasks.py            # find hosts + donors, write experiments/study-4-fresh.json
    python3 experiments/study4_make_tasks.py --freeze   # pin code_sha256 (run after the smoke test, before the study)

Rule (frozen here, every search snapshot and every rejected candidate recorded in experiments/study-4/):
  1. GitHub repository searches below, pushed 2026-12-02..2026-12-06 (after Study 3 and the v11 scorer), not
     forks, not archived. Union sorted by full name, then shuffled with seed 261206.
  2. Any repo ever named in a FusionEdges experiments/*.json file is skipped, so every task is new.
  3. HOSTS (need 10): React with Vite or Create React App, not Next.js, a navbar/nav/header file in src/, builds, and
     its first page shows 2 headings (h1-h3, outside nav/header/footer, exactly once, visible) at 1280px and 390px
     under the study's own browser check. Same rule as Study 1's replacements (experiments/study1_replace.py).
  4. DONORS (need 10): Next.js + React in package.json, one navbar-like .tsx/.jsx file (navbar, navigation, nav,
     header, site-header, main-menu) under components/, src/ or app/, 600 B - 20 KB, that exports something.
     Donors are pinned by commit and by the file's sha256 (they do not need to build, as in Study 1).
  5. Pairing: donors shuffled with the seed; host i gets donors i and i+1 (mod 10): 20 tasks, each host and each
     donor used exactly twice, no pair repeated.
  6. Prompt and acceptance contract: Study 1/2's exact template (only file names and preserved texts change).
Resumable: progress in experiments/study-4/hosts.json and donors.json.
"""
import hashlib, json, os, random, re, shutil, subprocess, sys, time, urllib.parse, urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "experiments" / "study-4"
OUT.mkdir(parents=True, exist_ok=True)
SPEC_OUT = ROOT / "experiments" / "study-4-fresh.json"
TEMPLATE = ROOT / "experiments" / "study-2-final.json"
SEED = 261206
N_HOSTS, N_DONORS = 10, 10
WINDOW = "pushed:2026-12-02..2026-12-06 fork:false archived:false"
HOST_QUERIES = [f"react vite language:JavaScript {WINDOW}", f"react portfolio language:JavaScript {WINDOW}",
                f"react website language:JavaScript {WINDOW}"]
DONOR_QUERIES = [f"nextjs portfolio language:TypeScript {WINDOW}", f"next.js website language:TypeScript {WINDOW}",
                 f"nextjs landing page language:TypeScript {WINDOW}"]
PAGES = 3
MAX_HOST_TRIES = 45       # candidates that reached install/build
WORK = Path("/tmp/fe-study4")
HOST_NAV = re.compile(r"(^|/)(navbar|nav|header)\.(jsx|tsx|js|ts)$", re.I)
DONOR_NAV = re.compile(r"(^|/)(navbar|navigation|nav|header|site-header|main-?menu)\.(tsx|jsx)$", re.I)
DONOR_RANK = ["navbar", "navigation", "nav", "header", "site-header", "mainmenu", "main-menu"]


def sh(cmd, cwd=None, timeout=900, env=None):
    r = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, **(env or {})})
    return r.returncode, (r.stdout + r.stderr)[-1500:]


def token():
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    if shutil.which("gh"):
        code, out = sh("gh auth token", timeout=20)
        if code == 0 and out.strip():
            return out.strip().splitlines()[-1]
    return None


def search(q, page, tok):
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({"q": q, "per_page": 100, "page": page})
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "fusionedges-study4",
                                               **({"Authorization": f"Bearer {tok}"} if tok else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["items"]


def candidates(kind, queries):
    path = OUT / f"candidates-{kind}.json"
    if path.exists():
        return json.loads(path.read_text())
    tok, seen = token(), {}
    for q in queries:
        for page in range(1, PAGES + 1):
            try:
                items = search(q, page, tok)
            except Exception as e:      # noqa: BLE001
                print("search stopped:", q, page, e); break
            for it in items:
                seen[it["full_name"]] = {"full_name": it["full_name"], "pushed_at": it["pushed_at"], "size_kb": it["size"]}
            if len(items) < 100:
                break
            time.sleep(7 if not tok else 2)
    names = sorted(seen)
    random.Random(f"{SEED}-{kind}").shuffle(names)
    c = {"made": date.today().isoformat(), "queries": queries, "seed": SEED, "order": [seen[n] for n in names]}
    path.write_text(json.dumps(c, indent=1))
    print(f"{len(names)} {kind} candidates recorded in {path}")
    return c


def used_repos():
    used = set()
    for f in (ROOT / "experiments").rglob("*.json"):
        if "node_modules" in f.parts or OUT in f.parents or f == SPEC_OUT:
            continue
        try:
            txt = f.read_text()
        except Exception:       # noqa: BLE001
            continue
        used |= {m.lower() for m in re.findall(r"github\.com/([\w.-]+/[\w.-]+?)(?:/tree/|\.git|\"|/|\s)", txt)}
    return used


def clone(name):
    d = WORK / name.replace("/", "__")
    if not (d / ".git").is_dir():
        code, msg = sh(f"git clone -q --depth 1 https://github.com/{name} {d}", timeout=600)
        if code:
            return None, None, "clone: " + msg[-200:]
    _, sha = sh("git rev-parse HEAD", cwd=d)
    return d, sha.strip().splitlines()[-1], ""


# ---- hosts: same checks as experiments/study1_replace.py -----------------------------------------------------------
VISIBLE_HEADINGS = """() => {
  const out = [];
  for (const el of document.querySelectorAll('h1,h2,h3')) {
    if (el.closest('nav,header,footer')) continue;
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (!r.width || !r.height || cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
    const text = (el.textContent || '').replace(/\\s+/g, ' ').trim();
    if (text.length < 4 || text.length > 60 || /["\\\\]/.test(text)) continue;
    out.push({tag: el.tagName.toLowerCase(), text});
  }
  return out;
}"""


def pick_headings(root):
    from fusionedges import browser
    from playwright.sync_api import sync_playwright
    httpd, url = browser._serve(Path(root))
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page(viewport={"width": 1280, "height": 800})
            try:
                pg.goto(url, wait_until="networkidle", timeout=30000)
            except Exception:       # noqa: BLE001
                pass
            pg.wait_for_timeout(2500)
            picked = []
            for h in pg.evaluate(VISIBLE_HEADINGS):
                sel = f'{h["tag"]}:has-text("{h["text"]}")'
                if pg.locator(sel).count() == 1 and all(p["text"] != h["text"] for p in picked):
                    picked.append({"selector": sel, "text": h["text"]})
                if len(picked) == 2:
                    break
            b.close()
            return picked
    finally:
        httpd.shutdown(); httpd.server_close()


def try_host(name):
    d, sha, why = clone(name)
    if not d:
        return {"ok": False, "why": why}
    try:
        pkg = json.loads((d / "package.json").read_text())
    except Exception:       # noqa: BLE001
        return {"ok": False, "why": "no package.json at the root"}
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    if "react" not in deps:
        return {"ok": False, "why": "not a React site"}
    if "next" in deps:
        return {"ok": False, "why": "uses Next.js"}
    build = "vite" if "vite" in deps else "react-scripts" if "react-scripts" in deps else None
    if not build:
        return {"ok": False, "why": "not Vite or Create React App"}
    navs = sorted((str(p.relative_to(d)) for p in (d / "src").rglob("*") if p.is_file() and HOST_NAV.search(str(p.relative_to(d)))
                   and "node_modules" not in p.parts),
                  key=lambda s: (["navbar", "nav", "header"].index(HOST_NAV.search(s).group(2).lower()), len(s), s)) \
        if (d / "src").is_dir() else []
    if not navs:
        return {"ok": False, "why": "no navbar/nav/header file in src/"}
    code, msg = sh("npm install --no-audit --no-fund --loglevel=error", cwd=d, timeout=1200)
    if code:
        code, msg = sh("npm install --no-audit --no-fund --loglevel=error --legacy-peer-deps", cwd=d, timeout=1200)
    if code:
        return {"ok": False, "why": "install: " + msg[-200:], "built": True}
    code, msg = sh("npm run build", cwd=d, timeout=900, env={"CI": "false", "DISABLE_ESLINT_PLUGIN": "true"})
    if code:
        return {"ok": False, "why": "build: " + msg[-200:], "built": True}
    root = next((d / x for x in ("dist", "build") if (d / x / "index.html").is_file()), None)
    if not root:
        return {"ok": False, "why": "no dist/ or build/ index.html", "built": True}
    preserve = pick_headings(root)
    if len(preserve) < 2:
        return {"ok": False, "why": f"first page shows {len(preserve)} usable headings (need 2)", "built": True}
    contract = {"selector": '[data-fe-transfer="study1-navbar"]', "preserve": preserve,
                "assertions": [], "interactive": False, "actions": []}
    from fusionedges.browser import inspect
    res = inspect(Path(root), "navbar", contract=contract)
    if res.get("skipped"):
        return {"ok": False, "why": "browser: " + res.get("reason", ""), "built": True}
    probs = [f"{vp}: {p}" for vp, v in res["viewports"].items() for p in v.get("contract_problems", [])
             if not p.startswith("expected exactly one " + contract["selector"])]
    if probs:
        return {"ok": False, "why": "; ".join(probs)[:300], "built": True}
    return {"ok": True, "built": True, "url": f"https://github.com/{name}/tree/{sha}", "build": build,
            "nav_file": navs[0], "acceptance": contract}


def try_donor(name):
    d, sha, why = clone(name)
    if not d:
        return {"ok": False, "why": why}
    try:
        pkg = json.loads((d / "package.json").read_text())
    except Exception:       # noqa: BLE001
        return {"ok": False, "why": "no package.json at the root"}
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    if "next" not in deps or "react" not in deps:
        return {"ok": False, "why": "not a Next.js + React app"}
    files = []
    for top in ("components", "src", "app"):
        if (d / top).is_dir():
            for p in (d / top).rglob("*"):
                rel = str(p.relative_to(d))
                if p.is_file() and DONOR_NAV.search(rel) and "node_modules" not in p.parts and "/ui/" not in f"/{rel}":
                    size = p.stat().st_size
                    if 600 <= size <= 20000 and "export" in p.read_text(errors="ignore"):
                        files.append(rel)
    if not files:
        return {"ok": False, "why": "no navbar-like component file (600 B - 20 KB, exported)"}

    def rank(rel):
        stem = DONOR_NAV.search(rel).group(2).lower()
        return (DONOR_RANK.index(stem) if stem in DONOR_RANK else 9, len(rel), rel)
    f = sorted(files, key=rank)[0]
    return {"ok": True, "url": f"https://github.com/{name}/tree/{sha}", "file": f,
            "sha256": hashlib.sha256((d / f).read_bytes()).hexdigest()}


def collect(kind, need, try_fn, max_tries=None):
    log_path = OUT / f"{kind}.json"
    log = json.loads(log_path.read_text()) if log_path.exists() else {"tried": {}}
    cands = candidates(kind, HOST_QUERIES if kind == "hosts" else DONOR_QUERIES)
    used = used_repos()
    passing = [v for v in log["tried"].values() if v.get("ok")]
    tries = sum(1 for v in log["tried"].values() if v.get("built") or v.get("ok"))
    for c in cands["order"]:
        if len(passing) >= need or (max_tries and tries >= max_tries):
            break
        name = c["full_name"]
        if name in log["tried"]:
            continue
        if name.lower() in used:
            log["tried"][name] = {"ok": False, "why": "already used in a FusionEdges task file"}
            continue
        print(kind[:-1], name, flush=True)
        try:
            r = try_fn(name)
        except Exception as e:      # noqa: BLE001
            r = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:200]}"}
        tries += bool(r.get("built") or r.get("ok"))
        log["tried"][name] = r
        log_path.write_text(json.dumps(log, indent=1))
        print("   ", "PASS" if r["ok"] else "skip", r.get("why", ""), flush=True)
        if r["ok"]:
            passing.append(r)
    return passing[:need]


def build_spec(hosts, donors):
    tmpl = json.loads(TEMPLATE.read_text())
    t0 = tmpl["tasks"][0]

    def prompt_for(nav_file, donor_file, acceptance):
        p = t0["prompt"].replace(t0["donor_component_file"], donor_file, 1)
        p = p.replace("(" + t0["host_nav_file"] + ")", "(" + nav_file + ")", 1)
        return p.replace(json.dumps(t0["acceptance"], indent=2), json.dumps(acceptance, indent=2))
    assert all(prompt_for(t["host_nav_file"], t["donor_component_file"], t["acceptance"]) == t["prompt"]
               for t in tmpl["tasks"]), "Study 2 prompt template no longer reproduces; do not build Study 4 from it"
    order = list(range(len(donors)))
    random.Random(f"{SEED}-pairing").shuffle(order)
    owner = lambda url: url.split("github.com/")[1].split("/")[0].lower()   # noqa: E731
    tasks = []
    for i, h in enumerate(hosts):
        for j in (order[i % len(order)], order[(i + 1) % len(order)]):
            dn = donors[j]
            tasks.append({"id": f"{owner(h['url'])}--{owner(dn['url'])}", "source": h["url"], "donor": dn["url"],
                          "component": "navbar", "family": "navbar", "host_nav_file": h["nav_file"],
                          "host_build": h["build"], "donor_component_file": dn["file"], "donor_file_sha256": dn["sha256"],
                          "prompt": prompt_for(h["nav_file"], dn["file"], h["acceptance"]), "acceptance": h["acceptance"]})
    # Scorer frozen before any Study 4 run (Dec 6): checks v11 + v13 (marker visible when its contents are) + v14 (fixed
    # navbar covering host text). Evidence: experiments/checker-v13-marker/ and checker-v14-overlap/ v1x-eval.json.
    env = dict(tmpl["env"], FUSIONEDGES_MARKER_DESCENDANTS="1", FUSIONEDGES_OVERLAP_CHECK="1")
    return {
        "name": "study-4-fresh", "evidence_version": 1, "status": "draft", "frozen_date": None,
        "scope": "Study 4: held-out test of the frozen scorer, replication of the Study 2/3 loop-vs-one-shot "
                 "comparison, and a hidden-checks loop (does the agent fit the checker?). 10 new React hosts x 2 new Next.js donors = 20 tasks, repos pushed after the scorer was "
                 "designed, none used before.",
        "conditions": ["prompt", "loop", "loop-hidden"], "repeats": 1, "seed": SEED, "env": env,
        "single_repeat_reason": "Demo deadline (Dec 8). Repeats were not independent in Studies 2-3 (same task tends to pass or fail both times); 20 fresh tasks carry the evidence. Report as confirming direction, with wide intervals.",
        "memory": "Disabled in every condition (no RAG memory, no lessons).",
        "primary_endpoint": "(1) Scorer vs blind review on these unseen results: precision, recall, kappa (scorer "
                            "frozen first). (2) Per task: blind-review 'works', loop vs prompt and loop vs "
                            "loop-hidden; exact two-sided sign test over tasks, ties dropped. (3) Checker-fitting: "
                            "scorer-pass rate minus review-works rate, loop vs loop-hidden.",
        "secondary_endpoints": ["strict_success (scorer) loop vs prompt; tokens per review-'works' result (all tokens); "
                                "pass@2 and pass^2; host regressions; rounds used; scorer-pass-but-review-fails cases "
                                "by round (checker-fitting)."],
        "budget_note": "prompt: Study 1-3 arm unchanged (1 request + up to 2 repairs). loop: Study 2/3 loop unchanged "
                       "(up to 6 rounds, full verdict). loop-hidden: same loop and ceiling, but the browser "
                       "checks are hidden from the agent (feedback and stopping use build + static checks only); "
                       "every result is still scored on all checks.",
        "uncertainty": "Fresh tasks; scorer frozen before runs. 2 repeats are not independent. Hosts must build and "
                       "render, which leans towards simpler sites. 20 tasks is small: report every cell, failures and "
                       "quota redos. best-of-n arm deferred (not built yet).",
        "code_sha256": None, "tasks": tasks,
        "note": "Built by experiments/study4_make_tasks.py; candidates and every rejection in experiments/study-4/."}


if __name__ == "__main__":
    if "--freeze" in sys.argv:
        from fusionedges.evidence import code_hash
        spec = json.loads(SPEC_OUT.read_text())
        spec.update(code_sha256=code_hash(), status="frozen", frozen_date=date.today().isoformat())
        SPEC_OUT.write_text(json.dumps(spec, indent=1))
        print(f"Frozen {SPEC_OUT.name}: code_sha256 {spec['code_sha256'][:12]}..., {len(spec['tasks'])} tasks")
        sys.exit(0)
    WORK.mkdir(parents=True, exist_ok=True)
    donors = collect("donors", N_DONORS, try_donor)
    print(f"\n{len(donors)}/{N_DONORS} donors\n", flush=True)
    hosts = collect("hosts", N_HOSTS, try_host, MAX_HOST_TRIES)
    print(f"\n{len(hosts)}/{N_HOSTS} hosts", flush=True)
    if len(hosts) < N_HOSTS or len(donors) < N_DONORS:
        sys.exit("Not enough candidates yet: raise MAX_HOST_TRIES or add a query, then run again (progress is kept).")
    spec = build_spec(hosts, donors)
    SPEC_OUT.write_text(json.dumps(spec, indent=1))
    print(f"\nWrote {SPEC_OUT} with {len(spec['tasks'])} tasks. Next: run-study4-smoke.command, then --freeze.")
