#!/usr/bin/env python3
"""Раскладывает скрины прицела из CS2 по броскам.

Как пользоваться (на своём ПК, где стоит CS2):
  1. Скопируй docs/cfg/cs2nades_<карта>.cfg в папку
     ...\\steamapps\\common\\Counter-Strike Global Offensive\\game\\csgo\\cfg\\
  2. Запусти карту с ботами, в консоли: exec cs2nades_<карта>
  3. Жми P (ставит в точку броска и наводит прицел), потом F12 (скрин Steam). И так до конца.
  4. Запусти:  python tools/shots.py <карта>
     Скрипт возьмёт последние скрины из папки Steam, подпишет их по броскам
     и положит в docs/shots/<карта>/. Потом закоммить и запушь — скрины появятся на сайте.

Опции:
  --new        если снимал по cs2nades_<карта>_new.cfg (только броски без скринов)
  --count N    сколько последних скринов взять (если прошёл не все броски) — они пойдут на первые N бросков
  --dir PATH   папка со скринами, если не нашлась сама
Нужен Pillow:  pip install pillow
"""
import argparse, glob, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_dirs():
    bases = [os.path.expandvars(r"%ProgramFiles(x86)%\Steam"), os.path.expandvars(r"%ProgramFiles%\Steam"),
             os.path.expanduser("~/.steam/steam"), os.path.expanduser("~/.local/share/Steam"),
             os.path.expanduser("~/Library/Application Support/Steam")]
    out = []
    for b in bases:
        out += glob.glob(os.path.join(b, "userdata", "*", "760", "remote", "730", "screenshots"))
    return out


def main():
    ap = argparse.ArgumentParser(description="Скрины прицела CS2 → docs/shots/")
    ap.add_argument("map"); ap.add_argument("--new", action="store_true"); ap.add_argument("--need", action="store_true")
    ap.add_argument("--count", type=int); ap.add_argument("--dir")
    a = ap.parse_args()
    try:
        from PIL import Image
    except ImportError:
        sys.exit("Нужен Pillow: pip install pillow")
    m = a.map.lower().replace("de_", "")
    cfg = os.path.join(ROOT, "docs", "cfg", f"cs2nades_{m}{'_need' if a.need else '_new' if a.new else ''}.cfg")
    if not os.path.exists(cfg): sys.exit(f"Нет файла {cfg}")
    order = re.search(r"^// order: (.*)$", open(cfg, encoding="utf-8").read(), re.M).group(1).split(",")
    order = [x for x in order if x]
    dirs = [a.dir] if a.dir else find_dirs()
    if not dirs: sys.exit("Не нашёл папку скринов Steam. Укажи её: --dir \"путь\"")
    files = []
    for d in dirs:
        files += [f for f in glob.glob(os.path.join(d, "*.jpg")) + glob.glob(os.path.join(d, "*.png"))]
    files.sort(key=os.path.getmtime)
    k = a.count or len(order)
    if k > len(order): sys.exit(f"В конфиге всего {len(order)} бросков")
    if len(files) < k: sys.exit(f"Нашёл только {len(files)} скринов, а нужно {k}. Укажи --count или --dir")
    pick = files[-k:]
    out = os.path.join(ROOT, "docs", "shots", m); os.makedirs(out, exist_ok=True)
    for lid, f in zip(order, pick):
        im = Image.open(f).convert("RGB")
        if im.width > 1280: im = im.resize((1280, round(im.height * 1280 / im.width)), Image.LANCZOS)
        im.save(os.path.join(out, lid + ".jpg"), quality=82)
    print(f"Готово: {k} скринов → docs/shots/{m}/")
    print(f"Проверь: первый скрин {os.path.basename(pick[0])} = бросок 1, последний {os.path.basename(pick[-1])} = бросок {k}")
    subprocess.run([sys.executable, os.path.join(ROOT, "build.py"), os.path.join(ROOT, "docs"), "--local"])
    print("Теперь: git add docs && git commit -m \"Скрины " + m + "\" && git push")


if __name__ == "__main__":
    main()
