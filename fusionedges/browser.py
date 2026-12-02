"""Open the result in a real browser, the way a user would, and report what only a user would notice.

The build catches import and syntax errors. It does not catch a page that throws when you scroll, a navbar whose
links are hidden on desktop, or a component that renders unstyled. This module serves the built site, opens it
in headless Chromium at desktop (1280px) and phone (390px) width, scrolls, and records:
  - the component (navbar/header, footer, ...) and how many of its links are visible;
  - page errors and console errors at load and while scrolling;
  - whether the page scrolls sideways on a phone;
  - a screenshot per width.

Errors that the ORIGINAL site already throws (built once per commit and cached) do not count against a run.
Needs Python Playwright (`pip install playwright && python -m playwright install chromium`); without it the
check is skipped and says so.
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import shutil
import socketserver
import tempfile
import threading
from pathlib import Path

VIEWPORTS = {"desktop": (1280, 800), "mobile": (390, 844)}
NETWORK_NOISE = ("Failed to load resource", "net::ERR_")   # third-party CDNs etc. are not the agent's doing

ALIASES = {"nav": "navbar", "menu": "navbar", "topbar": "navbar", "navigation": "navbar", "appbar": "navbar"}
ROLE_SELECTORS = {
    "navbar": 'header, nav, [class*="navbar"], [class*="Navbar"], [class*="menubar"], [class*="header"]',
    "header": 'header, nav, [class*="header"]',
    "footer": 'footer, [class*="footer"], [class*="Footer"]',
}

PROBE = r"""
([selector, top]) => {
  const vis = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity !== 0; };
  let els = selector ? [...document.querySelectorAll(selector)].filter(vis) : [];
  els = els.filter(el => top ? el.getBoundingClientRect().top + scrollY < 160
                             : el.getBoundingClientRect().bottom + scrollY > document.body.scrollHeight - 400);
  // the navbar is the element that holds the most visible links; among equals the smallest (innermost) one, so a
  // tall hero <header> that merely contains the nav is not mistaken for it (browser check v2, 1 Nov)
  const nlinks = el => [...el.querySelectorAll('a, button')].filter(vis).length;
  const area = el => { const q = el.getBoundingClientRect(); return q.width * q.height; };
  const ranked = els.map(el => [el, nlinks(el), area(el)]);
  const most = ranked.reduce((m, x) => Math.max(m, x[1]), 0);
  const bar = most ? ranked.filter(x => x[1] === most).sort((a, b) => a[2] - b[2])[0][0]
                   : els.sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
  const r = bar ? bar.getBoundingClientRect() : null;
  const links = bar ? [...bar.querySelectorAll('a, button')].filter(vis)
    .map(a => (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ')).filter(Boolean) : [];
  // links the navbar contains but does not show (display:none, zero size): fine on a phone (collapsed menu),
  // a bug on desktop when they outnumber the visible ones
  const hidden = bar ? [...bar.querySelectorAll('a')].filter(a => !vis(a))
    .map(a => (a.textContent || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ')).filter(Boolean) : [];
  // text in the bar that is nearly unreadable against what is behind it (WCAG contrast < 2:1; the guideline is 3:1)
  const cv = document.createElement('canvas'); cv.width = cv.height = 1; const cx = cv.getContext('2d', {willReadFrequently: true});
  const rgb = c => {   // any CSS colour (rgb, oklab, oklch, color(), named) -> {r,g,b,a}, via the browser's own canvas
    if (!c || c === 'transparent') return {r: 0, g: 0, b: 0, a: 0};
    const m = c.match(/^rgba?\(([^)]+)\)$/);
    if (m) { const v = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return {r: v[0], g: v[1], b: v[2], a: v.length > 3 ? v[3] : 1}; }
    cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data; return d[3] ? {r: d[0], g: d[1], b: d[2], a: d[3] / 255} : {r: 0, g: 0, b: 0, a: 0}; };
  const lum = c => { const f = x => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const backdrop = el => {   // blend translucent backgrounds up to the first opaque one; null if an image/gradient is in the way
    const layers = [];
    for (let e = el; e; e = e.parentElement) { const s = getComputedStyle(e);
      if (s.backgroundImage && s.backgroundImage !== 'none') return null;
      const c = rgb(s.backgroundColor); if (c && c.a > 0) { layers.push(c); if (c.a >= 0.99) break; } }
    let out = {r: 255, g: 255, b: 255, a: 1};
    if (layers.length && layers[layers.length - 1].a >= 0.99) out = layers.pop();
    else { const html = rgb(getComputedStyle(document.documentElement).backgroundColor); if (html && html.a >= 0.99) out = html; }
    for (let i = layers.length - 1; i >= 0; i--) { const c = layers[i];
      out = {r: c.r * c.a + out.r * (1 - c.a), g: c.g * c.a + out.g * (1 - c.a), b: c.b * c.a + out.b * (1 - c.a), a: 1}; }
    return out; };
  const lowContrast = [];
  if (bar) for (const el of bar.querySelectorAll('*')) {
    if (!vis(el)) continue;
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join(' ').trim();
    if (!own) continue;
    const s = getComputedStyle(el), fg = rgb(s.color), bg = backdrop(el);
    if (!fg || !bg || fg.a < 0.5 || (s.webkitTextFillColor && s.webkitTextFillColor !== s.color && rgb(s.webkitTextFillColor) && rgb(s.webkitTextFillColor).a < 0.1)) continue;
    const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a), ratio = (hi + 0.05) / (lo + 0.05);
    if (ratio < 2) lowContrast.push({text: own.slice(0, 40), ratio: Math.round(ratio * 100) / 100});
  }
  // v10 (Dec 1): is the navbar actually styled? Three signals, each from browser defaults, not tuned on labels:
  // links in the user-agent default look (blue/purple + underline), raw browser buttons, and utility classes
  // (Tailwind-style) that are in the markup but not applied (the donor's CSS never reached the page).
  const isDefaultLink = a => { const s = getComputedStyle(a), c = rgb(s.color);
    const blue = (c.r === 0 && c.g === 0 && (c.b === 238 || c.b === 255)) || (c.r === 85 && c.g === 26 && c.b === 139);
    return blue && /underline/.test(s.textDecorationLine || s.textDecoration || ''); };
  const isDefaultButton = b => { const s = getComputedStyle(b), c = rgb(s.backgroundColor);
    const grey = [[239, 239, 239], [240, 240, 240], [233, 233, 237], [221, 221, 221]].some(([x, y, z]) => c.r === x && c.g === y && c.b === z && c.a > 0.9);
    return grey && s.appearance !== 'none' && s.borderTopStyle === 'outset'; };
  const RESP = /^(sm|md|lg|xl|2xl):(flex|grid|block|hidden|inline-flex|inline-block|inline)$/;
  const expect = {flex: s => /flex/.test(s.display), 'inline-flex': s => /flex/.test(s.display), grid: s => /grid/.test(s.display),   // inside a flex/grid parent, inline-* computes as its block form
    hidden: s => s.display === 'none', 'items-center': s => s.alignItems === 'center',
    'justify-between': s => s.justifyContent === 'space-between', 'justify-center': s => s.justifyContent === 'center',
    absolute: s => s.position === 'absolute', fixed: s => s.position === 'fixed', sticky: s => s.position === 'sticky',
    'rounded-full': s => s.borderTopLeftRadius !== '0px', 'font-bold': s => +s.fontWeight >= 700,
    'font-semibold': s => +s.fontWeight >= 600, uppercase: s => s.textTransform === 'uppercase'};
  const DISPLAY = new Set(['flex', 'inline-flex', 'grid', 'hidden']);
  let utilEls = 0, unapplied = 0; const unappliedEx = [];
  if (bar) for (const el of [bar, ...bar.querySelectorAll('*')]) {
    const toks = String(el.getAttribute('class') || '').split(/\s+/).filter(Boolean);
    const resp = toks.some(t => RESP.test(t));
    const mine = toks.filter(t => expect[t] && !(resp && DISPLAY.has(t)));
    if (!mine.length) continue;
    utilEls++;
    const s = getComputedStyle(el), bad = mine.filter(t => !expect[t](s));
    if (bad.length) { unapplied++; if (unappliedEx.length < 5) unappliedEx.push(`<${el.tagName.toLowerCase()} class="${bad.join(' ')}">`); }
  }
  // responsive display classes (md:hidden, hidden md:flex, ...) evaluated at this viewport's width: a mobile-only
  // element shown on desktop, or a desktop-only one shown on a phone, means the breakpoint CSS never applied
  const BP = {sm: 640, md: 768, lg: 1024, xl: 1280, '2xl': 1536}, W = window.innerWidth;
  const DISP = /^(?:(sm|md|lg|xl|2xl):)?(flex|grid|block|hidden|inline-flex|inline-block|inline)$/;
  let respEls = 0, respBad = 0; const respEx = [];
  if (bar) for (const el of [bar, ...bar.querySelectorAll('*')]) {
    const toks = String(el.getAttribute('class') || '').split(/\s+/).map(t => t.match(DISP)).filter(Boolean);
    if (!toks.some(m => m[1])) continue;
    respEls++;
    let eff = null, effBp = -1;
    for (const m of toks) { const bp = m[1] ? BP[m[1]] : 0; if (bp <= W && bp >= effBp) { eff = m[2]; effBp = bp; } }
    if (!eff) continue;
    const par = el.parentElement, parShown = !par || getComputedStyle(par).display !== 'none';
    const shown = getComputedStyle(el).display !== 'none';
    const bad = (eff === 'hidden' && vis(el)) || (eff !== 'hidden' && !shown && parShown);
    if (bad) { respBad++; if (respEx.length < 4) respEx.push(`<${el.tagName.toLowerCase()} class="${toks.map(m => m[0]).join(' ')}">`); }
  }
  const visLinks = bar ? [...bar.querySelectorAll('a')].filter(vis) : [];
  const visButtons = bar ? [...bar.querySelectorAll('button')].filter(vis) : [];
  const styling = {links: visLinks.length, default_links: visLinks.filter(isDefaultLink).length,
    buttons: visButtons.length, default_buttons: visButtons.filter(isDefaultButton).length,
    utility_elements: utilEls, unapplied_utilities: unapplied, unapplied_examples: unappliedEx,
    responsive_elements: respEls, responsive_unapplied: respBad, responsive_examples: respEx};
  // v12: the host page's own look, to compare with the original site (donor CSS that leaks restyles the host)
  const look = el => { const s = getComputedStyle(el);
    return {font: (s.fontFamily || '').split(',')[0].replace(/["']/g, '').trim().toLowerCase(), size: parseFloat(s.fontSize) || 0,
            weight: +s.fontWeight || 400, color: s.color, background: s.backgroundColor}; };
  const pageLook = {body: look(document.body), html_bg: getComputedStyle(document.documentElement).backgroundColor, headings: {}};
  for (const h of document.querySelectorAll('h1,h2,h3')) {
    if (h.closest('nav,header,footer') || (bar && bar.contains(h)) || !vis(h)) continue;
    const t = (h.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase().slice(0, 60);
    if (t.length >= 3 && !(t in pageLook.headings)) pageLook.headings[t] = look(h);
    if (Object.keys(pageLook.headings).length >= 8) break;
  }
  return {
    page_look: pageLook,
    styling,
    low_contrast: lowContrast.slice(0, 10),
    found: !!bar,
    hidden: [...new Set(hidden)].slice(0, 30),
    tag: bar ? bar.tagName.toLowerCase() : null,
    classes: bar ? String(bar.className || '').slice(0, 160) : null,
    height: r ? Math.round(r.height) : null,
    width: r ? Math.round(r.width) : null,
    links: [...new Set(links)].slice(0, 30),
    sideways: document.documentElement.scrollWidth > innerWidth + 2,
    overflow_px: Math.max(0, document.documentElement.scrollWidth - innerWidth),
    text: (document.body.innerText || '').trim().length,
  };
}
"""


def available() -> tuple:
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        return False, "Playwright is not installed: pip install playwright && python -m playwright install chromium"
    return True, ""


def site_root(project: Path):
    """The folder to serve: a built site (build/, dist/, out/) or, for a plain HTML project, the project itself."""
    from .verify import site_dir
    project = Path(project)
    d = site_dir(project)
    if d:
        return d
    if (project / "index.html").exists() and not (project / "package.json").exists():
        return project
    return None


class _Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_head(self):   # single-page apps: unknown paths fall back to index.html
        path = Path(self.translate_path(self.path))
        if not path.exists() and "." not in Path(self.path.split("?")[0]).name:
            self.path = "/index.html"
        return super().send_head()


def _serve(root: Path):
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(_Handler, directory=str(root)))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"


def _errors(lst):
    return [e for e in lst if not any(n in e for n in NETWORK_NOISE)]


def inspect(root: Path, component: str = "navbar", shots: Path | None = None, wait_ms: int = 2500, contract: dict | None = None) -> dict:
    """Open the site at both widths. Returns {viewport: {...}} plus 'skipped' when it could not run."""
    ok, why = available()
    if not ok:
        return {"skipped": True, "reason": why}
    from playwright.sync_api import sync_playwright
    kw = (component or "").lower().strip()
    selector = ROLE_SELECTORS.get(ALIASES.get(kw, kw))     # None: an unknown component, only errors are checked
    top = kw != "footer"
    httpd, url = _serve(Path(root))
    out = {"skipped": False, "url": url, "component": kw, "viewports": {}}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for vp, (w, h) in VIEWPORTS.items():
                ctx = browser.new_context(viewport={"width": w, "height": h})
                page = ctx.new_page()
                errs = {"load": [], "scroll": []}
                phase = ["load"]
                page.on("pageerror", lambda e: errs[phase[0]].append("pageerror: " + str(e).split("\n")[0][:200]))
                page.on("console", lambda m: errs[phase[0]].append("console: " + m.text.split("\n")[0][:200])
                        if m.type == "error" else None)
                try:
                    page.goto(url, wait_until="networkidle", timeout=30000)
                except Exception as e:      # noqa: BLE001 - a page that never settles is still checked
                    errs["load"].append("navigation: " + str(e).split("\n")[0][:200])
                page.wait_for_timeout(wait_ms)
                probe = page.evaluate(PROBE, [selector, top])
                if contract:
                    from .contracts import evaluate
                    probe["contract_problems"] = evaluate(page, contract, shots=shots / vp if shots else None)
                shot = None
                if shots:
                    shots.mkdir(parents=True, exist_ok=True)
                    shot = shots / f"{vp}.png"
                    if contract and page.locator(contract["selector"]).count() == 1:
                        target = page.locator(contract["selector"])
                        if target.is_visible():
                            target.screenshot(path=str(shots / f"{vp}-component.png"))
                    page.screenshot(path=str(shots / f"{vp}-full.png"), full_page=True)
                    page.evaluate("window.scrollTo(0,0)")
                    page.screenshot(path=str(shot))
                phase[0] = "scroll"
                for dy in (300, 900, -5000):
                    page.mouse.wheel(0, dy)
                    page.wait_for_timeout(400)
                out["viewports"][vp] = {**probe, "errors_load": _errors(errs["load"]), "errors_scroll": _errors(errs["scroll"]),
                                        "network_errors": len(errs["load"]) + len(errs["scroll"])
                                        - len(_errors(errs["load"])) - len(_errors(errs["scroll"])),
                                        "screenshot": str(shot) if shot else None,
                                        "screenshot_sha256": hashlib.sha256(shot.read_bytes()).hexdigest() if shot else None}
                ctx.close()
            browser.close()
    except Exception as e:      # noqa: BLE001
        return {"skipped": True, "reason": f"browser check could not run: {str(e).splitlines()[0][:200]}"}
    finally:
        httpd.shutdown()
        httpd.server_close()
    return out


def _norm(e: str) -> str:
    return e.split(":", 1)[-1].strip().lower()[:120]


def problems(result: dict, baseline: dict | None = None, component: str = "navbar") -> list:
    """What a user would notice, in plain words. Errors the original site already had are ignored."""
    if not result or result.get("skipped"):
        return []
    known = set()
    for v in ((baseline or {}).get("viewports") or {}).values():
        known |= {_norm(e) for e in v.get("errors_load", []) + v.get("errors_scroll", [])}
    out = []
    name = component or "component"
    vps = result.get("viewports", {})
    for vp, v in vps.items():
        label = "desktop (1280px)" if vp == "desktop" else "phone (390px)"
        out.extend(f"On {label}: {p}" for p in v.get("contract_problems", []))
        if v.get("text", 0) < 20:
            out.append(f"On {label} the page is blank (almost no text rendered).")
            continue
        if ALIASES.get(result.get("component"), result.get("component")) in ROLE_SELECTORS:
            if not v.get("found"):
                out.append(f"On {label} no {name} is visible.")
            elif result.get("component") != "footer" and vp == "desktop" and len(v.get("links", [])) < 2:
                out.append(f"On {label} the {name} shows only {len(v.get('links', []))} link(s) "
                           f"({', '.join(v.get('links', [])) or 'none'}): its links are probably hidden.")
            elif result.get("component") != "footer" and vp == "desktop" and len(v.get("hidden", [])) >= 2 and len(v.get("hidden", [])) >= len(v.get("links", [])):
                out.append(f"On {label} {len(v['hidden'])} of the {name}'s links are hidden "
                           f"({', '.join(v['hidden'][:5])}); only {', '.join(v.get('links', [])) or 'nothing'} is visible.")
            elif result.get("component") != "footer" and vp == "mobile" and not v.get("links"):
                out.append(f"On {label} the {name} has no visible link or menu button.")
            low = v.get("low_contrast") or []
            base_vp_early = ((baseline or {}).get("viewports") or {}).get(vp) or {}
            base_low = {x.get("text") for x in base_vp_early.get("low_contrast", [])}
            low = [x for x in low if x.get("text") not in base_low]
            if v.get("found") and low:
                out.append(f"On {label} the {name}'s text is nearly unreadable against its background: "
                           + ", ".join(f"'{x['text']}' ({x['ratio']}:1)" for x in low[:3]) + " (needs at least 3:1).")
            st, bst = v.get("styling") or {}, (base_vp_early.get("styling") or {})
            if v.get("found") and result.get("component") != "footer" and st:
                why = []
                if st.get("default_links", 0) >= 2 and st["default_links"] >= 0.5 * max(1, st.get("links", 0)) \
                        and st["default_links"] > bst.get("default_links", 0):
                    why.append(f"{st['default_links']} of its {st['links']} links show the browser's default look (blue, underlined)")
                if st.get("default_buttons", 0) >= 1 and st["default_buttons"] > bst.get("default_buttons", 0):
                    why.append(f"{st['default_buttons']} button(s) are raw, unstyled browser buttons")
                if st.get("unapplied_utilities", 0) >= 3 and st["unapplied_utilities"] >= 0.3 * max(1, st.get("utility_elements", 0)) \
                        and st["unapplied_utilities"] > bst.get("unapplied_utilities", 0):
                    why.append(f"{st['unapplied_utilities']} of {st['utility_elements']} elements carry utility classes that are not "
                               f"applied (e.g. {', '.join(st.get('unapplied_examples', [])[:2])}): the donor's CSS (Tailwind?) "
                               f"is not set up in this site")
                if why:
                    out.append(f"On {label} the {name} is unstyled: " + "; ".join(why) + ".")
                if st.get("responsive_unapplied", 0) >= 1 and st["responsive_unapplied"] > bst.get("responsive_unapplied", 0):
                    out.append(f"On {label} the {name} shows the wrong layout for this screen width: "
                               f"{st['responsive_unapplied']} element(s) with responsive classes are shown or hidden "
                               f"against them (e.g. {', '.join(st.get('responsive_examples', [])[:2])}); the breakpoint "
                               f"CSS (md:, lg:) is not applied.")
            # host-style check: recorded always, a failure only with FUSIONEDGES_HOST_STYLE_CHECK=1. Rejected as a gate
            # (Dec 2): on Study 2 it flagged 8 results reviewers judged working (CSS changes people do not see:
            # one sans font for another, body vs container background). See experiments/checker-v12-host-style/.
            pl, bpl = v.get("page_look") or {}, base_vp_early.get("page_look") or {}
            if pl and bpl and os.environ.get("FUSIONEDGES_HOST_STYLE_CHECK") == "1":
                changed = []
                for t, hb in (bpl.get("headings") or {}).items():
                    ha = (pl.get("headings") or {}).get(t)
                    if not ha:
                        continue
                    why_h = []
                    if hb.get("font") and ha.get("font") != hb.get("font"):
                        why_h.append(f"font {hb['font']} -> {ha.get('font')}")
                    if hb.get("size") and abs((ha.get("size") or 0) - hb["size"]) > 0.15 * hb["size"]:
                        why_h.append(f"size {hb['size']:.0f}px -> {ha.get('size', 0):.0f}px")
                    if abs((ha.get("weight") or 400) - (hb.get("weight") or 400)) >= 200:
                        why_h.append(f"weight {hb.get('weight')} -> {ha.get('weight')}")
                    if _cdist(ha.get("color"), hb.get("color")) > 60:
                        why_h.append(f"colour {hb.get('color')} -> {ha.get('color')}")
                    if why_h:
                        changed.append(f"'{t[:30]}' ({', '.join(why_h)})")
                matched = sum(1 for t in (bpl.get("headings") or {}) if t in (pl.get("headings") or {}))
                body = []
                bb, ab = bpl.get("body") or {}, pl.get("body") or {}
                if bb.get("font") and ab.get("font") != bb.get("font"):
                    body.append(f"page font {bb['font']} -> {ab.get('font')}")
                if _cdist(_page_bg(pl), _page_bg(bpl)) > 60:
                    body.append(f"page background {_page_bg(bpl)} -> {_page_bg(pl)}")
                if len(changed) >= 2 or (matched == 1 and changed) or body:
                    out.append(f"On {label} the transfer restyled the host page itself (donor CSS leaking?): "
                               + "; ".join(body + changed[:3]) + ".")
            if result.get("component") != "footer" and v.get("found") and (v.get("height") or 0) > 160:
                out.append(f"On {label} the {name} is {v['height']}px tall: it is probably unstyled.")
        base_vp = ((baseline or {}).get("viewports") or {}).get(vp) or {}
        if vp == "mobile" and v.get("sideways") and not base_vp.get("sideways"):   # the original site may already do this
            out.append(f"On {label} the page scrolls sideways (something is wider than the screen).")
        elif (vp == "mobile" and v.get("sideways") and base_vp.get("sideways")
              and v.get("overflow_px") is not None and base_vp.get("overflow_px") is not None
              and v["overflow_px"] > base_vp["overflow_px"] + 4):
            out.append(f"On {label} horizontal overflow increased from {base_vp['overflow_px']}px to {v['overflow_px']}px.")
        for phase, key in (("when the page loads", "errors_load"), ("while scrolling", "errors_scroll")):
            new = [e for e in v.get(key, []) if _norm(e) not in known]
            if new:
                out.append(f"On {label} the page throws {phase}: {new[0]}" + (f" (+{len(new) - 1} more)" if len(new) > 1 else ""))
    seen, uniq = set(), []
    for p in out:       # the same error at both widths is one problem
        k = p.split(": ", 1)[-1] if "throws" in p else p
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return uniq


def _rgba(c):
    import re as _re
    m = _re.match(r"rgba?\(([^)]+)\)", c or "")
    if not m:
        return None
    v = [float(x) for x in _re.split(r"[ ,/]+", m.group(1).strip()) if x]
    return (v + [1.0])[:4] if len(v) >= 3 else None


def _cdist(a, b) -> float:
    """Largest channel difference between two CSS rgb() colours; 0 when either is unknown or transparent."""
    x, y = _rgba(a), _rgba(b)
    if not x or not y or x[3] < 0.5 or y[3] < 0.5:
        return 0.0
    return max(abs(x[i] - y[i]) for i in range(3))


def _page_bg(look: dict) -> str | None:
    """The page's visible background: body's if opaque, else html's, else white."""
    b = (look.get("body") or {}).get("background")
    if _rgba(b) and _rgba(b)[3] >= 0.5:
        return b
    h = look.get("html_bg")
    return h if _rgba(h) and _rgba(h)[3] >= 0.5 else "rgb(255, 255, 255)"


BASELINE_VERSION = "b12"   # bump when the probe records something new, so cached originals are re-rendered


def baseline(repo: dict, component: str, log=print) -> dict | None:
    """Browser result for the ORIGINAL site at the run's commit, built once and cached in examples/.browser/."""
    from . import paths
    from .verify import run_build
    commit = repo.get("commit") or ""
    if not commit:
        return None
    cache = paths.EXAMPLES / ".browser" / f"{(repo.get('label') or 'site').replace('/', '__')}-{commit[:12]}-{component}-{BASELINE_VERSION}.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text())
        except ValueError:
            pass
    ok, _ = available()
    if not ok:
        return None
    tmp = Path(tempfile.mkdtemp(prefix="fe-base-"))
    try:
        from .rescore import _export
        site = _export(repo, tmp / "site")
        if site is None:
            return None
        if site != tmp / "site":
            shutil.copytree(site, tmp / "site", dirs_exist_ok=True, ignore=shutil.ignore_patterns("node_modules", ".git"))
            site = tmp / "site"
        log("[browser] building the original site once, to know which errors it already has")
        b = run_build(site)
        root = site_root(site)
        if b.get("ok") is False or root is None:
            return None
        res = inspect(root, component, shots=None, wait_ms=2000)
        if not res.get("skipped"):
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(res))
        return res
    except Exception as e:      # noqa: BLE001
        log(f"[browser] could not check the original site ({e})")
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check(project: Path, component: str, shots: Path | None = None, base: dict | None = None, contract: dict | None = None) -> dict:
    """inspect + problems, for the pipeline. Returns {'skipped', 'reason'} or the result with 'problems' and 'pass'."""
    root = site_root(Path(project))
    if root is None:
        return {"skipped": True, "reason": "no built site to open (no build/, dist/ or out/ with index.html)"}
    res = inspect(root, component, shots, contract=contract)
    if res.get("skipped"):
        return res
    res["problems"] = problems(res, base, component)
    res["pass"] = not res["problems"]
    res["baseline_used"] = bool(base)
    return res
