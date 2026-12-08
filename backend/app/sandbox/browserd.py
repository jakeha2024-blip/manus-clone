#!/usr/bin/env python3
"""In-sandbox browser driver (runs INSIDE the sandbox, never in the backend process).

  python3 browserd.py call '<json action>'   -> prints one JSON line result (auto-starts the daemon)
  python3 browserd.py serve                  -> daemon: one headless Chromium page kept across calls

Actions: {"action":"navigate","url":..} | {"action":"click","selector":..} | {"action":"type","selector":..,"text":..,"submit":bool}
         {"action":"screenshot"} | {"action":"extract","selector":"body"} | {"action":"close"}
         take-control (no selector): {"action":"type_text","text":..} | {"action":"key","key":"Enter"}
         {"action":"scroll","dy":400,"x":640,"y":400} | {"action":"back"} | {"action":"reload"}
Every result carries url, title and screenshot_path (JPEG under .mc/shots/) so the backend can stream it to the computer panel.
No root needed: Chromium runs with --no-sandbox in an unprivileged container (arbitrary UID ok; HOME must be writable).
Listens on 127.0.0.1 only.
"""
import json, os, re, subprocess, sys, time, urllib.request

PORT = int(os.environ.get("MC_BROWSER_PORT", "9339"))

CHALLENGE = ('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="challenges.cloudflare.com"], '
             '[data-sitekey], #challenge-running, [data-captcha], input[name="captcha"]')


CODE_FIELD = ('input[autocomplete~="one-time-code" i], input[name="otp" i], input[id="otp" i], '
              'input[name="verification_code" i], input[id="verification-code" i], '
              'input[name="verificationCode" i], input[id="verificationCode" i]')


def captcha_present(page):
    return page.evaluate("""selector => {
        const visible = el => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length)
            && getComputedStyle(el).visibility !== 'hidden';
        const widgets = [...document.querySelectorAll(selector)].filter(visible);
        const solved = [...document.querySelectorAll(
            '[name="g-recaptcha-response"],[name="h-captcha-response"],[name="cf-turnstile-response"]'
        )].some(el => !!el.value);
        return widgets.some(el => !solved || /bframe|challenge-running/.test(el.src || el.id));
    }""", CHALLENGE)


def verification_pending(page):
    if captcha_present(page):
        return "captcha"
    from playwright.sync_api import Error
    for frame in page.frames:
        try:
            if any(field.is_visible() for field in frame.locator(CODE_FIELD).all()):
                return "verification_code"
        except Error:
            if not frame.is_detached():
                raise
    return None


def system_proxy():
    """Opt-in (MC_BROWSER_SYSTEM_PROXY=1): route Chromium through the machine's https proxy, for dev boxes whose
    only way out is a proxy. Off by default; pods and CI reach the web directly. Credentials are never logged."""
    if os.environ.get("MC_BROWSER_SYSTEM_PROXY") != "1":
        return None
    from urllib.parse import unquote, urlparse
    url = urllib.request.getproxies().get("https")
    if not url:
        return None
    u = urlparse(url)
    out = {"server": f"{u.scheme}://{u.hostname}:{u.port}"}
    if u.username:
        out.update(username=unquote(u.username), password=unquote(u.password or ""))
    return out


# Answer boxes an engine draws above its links (featured snippet, knowledge panel, people/profile card).
ANSWER_BOX = ("[data-attrid^='kc:'], [data-attrid*='age'], [data-attrid*='born'], .kp-header, .hgKElc, .IZ6rdc, .Z0LcW, "
              ".b_ans .b_focusTextLarge, .b_ans .b_focusTextMedium, .b_entityTP, .b_ans .b_rs_ans, "
              ".cm_content_wrap .detail_info, .api_cs_wrap .info_group, .profile_wrap, .cs_common_module .info_group")


def serve():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError, sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"], proxy=system_proxy())
    timeout = int(os.environ.get("MC_BROWSER_TIMEOUT_MS", "15000"))
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    context.set_default_timeout(timeout)
    page = context.new_page()
    state = {"n": 0, "challenge": None, "index": []}

    def restore_page():
        nonlocal page
        if page.is_closed():
            live = [p for p in context.pages if not p.is_closed()]
            page = live[-1] if live else context.new_page()
            state["index"] = []

    def target(a):
        if a.get("index") is not None:
            return state["index"][int(a["index"]) - 1] if 1 <= int(a["index"]) <= len(state["index"]) else None
        choices = [a.get("selector")] + (a.get("alternatives") or [])[:3]
        for selector in filter(None, choices):
            candidate = page.locator(selector).first
            try:
                candidate.wait_for(state="visible", timeout=min(timeout, 2500) if len(choices) > 1 else timeout)
                return candidate
            except Exception:
                if len(choices) == 1:
                    raise
        return None

    def act(a: dict) -> dict:
        nonlocal page
        kind = a.get("action", "screenshot")
        out = {}
        if kind == "close":
            return {"closed": True}
        restore_page()
        if kind == "challenge_status":
            state["challenge"] = verification_pending(page)
            return {"requires_user": state["challenge"]}
        if a.get("probe"):  # background search: a blocked engine must not leave the page locked for the agent
            state["challenge"] = None
        state["challenge"] = state["challenge"] or verification_pending(page)
        if state["challenge"] and not a.get("human"):
            kind = "screenshot"
        tabs = list(context.pages)
        if kind == "navigate":
            u = str(a.get("url", ""))
            if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", u):
                u = "https://" + u
            nav_timeout = int(a.get("timeout_ms") or 0) or None  # a background search gives up on a hung engine early
            if nav_timeout and a.get("probe"):
                try:
                    r = page.goto(u, wait_until="domcontentloaded", timeout=nav_timeout)
                except PlaywrightTimeoutError:
                    try:
                        page.goto("about:blank", timeout=3000)
                    except PlaywrightError:
                        pass
                    return {"error": f"navigation timed out after {nav_timeout} ms", "timed_out": True, "url": u}
            else:
                r = page.goto(u, wait_until="domcontentloaded")
            out["status"] = r.status if r else None
        elif kind == "click":
            try:
                if a.get("selector") or a.get("index") is not None or a.get("alternatives"):
                    selection = target(a)
                    if selection is None:
                        raise ValueError("element not found; inspect the page again")
                    selection.click()
                else:
                    page.mouse.click(float(a["x"]), float(a["y"]))
            except PlaywrightError:
                if not page.is_closed():
                    raise
            if page.is_closed():
                out["tab_closed"] = True
            restore_page()
            page.wait_for_load_state("domcontentloaded")
        elif kind == "type":
            if not (a.get("selector") or a.get("index") is not None or a.get("alternatives")):
                raise KeyError("selector or index required")
            selection = target(a)
            if selection is None:
                raise ValueError("element not found; inspect the page again")
            selection.fill(a.get("text", ""))
            if a.get("submit"):
                selection.press("Enter"); page.wait_for_load_state("domcontentloaded")
        elif kind == "type_text":  # take-control typing: no selector, the page has focus
            page.keyboard.type(str(a.get("text", "")))
        elif kind == "key":
            page.keyboard.press(str(a.get("key") or "Enter"))
        elif kind == "scroll":
            if a.get("selector"):
                box = page.locator(a["selector"]).bounding_box()
                if not box:
                    raise ValueError("scroll target is not visible")
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            else:
                page.mouse.move(float(a.get("x", 640)), float(a.get("y", 400)))
            page.mouse.wheel(0, float(a.get("dy", 400)))
        elif kind == "inspect_controls":
            out["controls"] = page.locator(a.get("selector") or "body").evaluate("""root =>
                Array.from(root.querySelectorAll('button,a,input,select,textarea,[role],[tabindex]'))
                .filter(el => el.checkVisibility())
                .slice(0, 30).map(el => ({
                    tag: el.tagName.toLowerCase(), type: el.getAttribute('type'),
                    label: (el.getAttribute('aria-label') || el.labels?.[0]?.innerText ||
                            el.innerText || el.placeholder || '').trim().slice(0,80),
                    selector: el.id ? '#' + CSS.escape(el.id) : null,
                    disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true'),
                    options: el.tagName === 'SELECT' ? Array.from(el.options).slice(0,15).map(
                        option => ({label:option.label,value:option.value})) : undefined
                }))""")
        elif kind in ("tabs", "tab"):
            pages = page.context.pages
            if kind == "tab":
                index = int(a["index"])
                if not 0 <= index < len(pages):
                    raise ValueError("tab index is out of range; list tabs first")
                page = pages[index]
                page.bring_to_front()
            out["tabs"] = [{"index": i, "url": p.url, "active": p == page} for i, p in enumerate(pages)]
        elif kind == "select":
            out["selected"] = page.locator(a["selector"]).select_option(str(a["value"]))
        elif kind == "upload":
            path = os.path.realpath(a["path"])
            if not os.path.isfile(path) or os.path.commonpath([os.getcwd(), path]) != os.getcwd():
                raise ValueError("upload requires an existing workspace file")
            page.locator(a["selector"]).set_input_files(path)
        elif kind == "back":
            page.go_back()
            page.wait_for_load_state("domcontentloaded")
        elif kind == "reload":
            page.reload(wait_until="domcontentloaded")
        elif kind == "extract":
            selector = a.get("selector")
            if selector:
                try:
                    text = page.inner_text(selector, timeout=1000)
                except PlaywrightTimeoutError:
                    out["missing_selector"] = selector
                    text = None
            else:
                text = page.inner_text("body")
            if text is not None:
                out["text"] = text[:int(a.get("max_chars", 8000))]
        elif kind == "serp":  # a search results page opened in the real browser -> [{title,url,snippet}]
            text = page.inner_text("body")[:4000].lower()
            out["blocked"] = ("/sorry/" in page.url or "unusual traffic" in text or "비정상적인 트래픽" in text
                              or "captcha" in text or "자동입력 방지" in text or "자동 입력 방지" in text)
            if not out["blocked"]:
                try:
                    box = page.evaluate(r"""sel => [...document.querySelectorAll(sel)].map(e => (e.innerText || '').trim())
                        .filter(Boolean).join(' \u00b7 ').replace(/\s+/g, ' ').slice(0, 600)""", ANSWER_BOX)
                except PlaywrightError:
                    box = ""
                if box:
                    out["answer_box"] = box
            out["results"] = [] if out["blocked"] else page.evaluate(r"""limit => {
                const seen = new Set(), res = [];
                for (const h of document.querySelectorAll('a h3, li.b_algo h2 a, h2 a, a.link_tit, a.title_link, a.news_tit, a.api_txt_lines.total_tit, .fds-comps-right-image-text-title, a[data-heatmap-target=".link"] .sds-comps-text-type-headline1, .total_tit a')) {
                    const a = h.closest('a') || h;
                    let url = a.href || '';
                    try { const u = new URL(url); if (u.pathname === '/url' && u.searchParams.get('q')) url = u.searchParams.get('q'); } catch (e) { continue; }
                    if (!/^https?:/.test(url) || seen.has(url) || /google\.|bing\.com\/(ck|search)|naver\.com\/(search|my)/.test(new URL(url).host + new URL(url).pathname)) continue;
                    const title = (h.innerText || '').trim();
                    if (!title) continue;
                    const box = a.closest('div.g, div.MjjYud, div[data-hveid], li.b_algo, li.bx, div.total_wrap, div.news_wrap, div.fds-ugc-block-mod, div.sds-comps-vertical-layout') || a.parentElement;
                    const snippet = (box ? box.innerText : '').replace(title, '').replace(/\s+/g, ' ').trim().slice(0, 300);
                    seen.add(url); res.push({title, url, snippet});
                    if (res.length >= limit) break;
                }
                // Naver's card layout (blogs, cafes, news, profile cards) has no title link the selectors above know
                for (const bx of document.querySelectorAll('.api_subject_bx, .fds-ugc-block-mod, .sc_new')) {
                    if (res.length >= limit) break;
                    const link = [...bx.querySelectorAll('a[href^="http"]')].find(a => !/search\.naver\.com|naver\.com\/(my|search)/.test(a.href) && (a.innerText || '').trim().length > 8);
                    if (!link || seen.has(link.href)) continue;
                    const head = bx.querySelector('.sds-comps-text-type-headline1, .title_area, .news_tit, .total_tit') || link;
                    const title = (head.innerText || '').replace(/새 창 열림/g, '').trim().slice(0, 120);
                    const snippet = (bx.innerText || '').replace(/새 창 열림/g, ' ').replace(title, '').replace(/\s+/g, ' ').trim().slice(0, 300);
                    if (!title) continue;
                    seen.add(link.href); res.push({title, url: link.href, snippet});
                }
                for (const r of res) r.snippet = r.snippet.replace(/새 창 열림/g, ' ').replace(/\s+/g, ' ').trim();
                return res;
            }""", int(a.get("limit", 10)))
        elif kind == "wait":
            selection = target(a)
            if selection is None:
                raise ValueError("wait needs a visible selector or element index")
            if a.get("index") is not None:
                selection.wait_for_element_state("visible", timeout=timeout)
        elif kind == "inspect":
            elements = page.locator("a[href],button,input:not([type=hidden]),select,textarea,[role=button]")
            state["index"] = []
            out["elements"] = []
            for element in elements.element_handles()[:150]:
                if not element.is_visible():
                    continue
                label = element.evaluate("""el => el.getAttribute('aria-label') || el.labels?.[0]?.innerText ||
                    el.getAttribute('placeholder') || el.innerText || el.getAttribute('name') || el.tagName""")
                state["index"].append(element)
                out["elements"].append({"index": len(state["index"]), "label": label.strip()[:100]})
                if len(state["index"]) >= 40:
                    break
        elif kind != "screenshot":
            raise ValueError(f"unknown action {kind}")
        new_pages = [p for p in context.pages if p not in tabs and not p.is_closed()]
        if new_pages:
            page = new_pages[-1]
            page.wait_for_load_state("domcontentloaded")
            out["popup"] = True
            state["index"] = []
        restore_page()
        if kind not in ("inspect", "inspect_controls", "screenshot", "wait", "extract", "scroll"):
            state["index"] = []
        if a.get("human") or not state["challenge"]:
            state["challenge"] = verification_pending(page) or state["challenge"]
        if state["challenge"]:
            out = {"requires_user": state["challenge"]}
        # screenshot goes to a file: stdout from the sandbox is size-capped, the backend reads the file binary-safe
        shots = os.path.join(os.getcwd(), ".mc", "shots"); os.makedirs(shots, exist_ok=True)
        state["n"] += 1
        path = os.path.join(shots, f"{state['n'] % 20}.jpg")  # ring of 20 files
        page.screenshot(path=path, type="jpeg", quality=60, mask=[f.locator(CODE_FIELD) for f in page.frames])
        out.update(url=page.url, title=page.title(), screenshot_path=os.path.relpath(path, os.getcwd()).replace(os.sep, "/"))
        return out

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            try:
                res, code = act(body), 200
            except Exception as e:
                pending = (verification_pending(page)
                           if body.get("action") != "challenge_status" and not page.is_closed() else None)
                if pending:
                    state["challenge"] = pending
                    res, code = act({"action": "screenshot"}), 200
                else:
                    detail = "Browser input failed" if body.get("human") else f"{type(e).__name__}: {e}"[:600]
                    res, code = {"error": detail, "url": page.url}, 200
            data = json.dumps(res).encode()
            self.send_response(code); self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data))); self.end_headers(); self.wfile.write(data)
            if body.get("action") == "close":
                os._exit(0)

    HTTPServer(("127.0.0.1", PORT), H).serve_forever()


def _post(a: dict, timeout: float = 60) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/", json.dumps(a).encode(), {"content-type": "application/json"})
    # never send loopback traffic through HTTP(S)_PROXY from the environment
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read())


def _log_path() -> str:
    """Next to the sandbox's own files, so the log is removed with the workdir; TMPDIR only as a fallback."""
    d = os.path.join(os.getcwd(), ".mc")
    try:
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "browserd.log")
    except OSError:
        return os.path.join(os.environ.get("TMPDIR", "/tmp"), "mc-browserd.log")


def call(a: dict) -> dict:
    try:
        return _post(a)
    except (ConnectionError, OSError):
        if a.get("action") == "close":
            return {"closed": True}
    log = open(_log_path(), "ab")
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "serve"], stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(60):
        time.sleep(0.5)
        try:
            return _post(a)
        except (ConnectionError, OSError):
            continue
    return {"error": "browser daemon did not start (see .mc/browserd.log next to the workdir)"}


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve()
    else:
        # marker line: merged stdout/stderr may carry unrelated noise (warnings, coverage, locale) after it
        result = json.dumps(call(json.loads(sys.argv[2] if len(sys.argv) > 2 else "{}")))
        # The sandbox shell keeps only the last 8000 characters of output, so a long extract would lose the
        # marker at the start of its line; the whole result also goes to a file the caller reads uncapped.
        out = os.environ.get("MC_RESULT_FILE") or os.path.join(".mc", f"result_{os.environ.get('MC_BROWSER_PORT', '9339')}.json")
        if os.path.isdir(os.path.dirname(out) or "."):
            try:
                with open(out, "w", encoding="utf-8") as f:
                    f.write(result)
            except OSError:
                pass
        print("__MC_RESULT__" + result, flush=True)
