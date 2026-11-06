"""Study 1 host replacement (no AI, no tokens).

Replaces every host that failed the readiness check with a fresh host chosen by a fixed, recorded rule, keeps each
failed host's two donors, and logs every swap. Run from the repo root, on a machine with internet:

    python3 experiments/study1_replace.py experiments/study-1-navbar.json

Rule (frozen here, recorded in experiments/study-1/candidates.json):
  1. GitHub repository search QUERIES below (pushed in the study window, not forks, not archived).
  2. The union of results is sorted by full name, then shuffled with the study seed (261103).
  3. Candidates are tried in that order. A candidate is skipped if it was ever used in any FusionEdges task file,
     is not a React site built with Vite or Create React App, uses Next.js, or has no navbar/nav/header file in src/.
  4. A candidate must build, and its first page must show 2 headings (h1-h3, outside nav/header/footer, exactly once,
     visible) at 1280px and 390px under the study's own browser check. Those 2 headings become its preserved texts.
  5. The first passing candidates replace the failed hosts in task-file order.
Resumable: progress is kept in experiments/study-1/replacements.json.
"""
import json, os, random, re, shutil, subprocess, sys, time, urllib.parse, urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

QUERIES = [
    "react vite language:JavaScript pushed:2026-10-01..2026-11-05 fork:false archived:false",
    "react portfolio language:JavaScript pushed:2026-10-01..2026-11-05 fork:false archived:false",
    "react website language:JavaScript pushed:2026-10-01..2026-11-05 fork:false archived:false",
]
PAGES = 3          # 100 results per page
MAX_TRIES = 40     # stop after this many candidates have been built and checked
WORK = Path("/tmp/fe-study1-replace")
NAV_RE = re.compile(r"(^|/)(navbar|nav|header)\.(jsx|tsx|js|ts)$", re.I)

spec_path = Path(sys.argv[1])
spec = json.loads(spec_path.read_text())
out_dir = spec_path.parent / "study-1"
out_dir.mkdir(parents=True, exist_ok=True)
ready = json.loads((out_dir / "readiness.json").read_text())
log_path = out_dir / "replacements.json"
log = json.loads(log_path.read_text()) if log_path.exists() else {"tried": {}, "swaps": []}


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
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "fusionedges-study1",
                                               **({"Authorization": f"Bearer {tok}"} if tok else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["items"]


# ---- 1-2. candidate list: made once, then frozen in candidates.json ---------------------------------------------
cand_path = out_dir / "candidates.json"
if cand_path.exists():
    cands = json.loads(cand_path.read_text())
else:
    tok = token()
    seen = {}
    for q in QUERIES:
        for page in range(1, PAGES + 1):
            try:
                items = search(q, page, tok)
            except Exception as e:      # noqa: BLE001
                print("search stopped:", q, page, e); break
            for it in items:
                seen[it["full_name"]] = {"full_name": it["full_name"], "default_branch": it["default_branch"],
                                         "pushed_at": it["pushed_at"], "size_kb": it["size"]}
            if len(items) < 100:
                break
            time.sleep(7 if not tok else 2)      # search API: 10/min unauthenticated
    names = sorted(seen)
    random.Random(spec["seed"]).shuffle(names)
    cands = {"made": date.today().isoformat(), "queries": QUERIES, "seed": spec["seed"],
             "rule": __doc__.split("Rule")[1].split("Resumable")[0].strip(),
             "order": [seen[n] for n in names]}
    cand_path.write_text(json.dumps(cands, indent=1))
    print(f"{len(names)} candidates recorded in {cand_path}")

# ---- which hosts to replace, and which repos are already used ---------------------------------------------------
tasks = spec["tasks"]
host_order = list(dict.fromkeys(t["source"] for t in tasks))
failed = [u for u in host_order if not ready["hosts"].get(u, {}).get("ok")]
done_old = {s["old_host"] for s in log["swaps"]}
failed = [u for u in failed if u not in done_old]
print(f"{len(failed)} hosts to replace")


def repo_of(url):
    return url.split("github.com/")[1].split("/tree/")[0].lower()


used = set()
for f in (ROOT / "experiments").rglob("*.json"):
    if "node_modules" in f.parts:
        continue
    try:
        txt = f.read_text()
    except Exception:       # noqa: BLE001
        continue
    used |= {m.lower() for m in re.findall(r"github\.com/([\w.-]+/[\w.-]+?)(?:/tree/|\.git|\"|/|\s)", txt)}
used |= {repo_of(t["source"]) for t in tasks} | {repo_of(t["donor"]) for t in tasks}

# ---- 3-4. try candidates in order --------------------------------------------------------------------------------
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


def try_candidate(c):
    name = c["full_name"]
    d = WORK / name.replace("/", "__")
    if not (d / ".git").is_dir():
        code, msg = sh(f"git clone -q --depth 1 https://github.com/{name} {d}", timeout=600)
        if code:
            return {"ok": False, "why": "clone: " + msg[-200:]}
    _, sha = sh("git rev-parse HEAD", cwd=d)
    sha = sha.strip().splitlines()[-1]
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
    navs = sorted((str(p.relative_to(d)) for p in (d / "src").rglob("*") if p.is_file() and NAV_RE.search(str(p.relative_to(d)))
                   and "node_modules" not in p.parts), key=lambda s: (["navbar", "nav", "header"].index(NAV_RE.search(s).group(2).lower()), len(s), s)) \
        if (d / "src").is_dir() else []
    if not navs:
        return {"ok": False, "why": "no navbar/nav/header file in src/"}
    code, msg = sh("npm install --no-audit --no-fund --loglevel=error", cwd=d, timeout=1200)
    if code:
        code, msg = sh("npm install --no-audit --no-fund --loglevel=error --legacy-peer-deps", cwd=d, timeout=1200)
    if code:
        return {"ok": False, "why": "install: " + msg[-200:]}
    code, msg = sh("npm run build", cwd=d, timeout=900, env={"CI": "false", "DISABLE_ESLINT_PLUGIN": "true"})
    if code:
        return {"ok": False, "why": "build: " + msg[-200:]}
    root = next((d / x for x in ("dist", "build") if (d / x / "index.html").is_file()), None)
    if not root:
        return {"ok": False, "why": "no dist/ or build/ index.html"}
    preserve = pick_headings(root)
    if len(preserve) < 2:
        return {"ok": False, "why": f"first page shows {len(preserve)} usable headings (need 2)"}
    contract = {"selector": '[data-fe-transfer="study1-navbar"]', "preserve": preserve,
                "assertions": [], "interactive": False, "actions": []}
    from fusionedges.browser import inspect
    res = inspect(Path(root), "navbar", contract=contract)
    if res.get("skipped"):
        return {"ok": False, "why": "browser: " + res.get("reason", "")}
    probs = [f"{vp}: {p}" for vp, v in res["viewports"].items() for p in v.get("contract_problems", [])
             if not p.startswith("expected exactly one " + contract["selector"])]
    if probs:
        return {"ok": False, "why": "; ".join(probs)[:300]}
    return {"ok": True, "url": f"https://github.com/{name}/tree/{sha}", "build": build,
            "nav_file": navs[0], "acceptance": contract}


passing = [v for v in log["tried"].values() if v.get("ok") and v["url"] not in {s["new_host"] for s in log["swaps"]}]
tries = len(log["tried"])
for c in cands["order"]:
    if len(passing) >= len(failed) or tries >= MAX_TRIES:
        break
    name = c["full_name"]
    if name in log["tried"]:
        continue
    if name.lower() in used:
        log["tried"][name] = {"ok": False, "why": "already used in a FusionEdges task file", "built": False}
        continue
    print("candidate", name, flush=True)
    try:
        r = try_candidate(c)
    except Exception as e:      # noqa: BLE001
        r = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:200]}"}
    if "install:" in r.get("why", "") or "build:" in r.get("why", "") or r.get("ok") or "headings" in r.get("why", "") \
            or r.get("why", "").startswith(("browser", "desktop", "mobile")):
        tries += 1      # only candidates that reached install/build count towards MAX_TRIES
    log["tried"][name] = r
    log_path.write_text(json.dumps(log, indent=1))
    print("   ", "PASS" if r["ok"] else "skip", r.get("why", ""), flush=True)
    if r["ok"]:
        passing.append(r)

# ---- 5. swap in task-file order, keeping each failed host's donors ----------------------------------------------
if len(passing) < len(failed):
    print(f"\nOnly {len(passing)} of {len(failed)} replacements found after {tries} candidates. "
          f"Nothing in the task file was changed. Raise MAX_TRIES or add a query, then run again.")
    sys.exit(1)

backup = out_dir / "study-1-navbar.before-replacements.json"
if not backup.exists():
    backup.write_text(spec_path.read_text())
for old, new in zip(failed, passing):
    owner = repo_of(new["url"]).split("/")[0]
    for t in tasks:
        if t["source"] != old:
            continue
        old_acc = json.dumps(t["acceptance"], indent=2)
        prompt = t["prompt"]
        assert old_acc in prompt and f"({t['host_nav_file']})" in prompt, f"prompt template changed for {t['id']}"
        prompt = prompt.replace(old_acc, json.dumps(new["acceptance"], indent=2))
        prompt = prompt.replace(f"({t['host_nav_file']})", f"({new['nav_file']})")
        old_id = t["id"]
        t.update(id=f"{owner}--{t['id'].split('--', 1)[1]}", source=new["url"], host_nav_file=new["nav_file"],
                 host_build=new["build"], acceptance=new["acceptance"], prompt=prompt)
        print(f"  {old_id} -> {t['id']}")
    log["swaps"].append({"old_host": old, "why_failed": ready["hosts"].get(old, {}).get("why")
                         or "preserved text not found on the first page", "new_host": new["url"],
                         "new_nav_file": new["nav_file"], "new_build": new["build"], "date": date.today().isoformat()})
spec_path.write_text(json.dumps(spec, indent=1))
log_path.write_text(json.dumps(log, indent=1))
print(f"\nReplaced {len(failed)} hosts. Log: {log_path}. Now re-run experiments/run-study1-ready.command to confirm all 15.")
