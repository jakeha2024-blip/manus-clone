"""Metacognition: the agent checking its own knowledge before it acts, after it fails and before it
answers.

The rule is simple and the same in all three places: **a fact is something a tool result in this
conversation showed; everything else is an assumption or an open question.** The ledger here keeps
those three piles apart, and the loop prints them into the thought stream so the user watches the
agent separate what it knows from what it is guessing.

  pre   — before the first action of a step        `Ledger.pre_line()`
  fail  — after a failed attempt                   `Ledger.fail_line()` + `decide()` (strategy change)
  post  — immediately before the final answer      `Ledger.post_line()` + `goal_check()` + `report_lines()`

`assess()` is an optional model pass over the same state (deep/max). It never writes facts into the
ledger: it can only re-label what the ledger already harvested from tool results.
"""
from __future__ import annotations

import json
import re

META_SYS = ("META. Review your own progress on this task before acting. Separate what a tool result in "
            "this conversation actually showed (verified) from what you assumed (assumed) from what you "
            "have not checked (unknown). Then judge your chance of finishing with the current approach "
            "and name the one thing blocking it. Reply JSON "
            '{"verified":[str],"assumed":[str],"unknown":[str],"confidence":0.0,"blocker":str,'
            '"next":"continue|change_tool|escalate|ask_user"}.')
GOAL_SYS = ("GOAL_CHECK. Judge whether the task is done, using only the evidence supplied. done=false unless "
            "a tool result shows each claimed result actually happened. Reply JSON "
            '{"done":bool,"missing":[str],"unverified":[str]}.')
REPORT_SYS = ("REPORT_SPLIT. Rewrite the closing note so that what was verified by a tool, what was assumed, "
              "and what could not be checked are not mixed. Keep every number and filename exactly. "
              'Reply JSON {"note":str}.')

_UNCHECKED = re.compile(r"^(?:[^:]{0,120}:\s*)?(?:I |we )?(?:will |would |should )", re.I)
_MARKERS = ("todo", "tbd", "가정", "추정", "예상", "아마", "likely", "probably", "assume", "guess", "placeholder",
            "예정", "예상됩니다")


def _short(text: object, limit: int = 160) -> str:
    s = " ".join(str(text or "").replace("\n", " ").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


class Ledger:
    """What a tool showed (verified), what the plan supposed (assumed), what is still open (unknown)."""

    def __init__(self, korean: bool = False, limit: int = 8):
        self.korean = korean
        self.limit = limit
        self.verified: list[dict] = []       # {tool, fact}
        self.assumed: list[str] = []
        self.unknown: list[str] = []
        self.failures: list[dict] = []       # {tool, why}
        self.checks = 0

    # ---- harvesting ------------------------------------------------------------------------
    def start(self, step: str, assumptions: list[str] | None = None) -> None:
        """A step begins: what it intends is an assumption until a tool result proves it."""
        self.assume(step)
        for a in assumptions or []:
            self.assume(a)

    def assume(self, text: object) -> None:
        s = _short(text, 120)
        if s and s not in self.assumed:
            self.assumed = (self.assumed + [s])[-self.limit:]

    def open(self, text: object) -> None:
        s = _short(text, 120)
        if s and s not in self.unknown:
            self.unknown = (self.unknown + [s])[-self.limit:]

    def resolve(self, texts: list[str]) -> None:
        """An open question is no longer open (a repair step proved it)."""
        drop = {" ".join(str(t).split())[:120] for t in texts or []}
        self.unknown = [u for u in self.unknown if u not in drop]

    def verified_by(self, tool: str, observation: object) -> None:
        s = _short(_readable(observation))
        if not s:
            return
        self.verified = (self.verified + [{"tool": tool, "fact": s}])[-self.limit:]

    def failed(self, tool: str, why: object) -> None:
        s = _short(why, 200)
        self.failures = (self.failures + [{"tool": tool, "why": s}])[-self.limit:]
        if s:
            self.open(s)

    # ---- the three moments -----------------------------------------------------------------
    def counts(self) -> tuple[int, int, int]:
        return len(self.verified), len(self.assumed), len(self.unknown)

    def confidence(self) -> float:
        """0..1 from the ledger alone: proved facts minus open questions, damped by failures."""
        v, a, u = self.counts()
        if not v and not u:
            return 0.5 if a else 0.6
        score = (v + 1) / (v + u + 2)
        score -= 0.12 * min(len(self.failures), 3)
        return round(max(0.05, min(0.97, score)), 2)

    def _label(self, ko: str, en: str) -> str:
        return ko if self.korean else en

    def meter(self) -> str:
        v, a, u = self.counts()
        return self._label(f"확인 {v} · 추정 {a} · 미확인 {u}", f"checked {v} · assumed {a} · open {u}")

    def pre_line(self, step: str = "") -> str:
        self.checks += 1
        head = self._label("실행 전 자문", "Before acting")
        tail = self._label(f"가정: {_short(self.assumed[-1], 60)}" if self.assumed else "가정 없음",
                           f"assuming: {_short(self.assumed[-1], 60)}" if self.assumed else "nothing assumed")
        return f"{head} — {self.meter()} · {tail}"

    def fail_line(self, cause: object = "", attempt: int = 1, of: int = 1) -> str:
        self.checks += 1
        head = self._label("막힌 원인 자문", "Checking why it stalled")
        odds = int(round(self.confidence() * 100))
        bit = _short(cause, 90) or self._label("원인 미상", "cause unknown")
        return (f"{head} — {bit} · {self._label('성공 가능성', 'chance')} {odds}% "
                f"({attempt}/{of}) · {self.meter()}")

    def post_line(self) -> str:
        self.checks += 1
        head = self._label("마무리 자문 — 확인한 것과 못 한 것을 나눔", "Before answering — verified vs not")
        return f"{head} — {self.meter()}"

    def prompt_block(self) -> str:
        """What the model is told about its own state (short: it goes into every step prompt)."""
        if not (self.verified or self.assumed or self.unknown):
            return ""
        ko = self.korean
        v = "; ".join(f"{e['tool']}: {e['fact'][:120]}" for e in self.verified[-4:]) or ("없음" if ko else "none")
        a = "; ".join(self.assumed[-4:]) or ("없음" if ko else "none")
        u = "; ".join(self.unknown[-4:]) or ("없음" if ko else "none")
        return (("확인된 사실(도구 결과): " if ko else "Verified by a tool result: ") + v + "\n"
                + ("추정(아직 증거 없음): " if ko else "Assumed, no evidence yet: ") + a + "\n"
                + ("미확인: " if ko else "Not checked: ") + u)

    def report_lines(self) -> list[str]:
        """The closing note's two piles: only what evidence supports, and plainly what it does not."""
        ko = self.korean
        v, a, u = self.counts()
        out: list[str] = []
        if u or a:
            if self.verified:
                out.append(("확인한 것:" if ko else "Checked:"))
                out += [f"- {e['fact'][:140]} ({e['tool']})" for e in self.verified[-4:]]
            if self.unknown:
                out.append(("확인하지 못한 것:" if ko else "Not checked:"))
                out += [f"- {x[:140]}" for x in self.unknown[-4:]]
        return out


_READABLE_KEYS = ("stdout", "output", "result", "answer", "text", "content", "title", "summary")


def _readable(observation: object) -> str:
    """A tool observation as a sentence a person can read: never a raw JSON object in the closing note.

    A live "1+1" run on 2026-12-08 ended with `Checked: - {"language": "python", "exit_code": 0, ...}`.
    JSON observations are reduced to their human field (stdout, output, title...), else dropped.
    """
    obj = observation
    if isinstance(obj, str) and obj.lstrip()[:1] in "{[":
        try:
            import json as _json
            obj = _json.loads(obj)
        except Exception:
            return ""  # a truncated JSON blob is never readable
    if isinstance(obj, dict):
        for k in _READABLE_KEYS:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        console = obj.get("console")
        if isinstance(console, list):
            outs = [str(c.get("output") or "").strip() for c in console if isinstance(c, dict)]
            outs = [o for o in outs if o]
            if outs:
                return outs[-1]
        return ""
    if isinstance(obj, list):
        return ""
    return "" if obj is None else str(obj)


def _pick(value, limit: int, max_items: int = 5) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for v in value:
        s = _short(v, limit)
        if s and s not in out:
            out.append(s)
    return out[:max_items]


def assess(reply: object, ledger: Ledger) -> dict:
    """Validate a META reply. Anything malformed leaves the ledger's own judgement in place."""
    if not isinstance(reply, dict):
        return {}
    out = {
        "verified": _pick(reply.get("verified"), 140),
        "assumed": _pick(reply.get("assumed"), 120),
        "unknown": _pick(reply.get("unknown"), 120),
    }
    try:
        conf = float(reply.get("confidence"))
        out["confidence"] = round(max(0.0, min(1.0, conf)), 2)
    except (TypeError, ValueError):
        out["confidence"] = ledger.confidence()
    nxt = str(reply.get("next") or "").strip().lower()
    out["next"] = nxt if nxt in ("continue", "change_tool", "escalate", "ask_user") else "continue"
    out["blocker"] = _short(reply.get("blocker") or "", 160)
    return out


def decide(state: dict, ledger: Ledger, *, can_escalate: bool, attempts: int, blocked_by_auth: bool = False) -> str:
    """Which lever to pull after an attempt failed: the model's own call, bounded by what exists."""
    if blocked_by_auth:
        return "ask_user"
    if state.get("next") in ("escalate", "change_tool", "ask_user"):
        nxt = state["next"]
        if nxt == "escalate" and not can_escalate:
            return "change_tool"
        return nxt
    if ledger.confidence() < 0.35 and attempts >= 2:
        return "escalate" if can_escalate else "change_tool"
    return "change_tool" if attempts else "continue"


def meta_line(state: dict, ledger: Ledger, decision: str) -> str:
    """One thought-stream line for the model's metacognitive answer."""
    ko = ledger.korean
    odds = int(round(float(state.get("confidence", ledger.confidence())) * 100))
    blocker = state.get("blocker") or ""
    plan = {"continue": ("계속", "continue"), "change_tool": ("도구·방법 전환", "switch tool"),
            "escalate": ("사고 단계 상향", "think deeper"), "ask_user": ("사용자 확인 요청", "ask the user")}[decision]
    head = ("스스로 평가" if ko else "Self-assessment")
    bits = [head, f"{ledger.meter()}", f"{'성공 가능성' if ko else 'chance'} {odds}%"]
    if blocker:
        bits.append(("막힌 곳: " if ko else "blocked by: ") + blocker[:90])
    bits.append(("다음: " if ko else "next: ") + plan[0 if ko else 1])
    return " · ".join(bits)


def goal_check_prompt(goal: str, criteria: str, steps: list[dict], ledger: Ledger) -> str:
    ko = ledger.korean
    body = "\n".join(f"- [{s.get('status')}] {s.get('description')}: {_short(s.get('result'), 200)}"
                     for s in steps or [])
    ev = "\n".join(f"- {e['tool']}: {e['fact']}" for e in ledger.verified[-6:]) or ("(없음)" if ko else "(none)")
    return (f"Task: {goal}\n" + (f"Done means: {criteria}\n" if criteria else "")
            + f"Steps:\n{body}\nTool evidence:\n{ev}")


def goal_verdict(reply: object) -> dict | None:
    if not isinstance(reply, dict) or not isinstance(reply.get("done"), bool):
        return None
    return {"done": bool(reply["done"]), "missing": _pick(reply.get("missing"), 120),
            "unverified": _pick(reply.get("unverified"), 120)}


def reviewed_note(reply: object) -> str:
    if isinstance(reply, dict):
        note = reply.get("note")
        if isinstance(note, str) and note.strip():
            return note.strip()[:2000]
    return ""


def is_still_assumed(text: str) -> bool:
    """A closing line that still reads as a plan rather than a result ("… 할 예정입니다")."""
    t = str(text or "")
    return bool(_UNCHECKED.match(t.strip())) or any(m in t.lower() for m in _MARKERS)


def json_state(ledger: Ledger) -> str:
    return json.dumps({"verified": [e["fact"] for e in ledger.verified], "assumed": ledger.assumed,
                       "unknown": ledger.unknown, "confidence": ledger.confidence()}, ensure_ascii=False)
