"""Agent tools. Pattern: TOOLS (prompt text) + TOOLKIT (function -> event `name`) + run_tool() -> JSON-able content
that becomes the `tool` event's `content` (status=called). `ctx` (optional) gives tools the session id and emit()
for side-channel events (browser_frame, preview). spawn_subagents is handled in loop.py (needs the LLM)."""
from __future__ import annotations
import base64, json, os, shutil, subprocess, sys, time, uuid
from contextlib import nullcontext
from ..config import settings
from . import media, playbooks, web

TOOLS = {
    "shell_exec": "Run a bash command in your computer's working folder. args: {command, timeout?: seconds<=120}",
    "file_read": "Read a file. args: {path}",
    "file_write": "Write a file. args: {path, content}",
    "code_exec": "Run a code snippet and get stdout/stderr. args: {language: python|node, code, timeout?: seconds<=120}",
    "web_search": "Search public web results. args: {query, max_results?, source?: auto|naver|google-news|duckduckgo-html|duckduckgo-lite|bing|wikipedia|searxng}",
    "web_fetch": "Fetch a URL as plain text. args: {url, max_chars?}",
    "browser_navigate": "Open a URL in your browser (screenshot returned). args: {url}",
    "browser_click": "Click an element. args: {index} from latest inspect, {selector, alternatives?: [str]}, or {x, y}",
    "browser_type": "Fill a field. args: {index or selector, text, alternatives?: [str], submit?: bool}",
    "browser_inspect": "List visible interactive elements with ephemeral indices. args: {}",
    "browser_wait": "Wait for an element to be visible. args: {index or selector, alternatives?: [str]}",
    "browser_scroll": "Scroll down or up. args: {dy, x?, y?}",
    "browser_extract": "Get visible text of the page or an element. args: {selector?}",
    "browser_screenshot": "Take a browser screenshot. args: {}",
    "browser_control": "Inspect visible control labels/selectors, switch tabs, operate a form or scroll. args: {action: inspect|tabs|tab|key|scroll|select|upload|wait, index?: zero-based tab, selector?: CSS/Playwright locator, key?: str, dy?: pixels, value?: option value, path?: workspace file}",
    "preview_port": "Make a web server you started (listening on 0.0.0.0:<port>) viewable by the user. args: {port}",
    "spawn_subagents": "Split independent work across parallel workers; results are merged. args: {tasks: [str, ...]}",
    "schedule_task": "Schedule a task to run later or repeatedly. args: {prompt, delay_seconds?, interval_seconds?}",
    "chaehomdan": "Korean 체험단 (product-testing campaign) playbook: eligible platforms, the exclusion rules, the application steps and when to hand over to the user. args: {platform?, campaign?, limit?}",
    "generate_image": "Create an image for the user: a data chart, a flow diagram or a designed poster. args: {prompt, title?, subtitle?, kind?: auto|chart|diagram|poster, data?: {labels:[str], values:[num], chart?: bar|line|donut}, steps?: [str], width?, height?}",
    "create_slides_doc": "Create a slide deck or a document the user can open. args: {title, kind?: slides|doc, slides?: [{title, bullets:[str]}], content?: markdown (## or --- starts a slide)}",
    "message_notify": "Send a short progress note to the user. args: {text}",
    "message_ask_user": "Ask the user a blocking question. args: {text}",
    "step_complete": "Finish the current step. args: {success: bool, result: str}",
}
TOOLKIT = {"shell_exec": "shell", "file_read": "file", "file_write": "file", "message_notify": "message",
           "generate_image": "image", "create_slides_doc": "deck",
           "message_ask_user": "message", "step_complete": "plan", "code_exec": "code",
           "web_search": "search", "web_fetch": "fetch", "preview_port": "preview",
           "spawn_subagents": "subagent", "schedule_task": "schedule", "chaehomdan": "chaehomdan",
           **{t: "browser" for t in TOOLS if t.startswith("browser_")}}
SUBAGENT_TOOLS = [t for t in TOOLS if t not in ("spawn_subagents", "message_ask_user", "schedule_task")]

# --- tool routing -------------------------------------------------------------------------------
# A 1.7B model (or any model) picks better from a handful of relevant tools than from all 17. The
# step text chooses the group; the essentials are always there. Routing is advisory: a call to any
# other real tool still runs (see loop._act), it just isn't advertised in the prompt.
ESSENTIAL_TOOLS = ("shell_exec", "file_read", "file_write", "step_complete")
TOOL_GROUPS: dict[str, tuple[str, ...]] = {
    # the playbook group sits first: a 체험단 request also matches "신청" and would otherwise be
    # pushed out of the prompt by the browser tools
    "chaehomdan": ("체험단", "리뷰단", "기자단", "레뷰", "리뷰플레이스", "리뷰노트", "클라우드리뷰", "디너의여왕",
                    "campaign", "제품 협찬"),
    "browser": ("web", "browse", "website", "click", "screenshot", "chromium", "page", "login", "form", "sign up", "웹",
                "사이트", "브라우저", "브라저", "클릭", "쿨릭", "누르", "눌러", "입력", "캡처", "로그인", "신청", "가입"),
    "code": ("python", "node", "script", "code", "코드", "스크립트", "계산", "파싱"),
    "search": ("search", "find out", "look up", "google", "검색", "검섹", "웹검", "찾아", "조사"),
    "fetch": ("fetch", "download", "crawl", "http", "본문", "텍스트", "가져와", "내려받"),
    "preview": ("port", "server", "serve", "preview", "localhost", "포트", "서버", "미리보기", "미리보긔", "배포"),
    "subagent": ("parallel", "sub-agents", "subagents", "split the work", "동시", "병렬", "나눠"),
    "schedule": ("schedule", "every day", "daily", "remind", "매일", "예약", "반복", "알려줘"),
    "image": ("image", "picture", "photo", "illustration", "poster", "draw", "chart", "graph", "diagram",
              "그림", "이지", "이미지", "짤", "사진", "포스터", "차트", "그래프", "도표", "도해"),
    "deck": ("slide", "deck", "presentation", "powerpoint", "ppt", "document", "report", "one-pager",
             "발표", "슬라이드", "슬라읻", "프레젠테이션", "문서", "보고서"),
}
GROUP_TOOLS: dict[str, tuple[str, ...]] = {
    "browser": ("browser_navigate", "browser_click", "browser_type", "browser_extract", "browser_control",
                "browser_screenshot", "browser_inspect"),
    "code": ("code_exec",), "search": ("web_search",), "fetch": ("web_fetch",),
    "preview": ("preview_port",), "subagent": ("spawn_subagents",), "schedule": ("schedule_task",),
    "image": ("generate_image",), "deck": ("create_slides_doc",), "chaehomdan": ("chaehomdan",),
}


def tools_for_task(task: str, subagent: bool = False, limit: int = 9) -> list[str]:
    """The tool names to put in the prompt for this step: essentials + the groups the text points at."""
    text = str(task or "").lower()
    banned = {"message_ask_user", "spawn_subagents", "schedule_task"} if subagent else set()
    picked = [t for t in ESSENTIAL_TOOLS if t not in banned]
    if any(w in text for w in ("tab", "popup", "scroll", "upload", "checkbox", "dropdown", "modal", "wait",
                               "form", "selector", "탭", "팝업", "스크롤", "업로드", "콤보", "모달", "드롭다운")):
        picked.append("browser_control")
    if any(w in text for w in ("본문", "페이지의 텍스트", "page text", "web_fetch", "text-only")):
        picked.append("web_fetch")
    if any(w in text for w in TOOL_GROUPS["search"]):
        picked.append("web_search")
    for group, words in TOOL_GROUPS.items():
        if not any(w in text for w in words):
            continue
        for t in GROUP_TOOLS[group]:
            if t not in picked and t not in banned:
                picked.append(t)
    for t in ("message_notify", "message_ask_user"):
        if t not in picked and t not in banned:
            picked.append(t)
    return picked[:max(4, limit)]

LANGS = {"python": ("py", "python3"), "py": ("py", "python3"), "node": ("js", "node"), "javascript": ("js", "node"),
         "js": ("js", "node")}
_BROWSERD = os.path.join(os.path.dirname(__file__), "..", "sandbox", "browserd.py")


def _q(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def _exec_timeout(args: dict, default: int) -> int:
    return max(1, min(int(args.get("timeout", default) or default), 120))


async def code_exec(sbx, args: dict) -> dict:
    lang = str(args.get("language", "python")).lower()
    if lang not in LANGS:
        raise ValueError(f"unsupported language {lang} (python|node)")
    ext, interp = LANGS[lang]
    t = _exec_timeout(args, 30)
    path = f".mc/code_{uuid.uuid4().hex[:8]}.{ext}"
    await sbx.write(path, str(args.get("code", "")))
    t0 = time.time()
    if os.name == "nt":
        command = subprocess.list2cmdline([sys.executable if interp == "python3" else interp,
                                           os.path.normpath(path)])
    else:
        from ..sandbox.base import K8sSandbox, LocalSandbox
        is_local = isinstance(sbx, LocalSandbox) and not isinstance(sbx, K8sSandbox)
        command = (f"timeout -k 2 {t} {interp} {path}"
                   if not is_local or shutil.which("timeout") else f"{interp} {path}")
    r = await sbx.shell(command, timeout=t + 2)
    timed_out = r["exit_code"] in (124, 137, -1)
    return {"language": "python" if interp == "python3" else "node", "exit_code": r["exit_code"], "timed_out": timed_out,
            "duration_ms": int((time.time() - t0) * 1000),
            "console": [{"command": f"{interp} {path}", "output": r["output"], "exit_code": r["exit_code"]}]}


async def _ensure_browserd(sbx) -> None:
    if getattr(sbx, "_browserd_ok", False):
        return
    with open(_BROWSERD, encoding="utf-8") as f:
        await sbx.write(".mc/browserd.py", f.read())
    sbx._browserd_ok = True


def _browser_guard(sbx):
    """Serialise browser_* calls on one sandbox. Parallel sub-agent workers share one daemon and one page,
    so two navigations at once interleave clicks and screenshots; the lock makes each call atomic."""
    lock = getattr(sbx, "browser_lock", None)
    if lock is None:
        return nullcontext()
    return lock() if callable(lock) else lock


async def browser(sbx, action: str, args: dict, ctx=None) -> dict:
    async with _browser_guard(sbx):
        return await _browser_call(sbx, action, args, ctx)


async def _browser_call(sbx, action: str, args: dict, ctx=None) -> dict:
    await _ensure_browserd(sbx)
    a = {"action": action, **{k: v for k, v in args.items() if k != "action"}}
    port = getattr(sbx, "browser_port", 9339)
    result_file = f".mc/result_{port}.json"  # browserd writes every result here too (calls are serialised per sandbox)
    r = await sbx.shell(f"MC_BROWSER_PORT={port} python3 .mc/browserd.py call {_q(json.dumps(a))}", timeout=90)
    res = _browser_result(r["output"])
    if res is None:
        # shell() keeps only the last 8000 characters: a long extract cuts the marker off its line
        # (live 2026-12-08: "browser driver failed (exit 0): 12월 08일 10:00시 현재 11.8 ..." with the data present)
        try:
            raw = base64.b64decode(await sbx.read_b64(result_file)).decode("utf-8", "replace")
            res = json.loads(raw) if raw.strip() else None
        except Exception:
            res = None
    if res is None:
        res = {"error": f"browser driver failed (exit {r['exit_code']}): {r['output'][-800:]}"}
    if selector := res.get("missing_selector"):
        return {**res, "error": f"페이지에 해당 요소가 없어요. 선택자: {selector}"}
    shot_path = res.pop("screenshot_path", None)
    shot = None
    if shot_path:
        try:
            shot = await sbx.read_b64(shot_path)
        except Exception as e:
            res["screenshot_error"] = f"{type(e).__name__}: {e}"[:200]
    if shot:
        if a.get("human"):
            res["screenshot_url"] = "data:image/jpeg;base64," + shot
        elif ctx is not None and not res.get("requires_user"):
            await ctx.emit("browser_frame", {"tool_call_id": ctx.tool_call_id, "step_id": ctx.step_id,
                                             "subagent_id": ctx.subagent_id, "url": res.get("url"),
                                             "title": res.get("title"), "image": "data:image/jpeg;base64," + shot})
            res["screenshot_url"] = save_screenshot(ctx.sid, shot)
    if res.get("error"):
        raise RuntimeError(res["error"])
    return res


def _browser_result(output: str) -> dict | None:
    marked = [l for l in str(output or "").splitlines() if l.startswith("__MC_RESULT__")]
    try:
        res = json.loads(marked[-1][len("__MC_RESULT__"):])
    except (ValueError, IndexError):
        return None
    return res if isinstance(res, dict) else None


def save_screenshot(sid: str, b64: str) -> str:
    from ..db import get_db
    d = os.path.join(settings.files_dir, sid); os.makedirs(d, exist_ok=True)
    raw = base64.b64decode(b64)
    p = os.path.join(d, f"shot_{uuid.uuid4().hex[:10]}.jpg")
    with open(p, "wb") as f:
        f.write(raw)
    fid = get_db().add_file(sid, os.path.basename(p), "image/jpeg", p, len(raw), kind="screenshot")
    return f"/api/v1/files/{fid}"


async def preview_port(sbx, args: dict, ctx=None) -> dict:
    port = int(args.get("port", 0))
    if not 1024 <= port <= 65535:
        raise ValueError("port must be 1024-65535 (non-root sandbox)")
    res = await sbx.expose(port)
    if ctx is not None:
        await ctx.emit("preview", {"tool_call_id": ctx.tool_call_id, "step_id": ctx.step_id, **res})
    return res


def save_generated(sid: str, name: str, data: bytes, mime: str) -> dict:
    """Store a file the agent made for the user (image / deck / document) and return its public handle."""
    from ..db import get_db
    d = os.path.join(settings.files_dir, sid)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "wb") as f:
        f.write(data)
    fid = get_db().add_file(sid, name, mime, p, len(data))
    return {"file_id": fid, "url": f"/api/v1/files/{fid}", "filename": name, "bytes": len(data), "mime": mime}


async def _remote_image(prompt: str, width: int, height: int) -> tuple[bytes, str, str] | None:
    """Optional free text-to-image endpoint. Returns (bytes, mime, ext) or None; never raises."""
    url = settings.image_api_url
    if not url:
        return None
    import httpx
    sep = "&" if "?" in url else "?"
    try:
        async with httpx.AsyncClient(timeout=settings.image_api_timeout, follow_redirects=True,
                                     trust_env=False) as c:
            r = await c.get(f"{url}{sep}prompt={_quote(prompt)}&width={width}&height={height}")
            ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
            if r.status_code == 200 and ctype.startswith("image/") and len(r.content) > 1024:
                ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
                       "image/gif": "gif", "image/svg+xml": "svg"}.get(ctype, "png")
                return r.content, ctype, ext
    except Exception:
        return None
    return None


def _quote(s: str) -> str:
    from urllib.parse import quote
    return quote(str(s), safe="")


async def generate_image(args: dict, ctx=None) -> dict:
    """A chart / diagram / poster for the user. Remote free API first when configured, local SVG always."""
    prompt = str(args.get("prompt") or "").strip()
    if not prompt and not args.get("data") and not args.get("steps"):
        raise ValueError("prompt is required")
    drawn = media.render_image({**args, "prompt": prompt or "An illustration"})
    saved = None
    remote = await _remote_image(prompt or drawn["title"], drawn["width"], drawn["height"])
    if remote:
        raw, mime, ext = remote
        saved = save_generated(ctx.sid if ctx else "", f"image_{uuid.uuid4().hex[:8]}.{ext}", raw, mime)
        out = {**saved, "width": drawn["width"], "height": drawn["height"], "prompt": prompt or drawn["title"],
               "kind": "image", "title": drawn["title"], "caption": drawn["caption"], "source": "api"}
    else:
        name = f"image_{uuid.uuid4().hex[:8]}.{drawn['ext']}"
        saved = save_generated(ctx.sid if ctx else "", name, drawn["content"], drawn["mime"])
        out = {**saved, "width": drawn["width"], "height": drawn["height"], "prompt": prompt or drawn["title"],
               "kind": drawn["kind"], "title": drawn["title"], "caption": drawn["caption"], "source": "local"}
    if ctx is not None:
        await ctx.emit("image_generated", {"tool_call_id": ctx.tool_call_id, "step_id": ctx.step_id,
                                           "subagent_id": ctx.subagent_id, **out})
    return out


async def create_slides_doc(args: dict, ctx=None) -> dict:
    """A self-contained HTML slide deck (or document) saved as a task file, plus its preview metadata."""
    title = str(args.get("title") or args.get("prompt") or "").strip()
    if not title and not args.get("content") and not args.get("slides"):
        raise ValueError("title or content is required")
    built = media.render_deck({**args, "title": title or "Untitled"})
    name = f"{media.slug(built['title'], 'deck')}_{uuid.uuid4().hex[:6]}.{built['ext']}"
    saved = save_generated(ctx.sid if ctx else "", name, built["content"], built["mime"])
    out = {**saved, "kind": built["kind"], "title": built["title"], "slides": built["slides"],
           "preview": built["preview"]}
    if ctx is not None:
        await ctx.emit("artifact", {"tool_call_id": ctx.tool_call_id, "step_id": ctx.step_id,
                                    "subagent_id": ctx.subagent_id, **out})
    return out


async def live_input(sbx, args: dict, ctx=None, *, takeover=False) -> dict:
    """Take-control input from the user on the live screenshot: click / type / key / scroll / navigate."""
    action = str(args.get("action") or "screenshot").lower()
    if action == "click":
        x, y = args.get("x"), args.get("y")
        if args.get("nx") is not None and args.get("ny") is not None:  # fraction of the 1280x800 frame
            x, y = float(args["nx"]) * 1280, float(args["ny"]) * 800
        elif x is not None and y is not None and 0 <= float(x) <= 1 and 0 <= float(y) <= 1:
            x, y = float(x) * 1280, float(y) * 800
        if x is None or y is None:
            raise ValueError("click needs x,y (pixels of a 1280x800 frame) or nx,ny (0..1)")
        a = {"action": "click", "x": float(x), "y": float(y)}
    elif action in ("type", "type_text", "text"):
        a = {"action": "type_text", "text": str(args.get("text") or "")}
    elif action == "key":
        a = {"action": "key", "key": str(args.get("key") or "Enter")}
    elif action == "scroll":
        a = {"action": "scroll", "dy": float(args.get("dy") or 400),
             "x": float(args.get("x") or 640), "y": float(args.get("y") or 400)}
    elif action == "navigate":
        a = {"action": "navigate", "url": str(args.get("url") or "")}
    elif action in ("back", "reload", "screenshot"):
        a = {"action": action}
    else:
        raise ValueError(f"unknown input action {action}")
    if takeover:
        a["human"] = True
    res = await browser(sbx, a.pop("action"), a, ctx)
    return {"ok": True, **res}


def schedule_task(args: dict, sid: str = "") -> dict:
    from ..scheduler import add_schedule
    return add_schedule(str(args.get("prompt", "")), int(args.get("interval_seconds", 0) or 0),
                        int(args.get("delay_seconds", 0) or 0), origin_session=sid)


SEARCH_NAV_TIMEOUT_MS = 10000
_BROWSER_ENGINES = (("google", "https://www.google.com/search?hl={hl}&q={q}"),
                    ("bing", "https://www.bing.com/search?setlang={hl}&q={q}"),
                    ("naver", "https://search.naver.com/search.naver?where=nexearch&query={q}"))


async def browser_search(sbx, query: str, limit: int, ctx=None) -> dict | None:
    """Search like a person: open the engine's results page in the sandbox's real browser (the user sees it in
    the computer panel) and read the result links. Google, then Bing, then Naver: an engine that shows a captcha,
    an error page or no on-topic result hands over to the next one. None when every engine failed."""
    hl = "ko" if web._HANGUL.search(query) else "en"
    for engine, url in _BROWSER_ENGINES:
        try:
            nav = await browser(sbx, "navigate", {"url": url.format(hl=hl, q=_quote(query)), "probe": True,
                                                  "timeout_ms": SEARCH_NAV_TIMEOUT_MS}, ctx)
            if nav.get("timed_out") or nav.get("error"):
                continue  # a hung or broken engine hands over to the next one
            page = nav if nav.get("requires_user") else await browser(sbx, "serp", {"limit": limit * 3}, ctx)
        except Exception:
            continue
        if page.get("blocked") or page.get("requires_user"):
            try:  # leave the captcha page so the agent's next browser call is not treated as a pending verification
                await browser(sbx, "navigate", {"url": "about:blank", "probe": True}, ctx)
            except Exception:
                pass
            continue
        results = web.relevant(query, page.get("results") or [])
        box = str(page.get("answer_box") or "").strip()
        if box and not web.relevant(query, [{"snippet": box}]):
            box = ""
        if results or box:
            found = {"query": query, "results": results[:limit], "engine": f"{engine} (browser)"}
            if box:  # the engine's own answer card: the fastest place a short factual answer appears
                found["answer_box"] = box[:600]
                found["results"] = [{"title": f"{engine} answer", "url": page.get("url") or url.format(hl=hl, q=_quote(query)),
                                     "snippet": box[:600]}] + found["results"][:limit - 1]
            return found
    return None


async def web_search_chain(sbx, query: str, limit=8, source=None, ctx=None) -> dict:
    """Real browser (Google, then Bing, then Naver) -> keyless HTTP engines (Naver, Google News, DDG, Wikipedia...)
    -> GitHub search."""
    if not query.strip():
        raise ValueError("empty query")
    limit = max(1, min(int(limit or 8), 20))
    if sbx is not None and source != "github":  # small models pick a source at random; the real browser goes first
        if found := await browser_search(sbx, query, limit, ctx):
            return found
    if source == "github":
        return await web.github_search(query, limit)
    try:
        found = await (web.web_search(query, limit, source) if source else web.web_search(query, limit))
    except web.SearchBlocked as e:
        found = {"query": query, "results": [], "error": str(e)}
    if found.get("results") or (source and source not in ("auto", "google", "browser")):
        if not found.get("results") and found.get("error", "").startswith("웹 검색에 실패"):
            raise web.SearchBlocked(found["error"])
        return found
    hub = await web.github_search(query, limit)
    if hub.get("results"):
        return hub
    if found.get("error", "").startswith("웹 검색에 실패"):
        raise web.SearchBlocked(found["error"] + " " + hub.get("error", ""))
    return found


async def run_tool(sbx, name: str, args: dict, ctx=None) -> dict:
    if name == "shell_exec":
        r = await sbx.shell(str(args.get("command", "")), timeout=_exec_timeout(args, 60))
        return {"timed_out": r["exit_code"] in (-1, 124),
                "console": [{"command": args.get("command"), "output": r["output"], "exit_code": r["exit_code"]}]}
    if name == "file_read":
        return await sbx.read(str(args.get("path", "")))
    if name == "file_write":
        return await sbx.write(str(args.get("path", "")), str(args.get("content", "")))
    if name == "code_exec":
        return await code_exec(sbx, args)
    if name == "web_search":
        return await web_search_chain(sbx, str(args.get("query", "")), args.get("max_results", 8), args.get("source"), ctx)
    if name == "web_fetch":
        return await web.web_fetch(str(args.get("url", "")), args.get("max_chars", 12000))
    if name == "browser_control":
        action = args.get("action")
        if action not in ("inspect", "tabs", "tab", "key", "scroll", "select", "upload", "wait"):
            raise ValueError("browser_control action must be inspect, tabs, tab, key, scroll, select, upload or wait")
        return await browser(sbx, "inspect_controls" if action == "inspect" else action,
                             {k: v for k, v in args.items() if k != "human"}, ctx)
    if name.startswith("browser_") and name in TOOLS:
        return await browser(sbx, name[len("browser_"):], {k: v for k, v in args.items() if k != "human"}, ctx)
    if name == "preview_port":
        return await preview_port(sbx, args, ctx)
    if name == "generate_image":
        return await generate_image(args, ctx)
    if name == "create_slides_doc":
        return await create_slides_doc(args, ctx)
    if name == "schedule_task":
        return schedule_task(args, getattr(ctx, "sid", ""))
    if name == "chaehomdan":
        return playbooks.checklist(args)
    raise ValueError(f"unknown tool {name}")


def observation(content: dict) -> str:
    """What the model sees (no screenshots / huge blobs)."""
    c = {k: v for k, v in content.items() if k not in ("screenshot", "old_content")}
    return json.dumps(c, ensure_ascii=False)[:4000]
