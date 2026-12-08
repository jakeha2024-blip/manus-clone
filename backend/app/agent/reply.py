"""Text that reaches a chat bubble, made safe before it is shown.

The model writes tool calls inside its own JSON reply, but a small or confused model sometimes puts
that JSON (or a half-written tool call, or a raw special token) into free text: a `message_notify`
text, a plan's message, `step_complete`'s result, or a thinking line. Sent as-is, the user sees
`{"tool":"shell_exec","args":...}` or `<|im_end|>` in their chat. Everything the agent shows the
user therefore passes through `sanitize()` first; the structured tool call itself still goes to the
`tool` event untouched.

`ack_for()` picks the one-line instant acknowledgement in the user's language: a friendly Korean
assistant tone for Korean input, the original English line otherwise.
"""
from __future__ import annotations

import json
import re

ACK_KO = "네~ 바로 확인해서 진행해 볼게요!"
ACK_EN = "Got it — planning now."

_HANGUL = re.compile(r"[\u3131-\u318e\uac00-\ud7a3]")

# Tokens that belong to a chat template, never to a sentence.
_SPECIAL = re.compile(
    r"<\|[^|>]{1,40}\|>"                    # <|im_end|>, <|eot_id|>, <|assistant|>, <|end|>
    r"|<(?:start|end)_of_turn>"             # <start_of_turn> / <end_of_turn>
    r"|</?s>"                               # </s>
    r"|\[/?INST\]"                          # [INST] [/INST]
    r"|<\|?(?:endoftext)\|?>",
    re.I)

_CALL_BLOCK = re.compile(
    r"<\|?(?:tool_call|function_call|tool|function)\|?>.*?<\|?/\|?(?:tool_call|function_call|tool|function)\|?>",
    re.S | re.I)
_FENCE = re.compile(r"```[A-Za-z0-9_-]*\s*\n?(.*?)```", re.S)
_LEAD_ROLE = re.compile(r"^\s*(?:assistant|ai|thought|reasoning)\s*[:：]\s*", re.I)
_BLANK = re.compile(r"\n{3,}")
_TOOL_KEYS = ("tool", "args", "arguments", "thought", "function", "tool_call", "tool_name")


_ACKS_KO = ("네, '{q}' 바로 알아볼게요.", "'{q}' 요청 받았어요. 지금 시작할게요!", "알겠어요. '{q}'부터 확인해 볼게요.",
            "좋아요, '{q}' 작업을 바로 진행할게요.")
_ACKS_EN = ("Got it. Starting on '{q}' now.", "On it: '{q}'.", "Sure, working on '{q}' right away.")


def is_korean(message: str) -> bool:
    return bool(_HANGUL.search(str(message or "")))


def ack_for(message: str) -> str:
    """The instant, LLM-free acknowledgement: names the request, in the language the user just wrote in."""
    ko = is_korean(message)
    q = " ".join(_SPECIAL.sub("", str(message or "")).replace("'", "").split())
    if not q or "`" in q or "://" in q:
        return ACK_KO if ko else ACK_EN
    q = q if len(q) <= 28 else q[:27].rstrip() + "…"
    options = _ACKS_KO if ko else _ACKS_EN
    return options[sum(map(ord, q)) % len(options)].format(q=q)


_SCRIPTS = (("cyrillic", 0x0400, 0x052F), ("arabic", 0x0600, 0x06FF), ("hebrew", 0x0590, 0x05FF),
            ("thai", 0x0E00, 0x0E7F), ("devanagari", 0x0900, 0x097F), ("greek", 0x0370, 0x03FF),
            ("kana", 0x3040, 0x30FF), ("han", 0x4E00, 0x9FFF), ("hangul", 0xAC00, 0xD7A3))


def scripts(text: str) -> set[str]:
    found = set()
    for ch in str(text or ""):
        code = ord(ch)
        found.update(name for name, lo, hi in _SCRIPTS if lo <= code <= hi)
    return found


def keep_user_script(query: str, message: str) -> str:
    """A search query must stay in the user's writing system: a small model transliterates a Korean name
    into Cyrillic or a made-up romanisation and then searches for nobody. Fall back to the user's own words."""
    asked, used = scripts(message), scripts(query)
    if used - asked or (asked and not used & asked):
        return " ".join(str(message).split())[:120]
    return query


def _balanced_object(text: str, start: int) -> tuple[str | None, int]:
    """The first balanced {...} starting at `start`, string-aware. (None, start+1) when unbalanced."""
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1], i + 1
    return None, start + 1


def is_tool_call(text: str) -> bool:
    """True when this looks like the model's tool-call object rather than prose with braces."""
    t = (text or "").strip()
    if not t.startswith("{"):
        return False
    try:
        got = json.loads(t)
    except Exception:
        got = None
    if isinstance(got, dict):
        return any(k in got for k in _TOOL_KEYS)
    # not valid JSON but the shape of one: require two of the markers so "{'a': 1}" style prose survives
    return sum(f'"{k}"' in t for k in ("tool", "args", "thought")) >= 2


def _strip_objects(s: str) -> str:
    out, i = [], 0
    while True:
        j = s.find("{", i)
        if j < 0:
            out.append(s[i:])
            return "".join(out)
        obj, end = _balanced_object(s, j)
        if obj is not None and is_tool_call(obj):
            out.append(s[i:j])
            i = end
        else:
            out.append(s[i:j + 1])
            i = j + 1


def sanitize(text: object, limit: int = 4000, fallback: str = "") -> str:
    """Clean one piece of model-authored text for display. Never raises, never returns raw JSON."""
    s = str(text if text is not None else "")
    if not s:
        return fallback
    s = s.replace("\u200b", "").replace("\ufeff", "")
    s = _SPECIAL.sub("", s)
    s = _CALL_BLOCK.sub("", s)
    s = _FENCE.sub(lambda m: "" if is_tool_call(m.group(1)) else m.group(0), s)
    s = _strip_objects(s)
    s = _LEAD_ROLE.sub("", s)
    s = _BLANK.sub("\n\n", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = s.strip().strip("`").strip()
    if s in ("{}", "[]", "null", "None", '""', "''"):
        return fallback
    s = s[:limit].rstrip()
    return s or fallback


def summary(history: list[str], done: str = "Done.") -> str:
    """The closing message: only the step lines that still read as prose after sanitizing."""
    lines = [sanitize(h, limit=1200) for h in history or []]
    lines = [x for x in lines if x]
    return done if not lines else done + "\n" + "\n".join(lines)


def final_report(steps: list[dict], message: str = "") -> str:
    """The closing message, in the user's language: what each step produced, and plainly which ones did not finish."""
    ko = bool(_HANGUL.search(str(message or "")))
    ok_lines, bad_lines, replaced = [], [], []
    for st in steps or []:
        desc = sanitize(st.get("description"), limit=200)
        res = sanitize(st.get("result"), limit=1200)
        if st.get("status") == "completed":
            ok_lines.append(f"- {res or desc}" if (res or desc) else "")
        elif st.get("replanned"):
            replaced.append(f"- {desc}: {res}" if desc else f"- {res}")
        else:
            why = res or ("끝내지 못했어요" if ko else "not finished")
            bad_lines.append(f"- {desc}: {why}" if desc else f"- {why}")
            if st.get("obstacle"):
                bad_lines.append(("  마지막 장애물: " if ko else "  Last obstacle: ") + str(st["obstacle"]))
            for fact in st.get("evidence", []):
                from .metacog import _readable  # a tool's JSON never reaches the closing message raw
                fact = sanitize(_readable(fact), limit=300)
                if fact:
                    bad_lines.append(("  확인한 근거: " if ko else "  Partial evidence: ") + fact)
    ok_lines = [x for x in ok_lines if x]
    if not bad_lines and replaced:
        head = "다른 방법으로 다시 진행했어요." if ko else "Completed using a revised plan."
        hurdle = "처음에 막힌 단계:" if ko else "Earlier failed attempts:"
        return "\n".join([head, *ok_lines, "", hurdle, *replaced])
    if not bad_lines:
        head = "다 끝냈어요! 결과는 이래요." if ko else "Done. Here is what I did:"
        return head if not ok_lines else head + "\n" + "\n".join(ok_lines)
    head = "끝까지 해 봤는데, 마무리하지 못한 단계가 있어요." if ko else "Done, but some steps did not finish:"
    out = [head] + bad_lines + replaced
    if ok_lines:
        out += ["", "완료한 것:" if ko else "Completed:"] + ok_lines
    return "\n".join(out)
