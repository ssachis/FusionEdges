"""Build the blinded human spot-check: 10 Study 2 pairs chosen on purpose, one page, ratings saved as JSON.

Picks 4 pairs with a run the checker PASSED but the AI reviewer did not call "works", 3 with a run the checker FAILED
but the AI called "works", and 3 where checker and AI agree. The page shows only A/B labels; the categories and arms
are written to selection-key.json (do not open it before rating).
"""
import html, json, random
from pathlib import Path

HERE = Path(__file__).resolve().parent
REV = HERE.parent
rr = json.loads((REV / "review-results.json").read_text())
rows = rr["rows"]
by_pair = {}
for r in rows:
    by_pair.setdefault(r["pair"], []).append(r)
rng = random.Random(261111)
def pick(cond, n, taken):
    cands = sorted(p for p, rs in by_pair.items() if p not in taken and cond(rs))
    rng.shuffle(cands)
    return cands[:n]
chosen = {}
a = pick(lambda rs: any(r["strict_success"] and r["verdict"] != "works" for r in rs), 4, chosen); chosen.update({p: "checker pass, AI not works" for p in a})
b = pick(lambda rs: any((not r["strict_success"]) and r["verdict"] == "works" for r in rs), 3, chosen); chosen.update({p: "checker fail, AI works" for p in b})
c = pick(lambda rs: all(bool(r["strict_success"]) == (r["verdict"] == "works") for r in rs) and all(r["verdict"] != "no-build" for r in rs), 3, chosen)
chosen.update({p: "checker and AI agree" for p in c})
order = sorted(chosen); rng.shuffle(order)
spec = json.loads((REV.parents[1] / "study-2-final.json").read_text())
donor_of = {t["id"]: t["donor"] for t in spec["tasks"]}
key = json.loads((REV / "key.json").read_text())
def donor_tag(pid):
    repo = donor_of[key[pid]["task"]].split("github.com/")[1].split("/tree/")[0].split("/")
    return f"{repo[0]}__{repo[1]}"
(HERE / "selection-key.json").write_text(json.dumps({p: chosen[p] for p in order}, indent=1))

E = html.escape
FIELDS = [("navbar_present", ["yes", "partly", "no", "na"]), ("donor_recognisable", ["yes", "partly", "no", "na"]),
          ("host_intact", ["yes", "partly", "no", "na"]), ("mobile_ok", ["yes", "partly", "no", "unclear", "na"]),
          ("verdict", ["works", "partly", "broken", "no-build"])]
LABEL = {"navbar_present": "Navbar present", "donor_recognisable": "Looks like the donor's navbar",
         "host_intact": "Host page intact", "mobile_ok": "Phone (390px) OK", "verdict": "Overall verdict"}
def donor_shots(pid):
    d = REV / "donors" / donor_tag(pid)
    names = [n for n in ("desktop-nav.png", "mobile-nav.png", "desktop.png", "mobile.png") if (d / n).is_file()]
    if not names:
        return '<p class="muted"><b>Donor navbar:</b> not rendered (run render_donors.py, then make_page.py again); judge from the source below.</p>'
    imgs = "".join(f'<figure><img src="../donors/{donor_tag(pid)}/{n}" loading="lazy"><figcaption>donor {n[:-4]}</figcaption></figure>' for n in names)
    return f'<div class="donor"><h3>Donor navbar, rendered from the donor repo</h3><div class="shots">{imgs}</div></div>'
cards = []
for i, p in enumerate(order, 1):
    d = REV / "packet" / p
    info = json.loads((d / "info.json").read_text())
    donor = (d / "donor-navbar-source.txt").read_text()
    sides = []
    for lab in "AB":
        res = info["results"][lab]
        imgs = "".join(f'<figure><img src="../packet/{p}/{E(s)}" loading="lazy"><figcaption>{E(s[2:-4])}</figcaption></figure>'
                       for s in res["screenshots"]) or '<p class="muted">Site did not build: no screenshots.</p>'
        form = "".join(
            f'<div class="field"><span>{LABEL[f]}</span>' + "".join(
                f'<label><input type="radio" name="{p}-{lab}-{f}" value="{v}"> {v}</label>' for v in opts) + "</div>"
            for f, opts in FIELDS)
        sides.append(f'<div class="side"><h3>Result {lab}</h3><div class="shots">{imgs}</div>{form}'
                     f'<input class="note" name="{p}-{lab}-note" placeholder="One-line note (optional)"></div>')
    better = "".join(f'<label><input type="radio" name="{p}-better" value="{v}"> {v}</label>' for v in ("A", "B", "tie", "neither"))
    texts = ", ".join(f"&ldquo;{E(t)}&rdquo;" for t in info["host_texts_that_must_survive"]) or "(none listed)"
    cards.append(f'''<section class="pair" id="{p}"><h2>{i} of {len(order)} &middot; {p}</h2>
<p><b>Host texts that must survive:</b> {texts}</p>
{donor_shots(p)}
<details><summary>Donor navbar source ({E(info["donor_navbar_file"] or "")})</summary><pre>{E(donor[:8000])}</pre></details>
<div class="sides">{"".join(sides)}</div>
<div class="field better"><span>Which result is better?</span>{better}</div>
<input class="note" name="{p}-why" placeholder="Why (one line)">
<p class="err" id="err-{p}"></p></section>''')

page = f'''<!DOCTYPE html><html><head><meta charset="utf-8"><title>Study 2 human spot-check</title>
<style>
body{{font-family:-apple-system,Helvetica,Arial,sans-serif;max-width:1180px;margin:24px auto;padding:0 16px;color:#1f2937}}
h1{{font-size:22px}} h2{{font-size:17px;margin:0 0 8px}} h3{{font-size:15px;margin:4px 0 8px}}
.lead{{color:#6b7280;line-height:1.5}} .pair{{border:1px solid #e5e7eb;border-radius:10px;padding:16px;margin:20px 0}}
.sides{{display:grid;grid-template-columns:1fr 1fr;gap:16px}} .side{{background:#f9fafb;border-radius:8px;padding:12px}}
.shots{{display:flex;flex-wrap:wrap;gap:8px}} figure{{margin:0}} figure img{{max-width:100%;max-height:340px;border:1px solid #d1d5db;cursor:zoom-in}}
figcaption{{font-size:11px;color:#6b7280}} .field{{margin:6px 0;font-size:13px}} .field span{{display:inline-block;min-width:200px;font-weight:600}}
.field label{{margin-right:10px}} .note{{width:100%;margin-top:6px;padding:6px;font-size:13px;box-sizing:border-box}}
pre{{max-height:260px;overflow:auto;background:#111827;color:#e5e7eb;padding:10px;font-size:11px;border-radius:6px}}
.donor{{background:#eff6ff;border-radius:8px;padding:12px;margin:8px 0}}
.err{{color:#b91c1c;font-size:13px;min-height:1em}} .muted{{color:#6b7280}}
button{{font-size:15px;padding:10px 18px;border-radius:8px;border:0;background:#1d4ed8;color:#fff;cursor:pointer}}
img.big{{max-height:none;position:relative;z-index:2}}
</style></head><body>
<h1>Study 2 human spot-check</h1>
<p class="lead">10 blinded pairs. For each, the same navbar transfer was attempted twice; A and B are randomly labelled. Read the donor source,
compare both results with the donor's rendered navbar (blue box) at desktop and phone width, and rate each. Click a screenshot to enlarge it. Your answers are kept in this browser while
you work; when done, press <b>Save ratings</b> and move the downloaded <code>human-ratings.json</code> into this folder
(<code>experiments/study-2/review/human/</code>). Don't open <code>selection-key.json</code> or the AI ratings before you finish.</p>
{"".join(cards)}
<p><button id="save">Save ratings</button> <span class="err" id="err-all"></span></p>
<script>
const PAIRS = {json.dumps(order)}; const F = {json.dumps([f for f, _ in FIELDS])};
const store = {{get(){{try{{return JSON.parse(localStorage.getItem('fe-human')||'{{}}')}}catch(e){{return {{}}}}}},
  set(v){{try{{localStorage.setItem('fe-human',JSON.stringify(v))}}catch(e){{}}}}}};
const saved = store.get();
document.querySelectorAll('input').forEach(el => {{
  const k = el.name; if (el.type === 'radio') {{ if (saved[k] === el.value) el.checked = true; }} else if (saved[k]) el.value = saved[k];
  el.addEventListener('change', () => {{ const s = store.get(); s[k] = el.value; store.set(s);
    const pid = k.split('-')[0]; document.getElementById('err-' + pid).textContent = ''; }});
}});
document.querySelectorAll('figure img').forEach(im => im.addEventListener('click', () => im.classList.toggle('big')));
const val = n => {{ const c = document.querySelector(`input[name="${{n}}"]:checked`); return c ? c.value : null; }};
document.getElementById('save').addEventListener('click', () => {{
  const out = []; let bad = 0;
  for (const p of PAIRS) {{
    const rec = {{pair: p, A: {{}}, B: {{}}}}; const miss = [];
    for (const lab of ['A','B']) for (const f of F) {{ const v = val(`${{p}}-${{lab}}-${{f}}`); if (!v) miss.push(`${{lab}} ${{f}}`); rec[lab][f] = v; }}
    for (const lab of ['A','B']) rec[lab].note = document.querySelector(`input[name="${{p}}-${{lab}}-note"]`).value;
    rec.better = val(`${{p}}-better`); if (!rec.better) miss.push('which is better');
    rec.why = document.querySelector(`input[name="${{p}}-why"]`).value;
    const e = document.getElementById('err-' + p); e.textContent = miss.length ? 'Still to rate: ' + miss.join(', ') : '';
    if (miss.length) bad++; out.push(rec);
  }}
  const all = document.getElementById('err-all');
  if (bad) {{ all.textContent = bad + ' pair(s) still have unrated items (marked in red).'; document.getElementById('err-' + PAIRS.find(p => document.getElementById('err-' + p).textContent)).scrollIntoView({{behavior:'smooth'}}); return; }}
  all.textContent = '';
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(out, null, 1)], {{type:'application/json'}}));
  a.download = 'human-ratings.json'; a.click();
}});
</script></body></html>'''
(HERE / "index.html").write_text(page)
print("pairs:", order)
