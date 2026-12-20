#!/usr/bin/env python3
"""Ищет в демках моменты, когда игрок стоял в точке броска и смотрел туда же (даже без гранаты).

Нужен для бросков, у которых нет ни одного кадра: по такому моменту tools/pro_shots.py
вырежет кадр из видео от первого лица (opencs2). Берутся только матчи, для которых есть видео.
Результат: docs/data/pro_views/<карта>.json  {id броска: [[матч, тик, игрок, команда, x, y, z], ...]}

Запуск: python tools/pro_views.py mirage [--max 150]
"""
import json, math, os, re, sys
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pro_extract as PE  # noqa: E402  (REPO, ALIASES, загрузка с повторами)
from pro_shots import hf_hub_download  # noqa: E402  (с повторами при 429)

POV = "blanchon/opencs2_dataset"


def main():
    m = sys.argv[1]
    mx = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 150
    data = json.load(open(os.path.join(ROOT, "docs", "data", "lineups.json"), encoding="utf-8"))
    M = next((x for x in data["maps"] if x["k"] == m), None)
    if not M: print(m, "нет на сайте"); return
    framed = {l["g"] for l in M["lineups"] if l.get("img")}
    need = [l for l in M["lineups"] if not l.get("img")]
    need.sort(key=lambda l: l["g"] in framed)  # сначала точки, где кадра нет совсем
    targets = []
    for l in need:
        v = list(map(float, re.findall(r"-?\d+(?:\.\d+)?", l["cmd"])))
        targets.append((l["id"], np.array(v[:3]), v[3], v[4]))
    print(f"{m}: бросков без кадра {len(targets)}")
    if not targets: return
    mi = pd.read_parquet(hf_hub_download(POV, "index/matches.parquet", repo_type="dataset"))
    have = {int(a) for a, b in zip(mi["match_id"], mi["map_name"]) if str(b) == f"de_{m}"}
    pro = json.load(open(os.path.join(ROOT, "docs", "data", "pro", f"{m}.json"), encoding="utf-8"))
    keys = [k for k in pro["matches"] if k.split("/")[0].isdigit() and int(k.split("/")[0]) in have]
    od = os.path.join(ROOT, "docs", "data", "pro_views"); os.makedirs(od, exist_ok=True)
    out_path = os.path.join(od, f"{m}.json")
    out = json.load(open(out_path, encoding="utf-8")) if os.path.exists(out_path) else {"done": [], "views": {}}
    from demoparser2 import DemoParser
    n = 0
    for key in keys:
        if key in out["done"]: continue
        if n >= mx: break
        rp = (main.idx or {}).get(key)
        if rp is None: continue
        try:
            lp = hf_hub_download(PE.REPO, rp, repo_type="dataset", local_dir="/tmp/demos")
            p = DemoParser(lp)
            st = p.parse_ticks(["X", "Y", "Z", "pitch", "yaw", "name", "team_clan_name", "is_alive"])
            os.remove(lp)
        except Exception as e:
            print("  ошибка", key, type(e).__name__, str(e)[:150]); continue
        st = st.dropna(subset=["X", "Y", "Z", "pitch", "yaw"])
        X = st[["X", "Y", "Z"]].values.astype(float); PI = st["pitch"].values.astype(float); YA = st["yaw"].values.astype(float)
        found = 0
        for lid, pos, pa, ya in targets:
            if len(out["views"].get(lid, [])) >= 3: continue
            mask = (np.abs(X[:, 0] - pos[0]) < 10) & (np.abs(X[:, 1] - pos[1]) < 10) & (np.abs(X[:, 2] - pos[2]) < 20)
            if not mask.any(): continue
            dyaw = np.abs((YA - ya + 180) % 360 - 180)
            ok = np.where(mask & (np.abs(PI - pa) < 1.2) & (dyaw < 1.2))[0]
            if not len(ok): continue
            # лучший момент: ближе всего по углу
            j = ok[np.argmin(np.abs(PI[ok] - pa) + dyaw[ok])]
            r = st.iloc[j]
            out["views"].setdefault(lid, []).append([key, int(r["tick"]) + 2, str(r.get("name") or ""), str(r.get("team_clan_name") or ""),
                                                     round(float(r["X"]), 1), round(float(r["Y"]), 1), round(float(r["Z"]), 1)])
            found += 1
        out["done"].append(key); n += 1
        print(f"  {key.split('/')[-1]}: совпадений {found}")
        json.dump(out, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{m}: бросков с найденным моментом {len(out['views'])} из {len(targets)}")


if __name__ == "__main__":
    main.idx = None
    try:
        main.idx = {p.split("/", 2)[-1]: p for _, _, p, _ in PE.list_demos(sys.argv[1])}
    except Exception as e:
        print("список демок:", e)
    main()
