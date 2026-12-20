#!/usr/bin/env python3
"""Вытаскивает все броски гранат из демок про-матчей.

Демки — открытый набор blanchon/cs2_dataset_demo (CC BY 4.0):
https://huggingface.co/datasets/blanchon/cs2_dataset_demo — записи матчей CS2 с HLTV.
Для каждого броска: тип, сторона, игрок, команда, где стоял (X Y Z), куда смотрел (pitch yaw),
прыгал/бежал ли, где граната упала. Результат: docs/data/pro/<карта>.json

Запуск: python tools/pro_extract.py mirage [--max 40]
"""
import json, math, os, re, sys, time
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "blanchon/cs2_dataset_demo"
ALIASES = {"dust2": ["dust2", "dust-2", "dust_2", "dust-ii", "dustii", "dust"], "mirage": ["mirage"], "inferno": ["inferno"],
           "nuke": ["nuke"], "ancient": ["ancient"], "anubis": ["anubis"], "vertigo": ["vertigo"], "overpass": ["overpass"],
           "train": ["train"], "cache": ["cache"]}
GT = {"smokegrenade": "smoke", "smoke": "smoke", "flashbang": "flash", "flash": "flash", "hegrenade": "he", "he": "he",
      "molotov": "molotov", "incgrenade": "molotov", "incendiary": "molotov", "inferno": "molotov", "decoy": "decoy"}


def gtype(s):
    s = str(s).lower().replace("_projectile", "").replace("grenade", "grenade")
    for k, v in GT.items():
        if k in s.replace(" ", ""):
            return v
    return None


EXTRA = {"train": "aldigobbler/cs2demos"}  # карты, которых нет в основном наборе (демки HLTV, Tier 1–2, 2025)


def list_demos(m):
    """Демки карты из метаданных набора, новые первыми: (дата, матч, путь, событие)."""
    if m in EXTRA:
        from huggingface_hub import HfApi
        pat = re.compile(r"[-_](?:de_)?(%s)\.dem$" % "|".join(map(re.escape, ALIASES[m])), re.I)
        fs = [f.path for f in HfApi().list_repo_tree(EXTRA[m], repo_type="dataset", recursive=True) if f.path.endswith(".dem") and pat.search(f.path)]
        return [("2025", 0, p, "") for p in sorted(fs)]
    from huggingface_hub import HfApi, hf_hub_download
    import pandas as pd
    api = HfApi()
    files = [f.path for f in api.list_repo_tree(REPO, repo_type="dataset", path_in_repo="data") if f.path.endswith(".parquet")]
    meta = pd.concat([pd.read_parquet(hf_hub_download(REPO, f, repo_type="dataset")) for f in files], ignore_index=True)
    if not globals().get("_shown"):
        print("  колонки метаданных:", list(meta.columns)); globals()["_shown"] = 1
    mc = next((c for c in meta.columns if "map" in c.lower() and meta[c].astype(str).str.contains("de_").any()), None)
    pc = next((c for c in meta.columns if meta[c].astype(str).str.endswith(".dem").any()), None)
    dc = next((c for c in meta.columns if "date" in c.lower() or "time" in c.lower()), None)
    ec = next((c for c in meta.columns if "event" in c.lower()), None)
    mid = next((c for c in meta.columns if "match" in c.lower() and "id" in c.lower()), None)
    if pc is None:  # пути нет в метаданных — берём из дерева файлов
        paths = [f.path for f in api.list_repo_tree(REPO, repo_type="dataset", path_in_repo="demos", recursive=True) if f.path.endswith(".dem")]
        pat = re.compile(r"[-_](?:de_)?(%s)\.dem$" % "|".join(map(re.escape, ALIASES[m])), re.I)
        return [("", int((re.search(r"/(\d+)/", p) or [0, 0])[1]), p, "") for p in sorted(paths, reverse=True) if pat.search(p)]
    d = meta[meta[mc].astype(str).str.lower().str.replace("de_", "") == m] if mc else meta
    out = []
    for r in d.to_dict("records"):
        p = str(r[pc]); p = p if p.startswith("demos/") else p[p.find("demos/"):] if "demos/" in p else p
        stars = int(r.get("stars") or 0) if str(r.get("stars", "")).strip().lstrip("-").isdigit() else 0
        out.append((str(r.get(dc, "")), int(r.get(mid) or 0) if mid else 0, p, str(r.get(ec, "")) if ec else "", stars))
    # сначала матчи, у которых есть видео от первого лица (opencs2), потом посильнее (звёзды HLTV), потом новые
    try:
        pov = pd.read_parquet(hf_hub_download("blanchon/opencs2_dataset", "index/matches.parquet", repo_type="dataset"))
        have = {(int(a), str(b).replace("de_", "")) for a, b in zip(pov["match_id"], pov["map_name"])}
    except Exception as e:
        print("  opencs2:", e); have = set()
    out.sort(key=lambda x: ((x[1], m) in have, x[4], x[0], x[1]), reverse=True)
    return [x[:4] for x in out]
    return out


def col(df, *names):
    for n in names:
        if n in df.columns: return n
    return None


def extract(path, m):
    from demoparser2 import DemoParser
    p = DemoParser(path)
    hdr = p.parse_header()
    mapname = str(hdr.get("map_name", "")).lower()
    if m not in mapname.replace("_", ""):
        if not (m == "dust2" and "dust2" in mapname):
            print("  другая карта в демке:", mapname); return []
    # начало матча — первый freeze_end после разминки
    start = 0
    try:
        ev = p.parse_event("round_announce_match_started")
        if len(ev): start = int(ev["tick"].max())
    except Exception: pass
    if not start:
        try:
            fe = p.parse_event("round_freeze_end"); start = int(fe["tick"].min()) if len(fe) else 0
        except Exception: pass
    g = p.parse_grenades()
    if not len(g): return []
    ent = col(g, "grenade_entity_id", "entity_id", "entityid")
    sid = col(g, "thrower_steamid", "steamid")
    gx, gy, gz = col(g, "X", "x"), col(g, "Y", "y"), col(g, "Z", "z")
    g = g.dropna(subset=[gx, gy, gz, sid])
    keyc = [ent] if ent else [sid, "grenade_type"]
    throws = []
    for key, d in g.sort_values("tick").groupby(keyc):
        d = d.sort_values("tick")
        if not ent:  # без id: делим на отдельные полёты по разрывам во времени
            parts = np.split(d, np.where(np.diff(d["tick"].values) > 64)[0] + 1)
        else:
            parts = [d]
        for q in parts:
            if len(q) < 3: continue
            t0 = int(q["tick"].iloc[0])
            if t0 < start: continue
            ty = gtype(q["grenade_type"].iloc[0])
            if not ty or ty == "decoy": continue
            throws.append({"t": ty, "tick": t0, "sid": int(q[sid].iloc[0]),
                           "land": [float(q[gx].iloc[-1]), float(q[gy].iloc[-1]), float(q[gz].iloc[-1])]})
    if not throws: return []
    # состояние игрока в момент броска (и чуть раньше — чтобы понять, прыгал/бежал ли)
    ticks = sorted({t["tick"] + dt for t in throws for dt in (-1, -9, -33)})
    props = ["X", "Y", "Z", "pitch", "yaw", "team_num", "last_place_name", "team_clan_name", "name"]
    st = p.parse_ticks(props, ticks=[t for t in ticks if t > 0])
    stid = col(st, "steamid")
    idx = {(int(r[stid]), int(r["tick"])): r for r in st.to_dict("records")}
    # названия мест: по позициям игроков в течение матча
    try:
        smp = p.parse_ticks(["X", "Y", "Z", "last_place_name"], ticks=list(range(start, start + 64 * 60 * 120, 96)))
        smp = smp.dropna(subset=["X", "Y", "Z"])
        smp = smp[smp["last_place_name"].astype(str).str.len() > 0]
        SP = smp[["X", "Y", "Z"]].values.astype(float); SN = smp["last_place_name"].astype(str).values
    except Exception:
        SP, SN = np.zeros((0, 3)), np.array([])
    out = []
    for t in throws:
        r = idx.get((t["sid"], t["tick"] - 1))
        if not r: continue
        r9 = idx.get((t["sid"], t["tick"] - 9)); r33 = idx.get((t["sid"], t["tick"] - 33))
        x, y, z = float(r["X"]), float(r["Y"]), float(r["Z"])
        jump = bool(r33 and z - float(r33["Z"]) > 12) or bool(r9 and z - float(r9["Z"]) > 6)
        speed = math.hypot(x - float(r9["X"]), y - float(r9["Y"])) / 8 * 64 if r9 else 0  # юнитов/сек
        land = t["land"]; lp = ""
        if len(SP):
            dd = np.sum((SP - np.array(land)) ** 2 * np.array([1, 1, 4]), axis=1); j = int(np.argmin(dd))
            if dd[j] < 400 ** 2: lp = SN[j]
        team = int(r.get("team_num") or 0)
        out.append({"t": t["t"], "s": "T" if team == 2 else "CT" if team == 3 else "", "pl": str(r.get("name") or ""),
                    "tm": str(r.get("team_clan_name") or ""), "p": [round(x, 1), round(y, 1), round(z, 1)],
                    "a": [round(float(r["pitch"]), 2), round(float(r["yaw"]), 2)], "j": int(jump), "v": int(speed),
                    "l": [round(v, 0) for v in land], "fp": str(r.get("last_place_name") or ""), "lp": lp, "tk": t["tick"]})
    return out


def local_main(m, folder):
    """Демки, скачанные вручную (например, с HLTV через Google Диск): разбираем все .dem этой карты из папки."""
    od = os.path.join(ROOT, "docs", "data", "pro"); os.makedirs(od, exist_ok=True)
    path = os.path.join(od, f"{m}.json")
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"map": m, "matches": {}}
    files = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(folder) for f in fs if f.lower().endswith(".dem"))
    print(f"{m}: демок в папке {len(files)}")
    for f in files:
        key = "local/" + os.path.basename(f)
        if key in data["matches"]: continue
        try:
            th = extract(f, m)
        except Exception as e:
            print("  ошибка", os.path.basename(f), type(e).__name__, str(e)[:200]); continue
        if not th: continue  # другая карта из серии bo3
        data["matches"][key] = {"y": "local", "id": 0, "n": os.path.basename(f)[:-4], "e": "HLTV", "throws": th}
        print(f"  {os.path.basename(f)}: {len(th)} бросков")
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{m}: готово, матчей {len(data['matches'])}")


def main():
    m = sys.argv[1]
    if "--local" in sys.argv:
        return local_main(m, sys.argv[sys.argv.index("--local") + 1])
    mx = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 40
    from huggingface_hub import hf_hub_download
    od = os.path.join(ROOT, "docs", "data", "pro"); os.makedirs(od, exist_ok=True)
    path = os.path.join(od, f"{m}.json")
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"map": m, "matches": {}}
    demos = list_demos(m)
    print(f"{m}: демок в наборе {len(demos)}, уже разобрано {len(data['matches'])}")
    done = 0
    for year, mid, rp, event in demos:
        key = rp.split("/", 2)[-1]
        old = data["matches"].get(key)
        if old and (not old["throws"] or "tk" in old["throws"][0]): continue
        if done >= mx: break
        t0 = time.time()
        try:
            lp = hf_hub_download(EXTRA.get(m, REPO), rp, repo_type="dataset", local_dir="/tmp/demos")
            th = extract(lp, m)
            os.remove(lp)
        except Exception as e:
            print("  ошибка", rp, type(e).__name__, str(e)[:200]); continue
        teams = os.path.basename(rp)[:-4]
        data["matches"][key] = {"y": year, "id": mid, "n": teams, "e": event, "throws": th}
        done += 1
        print(f"  {teams}: {len(th)} бросков, {time.time()-t0:.0f} c")
    # храним до 200 матчей на карту
    data["matches"] = dict(list(data["matches"].items())[-200:])
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{m}: готово, матчей {len(data['matches'])}")


if __name__ == "__main__":
    main()
