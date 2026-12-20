#!/usr/bin/env python3
"""Рисует «вид из глаз» для каждого броска по 3D-геометрии карты (без запуска игры).

Геометрия карт — открытый набор awpy-data (коллизии из файлов CS2).
Для каждого пикселя пускается луч из глаз игрока по углам setang; по расстоянию до стены
считается освещение, получается глиняный рендер с прицелом и подписью техники броска.
Картинки: docs/renders/<карта>/<id>.jpg. Запуск: python tools/render_views.py [docs] [--force] [--map mirage]
"""
import json, math, os, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OUT = ARGS[0] if ARGS else os.path.join(ROOT, "docs")
W, H = 400, 225              # рендер, потом увеличивается в 2 раза
FOV = 106.26                 # горизонтальный FOV CS2 в 16:9 (fov 90 при 4:3)
EYE = 64.0                   # высота глаз стоя
FAR = 6000.0
STEPS = 22
TECH_SHORT = {"Прыжок": "Jumpthrow", "С разбега (W)": "W", "Шагом": "Shift", "Присев": "Ctrl",
              "Левая кнопка": "ЛКМ", "Правая кнопка (недалеко)": "ПКМ", "Обе кнопки мыши": "ЛКМ+ПКМ", "Стоя": "Стоя"}


def rays(pitch, yaw):
    p, y = math.radians(pitch), math.radians(yaw)
    fwd = np.array([math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), -math.sin(p)])
    right = np.array([math.sin(y), -math.cos(y), 0.0])
    up = np.cross(right, fwd)
    tx = math.tan(math.radians(FOV) / 2); ty = tx * H / W
    xs = (np.arange(W) + .5) / W * 2 - 1; ys = 1 - (np.arange(H) + .5) / H * 2
    gx, gy = np.meshgrid(xs * tx, ys * ty)
    d = fwd[None, None] + gx[..., None] * right[None, None] + gy[..., None] * up[None, None]
    return (d / np.linalg.norm(d, axis=-1, keepdims=True)).reshape(-1, 3), fwd


def depth(checker, eye, dirs):
    """Расстояние до первой стены по каждому лучу (бинарный поиск по is_occluded_many)."""
    n = len(dirs)
    hit = np.asarray(checker.is_occluded_many(eye, (eye + dirs * FAR).astype(np.float32)).to_numpy())
    lo = np.zeros(n); hi = np.full(n, FAR)
    for _ in range(STEPS):
        mid = (lo + hi) / 2
        occ = np.asarray(checker.is_occluded_many(eye, (eye + dirs * mid[:, None]).astype(np.float32)).to_numpy())
        hi = np.where(occ, mid, hi); lo = np.where(occ, lo, mid)
    return np.where(hit, hi, np.inf)


def shade(d, dirs, eye):
    d2 = d.reshape(H, W); sky = ~np.isfinite(d2)
    dd = np.where(sky, FAR, d2)
    P = eye + dirs.reshape(H, W, 3) * dd[..., None]
    # нормали по соседям через 2 пикселя — гасит рябь от точности поиска
    dx = np.roll(P, -2, 1) - np.roll(P, 2, 1); dy = np.roll(P, -2, 0) - np.roll(P, 2, 0)
    nrm = np.cross(dx, dy); nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True) + 1e-9
    v = dirs.reshape(H, W, 3)
    nrm = np.where((np.sum(nrm * v, -1) > 0)[..., None], -nrm, nrm)   # нормаль к зрителю
    sun = np.array([0.45, 0.3, 0.84]); sun /= np.linalg.norm(sun)
    lam = np.clip(np.sum(nrm * sun, -1), 0, 1)
    upness = np.clip(nrm[..., 2], 0, 1)
    base = np.where((upness > 0.75)[..., None], [148, 136, 116], [214, 196, 160])  # пол темнее стен
    head = np.abs(np.sum(nrm * v, -1))
    col = base * (0.30 + 0.35 * lam + 0.40 * head)[..., None] + 14 * upness[..., None]
    fog = np.clip(dd / 4500, 0, 1)[..., None] ** 1.3
    col = col * (1 - fog * .55) + np.array([186, 205, 222]) * fog * .55
    # контуры по скачкам глубины — чтобы читались края стен и ящиков
    lg = np.log(dd + 1)
    edge = (np.abs(np.gradient(lg, axis=0)) + np.abs(np.gradient(lg, axis=1))) > 0.05
    nedge = (np.abs(np.gradient(nrm, axis=0)).sum(-1) + np.abs(np.gradient(nrm, axis=1)).sum(-1)) > 0.9
    col = np.where((edge | nedge)[..., None] & ~sky[..., None], col * 0.55, col)
    t = np.linspace(0, 1, H)[:, None, None]
    skycol = np.array([120, 170, 225]) * (1 - t) + np.array([200, 222, 240]) * t
    col = np.where(sky[..., None], np.broadcast_to(skycol, col.shape), col)
    return Image.fromarray(np.clip(col, 0, 255).astype(np.uint8))


def font(size):
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"):
        try: return ImageFont.truetype(f, size)
        except Exception: pass
    return ImageFont.load_default()


def decorate(img, lu):
    img = img.resize((W * 2, H * 2), Image.LANCZOS).filter(ImageFilter.SMOOTH)
    dr = ImageDraw.Draw(img); cx, cy = W, H
    dr.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], outline=(0, 0, 0), width=4)
    dr.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], outline=(200, 255, 90), width=2)
    dr.ellipse([cx - 2, cy - 2, cx + 2, cy + 2], fill=(200, 255, 90))
    move = [TECH_SHORT[t] for t in lu.get("tech", []) if t in ("С разбега (W)", "Шагом", "Присев")]
    throw = [TECH_SHORT[t] for t in lu.get("tech", []) if t in ("Прыжок",)]
    click = [TECH_SHORT[t] for t in lu.get("tech", []) if "кноп" in t]
    label = " + ".join(move + throw) or "Стоя"
    if click and click[0] != "ЛКМ": label += " · " + click[0]
    f = font(22); tw = dr.textlength(label, font=f)
    bx0, by0 = W - tw / 2 - 26, H * 2 - 62
    dr.rectangle([bx0, by0, bx0 + tw + 52, by0 + 38], fill=(70, 70, 70, 210))
    dr.line([bx0, by0, bx0, by0 + 38], fill=(220, 220, 220), width=2)
    dr.line([bx0 + tw + 52, by0, bx0 + tw + 52, by0 + 38], fill=(220, 220, 220), width=2)
    dr.text((W, by0 + 19), label, font=f, fill=(255, 255, 255), anchor="mm")
    dr.text((10, 8), "рендер по геометрии карты", font=font(14), fill=(30, 30, 30))
    return img


def main():
    from awpy import VisibilityChecker
    data = json.load(open(os.path.join(OUT, "data", "lineups.json"), encoding="utf-8"))
    only = sys.argv[sys.argv.index("--map") + 1] if "--map" in sys.argv else None
    force = "--force" in sys.argv
    for M in data["maps"]:
        m = M["k"]
        if only and m != only: continue
        try:
            checker = VisibilityChecker(f"de_{m}")
        except Exception as e:
            print(f"{m}: нет геометрии ({e})"); continue
        od = os.path.join(OUT, "renders", m); os.makedirs(od, exist_ok=True)
        done = 0
        for lu in M["lineups"]:
            path = os.path.join(od, lu["id"] + ".jpg")
            if os.path.exists(path) and not force: continue
            sp = lu["cmd"].replace(";", " ").split()
            x, y, z = map(float, sp[1:4]); pitch, yaw = float(sp[5]), float(sp[6])
            crouch = "Присев" in lu.get("tech", [])
            eye = np.array([x, y, z + (46.0 if crouch else EYE)])
            dirs, _ = rays(pitch, yaw)
            d = depth(checker, eye, dirs)
            decorate(shade(d, dirs, eye), lu).convert("RGB").save(path, quality=80)
            done += 1
        print(f"{M['n']}: нарисовано {done}")


if __name__ == "__main__":
    main()
