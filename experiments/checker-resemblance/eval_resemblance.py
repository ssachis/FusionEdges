import json, sys, collections
from pathlib import Path
sys.path.insert(0, '/home/claude/fusionedges')
from fusionedges.resemblance import donor_labels, resemblance
tasks = {json.loads(l)['id']: json.loads(l) for l in open('/home/claude/fusionedges/bench/tasks.jsonl')}
lab_cache = {}
def labels(t):
    d = t['donor'].split('github.com/')[1].split('/tree/')[0].replace('/', '__')
    if d not in lab_cache: lab_cache[d] = donor_labels(Path('/home/claude/donors') / d, t['donor_component_file'])
    return lab_cache[d]
out = {}
for study, ev, rv in ((2, '/home/claude/v10s2/v10-eval.json', 'experiments/study-2/review/review-results.json'),
                      (3, '/home/claude/v10/v10-eval.json', 'experiments/study-3/review/review-results.json')):
    E = json.load(open(ev))['rows']; probes = json.load(open(Path(ev).parent / 'v10-probe.json'))
    R = {r['run_id']: r for r in json.load(open(rv))['rows']}
    rows = []
    for e in E:
        p = probes.get(e['run_id']); vis = (((p or {}).get('viewports') or {}).get('desktop') or {}).get('links') or []
        rs = resemblance(labels(tasks[e['task']]), vis)
        rr = R[e['run_id']]; donor_rating = rr.get('donor_recognisable') or rr.get('donor')
        rows.append({**e, 'res': rs, 'v11': e['v10'] and rs['pass'] is not False, 'donor_rating': donor_rating})
    def conf(key, xs):
        tp=sum(x[key] and x['review']=='works' for x in xs); fp=sum(x[key] and x['review']!='works' for x in xs)
        fn=sum(not x[key] and x['review']=='works' for x in xs); tn=len(xs)-tp-fp-fn; n=len(xs)
        po=(tp+tn)/n; pe=((tp+fp)*(tp+fn)+(fn+tn)*(fp+tn))/n**2
        return dict(passes=tp+fp, tp=tp, fp=fp, precision=round(tp/(tp+fp),3), recall=round(tp/(tp+fn),3), kappa=round((po-pe)/(1-pe),3))
    removed = [x for x in rows if x['v10'] and not x['v11']]
    by_rating = collections.defaultdict(list)
    for x in rows:
        if x['res']['recall'] is not None and x['donor_rating']: by_rating[x['donor_rating']].append(x['res']['recall'])
    out[study] = {'v10': conf('v10', rows), 'v10+resemblance': conf('v11', rows),
                  'removed': collections.Counter(x['review'] for x in removed),
                  'mean_recall_by_donor_rating': {k: round(sum(v)/len(v),2) for k, v in by_rating.items()},
                  'no_rule': sum(1 for x in rows if x['res']['pass'] is None)}
    json.dump(rows, open(f'/home/claude/v10/resemblance-study{study}.json','w'), indent=1, default=dict)
print(json.dumps(out, indent=1, default=dict))
