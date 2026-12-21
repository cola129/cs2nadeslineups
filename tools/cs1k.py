#!/usr/bin/env python3
"""Броски и кадры из набора CounterStrike-1K (ArnieRamesh/CounterStrike-Dataset, CC BY-NC 4.0).

В наборе про-матчи CS2 (осень 2026, включая Cache) с видео от первого лица каждого игрока,
позицией и прицелом на каждом тике и событиями (в том числе grenade_thrown).

  python tools/cs1k.py extract cache   — броски → docs/data/pro/cache.json (ключи cs1k/<match>)
  python tools/cs1k.py shots cache     — кадры для бросков без кадра → docs/shots/cache/
"""
import io, json, math, os, re, subprocess, sys, tarfile, time
import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "ArnieRamesh/CounterStrike-Dataset"
RES = f"https://huggingface.co/datasets/{REPO}/resolve/main/"
API = f"https://huggingface.co/api/datasets/{REPO}/tree/main/"
TYPES = {"smokegrenade": "smoke", "flashbang": "flash", "hegrenade": "he", "molotov": "molotov", "incgrenade": "molotov"}
DET = {"smokegrenade_detonate": "smoke", "flashbang_detonate": "flash", "hegrenade_detonate": "he", "inferno_startburn": "molotov"}
S = requests.Session(); S.headers["User-Agent"] = "cs2nades"


def get(url, **kw):
    for i in range(8):
        try:
            r = S.get(url, timeout=120, **kw)
            if r.status_code == 429: time.sleep(20 * (i + 1)); continue
            if r.status_code == 404: r.raise_for_status()
            r.raise_for_status(); return r
        except requests.RequestException as e:
            if i == 7 or (getattr(e, "response", None) is not None and e.response.status_code == 404): raise
            time.sleep(10 * (i + 1))


def parquet(path, cache="/tmp/cs1k"):
    os.makedirs(cache, exist_ok=True)
    local = os.path.join(cache, path.replace("/", "_"))
    if not os.path.exists(local):
        with get(RES + path, stream=True) as r, open(local, "wb") as f:
            for ch in r.iter_content(1 << 20): f.write(ch)
    return pd.read_parquet(local)


def teams_of(url):
    m = re.search(r"/matches/\d+/(.+?)-vs-(.+?)-(?:[a-z0-9]+-){0,8}?(?:[a-z0-9]+)$", url or "")
    slug = (url or "").rsplit("/", 1)[-1]
    a, _, rest = slug.partition("-vs-")
    return [a.replace("-", " ")], rest.replace("-", " ")


def weapon_type(name):
    s = str(name).lower().replace("weapon_", "")
    for k, v in TYPES.items():
        if k in s: return v
    return None


def extract(m):
    matches = parquet("metadata/matches.parquet")
    mm = matches[matches["map"] == f"de_{m}"]
    od = os.path.join(ROOT, "docs", "data", "pro"); os.makedirs(od, exist_ok=True)
    path = os.path.join(od, f"{m}.json")
    data = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {"map": m, "matches": {}}
    print(f"{m}: матчей в CS-1K {len(mm)}")
    for r in mm.to_dict("records"):
        key = f"cs1k/{r['match_id']}"
        if key in data["matches"]: continue
        base = f"labels/map=de_{m}/match={r['match_id']}/"
        try:
            ev = parquet(base + "events.parquet"); st = parquet(base + "states.parquet")
        except Exception as e:
            print("  нет данных", key, e); continue
        slug = (r.get("hltv_url") or "").rsplit("/", 1)[-1]
        a, _, rest = slug.partition("-vs-")
        # второе название — до названия турнира не отделить надёжно, берём первые 1–3 слова
        mt = [a.replace("-", " ")] + [" ".join(rest.split("-")[:k]) for k in (1, 2, 3)]
        thr = ev[ev["event"] == "grenade_thrown"].sort_values("tick")
        det = ev[ev["event"].isin(DET)].sort_values("tick")
        stk = st.set_index(["player_id", "tick"]).sort_index()
        smp = st[st["tick"] % 64 == 0].dropna(subset=["pos_x"])
        SP = smp[["pos_x", "pos_y", "pos_z"]].values.astype(float); SN = smp["last_place_name"].astype(str).values
        wid = {}
        out = []
        for e in thr.to_dict("records"):
            pid, tk = e["player_id"], int(e["tick"])
            if pd.isna(pid): continue
            pid = int(pid)
            # тип гранаты: из активного оружия нельзя (только id) — берём по ближайшему взрыву этого игрока
            d = det[(det["tick"] > tk) & (det["tick"] < tk + 64 * 25) & ((det["player_id"] == pid) | (det["attacker_id"] == pid))]
            if not len(d): continue
            d0 = d.iloc[0]; ty = DET[d0["event"]]
            lx, ly, lz = d0["event_x"], d0["event_y"], d0["event_z"]
            if pd.isna(lx): lx, ly, lz = d0["player_x"], d0["player_y"], d0["player_z"]
            if pd.isna(lx): continue
            try:
                s1 = stk.loc[(pid, tk - 1)]; s9 = stk.loc[(pid, tk - 9)]
            except KeyError:
                continue
            if isinstance(s1, pd.DataFrame): s1 = s1.iloc[0]
            if isinstance(s9, pd.DataFrame): s9 = s9.iloc[0]
            nz = lambda v, d=0: d if v is None or pd.isna(v) else v
            if any(pd.isna(s1[c]) for c in ("pos_x", "pos_y", "pos_z", "pitch", "yaw")): continue
            x, y, z = float(s1["pos_x"]), float(s1["pos_y"]), float(s1["pos_z"])
            jump = not bool(nz(s1["grounded"], True))
            speed = math.hypot(float(nz(s1["vel_x"])), float(nz(s1["vel_y"])))
            lp = ""
            if len(SP):
                dd = np.sum((SP - np.array([lx, ly, lz], float)) ** 2 * np.array([1, 1, 4]), axis=1); j = int(np.argmin(dd))
                if dd[j] < 400 ** 2: lp = SN[j]
            team = int(nz(s1["team_num"]))
            out.append({"t": ty, "s": "T" if team == 2 else "CT" if team == 3 else "", "pl": f"игрок {pid + 1}", "tm": "", "mt": mt,
                        "p": [round(x, 1), round(y, 1), round(z, 1)], "a": [round(float(s1["pitch"]), 2), round(float(s1["yaw"]), 2)],
                        "j": int(jump), "v": int(speed), "l": [round(float(lx)), round(float(ly)), round(float(lz))],
                        "fp": str(nz(s1["last_place_name"], "")), "lp": lp, "tk": tk, "pid": pid, "rd": int(e["round_idx"])})
        data["matches"][key] = {"y": "2026", "id": 0, "n": slug, "e": "CS-1K", "throws": out}
        print(f"  {slug[:60]}: {len(out)} бросков")
        json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{m}: готово, матчей {len(data['matches'])}")


def shots(m, mx=400):
    lin = json.load(open(os.path.join(ROOT, "docs", "data", "lineups.json"), encoding="utf-8"))
    M = next((x for x in lin["maps"] if x["k"] == m), None)
    if not M: return
    ex = json.load(open(os.path.join(ROOT, "docs", "data", "pro_ex.json"), encoding="utf-8")).get(m, {})
    pro = json.load(open(os.path.join(ROOT, "docs", "data", "pro", f"{m}.json"), encoding="utf-8"))
    throws = {(k, t["tk"]): t for k, mt in pro["matches"].items() for t in mt["throws"] if "tk" in t}
    clips = parquet("metadata/clips.parquet")
    clips = clips[clips["map"] == f"de_{m}"]
    print("  пример clip_path:", clips["clip_path"].iloc[0] if len(clips) else "-")
    # что нужно вырезать: бросок без кадра → (матч, раунд, игрок, тик)
    want = {}
    for l in M["lineups"]:
        if l.get("img") or l["id"] not in ex: continue
        for e in ex[l["id"]]["ex"]:
            key, tick = e[0], e[1]
            if not key.startswith("cs1k/"): continue
            t = throws.get((key, tick))
            if not t: continue
            mid = key.split("/")[1]
            c = clips[(clips["match_id"] == mid) & (clips["round_idx"] == t["rd"]) & (clips["player_id"] == t["pid"])]
            if not len(c): continue
            c = c.iloc[0]
            want[l["id"]] = (c["clip_path"], c["sample_key"], int(c["frame0_tick"]), int(c["frame_tick_stride"]), float(c["fps"]), tick, key)
            break
        if len(want) >= mx: break
    print(f"{m}: кадров вырезать {len(want)}")
    # клипы лежат в архивах shards/map=…/match=…/00000N.tar в произвольном порядке — листаем архивы матча, пока не найдём все нужные
    by_match = {}
    for lid, w in want.items():
        by_match.setdefault(w[6].split("/")[1], {})[w[1]] = (lid, w)
    od = os.path.join(ROOT, "docs", "shots", m); os.makedirs(od, exist_ok=True)
    mp = os.path.join(ROOT, "docs", "data", "shots_meta", f"{m}.json"); os.makedirs(os.path.dirname(mp), exist_ok=True)
    meta = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
    done = 0
    for mid, need in by_match.items():
        try:
            tars = sorted(x["path"] for x in get(API + f"shards/map=de_{m}/match={mid}?limit=100").json()
                          if x["path"].endswith(".tar") and not x["path"].endswith(".masks.tar"))
        except Exception as e:
            print("  нет архивов", mid, e); continue
        print(f"  матч {mid}: нужно клипов {len(need)}, архивов {len(tars)}")
        for tar in tars:
            if not need: break
            try:
                with get(RES + tar, stream=True) as r:
                    tf = tarfile.open(fileobj=r.raw, mode="r|")
                    for mem in tf:
                        k = os.path.basename(mem.name); sk = k.split(".")[0]
                        if sk in need and k.endswith(".rgb.mp4"):
                            lid, w = need.pop(sk)
                            open("/tmp/clip.mp4", "wb").write(tf.extractfile(mem).read())
                            t = max((w[5] - 2 - w[2]) / w[3] / w[4], 0)
                            out = os.path.join(od, lid + ".jpg")
                            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", "/tmp/clip.mp4",
                                            "-frames:v", "1", "-q:v", "3", out], timeout=120)
                            if os.path.exists(out) and os.path.getsize(out) > 5000:
                                meta[lid] = {"pl": "", "tm": "", "m": pro["matches"][w[6]]["n"][:60]}
                                done += 1
                                json.dump(meta, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
                        if not need: break
            except Exception as e:
                print("   ошибка", tar, type(e).__name__, str(e)[:200])
    print(f"{m}: новых кадров {done}")


if __name__ == "__main__":
    cmd, m = sys.argv[1], sys.argv[2]
    extract(m) if cmd == "extract" else shots(m, int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 400)
