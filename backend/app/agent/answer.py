"""Short factual questions answered straight from search results.

A small model that already holds a search result saying "2004년 11월 21일 출생" still goes on to open
news articles (which answer 403), click screenshots and finally gives up. When the user asked a short
factual question and the results already contain the answer, the agent stops there and answers:

- `is_fact_question()` decides whether the request is that kind of question (not "build", "write", ...).
- `age_answer()` answers "how old is X" deterministically from a birth date in a snippet about X
  (models get the date arithmetic wrong, and the answer depends on today's date).
- `SNIPPET_SYS` asks the model for an answer that a numbered result states; `grounded()` rejects an
  answer that shares nothing with the result it cites.
- `search_from_shell()` turns `curl https://www.google.com/search?q=...` into a real web_search, so the
  query stays in the user's script and goes through the browser search chain.
"""
from __future__ import annotations

import datetime as _dt
import re
from urllib.parse import parse_qs, unquote_plus, urlparse

_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_ASK_KO = re.compile(r"(?<![\uac00-\ud7a3])(나이|몇\s*살|몇\s*년생|생일|생년월일|언제|누구|어디|얼마|몇|무엇|뭐|본명|국적|수도|인구|높이|길이|키)(?![\uac00-\ud7a3]{2})|\?|(인가요|일까요?|나요|인가)$")
_ASK_EN = re.compile(r"(\?|^\s*(who|what|when|where|which|how (old|many|much|tall|long|far)|is|are|was|were|did|does)\b|\b(age|born|birthday|height|capital|population)\b)", re.I)
_TASK = re.compile(r"(만들|작성|생성|코드|구현|설계|번역|요약해|정리해|분석해|비교해|웹사이트|사이트를|슬라이드|발표|보고서|이미지|그려|파일|예약|주문|보내|등록|설치|삭제|실행|변경|설정|저장|업로드|다운로드|검증|테스트|연결|"
                   r"\b(build|create|write|make|generate|code|implement|design|translate|summari[sz]e|analy[sz]e|compare|draw|book|order|send|deploy|install|run|execute)\b)", re.I)
_AGE_KO = re.compile(r"(?<![\uac00-\ud7a3])(나이|몇\s*살|몇\s*년생|연세)")
_AGE_EN = re.compile(r"\b(how old|age)\b", re.I)

_MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                           "september", "october", "november", "december"])}
_MONTHS.update({m[:3]: v for m, v in list(_MONTHS.items())})
_BIRTH = [
    re.compile(r"(?P<y>(?:19|20)\d{2})\s*년\s*(?P<m>\d{1,2})\s*월\s*(?P<d>\d{1,2})\s*일"),
    re.compile(r"(?P<y>(?:19|20)\d{2})\s*[.\-/]\s*(?P<m>\d{1,2})\s*[.\-/]\s*(?P<d>\d{1,2})"),
    re.compile(r"(?P<mn>[A-Za-z]{3,9})\.?\s+(?P<d>\d{1,2}),?\s+(?P<y>(?:19|20)\d{2})"),
    re.compile(r"(?P<d>\d{1,2})\s+(?P<mn>[A-Za-z]{3,9})\.?\s+(?P<y>(?:19|20)\d{2})"),
]
_BIRTH_CUE = re.compile(r"(출생|태어|생년월일|생\b|년생|born|birth|b\.)", re.I)
_SEARCH_URL = re.compile(r"https?://(?:www\.|html\.|lite\.|m\.)?(?:google|bing|duckduckgo|search\.naver|naver|search\.yahoo|yandex)"
                         r"\.[a-z.]+/[^\s'\"]*", re.I)


def is_fact_question(text: str) -> bool:
    """A short question with one factual answer (age, date, person, place, number), not a piece of work."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 80 or "\n" in str(text) or _TASK.search(t):
        return False
    return bool((_ASK_KO.search(t) if _HANGUL.search(t) else _ASK_EN.search(t)))


_PARTICLE = re.compile(r"(은|는|이|가|의|을|를|도|요|이야|이에요|인가요|예요|에요)$")
_ASK_WORDS = re.compile(r"(나이|살|몇|몇살|연세|년생|생일|age|old|how|the|is|are|was|of|what|who|when|where)", re.I)


def subject_words(question: str) -> list[str]:
    """The entity the question is about: the question minus its question words ("아이브 리즈 나이" -> 아이브, 리즈)."""
    out = []
    for w in re.findall(r"[0-9A-Za-z\u00c0-\u024f\uac00-\ud7a3]+", str(question or "")):
        if _HANGUL.search(w) and len(w) > 2:
            w = _PARTICLE.sub("", w)
        if len(w) >= 2 and not _ASK_WORDS.fullmatch(w):
            out.append(w)
    return out


def _date(m) -> _dt.date | None:
    try:
        month = int(m.group("m")) if "m" in m.groupdict() and m.group("m") else _MONTHS.get(m.group("mn").lower()[:9]) \
            or _MONTHS.get(m.group("mn").lower()[:3])
        return _dt.date(int(m.group("y")), int(month), int(m.group("d")))
    except (TypeError, ValueError, KeyError, IndexError):
        return None


def birth_date(text: str, subject: list[str]) -> _dt.date | None:
    """The birth date written right after the subject's name in one snippet ("리즈 (김지원) 2004년 11월 21일 출생");
    None when the snippet gives no date next to that name (it may be about another member)."""
    low = str(text or "")
    key = subject[-1].lower() if subject else ""
    if not key or key not in low.lower():
        return None
    ends = [m.end() for m in re.finditer(re.escape(key), low.lower())]
    best = None
    for rx in _BIRTH:
        for m in rx.finditer(low):
            d = _date(m)
            if not d or not (1900 <= d.year <= _dt.date.today().year):
                continue
            if not _BIRTH_CUE.search(low[max(0, m.start() - 24):m.end() + 12]):
                continue
            gaps = [m.start() - e for e in ends if 0 <= m.start() - e <= 60]
            if gaps and (best is None or min(gaps) < best[0]):
                best = (min(gaps), d)
    return best[1] if best else None


def age_on(born: _dt.date, today: _dt.date) -> int:
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def age_answer(question: str, results: list[dict], today: _dt.date | None = None) -> dict | None:
    """'X 나이' / 'how old is X' -> {'text', 'url', 'title'} from the first result that gives X's birth date."""
    q = str(question or "")
    ko = bool(_HANGUL.search(q))
    if not (_AGE_KO.search(q) if ko else _AGE_EN.search(q)):
        return None
    subject = subject_words(q)
    if not subject:
        return None
    today = today or _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9))).date()
    for r in results or []:
        text = f"{r.get('title', '')} {r.get('snippet', '')}"
        born = birth_date(text, subject)
        if not born:
            continue
        age = age_on(born, today)
        name = " ".join(subject)
        if ko:
            line = (f"{name}의 나이는 만 {age}세예요. {born.year}년 {born.month}월 {born.day}일생이에요 "
                    f"({today.year}년 {today.month}월 {today.day}일 기준).")
        else:
            line = (f"{name} is {age} years old, born {born.strftime('%B')} {born.day}, {born.year} "
                    f"(as of {today.isoformat()}).")
        return {"text": line, "url": r.get("url", ""), "title": r.get("title", ""), "how": "birth_date"}
    return None


SNIPPET_SYS = ("SNIPPET_ANSWER. You read numbered web search results and answer the user's question ONLY if a "
               "result states the answer. Reply with ONE JSON object: "
               '{"answer": "<one or two sentences in the user\'s language, quoting the fact from the result>", '
               '"source": <result number>} or {"answer": null} when no result states it. Never guess.')


def snippet_prompt(question: str, results: list[dict]) -> str:
    lines = [f"[{i + 1}] {r.get('title', '')} — {r.get('snippet', '')} ({r.get('url', '')})"
             for i, r in enumerate((results or [])[:8])]
    return f"Question: {question}\nResults:\n" + "\n".join(lines)


_TOKEN = re.compile(r"\d+|[A-Za-z\u00c0-\u024f]{3,}|[\uac00-\ud7a3]{2,}")


def _stem(t: str) -> str:
    return t[:2] if _HANGUL.match(t) else t


def grounded(answer: str, question: str, snippet: str) -> bool:
    """The answer must repeat a fact from the cited result: a number or a word the question did not already contain."""
    asked = {_stem(t.lower()) for t in _TOKEN.findall(str(question or ""))}
    src = str(snippet or "").lower()
    for t in (t.lower() for t in _TOKEN.findall(str(answer or ""))):
        if _stem(t) in asked:
            continue
        if t.isdigit():
            if len(t) >= 2 and re.search(rf"(?<!\d){t}(?!\d)", src):
                return True
        elif t in src or (_HANGUL.match(t) and len(t) > 2 and _stem(t) in src):
            return True
    return False


def pick_answer(reply: object, question: str, results: list[dict]) -> dict | None:
    if not isinstance(reply, dict):
        return None
    text = reply.get("answer")
    if not isinstance(text, str) or not text.strip() or text.strip().lower() in ("null", "none", "unknown"):
        return None
    try:
        n = int(str(reply.get("source", "")).strip("[] "))
    except ValueError:
        return None
    if not 1 <= n <= len(results or []):
        return None
    r = results[n - 1]
    if not grounded(text, question, f"{r.get('title', '')} {r.get('snippet', '')}"):
        return None
    return {"text": text.strip()[:600], "url": r.get("url", ""), "title": r.get("title", ""), "how": "snippet"}


def search_from_shell(command: str) -> str | None:
    """`curl "https://www.google.com/search?q=..."` -> the query it was looking for, else None."""
    m = _SEARCH_URL.search(str(command or ""))
    if not m or not re.search(r"\b(curl|wget|http|lynx|w3m)\b", str(command)):
        return None
    qs = parse_qs(urlparse(m.group(0)).query)
    for key in ("q", "query", "p", "text", "wd"):
        if qs.get(key):
            return unquote_plus(qs[key][0]).strip() or None
    return None


def format_answer(ans: dict, korean: bool) -> str:
    out = ans["text"]
    if ans.get("url", "").startswith("http"):
        label = (ans.get("title") or ans["url"]).strip()[:80]
        out += ("\n\n출처: " if korean else "\n\nSource: ") + f"[{label}]({ans['url']})"
    return out


# ---- direct answers: no computer, no tools -------------------------------------------------------------
# A one-line request the model can answer from what it already knows ("1+1", "고양이에 대해 한 문장으로",
# "파이썬 리스트 정렬하는 법") does not need a sandbox, a plan, a search and a shell. Live runs on 2026-12-08
# spent 4-10 tool calls and up to 115 s on these. `is_direct()` picks them out conservatively: anything that
# names current information, a link, a file or a piece of work still goes through the full agent loop.
_LIVE = re.compile(r"(오늘|내일|어제|지금|현재|최신|최근|실시간|날씨|기온|미세먼지|뉴스|주가|시세|환율|가격|얼마|검색|찾아|링크|사이트|주소|"
                   r"https?://|www\.|\.com\b|\b(today|tomorrow|yesterday|now|current|latest|recent|live|weather|news|price|"
                   r"stock|rate|search|look\s*up|find|link|website|url)\b)", re.I)
_SHORT_WRITE = re.compile(r"(한\s*문장|한\s*줄|두\s*문장|세\s*문장|짧게|간단히|간단하게|\b(one|two|a)\s+(sentence|line)s?\b|\bbriefly\b|\bin short\b)", re.I)
_EXPLAIN = re.compile(r"(하는\s*법|하는\s*방법|방법은|뭐야|뭔가요|무엇인가요|설명해|차이|의미|뜻|\b(how to|how do i|what is|what's|explain|difference between|meaning of)\b)", re.I)
_GREETING = re.compile(r"^\s*(안녕|안녕하세요|하이|헬로|고마워|감사합니다|땡큐|hi|hello|hey|thanks|thank you)[\s!.?~]*$", re.I)
_ARITH = re.compile(r"^[\s\d+\-*/×÷().,%^]+?(?:=\s*\??|\?|은\??|는\??|은요\??|이\s*뭐야\??)?\s*$")
_HEAVY = re.compile(r"(만들|작성|생성|구현|설계|번역|요약|정리|분석|비교|파일|예약|주문|보내|등록|설치|삭제|실행|변경|설정|저장|업로드|다운로드|"
                    r"보고서|슬라이드|이미지|그려|코드를\s*짜|\b(build|create|generate|implement|design|translate|summari[sz]e|"
                    r"analy[sz]e|compare|file|book|order|send|deploy|install|run|execute|save|upload|download|report|slides?|image|draw)\b)", re.I)


def arithmetic(text: str) -> str | None:
    """The value of a plain arithmetic expression ("1+1", "12*(3+4)=?"), or None. Never runs code."""
    import ast, operator as op
    t = str(text or "").strip()
    if not _ARITH.match(t) or not re.search(r"\d\s*[+\-*/×÷%^]\s*[\d(]", t):
        return None
    expr = re.sub(r"(=\s*\??|\?|은요\??|은\??|는\??|이\s*뭐야\??)\s*$", "", t).replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", "")
    ops = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.Mod: op.mod,
           ast.Pow: op.pow, ast.USub: op.neg, ast.UAdd: op.pos, ast.FloorDiv: op.floordiv}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 64:
                raise ValueError("exponent too large")
            return ops[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in ops:
            return ops[type(n.op)](ev(n.operand))
        raise ValueError("not arithmetic")
    try:
        v = ev(ast.parse(expr.strip(), mode="eval"))
    except Exception:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, float):
        v = round(v, 10)
    return f"{expr.strip()} = {v}"


def is_direct(text: str) -> bool:
    """A one-line request answered from the model's own knowledge, with no tool (see the note above)."""
    raw = str(text or "")
    t = " ".join(raw.split())
    if not t or len(t) > 60 or "\n" in raw.strip():
        return False
    if arithmetic(t) or _GREETING.match(t):
        return True
    if _LIVE.search(t) or is_fact_question(t):
        return False  # current facts and look-ups keep their search
    if _SHORT_WRITE.search(t):
        return True  # "한 문장으로 써줘" is writing, but writing one sentence needs no computer
    return bool(_EXPLAIN.search(t)) and not _HEAVY.search(t)


DIRECT_SYS = ("Answer the user directly from your own knowledge in their language. No tools, no plan, no JSON, "
              "no code fences unless they asked for code. Keep it as short as the request asks: one sentence when "
              "they asked for one sentence, a few lines otherwise.")


# ---- composed answers: writing from knowledge, with a measured length -----------------------------------
# "AI 역사를 800자로 정리해줘" is writing from the model's own knowledge. Live on 2026-12-08 the full loop wrote
# the text into a file, re-measured it with a shell, "corrected unverified work" twice and ran out of its token
# budget after 341.6 s, ending with "마무리하지 못한 단계가 있어요" although an 844-character draft existed.
# `is_compose()` sends such a request to one model call plus a deterministic length check (one revision at most).
_COMPOSE = re.compile(r"(정리해|요약해|설명해|써\s*줘|써줘|작성해|소개해|알려\s*줘|\b(write|summari[sz]e|explain|describe|outline)\b)", re.I)
_DELIVERABLE = re.compile(r"(파일|문서로|pdf|docx|pptx|엑셀|xlsx|csv|슬라이드|발표|이미지|그림|사이트|웹사이트|앱|코드|프로그램|스크립트|"
                          r"링크|출처|참고\s*문헌|논문\s*찾|\b(file|document|pdf|docx|slides?|image|website|app|code|script|program|sources?|citations?|links?)\b)", re.I)
_LENGTH = re.compile(r"(\d{2,5})\s*(자|글자|characters?|chars?|단어|words?)", re.I)


def is_compose(text: str) -> bool:
    raw = str(text or "")
    t = " ".join(raw.split())
    if not t or len(t) > 80 or "\n" in raw.strip():
        return False
    if _LIVE.search(t) or _DELIVERABLE.search(t):
        return False
    return bool(_COMPOSE.search(t)) and bool(_LENGTH.search(t) or _SHORT_WRITE.search(t))


def length_target(text: str) -> tuple[int, str] | None:
    """(count, unit) the request asks for: unit 'chars' or 'words'."""
    m = _LENGTH.search(str(text or ""))
    if not m:
        return None
    unit = "words" if re.match(r"(단어|word)", m.group(2), re.I) else "chars"
    return int(m.group(1)), unit


def measure(text: str, unit: str) -> int:
    t = str(text or "").strip()
    return len(t.split()) if unit == "words" else len(t)


def length_ok(text: str, target: tuple[int, str] | None, tolerance: float = 0.12) -> bool:
    if not target:
        return True
    n, unit = target
    return abs(measure(text, unit) - n) <= max(10, n * tolerance)


def compose_sys(target: tuple[int, str] | None) -> str:
    base = ("Write the requested text directly from your own knowledge in the user's language. Plain prose, no title "
            "line, no JSON, no code fences, no notes about the length. Use only the user's language and script.")
    if target:
        n, unit = target
        base += (f" Length: about {n} {'characters including spaces' if unit == 'chars' else 'words'}"
                 f" (within {int(max(10, n * 0.1))}).")
    return base
