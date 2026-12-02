"""Re-probe Study 2/3 sites with browser probe v12; compare checker v11 vs v12 (adds the host-style check) with review."""
import json, sys, collections
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
SITES, SDIR, REPO, BASES, OUT = sys.argv[1:6]
sys.path.insert(0, REPO)
from fusionedges import browser
SITES, SDIR, OUT = Path(SITES), Path(SDIR), Path(OUT)
tasks = {json.loads(l)['id']: json.loads(l) for l in open(Path(REPO) / 'bench/tasks.jsonl')}
bases = json.load(open(BASES))
res = json.loads((SDIR / 'results.json').read_text())['runs_detail']
rev = {r['run_id']: r['verdict'] for r in json.loads((SDIR / 'review/review-results.json').read_text())['rows']}
cache = OUT / 'probes.json'
probes = json.loads(cache.read_text()) if cache.exists() else {}
def probe(rid):
    for d in ('dist', 'build', 'out'):
        root = SITES / rid / 'project' / d
        if (root / 'index.html').exists():
            return rid, browser.inspect(root, 'navbar', wait_ms=1500)
    return rid, None
todo = [r['run_id'] for r in res if r['run_id'] not in probes]
with ThreadPoolExecutor(4) as ex:
    for i, (rid, p) in enumerate(ex.map(probe, todo)):
        probes[rid] = p
        if i % 10 == 0: cache.write_text(json.dumps(probes))
cache.write_text(json.dumps(probes))
def base_for(task):
    repo, sha = task['host'].split('github.com/')[1].split('/tree/')
    return bases.get(f"{repo.replace('/', '__')}-{sha[:12]}-navbar-b12.json")
KINDS = {'unstyled': 'is unstyled', 'responsive': 'wrong layout', 'host_restyled': 'restyled the host'}
rows = []
for r in res:
    p, b = probes.get(r['run_id']), base_for(tasks[r['task_id']])
    probs = browser.problems(p, b, 'navbar') if p and not p.get('skipped') else []
    hit = {k: [x for x in probs if s in x] for k, s in KINDS.items()}
    st = bool(r['strict_success'])
    rows.append({'run_id': r['run_id'], 'arm': r['arm'], 'task': r['task_id'], 'review': rev[r['run_id']], 'has_base': b is not None,
                 'v11': st and not hit['unstyled'] and not hit['responsive'],
                 'v12': st and not any(hit.values()), 'host_restyled': hit['host_restyled'][:1]})
def conf(key, xs):
    tp = sum(x[key] and x['review'] == 'works' for x in xs); fp = sum(x[key] and x['review'] != 'works' for x in xs)
    fn = sum(not x[key] and x['review'] == 'works' for x in xs); tn = len(xs) - tp - fp - fn; n = len(xs)
    po = (tp + tn) / n; pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / n ** 2
    return {'passes': tp + fp, 'tp': tp, 'fp': fp, 'precision': round(tp / (tp + fp), 3), 'recall': round(tp / (tp + fn), 3), 'kappa': round((po - pe) / (1 - pe), 3)}
summary = {'v11': conf('v11', rows), 'v12': conf('v12', rows),
           'removed_by_host_check': dict(collections.Counter(x['review'] for x in rows if x['v11'] and not x['v12'])),
           'flagged_any': dict(collections.Counter(x['review'] for x in rows if x['host_restyled'])),
           'runs_without_base': sum(not x['has_base'] for x in rows),
           'by_arm': {a: {'v11': conf('v11', [x for x in rows if x['arm'] == a]), 'v12': conf('v12', [x for x in rows if x['arm'] == a])} for a in sorted({x['arm'] for x in rows})}}
(OUT / 'v12-eval.json').write_text(json.dumps({**summary, 'rows': rows}, indent=1))
print(json.dumps({k: summary[k] for k in ('v11', 'v12', 'removed_by_host_check', 'flagged_any', 'runs_without_base')}, indent=1))
