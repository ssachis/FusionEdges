"""Render each Study 2 donor's navbar at its pinned commit: desktop (1280px) and phone (390px) screenshots.

Builds the donor Next.js site from examples/<owner>__<repo>/<commit> in a temporary copy (`next build` + `next start`,
falling back to `next dev` when the build fails), opens it in Chromium and saves:
    donors/<owner>__<repo>/desktop.png, mobile.png       top of the page
    donors/<owner>__<repo>/desktop-nav.png, mobile-nav.png   the navbar crop, when one is found
The 5 donors in the human spot-check go first. Resumable: finished donors are skipped. No AI calls.

    python3 experiments/study-2/review/render_donors.py            (skips donors that already failed)
    python3 experiments/study-2/review/render_donors.py --retry    (tries the failed ones again)
"""
import json, os, shutil, signal, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

REV = Path(__file__).resolve().parent
ROOT = REV.parents[2]
spec = json.loads((ROOT / "experiments/study-2-final.json").read_text())
OUT = REV / "donors"
OUT.mkdir(exist_ok=True)
status_f = OUT / "status.json"
status = json.loads(status_f.read_text()) if status_f.exists() else {}

donors = list(dict.fromkeys(t["donor"] for t in spec["tasks"]))
first = set()
try:
    sel = json.loads((REV / "human/selection-key.json").read_text())
    key = json.loads((REV / "key.json").read_text())
    ids = {t["id"]: t["donor"] for t in spec["tasks"]}
    first = {ids[key[p]["task"]] for p in sel}
except (OSError, KeyError, ValueError):
    pass
donors.sort(key=lambda u: u not in first)

NAV = 'header, nav, [class*="navbar"], [class*="Navbar"], [class*="header"], [class*="Header"]'


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def wait_up(url, secs):
    end = time.time() + secs
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=5); return True
        except Exception:
            time.sleep(2)
    return False


def shoot(url, dest):
    from playwright.sync_api import sync_playwright
    got = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for vp, (w, h) in {"desktop": (1280, 800), "mobile": (390, 844)}.items():
            page = b.new_context(viewport={"width": w, "height": h}).new_page()
            try:
                page.goto(url, wait_until="networkidle", timeout=45000)
            except Exception:
                pass
            page.wait_for_timeout(2500)
            page.screenshot(path=str(dest / f"{vp}.png")); got.append(f"{vp}.png")
            for el in page.locator(NAV).all()[:8]:
                try:
                    bb = el.bounding_box()
                    if el.is_visible() and bb and bb["y"] < 200 and 20 < bb["height"] < 400 and bb["width"] > w * 0.4:
                        el.screenshot(path=str(dest / f"{vp}-nav.png")); got.append(f"{vp}-nav.png"); break
                except Exception:
                    continue
        b.close()
    return got


for i, url in enumerate(donors, 1):
    repo, commit = url.split("github.com/")[1].split("/tree/")
    owner, name = repo.split("/")[:2]
    tag = f"{owner}__{name}"
    dest = OUT / tag
    if (dest / "desktop.png").exists():
        print(f"[{i}/{len(donors)}] {tag}: already rendered"); continue
    if tag in status and "--retry" not in sys.argv:
        print(f"[{i}/{len(donors)}] {tag}: skipped, failed before ({status[tag]}); add --retry to try again"); continue
    src = ROOT / "examples" / tag / commit.split("/")[0]
    if not src.is_dir():
        status[tag] = "source not in examples/"; print(f"[{i}/{len(donors)}] {tag}: source missing"); continue
    print(f"[{i}/{len(donors)}] {tag}{' (spot-check)' if url in first else ''}: installing + building ...", flush=True)
    tmp = Path(tempfile.mkdtemp(prefix="fe-donor-")) / "site"
    shutil.copytree(src, tmp, ignore=shutil.ignore_patterns("node_modules", ".next", ".git", "out"))
    env = dict(os.environ, CI="1", NEXT_TELEMETRY_DISABLED="1")
    log = open(tmp.parent / "log.txt", "w")
    proc, how = None, ""
    try:
        r = subprocess.run(["npm", "install", "--no-audit", "--no-fund", "--loglevel=error", "--legacy-peer-deps"],
                           cwd=tmp, env=env, stdout=log, stderr=log, timeout=900)
        if r.returncode != 0:
            status[tag] = "npm install failed"; print("   npm install failed"); continue
        port = free_port()
        built = subprocess.run(["npx", "next", "build"], cwd=tmp, env=env, stdout=log, stderr=log, timeout=900).returncode == 0
        cmd, how = (["npx", "next", "start", "-p", str(port)], "next start") if built else (["npx", "next", "dev", "-p", str(port)], "next dev (build failed)")
        proc = subprocess.Popen(cmd, cwd=tmp, env=env, stdout=log, stderr=log, start_new_session=True)
        if not wait_up(f"http://127.0.0.1:{port}/", 120 if built else 240):
            status[tag] = f"server did not start ({how})"; print("   server did not start"); continue
        dest.mkdir(exist_ok=True)
        got = shoot(f"http://127.0.0.1:{port}/", dest)
        status[tag] = f"ok via {how}: {', '.join(got)}"
        print(f"   ok via {how}: {', '.join(got)}")
    except subprocess.TimeoutExpired:
        status[tag] = "timed out"; print("   timed out")
    except Exception as e:      # noqa: BLE001 - one donor must not stop the rest
        status[tag] = f"error: {str(e)[:200]}"; print(f"   error: {e}")
    finally:
        if proc:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except Exception:
                pass
        log.close()
        shutil.rmtree(tmp.parent, ignore_errors=True)
        status_f.write_text(json.dumps(status, indent=1))
print("\nDone. Status per donor in", status_f)
