"""D2: measure the planner step bar's own transition when the current step changes (ticker swap).

usage: python qa/tools/planner_probe.py --url http://localhost:4173/ --prompt "..." --out qa/shots-1208/planner
Starts a task from the home composer, then for every ticker swap records the computed transition
(duration, easing, properties), the measured swap time from the first frame the entering line moves to
the last, and rAF FPS over that window; saves one frame before and one after the first swap.
"""
import argparse, asyncio, json
from playwright.async_api import async_playwright

HOOK = r"""
(() => {
  window.__swaps = [];
  const frames = [];
  const tick = t => { frames.push(t); requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
  window.__frames = frames;
  const watch = () => {
    const tk = document.querySelector('.planner .ticker');
    if (!tk) return setTimeout(watch, 50);
    new MutationObserver(muts => {
      for (const m of muts) for (const n of m.addedNodes) {
        if (!(n instanceof HTMLElement) || !n.classList.contains('ticker-line')) continue;
        const t0 = performance.now(), cs = getComputedStyle(n);
        const rec = {t0, text: n.textContent.slice(0, 40), duration: cs.transitionDuration, easing: cs.transitionTimingFunction,
                     props: cs.transitionProperty, ys: []};
        const sample = () => {
          const y = n.getBoundingClientRect().y, o = +getComputedStyle(n).opacity;
          rec.ys.push([performance.now() - t0, Math.round(y * 100) / 100, o]);
          if (performance.now() - t0 < 600) requestAnimationFrame(sample); else window.__swaps.push(rec);
        };
        requestAnimationFrame(sample);
      }
    }).observe(tk, {childList: true, subtree: true});
  };
  watch();
})();
"""


async def main(o):
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--disable-gpu", "--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 1440, "height": 900})
        await ctx.request.post(o.url.rstrip("/") + "/api/session")  # the local single-user session (as the e2e suite does)
        pg = await ctx.new_page()
        await pg.goto(o.url, wait_until="networkidle")
        ta = pg.locator("textarea").first
        await ta.fill(o.prompt); await ta.press("Enter")
        await pg.wait_for_selector(".planner .ticker", timeout=60000)
        await pg.evaluate(HOOK)
        await pg.screenshot(path=o.out + "-before.png")
        for _ in range(int(o.timeout * 5)):
            n = await pg.evaluate("window.__swaps.length")
            if n >= o.swaps:
                break
            await pg.wait_for_timeout(200)
        await pg.screenshot(path=o.out + "-after.png")
        swaps = await pg.evaluate("window.__swaps")
        frames = await pg.evaluate("window.__frames")
        out = []
        for s in swaps:
            moving = [t for t, y, op in s["ys"] if op < 0.999 or abs(y - s["ys"][-1][1]) > 0.01]
            settle = max(moving) if moving else 0
            win = [f for f in frames if s["t0"] <= f <= s["t0"] + max(settle, 1)]
            gaps = [b2 - a2 for a2, b2 in zip(win, win[1:])]
            fps = round(1000 / (sum(gaps) / len(gaps)), 1) if gaps else None
            out.append({"text": s["text"], "css_duration": s["duration"], "css_easing": s["easing"], "props": s["props"],
                        "measured_ms": round(settle), "fps": fps, "frames": len(win)})
        json.dump(out, open(o.out + ".json", "w"), ensure_ascii=False, indent=1)
        print(json.dumps(out, ensure_ascii=False))
        await b.close()


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--url", default="http://localhost:4173/")
    a.add_argument("--prompt", default="Write hello to hello.txt, then read it back, then summarize it")
    a.add_argument("--out", default="qa/shots-1208/planner"); a.add_argument("--swaps", type=int, default=2)
    a.add_argument("--timeout", type=float, default=60)
    asyncio.run(main(a.parse_args()))
