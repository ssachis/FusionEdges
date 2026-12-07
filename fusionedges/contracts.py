"""Explicit acceptance contracts for any component; no navigation-specific heuristics.

Selectors and behavior are frozen before running. Assertions test presence/content/behavior;
visual donor fidelity still requires a separate blinded review.
"""
from __future__ import annotations
import os


def validate(contract):
    if not contract.get('selector') or not contract.get('preserve'):
        raise ValueError('Freeze component selector and host-preservation assertions before evaluation')
    if contract.get('interactive') and not contract.get('actions'):
        raise ValueError('Interactive components require behavior assertions')
    for item in contract.get('preserve', []):
        if not item.get('selector') or not item.get('text'):
            raise ValueError('Preservation assertions require selector and expected text')
    for action in contract.get('actions', []):
        if action.get('type') not in ('click','press') or not action.get('selector') or not action.get('expect'):
            raise ValueError('Actions require click/press, selector, and an expected state')
        if action['type']=='press' and not action.get('key'):
            raise ValueError('press requires a key')


def evaluate(page, contract, shots=None):
    validate(contract)
    problems=[]
    def check(item, scope=None):
        loc=(scope or page).locator(item['selector'])
        if loc.count()==0 and item.get('visible',True) is False:
            return None  # hidden may legitimately mean unmounted (e.g. a closed Radix panel)
        if loc.count()!=1:
            return f"expected exactly one {item['selector']}; found {loc.count()}"
        want=item.get('visible',True)
        seen=loc.is_visible()
        if not seen and want and os.environ.get('FUSIONEDGES_MARKER_DESCENDANTS')=='1':
            # candidate v13: a marker wrapper around a position:fixed/absolute navbar has a 0px box, so Playwright calls
            # it hidden although the navbar inside is on screen. Count the marker visible when something inside it is.
            seen=loc.locator('*:visible').count()>0
        if seen!=want:
            return f"unexpected visibility: {item['selector']}"
        if item.get('text') and ' '.join(item['text'].split()) not in ' '.join((loc.text_content() or '').split()):
            return f"expected content missing: {item['selector']}"
        if item.get('attribute') and loc.get_attribute(item['attribute'])!=item.get('value'):
            return f"unexpected {item['attribute']}: {item['selector']}"
        return None
    for assertion in [{'selector':contract['selector']}] + contract.get('preserve',[]) + contract.get('assertions',[]):
        try:
            bad=check(assertion)
            if bad:problems.append(bad)
        except Exception as e:problems.append(f"assertion could not run: {type(e).__name__}")
    if page.locator(contract['selector']).count() != 1:
        return problems  # missing component: do not wait on impossible interaction targets
    if os.environ.get('FUSIONEDGES_OVERLAP_CHECK')=='1':
        # candidate v14: a fixed/sticky navbar laid over the host page hides host text (reviewers: "covers the
        # heading"). For each host-preservation element, hit-test the centres of its first lines of text: if the
        # topmost element there belongs to the transferred component, that host text is covered.
        for item in contract.get('preserve',[]):
            try:
                host=page.locator(item['selector'])
                if host.count()!=1:continue  # missing host content is already reported above
                comp=page.locator(contract['selector']).element_handle()
                hit=page.evaluate(_COVERED, [comp, host.element_handle()])
                if hit and hit['covered']:
                    problems.append(f"host content covered by component: {item['selector']}")
            except Exception as e:problems.append(f"overlap check could not run: {type(e).__name__}")
    for action_index, action in enumerate(contract.get('actions',[]), 1):
        try:
            loc=page.locator(action['selector'])
            if action['type']=='click':loc.click(timeout=2000)
            else:loc.press(action['key'],timeout=2000)
            exp=action['expect']
            target=page.locator(exp['selector'])
            target.wait_for(state='visible' if exp.get('visible',True) else 'hidden',timeout=2000)
            bad=check(exp)
            if bad:problems.append(bad)
            if shots is not None:
                from pathlib import Path
                dest=Path(shots); dest.mkdir(parents=True,exist_ok=True)
                page.locator(contract['selector']).screenshot(path=str(dest/f'action-{action_index}.png'))
        except Exception as e:problems.append(f"behavior failed at {action['selector']}: {type(e).__name__}")
    # Preserve unrelated host content after the interaction as well.
    for item in contract.get('preserve',[]):
        try:
            bad=check(item)
            if bad:problems.append('after interaction: '+bad)
        except Exception as e:problems.append(f"host preservation check failed: {type(e).__name__}")
    return problems


# v14 hit test: centres of up to 3 text lines of the host element, only those inside the viewport.
_COVERED = """([c, el]) => {
  if (!c || !el || c.contains(el)) return null;
  const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {acceptNode: n => n.textContent.trim() ?
    NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT});
  let checked = 0, covered = 0, n;
  while ((n = w.nextNode()) && checked < 3) {
    const r = document.createRange(); r.selectNodeContents(n);
    for (const b of r.getClientRects()) {
      if (checked >= 3) break;
      const x = b.left + b.width / 2, y = b.top + b.height / 2;
      if (b.width < 1 || b.height < 1 || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
      checked++;
      const t = document.elementFromPoint(x, y);
      if (t && c.contains(t) && !el.contains(t)) covered++;
    }
  }
  return {checked, covered};
}"""
