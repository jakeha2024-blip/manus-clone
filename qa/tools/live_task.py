"""Run one prompt against a manus-clone backend over the v2 WebSocket and record every event.

usage: python qa/tools/live_task.py --url wss://openbot.ink --prompt "1+1" --out run.json
Records ack ms, first-content ms, total s, tool count, final message, and whether the final
message contains the partial-completion phrase. Secrets are never sent or logged.
"""
import argparse, asyncio, json, time, uuid
import aiohttp

PARTIAL = ("마무리하지 못한 단계", "some steps did not finish")


async def run(url, prompt, model, timeout):
    sid = "qa-" + uuid.uuid4().hex[:10]
    t0 = time.monotonic(); ev = []; ack = first = None; tools = 0; final = ""; status = None
    async with aiohttp.ClientSession(trust_env=True) as http, http.ws_connect(
            url.rstrip("/") + "/api/v1/ws/chat", max_msg_size=2**24, heartbeat=30) as ws:
        await ws.send_str(json.dumps({"id": "j", "version": 2, "type": "join_session", "session_id": sid, "last_event_id": None}))
        msg = {"id": "c", "version": 2, "type": "chat", "session_id": sid, "message": prompt}
        if model:
            msg["model_id"] = model
        await ws.send_str(json.dumps(msg))
        while time.monotonic() - t0 < timeout:
            try:
                m = await asyncio.wait_for(ws.receive(), 60)
                if m.type != aiohttp.WSMsgType.TEXT:
                    break
                f = json.loads(m.data)
            except asyncio.TimeoutError:
                continue
            if f.get("type") == "stream_end":
                break
            e = f.get("event") or f.get("type"); d = f.get("data") or {}
            if e == "browser_frame":
                continue
            ms = round((time.monotonic() - t0) * 1000)
            ev.append({"ms": ms, "event": e, "data": {k: v for k, v in d.items() if k not in ("image",)}})
            if e == "message" and d.get("role") == "assistant":
                ack = ack if ack is not None else ms
            if e in ("thinking", "plan", "message") and first is None and not (e == "message" and d.get("role") == "user"):
                first = ms
            if e == "tool" and d.get("status") in ("calling", "running", None) and d.get("tool_call_id"):
                pass
            if e == "message" and d.get("role") == "assistant":
                final = d.get("content") or final
            if e == "status_update":
                status = d.get("agent_status")
    calls = {x["data"].get("tool_call_id") for x in ev if x["event"] == "tool" and x["data"].get("tool_call_id")}
    names = [x["data"].get("name") or x["data"].get("tool") for x in ev if x["event"] == "tool" and x["data"].get("status") == "called"]
    return {"session_id": sid, "prompt": prompt, "ack_ms": ack, "first_content_ms": first,
            "total_s": round(time.monotonic() - t0, 1), "tools": len(calls), "tool_names": names,
            "status": status, "partial": any(p in final for p in PARTIAL), "final": final, "events": ev}


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--url", default="wss://openbot.ink"); a.add_argument("--prompt", required=True)
    a.add_argument("--model"); a.add_argument("--out"); a.add_argument("--timeout", type=float, default=420)
    o = a.parse_args(); r = asyncio.run(run(o.url, o.prompt, o.model, o.timeout))
    s = {k: v for k, v in r.items() if k != "events"}; s["final"] = s["final"][:300]
    print(json.dumps(s, ensure_ascii=False))
    if o.out:
        json.dump(r, open(o.out, "w"), ensure_ascii=False, indent=1)
