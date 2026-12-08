"""Shoot the clone's home (1440x900) and phone home (393x852 DPR3) twice and score them against the
committed references (qa/screens/home-1440x900.png, qa/screens/iphone15pro-393x852.png).

SSIM: skimage structural_similarity on luminance, gaussian_weights, sigma 1.5, data_range 255.
Writes qa/shots-1208/local-home-1440-r{1,2}.png, local-mobile-393-r{1,2}.png and prints JSON.
"""
import hashlib, json, sys
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright
from skimage.metrics import structural_similarity

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
FREEZE = "*{caret-color:transparent!important;animation:none!important;transition:none!important}"
CASES = [("home-1440", "qa/screens/home-1440x900.png", dict(viewport={"width": 1440, "height": 900}, device_scale_factor=1)),
         ("mobile-393", "qa/screens/iphone15pro-393x852.png", dict(viewport={"width": 393, "height": 852}, device_scale_factor=3,
                                                                    is_mobile=True, has_touch=True))]


def lum(p):
    return np.asarray(Image.open(p).convert("L"), dtype=np.float64)


def score(a, b):
    s = structural_similarity(a, b, gaussian_weights=True, sigma=1.5, use_sample_covariance=False, data_range=255)
    d = np.abs(a - b)
    return round(float(s), 4), round(float((d > 25).mean() * 100), 3), round(float(d.mean()), 3)


out = {}
with sync_playwright() as pw:
    b = pw.chromium.launch(args=["--disable-gpu", "--no-sandbox", "--font-render-hinting=none"])
    for name, ref, opts in CASES:
        runs = []
        for r in (1, 2):
            ctx = b.new_context(**opts)
            ctx.request.post(BASE + "/api/session")
            pg = ctx.new_page(); pg.goto(BASE + "/", wait_until="networkidle"); pg.add_style_tag(content=FREEZE)
            pg.wait_for_timeout(1500)
            path = f"qa/shots-1208/local-{name}-r{r}.png"; pg.screenshot(path=path); ctx.close()
            runs.append(path)
        a, b2, ref_l = lum(runs[0]), lum(runs[1]), lum(ref)
        out[name] = {"ref": ref, "ssim_r1": score(ref_l, a)[0] if a.shape == ref_l.shape else f"shape {a.shape} vs {ref_l.shape}",
                     "diff_pct_r1": score(ref_l, a)[1] if a.shape == ref_l.shape else None,
                     "mean_abs_r1": score(ref_l, a)[2] if a.shape == ref_l.shape else None,
                     "ssim_r2": score(ref_l, b2)[0] if b2.shape == ref_l.shape else None,
                     "stable_md5": hashlib.md5(open(runs[0], "rb").read()).hexdigest() == hashlib.md5(open(runs[1], "rb").read()).hexdigest()}
    b.close()
print(json.dumps(out, indent=1))
