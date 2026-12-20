#!/usr/bin/env python3
"""Вытаскивает все броски гранат из демок про-матчей.

Демки — открытый набор CounterQuant CS2 Demos (Eimantas Kulbe, CC BY 4.0):
https://huggingface.co/datasets/KEDevO/CounterQuant-CS2-Demos — записи матчей Tier 1 с HLTV.
Для каждого броска: тип, сторона, игрок, команда, где стоял (X Y Z), куда смотрел (pitch yaw),
прыгал/бежал ли, где граната упала. Результат: docs/data/pro/<карта>.json

Запуск: python tools/pro_extract.py mirage [--max 40]
"""
import json, math, os, re, sys, time
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "KEDevO/CounterQuant-CS2-Demos"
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


def list_demos(m):
    from huggingface_hub import HfApi
    api = HfApi(); names = ALIASES[m]
    pat = re.compile(r"[-_/](?:de_)?(%s)\.dem$" % "|".join(map(re.escape, names)), re.I)
    out = []
    for year in ("2026", "2025"):
        try:
            files = api.list_repo_tree(REPO, repo_type="dataset", path_in_repo=f"data/{year}/tier1", recursive=True)
            for f in files:
                p = getattr(f, "path", "")
                if p.endswith(".dem") and pat.search(p):
                    mid = re.search(r"/(\d+)/", p)
                    out.append((year, int(mid.group(1)) if mid else 0, p, getattr(f, "size", 0) or 0))
        except Exception as e:
            print("  список", year, e)
        if len(out) >= 200: break
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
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
                    "l": [round(v, 0) for v in land], "fp": str(r.get("last_place_name") or ""), "lp": lp})
    return out


def main():
    m = sys.argv[1]
    mx = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 40
    from huggingface_hub import hf_hub_download
    od = os.path.join(ROOT, "docs", "data", "pro"); os.makedirs(od, exist_ok=True)
    path = os.path.join(od, f"{m}.json")
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"map": m, "matches": {}}
    demos = list_demos(m)
    print(f"{m}: демок в наборе {len(demos)}, уже разобрано {len(data['matches'])}")
    done = 0
    for year, mid, rp, size in demos:
        key = rp.split("/", 3)[-1]
        if key in data["matches"]: continue
        if done >= mx: break
        t0 = time.time()
        try:
            lp = hf_hub_download(REPO, rp, repo_type="dataset", local_dir="/tmp/demos")
            th = extract(lp, m)
            os.remove(lp)
        except Exception as e:
            print("  ошибка", rp, type(e).__name__, str(e)[:200]); continue
        teams = os.path.basename(rp)[:-4]
        data["matches"][key] = {"y": year, "id": mid, "n": teams, "throws": th}
        done += 1
        print(f"  {teams}: {len(th)} бросков, {time.time()-t0:.0f} c")
    # храним последние 60 матчей карты
    keep = sorted(data["matches"].items(), key=lambda kv: (kv[1]["y"], kv[1]["id"]), reverse=True)[:60]
    data["matches"] = dict(keep)
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{m}: готово, матчей {len(data['matches'])}")


if __name__ == "__main__":
    main()
