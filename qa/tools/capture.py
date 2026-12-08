#!/usr/bin/env python3
"""Capture the live manus.im share page and the clone's task screen at one viewport.

  PLAYWRIGHT_BROWSERS_PATH=/workspace/.cache/ms-playwright \
  LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu \
  python3 qa/tools/capture.py --w 1440 --h 900 --run 1 [--targets real-share,clone-task]

Writes /workspace/tmp/qa-capture/<W>x<H>/run<N>/{<target>.png,log.json} with, per target:
  masks  : brand-word / logo rects (painted magenta on both sides before diffing)
  regions: sidebar / header / composer / chat / computer boxes from each page's own DOM
  state  : the scroll + panel normalisation that was applied (logged, not hidden)

State normalisation (applied to real and clone alike, because the live page's chat sits at
the top when a share link first opens and at the bottom right after the panel is opened):
  *-share / clone-task-closed : chat scrolled to the top
  *-computer / clone-task    : chat scrolled to the bottom, computer panel open
"""
import argparse, functools, http.server, json, os, socketserver, subprocess, sys, threading, time

ap = argparse.ArgumentParser()
ap.add_argument('--w', type=int, default=1440)
ap.add_argument('--h', type=int, default=900)
ap.add_argument('--run', type=int, default=1)
ap.add_argument('--targets', default='')
ap.add_argument('--dist', default=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'frontend', 'dist'))
ap.add_argument('--port', type=int, default=4185)
ap.add_argument('--scheme', default='light', choices=['light', 'dark'])
ap.add_argument('--locale', default='en-US', choices=['en-US', 'ko-KR'])
ap.add_argument('--clone-base', help='Use an already running clone instead of serving --dist')
ap.add_argument('--out', default='/workspace/tmp/qa-capture')
A = ap.parse_args()
OUT = f'{A.out}/{A.w}x{A.h}/run{A.run}'
os.makedirs(OUT, exist_ok=True)
SHARE = 'https://manus.im/share/lR2i9COtWc3esId2bPF0B0'
CLONE = A.clone_base or f'http://127.0.0.1:{A.port}'

TARGETS = [
    dict(name='real-home', url='https://manus.im/', kind='real', wait=8000),
    dict(name='real-share', url=SHARE, kind='real', wait=10000, state='top'),
    dict(name='real-share-computer', url=SHARE, kind='real', wait=10000, state='bottom', panel=True),
    dict(name='clone-home', url=CLONE + '/', kind='clone', wait=3000),
    dict(name='clone-task', url=CLONE + '/?demo=1#/share/demo', kind='clone', wait=14000, state='bottom'),
    dict(name='clone-task-closed', url=CLONE + '/?demo=1#/share/demo', kind='clone', wait=14000, state='top', close=True),
]
if A.targets:
    want = set(A.targets.split(','))
    TARGETS = [t for t in TARGETS if t['name'] in want]

from playwright.sync_api import sync_playwright

FREEZE = '*{caret-color:transparent!important;animation:none!important;transition:none!important}'
# Deterministic-font normalisation for the share/task pairs (opt-in, logged as fonts='norm'):
# the reference page's own stack has no resolvable member on this Linux box (its body text falls
# back to FreeSerif while the clone — like the real app on macOS — uses a sans), so both pages get
# the same stack before the shot and the metric measures layout, not the box's font substitution.
FONT_NORM = '''
* { font-family: "Liberation Sans", "FreeSans", sans-serif !important; }
code, pre, kbd, samp, .monaco-editor, .monaco-editor *, textarea { font-family: "Liberation Mono", "FreeMono", monospace !important; }
'''
HIDE3P = '#credential_picker_container,#credential_picker_iframe,iframe[src*="accounts.google.com"]{display:none!important}'

# Only the conversation scroller is normalised (never the computer panel's document).
JS_SCROLLERS = """([pos, kind]) => {
  const els = kind === 'clone'
    ? [...document.querySelectorAll('.chat__scroll')]
    : [...document.querySelectorAll('.simplebar-content-wrapper')];
  els.forEach(e => { e.scrollTop = pos === 'top' ? 0 : e.scrollHeight; });
  window.scrollTo(0, 0);
  return els.length;
}"""

JS_INSPECT = r"""
(kind) => {
  const W = innerWidth, H = innerHeight;
  const R = r => [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)];
  const vis = r => r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < H && r.right > 0 && r.left < W;
  const masks = [];
  const re = kind === 'real' ? /(^|[^A-Za-z/])(manus)(?![A-Za-z])/gi : /\b(agent|Agent)(?:'s)?\b/g;
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = tw.nextNode())) {
    const t = n.nodeValue; re.lastIndex = 0; let m;
    const pe = n.parentElement; if (!pe) continue;
    const cs = getComputedStyle(pe); if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    while ((m = re.exec(t))) {
      let s = m.index, e = m.index + m[0].length;
      if (kind === 'real') { s = m.index + m[1].length; e = s + m[2].length; }
      const rg = document.createRange(); rg.setStart(n, s); rg.setEnd(n, e);
      for (const r of rg.getClientRects()) if (vis(r)) masks.push([...R(r), 'brand-word:' + t.slice(s, e)]);
    }
  }
  for (const el of document.querySelectorAll('svg,img')) {
    const r = el.getBoundingClientRect();
    if (!vis(r) || r.width > 48 || r.height > 48 || r.width < 8) continue;
    const topLeft = r.top < 56 && r.left < Math.min(140, W * 0.3);
    const nearWord = masks.some(m => m[4].startsWith('brand') && Math.abs((m[1] + m[3] / 2) - (r.top + r.height / 2)) < 16 && m[0] - r.right >= -2 && m[0] - r.right < 28);
    if (topLeft || nearWord) masks.push([...R(r), 'logo:' + el.tagName.toLowerCase()]);
  }
  if (kind === 'real') { for (const a of document.querySelectorAll('a')) { const r = a.getBoundingClientRect();
    if (vis(r) && r.top < 56 && r.left < W * 0.25 && r.width < 220 && a.querySelector('svg,img')) masks.push([...R(r), 'logo:header-link']); } }
  else { for (const el of document.querySelectorAll('.mark')) { const r = el.getBoundingClientRect(); if (vis(r)) masks.push([...R(r), 'logo:clone']); } }

  const regions = {};
  const box = el => el ? R(el.getBoundingClientRect()) : null;
  const q = s => document.querySelector(s);
  const full = [...document.querySelectorAll('body *')].map(e => [e, e.getBoundingClientRect()]).filter(([e, r]) => r.height >= H - 2 && r.top <= 1);
  if (kind === 'clone') {
    regions.sidebar = box(q('aside.rail'));
    regions.header = box(q('[data-test=task-header],[data-test=share-header]')) || null;
    regions.chat = box(q('.chatcol'));
    regions.composer = box(q('.bbar')) || null;
    regions.computer = box(q('[data-test=computer]'));
  } else {
    const ta = q('textarea') || q('[contenteditable="true"]');
    if (ta) { let c = ta; while (c && c !== document.body) { const s = getComputedStyle(c); if (parseFloat(s.borderRadius) >= 12 && parseFloat(s.borderTopWidth) > 0) break; c = c.parentElement; } regions.composer = box(c); }
    const hdr = [...document.querySelectorAll('header,nav')].map(e => [e, e.getBoundingClientRect()]).filter(([e, r]) => r.top < 2 && r.height > 30 && r.height < 120 && r.left < 2);
    if (hdr.length) regions.header = R(hdr.sort((a, b) => b[1].width - a[1].width)[0][1]);
    const right = full.filter(([e, r]) => r.left > W * 0.3 && r.width > 200).sort((a, b) => b[1].width - a[1].width)[0];
    if (right) regions.computer = R(right[1]);
    const left = full.filter(([e, r]) => r.left < 1 && r.width < W - 2 && r.width > 200).sort((a, b) => b[1].width - a[1].width)[0];
    if (location.pathname.startsWith('/share')) {
      regions.chat = left ? R(left[1]) : [0, 0, W, H];
      const bars = [...document.querySelectorAll('div')].map(e => [e, e.getBoundingClientRect()]).filter(([e, r]) => getComputedStyle(e).position === 'sticky' && r.bottom > H - 40 && r.height > 30 && r.height < 200 && vis(r));
      if (bars.length) regions.composer = R(bars.sort((a, b) => b[1].height - a[1].height)[0][1]);
    }
  }
  return { masks, regions };
}
"""

JS_OPEN_PANEL = r"""() => {
  const els = [...document.querySelectorAll('body *')].filter(e => /(?:Step|단계)\s*\d+\s*\/\s*\d+/.test(e.textContent || '') && (e.textContent || '').length < 200);
  els.sort((a, b) => a.textContent.length - b.textContent.length);
  const el = els[0]; if (!el) return null;
  let bar = el;
  for (let i = 0; i < 8 && bar; i++) { const r = bar.getBoundingClientRect(); if (r.width > Math.min(300, innerWidth * 0.7)) break; bar = bar.parentElement; }
  const r = bar.getBoundingClientRect();
  return [r.left + 31, r.top + r.height / 2];
}"""


def serve(directory, port):
    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(('127.0.0.1', port), functools.partial(Q, directory=directory))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def ready(p, target):
    if target['kind'] == 'real':
        if '/share' in target['url']:
            p.get_by_text('다시 보기' if A.locale == 'ko-KR' else 'Watch again', exact=True).wait_for(timeout=40000)
        else:
            p.wait_for_function("""() => !!document.querySelector('p[data-placeholder="Assign a task or ask anything"]')
                || [...document.querySelectorAll('h1')].some(h => h.innerText.trim() === '무엇을 도와드릴까요?')""", timeout=40000)
    else:
        if '/share/' in target['url']:
            p.wait_for_selector('[data-test=replay-done]', timeout=40000)
            p.wait_for_function("() => [...document.images].every(i => i.complete)", timeout=20000)
        elif 'task' in target['url']:
            p.wait_for_selector('[data-test=task-done]', timeout=40000)
            p.wait_for_function("() => [...document.images].every(i => i.complete && i.naturalWidth > 0)", timeout=20000)
        p.wait_for_function("() => document.fonts.status === 'loaded'", timeout=15000)


def main():
    srv = serve(A.dist, A.port) if not A.clone_base and any(t['kind'] == 'clone' for t in TARGETS) else None
    log = {}
    with sync_playwright() as pw:
        launch = dict(args=['--disable-gpu', '--no-sandbox', '--font-render-hinting=none'])
        _px = os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy')
        if _px and not os.environ.get('CAPTURE_NO_PROXY'):  # boxes whose outbound HTTPS only works through a proxy
            from urllib.parse import urlsplit, unquote
            u = urlsplit(_px)
            launch['proxy'] = {'server': f'{u.scheme}://{u.hostname}:{u.port}', 'bypass': '127.0.0.1,localhost'}
            if u.username:
                launch['proxy'].update(username=unquote(u.username), password=unquote(u.password or ''))
        b = pw.chromium.launch(**launch)
        for t in TARGETS:
            ctx = b.new_context(viewport={'width': A.w, 'height': A.h}, device_scale_factor=1, locale=A.locale,
                                timezone_id='America/Los_Angeles', color_scheme=A.scheme)
            p = ctx.new_page()
            try:
                p.goto(t['url'], wait_until='domcontentloaded', timeout=60000)
                time.sleep(t['wait'] / 1000 * 0.25)
                ready(p, t)
                p.add_style_tag(content=HIDE3P)
                if t.get('fonts') == 'norm':
                    p.add_style_tag(content=FONT_NORM)
                    time.sleep(0.8)
                if t.get('panel'):
                    p.evaluate(JS_SCROLLERS, ['bottom', t['kind']])
                    pt = p.evaluate(JS_OPEN_PANEL)
                    if pt:
                        p.mouse.click(pt[0], pt[1]); time.sleep(4)
                        opened = p.evaluate("() => /is using|사용 중입니다/i.test(document.body.innerText)")
                    else:
                        opened = False
                    t['panel_opened'] = bool(opened)
                    if not opened:
                        raise RuntimeError('Live computer panel did not open')
                if t['name'] == 'clone-task' and not p.locator('[data-test=computer]').count():
                    p.locator('[data-test=panel-open],[data-test=share-show-computer]').first.click()
                if t.get('close'):
                    p.evaluate("() => document.querySelector('[data-test=computer] .pc__x')?.click()")
                    time.sleep(0.8)
                if t.get('state'):
                    n = p.evaluate(JS_SCROLLERS, [t['state'], t['kind']])
                    t['scrollers'] = n
                    time.sleep(0.6)
                p.add_style_tag(content=FREEZE)
                p.evaluate("() => document.querySelectorAll('video').forEach(v => { try { v.pause(); v.currentTime = 0 } catch (e) {} })")
                time.sleep(0.5)
                info = p.evaluate(JS_INSPECT, t['kind'])
                st = p.evaluate("() => ({scrollY, t: new Date().toISOString()})")
                p.screenshot(path=f"{OUT}/{t['name']}.png", timeout=60000)
                log[t['name']] = {'kind': t['kind'], 'state': t.get('state'), 'panel': t.get('panel_opened'), 'fonts': t.get('fonts', 'raw'),
                                  'locale': A.locale, 'scheme': A.scheme, 'device_scale_factor': 1,
                                  'scrollers': t.get('scrollers'), **st, **info}
                print(t['name'], 'ok', 'masks=%d' % len(info['masks']),
                      ' '.join(f'{k}:{v}' for k, v in info['regions'].items() if v), flush=True)
            except Exception as e:
                log[t['name']] = {'error': type(e).__name__}
                print(t['name'], 'ERROR', type(e).__name__, flush=True)
            ctx.close()
        b.close()
    if srv:
        srv.shutdown()
    f = f'{OUT}/log.json'
    json.dump({**(json.load(open(f)) if os.path.exists(f) else {}), **log}, open(f, 'w'), indent=1)
    print('->', OUT)


if __name__ == '__main__':
    main()
