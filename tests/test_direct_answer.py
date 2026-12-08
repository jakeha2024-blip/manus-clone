"""One-line requests answered without the computer (2026-12-08 live: '1+1' and a one-sentence cat line used tools)."""
import asyncio
from app.agent import answer as quick, metacog


def test_is_direct_picks_only_self_contained_requests():
    for q in ["1+1", "12*(3+4)=?", "안녕하세요", "고양이에 대해 한 문장으로 말해줘", "파이썬 리스트 정렬하는 법"]:
        assert quick.is_direct(q), q
    for q in ["서울 날씨 알려줘", "AI 역사를 800자로 정리해줘", "대한민국 수도는?", "오늘 환율", "웹사이트 만들어줘",
              "리즈 나이", "https://example.com 요약해줘", "Write hello", "2**999999"]:
        assert not quick.is_direct(q), q


def test_arithmetic_is_deterministic_and_safe():
    assert quick.arithmetic("1+1") == "1+1 = 2"
    assert quick.arithmetic("1.5 + 2") == "1.5 + 2 = 3.5"
    assert quick.arithmetic("2**999999") is None
    assert quick.arithmetic("__import__('os')") is None


def test_closing_note_never_shows_raw_json():
    led = metacog.Ledger(korean=False)
    led.verified_by("code_exec", '{"language": "python", "exit_code": 0, "console": [{"command": "python3 x.py", "output": "2"}]}')
    led.verified_by("web_fetch", '{"status": 200, "title": "Example Domain"')  # truncated blob
    led.open("x")
    lines = led.report_lines()
    assert not any("{" in l for l in lines), lines
    assert any(l.endswith("2 (code_exec)") for l in lines), lines


def test_direct_run_uses_no_tool_and_no_sandbox(monkeypatch):
    from app.agent import loop as loopmod
    made = []
    monkeypatch.setattr(loopmod, "make_sandbox", lambda sid: made.append(sid))
    r = loopmod.Runner("direct-1", None, {})
    events = []
    orig = r.s.emit

    async def emit(ev, data):
        events.append(ev)
        return await orig(ev, data)
    r.s.emit = emit
    asyncio.run(r.run("1+1"))
    assert made == [], "a direct answer must not boot the computer"
    assert "tool" not in events and "done" in events


def test_compose_requests_get_a_measured_length():
    assert quick.is_compose("AI 역사를 800자로 정리해줘")
    assert quick.length_target("AI 역사를 800자로 정리해줘") == (800, "chars")
    assert not quick.is_compose("AI 역사 보고서를 파일로 800자")  # a deliverable keeps the full loop
    assert not quick.is_compose("오늘 뉴스 300자로 정리해줘")      # current information keeps its search
    assert quick.length_ok("가" * 790, (800, "chars")) and not quick.length_ok("가" * 500, (800, "chars"))


def test_compose_run_revises_once_to_the_requested_length(monkeypatch):
    from app.agent import loop as loopmod
    monkeypatch.setattr(loopmod, "make_sandbox", lambda sid: (_ for _ in ()).throw(AssertionError("no computer")))
    r = loopmod.Runner("compose-1", None, {})
    replies = iter(["가" * 400, "나" * 805])

    async def complete(messages):
        return next(replies)
    r.llm.complete = complete
    sent = []
    orig = r.s.emit

    async def emit(ev, data):
        sent.append((ev, data))
        return await orig(ev, data)
    r.s.emit = emit
    asyncio.run(r.run("AI 역사를 800자로 정리해줘"))
    finals = [d["content"] for e, d in sent if e == "message" and d.get("role") == "assistant"]
    assert finals[-1] == "나" * 805
    assert not any(e == "tool" for e, _ in sent)
    assert "마무리하지 못한" not in finals[-1]


def test_browser_result_survives_the_8000_character_shell_cap():
    from app.agent import tools
    big = {"text": "날씨 " * 5000, "url": "https://example.com"}

    class Sbx:
        browser_port = 9339
        _browserd_ok = True
        files = {}

        async def shell(self, cmd, timeout=60):
            import json as j, re
            m = re.search(r"MC_BROWSER_PORT=(\d+) python3 \.mc/browserd\.py call", cmd)
            if m:
                out = "__MC_RESULT__" + j.dumps(big)
                self.files[f".mc/result_{m.group(1)}.json"] = out[len("__MC_RESULT__"):]
                return {"exit_code": 0, "output": out[-8000:]}  # the marker is cut off, as in the live pod
            return {"exit_code": 0, "output": ""}

        async def read_b64(self, path, max_bytes=5_000_000):
            import base64
            return base64.b64encode(self.files[path].encode()).decode()
    res = asyncio.run(tools._browser_call(Sbx(), "extract", {}))
    assert res["url"] == "https://example.com" and len(res["text"]) == len(big["text"])


def test_closing_report_evidence_is_never_raw_json():
    from app.agent.reply import final_report
    out = final_report([{"description": "초안", "status": "failed", "result": "budget",
                         "evidence": ['{"content": "인공지능의 역사는 1950년대", "path": "a.txt"}', '{"timed_out": false, "console": [']}],
                       "AI 역사")
    assert "{" not in out and "인공지능의 역사는 1950년대" in out
