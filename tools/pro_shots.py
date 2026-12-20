#!/usr/bin/env python3
"""Кадр «куда целиться» из настоящего видео про-матча.

Видео от первого лица — открытый набор blanchon/opencs2_dataset (рендеры CC BY 4.0):
для каждого игрока в каждом раунде есть video.mp4 и ticks.parquet (тик демки → время в видео).
Для броска из про-матча находим этот раунд, игрока (по позиции в момент броска) и вырезаем
кадр за мгновение до броска. Сохраняем в docs/shots/<карта>/<id>.jpg и подпись в docs/data/shots_meta/<карта>.json.

Запуск: python tools/pro_shots.py mirage [--max 60]   (нужны ffmpeg и интернет)
"""
import json, math, os, re, subprocess, sys
import pandas as pd
from huggingface_hub import HfApi, hf_hub_url

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POV = "blanchon/opencs2_dataset"
api = HfApi()
import time as _time
from huggingface_hub import hf_hub_download as _dl


def hf_hub_download(*a, **k):
    """Скачивание с повторами: Hugging Face ограничивает частоту запросов (429)."""
    for i in range(8):
        try:
            return _dl(*a, **k)
        except Exception as e:
            if i == 7: raise
            _time.sleep(min(15 * (i + 1), 90))


def tree(path):
    for i in range(6):
        try:
            return [f.path for f in api.list_repo_tree(POV, repo_type="dataset", path_in_repo=path, recursive=True)]
        except Exception as e:
            if i == 5: raise
            _time.sleep(min(20 * (i + 1), 90))
FFMPEG = __import__("shutil").which("ffmpeg") or "ffmpeg"


def parse_cmd(cmd):
    v = list(map(float, re.findall(r"-?\d+(?:\.\d+)?", cmd)))
    return v[0:3], v[3:5]


def main():
    m = sys.argv[1]
    mx = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 60
    data = json.load(open(os.path.join(ROOT, "docs", "data", "lineups.json"), encoding="utf-8"))
    M = next(x for x in data["maps"] if x["k"] == m)
    pro = json.load(open(os.path.join(ROOT, "docs", "data", "pro", f"{m}.json"), encoding="utf-8"))
    throws = {}  # (матч, тик) -> бросок (позиция игрока)
    for key, mt in pro["matches"].items():
        for t in mt["throws"]:
            if "tk" in t: throws[(key, t["tk"])] = t
    mi = pd.read_parquet(hf_hub_download(POV, "index/matches.parquet", repo_type="dataset"))
    have = {int(a) for a, b in zip(mi["match_id"], mi["map_name"]) if str(b) == f"de_{m}"}
    rounds = pd.read_parquet(hf_hub_download(POV, "index/rounds.parquet", repo_type="dataset"))
    rounds = rounds[rounds["map_name"] == f"de_{m}"]
    od = os.path.join(ROOT, "docs", "shots", m); os.makedirs(od, exist_ok=True)
    os.makedirs(os.path.join(ROOT, "docs", "data", "shots_meta"), exist_ok=True)
    meta_path = os.path.join(ROOT, "docs", "data", "shots_meta", f"{m}.json")
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
    trees = {}
    ex = json.load(open(os.path.join(ROOT, "docs", "data", "pro_ex.json"), encoding="utf-8")).get(m, {})
    for l in M["lineups"]:
        if l["id"] in ex: l["ex"] = ex[l["id"]]["ex"]; l["pcmd"] = ex[l["id"]]["pcmd"]
    # моменты «стоял в точке и смотрел туда же» из tools/pro_views.py — тоже годятся для кадра
    vp = os.path.join(ROOT, "docs", "data", "pro_views", f"{m}.json")
    views = json.load(open(vp, encoding="utf-8")).get("views", {}) if os.path.exists(vp) else {}
    for l in M["lineups"]:
        if l["id"] in views:
            l["ex"] = (l.get("ex") or []) + views[l["id"]]
            l.setdefault("pcmd", l["cmd"])
    todo = [l for l in M["lineups"] if l.get("ex") and not l.get("img")]
    # кадр подходит к броску, если про-игрок стоял почти там же и смотрел почти так же
    def fits(l):
        if l["src"] == "pro": return True
        a, b = parse_cmd(l["cmd"]), parse_cmd(l.get("pcmd", l["cmd"]))
        return math.dist(a[0][:2], b[0][:2]) < 12 and abs(a[1][0] - b[1][0]) < 1.5 and abs((a[1][1] - b[1][1] + 180) % 360 - 180) < 1.5
    todo = sorted([l for l in todo if fits(l)], key=lambda l: -l.get("pro", 0))
    print(f"{m}: бросков без кадра {len(todo)}, матчей с видео {len(have)}")
    done = 0
    for l in todo:
        if done >= mx: break
        for e in l["ex"]:
            key, tick, pl, tm = e[:4]
            if not key.split("/")[0].isdigit(): continue
            mid = int(key.split("/")[0])
            if mid not in have: continue
            th = {"p": e[4:7]} if len(e) >= 7 else throws.get((key, tick))
            r = rounds[(rounds["match_id"] == mid) & (rounds["round_start_tick"] <= tick) & (rounds["official_end_tick"] >= tick)]
            if not len(r) or not th: continue
            rnd = int(r["round"].iloc[0])
            if mid not in trees:
                try:
                    trees[mid] = tree(f"rounds/match_id={mid}")
                except Exception as e:
                    print("  нет папки матча", mid, e); trees[mid] = []
            rr = re.compile(rf"/map_name=de_{m}/round=0*{rnd}/player=[^/]+/ticks\.parquet$")
            best = None
            for tp in [p for p in trees[mid] if rr.search(p)]:
                try:
                    tk = pd.read_parquet(hf_hub_download(POV, tp, repo_type="dataset"), columns=["tick", "t", "x", "y", "z"])
                except Exception:
                    continue
                row = tk[tk["tick"] <= tick - 2].tail(1)
                if not len(row): continue
                d = math.hypot(float(row["x"].iloc[0]) - th["p"][0], float(row["y"].iloc[0]) - th["p"][1])
                if d < 8 and (best is None or d < best[0]):
                    best = (d, tp, float(row["t"].iloc[0]))
            if not best: continue
            video = best[1].replace("ticks.parquet", "video.mp4")
            if video not in trees[mid]: continue
            url = hf_hub_url(POV, video, repo_type="dataset")
            out = os.path.join(od, l["id"] + ".jpg")
            for i in range(4):
                r_ = subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-ss", f"{max(best[2], 0):.3f}", "-i", url,
                                     "-frames:v", "1", "-q:v", "3", out], capture_output=True, text=True, timeout=180)
                if r_.returncode == 0 and os.path.exists(out) and os.path.getsize(out) >= 5000: break
                _time.sleep(20 * (i + 1))
            if r_.returncode or not os.path.exists(out) or os.path.getsize(out) < 5000:
                print("  ffmpeg:", r_.stderr[-200:]); continue
            meta[l["id"]] = {"pl": pl, "tm": tm, "m": key.split("/")[-1][:-4]}
            done += 1
            json.dump(meta, open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
            print(f"  {M['groups'][l['g']]['n']} ({l['t']}): кадр из {key.split('/')[-1]}, {pl}")
            break
    json.dump(meta, open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"{m}: новых кадров {done}")


if __name__ == "__main__":
    main()
