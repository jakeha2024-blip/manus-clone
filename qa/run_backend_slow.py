"""QA launcher (frontend-owned): runs the backend unmodified with MODEL=mock, adding a delay to each mock
LLM call so a run lasts long enough to screenshot mid-run. Does not edit backend/.

Two test-seam patches for the e2e suite, both at the outside edge and both documented in qa/e2e_test.py:
  * keychat.verify: a pasted key containing the marker E2ETEST is accepted by a local stub instead of a
    provider's /models endpoint, answering with a fixed model list for that provider (the whole registration path in the backend stays real; the key text is
    still masked, encrypted and never echoed). Any real key still goes to the network as before.
  * SEARCH_ENDPOINT (run_all.sh) points web_search at qa/fixtures/ddg.html so the parser is real and the
    site's bot check is not part of the test.
"""
import os, sys, asyncio, tempfile
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp()); os.environ.setdefault("DEFAULT_MODEL", "mock"); os.environ.setdefault("SANDBOX_MODE", "local")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app import llm
DELAY = float(os.environ.get("MOCK_DELAY", "1.5"))
_orig = llm.MockLLM.complete
async def slow(self, messages):
    await asyncio.sleep(DELAY)
    sys0 = str(messages[0].get("content", "")) if messages else ""
    if os.environ.get("MOCK_PROSE") and sys0.startswith(("Answer the user directly", "Write the requested text")):
        # measurement seam for the direct/compose path: the mock answers in prose (a real model does),
        # sized to the requested length so the deterministic length check is exercised end to end
        import re as _re
        m = _re.search(r"about (\d+) characters", sys0)
        return ("가나다라마바사 " * 200)[: int(m.group(1))] if m else "고양이는 독립적이면서도 다정한 반려동물이에요."
    return await _orig(self, messages)
llm.MockLLM.complete = slow

from app.models import keychat, providers
_real_verify = providers.verify
async def _verify(key, cands, base_url=None):
    if "E2ETEST" in key:  # fixture key: the provider's liveness check only
        prov = next((p for p, _ in cands if p not in ("openai_compatible",)), "anthropic")
        if prov == "gemini":  # model picker e2e: a Gemini-shaped list incl. models that cannot chat
            return prov, ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash",
                          "gemini-2.0-flash-lite", "gemini-3-pro-preview", "gemini-embedding-001",
                          "gemini-2.5-flash-preview-tts", "gemini-2.5-flash-image", "imagen-4.0-generate-001"]
        return prov, ["claude-sonnet-4-5", "claude-haiku-4-5"]
    return await _real_verify(key, cands, base_url)
keychat.verify = _verify

import uvicorn
uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ.get("BACKEND_PORT", "8000")), log_level="warning")
