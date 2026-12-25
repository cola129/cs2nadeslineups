#!/usr/bin/env python3
"""Собирает лайнапы гранат CS2 в docs/data/lineups.json.

Источники:
  official  — аннотации, которые Valve кладёт в игру (SteamDatabase/GameTracking-CS2)
  community — открытый набор ReneRebsdorf/CS2-annotations (MIT)
  pro       — броски из демок про-матчей: открытый набор blanchon/cs2_dataset_demo (CC BY 4.0, демки с HLTV),
              разбирает tools/pro_extract.py, здесь — поиск повторяющихся бросков
Радары и координаты карт — MurkyYT/cs2-map-icons (из файлов игры).
"""
import subprocess
import hashlib, json, math, os, re, sys, urllib.request

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OUT = ARGS[0] if ARGS else "docs"
# Активный пул карт (с июля 2026: Cache вместо Overpass). Чтобы вернуть карту — добавь её сюда.
MAPS = {"mirage": "Mirage", "inferno": "Inferno", "dust2": "Dust II", "nuke": "Nuke", "ancient": "Ancient",
        "anubis": "Anubis", "cache": "Cache"}
OLD_MAPS = {"overpass": "Overpass", "vertigo": "Vertigo", "train": "Train"}  # сейчас не показываются
SRC = {
    "official": "https://raw.githubusercontent.com/SteamDatabase/GameTracking-CS2/master/game/csgo/pak01_dir/annotations/official/de_{m}/de_{m}.txt",
    "community": "https://raw.githubusercontent.com/ReneRebsdorf/CS2-annotations/main/local/de_{m}/de_{m}.txt",
}
RADAR = "https://raw.githubusercontent.com/MurkyYT/cs2-map-icons/main/"


def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cs2nades"}), timeout=60) as r:
            return r.read()
    except Exception as e:
        print("  нет", url.split("/")[-1], e)
        return None


def parse_kv3(text):
    """Достаёт узлы MapAnnotationNodeN как словари (только нужные поля)."""
    nodes = []
    for m in re.finditer(r"MapAnnotationNode\d+\s*=\s*\{", text):
        i = m.end(); depth = 1
        while depth and i < len(text):
            c = text[i]
            if c == "{": depth += 1
            elif c == "}": depth -= 1
            i += 1
        body = text[m.end():i - 1]
        top = re.sub(r"\{[^{}]*\}", "", body)   # поля верхнего уровня без вложенных блоков
        n = {}
        for k, v in re.findall(r'^\s*(\w+)\s*=\s*(.+?)\s*$', top, re.M):
            v = v.strip()
            if v.startswith("["):
                n[k] = [float(x) for x in v.strip("[]").split(",")]
            elif v.startswith('"'):
                n[k] = v.strip('"')
            elif v in ("true", "false"):
                n[k] = v == "true"
            else:
                n[k] = v
        for blk in ("Title", "Desc"):
            mm = re.search(blk + r'\s*=\s*\{[^{}]*?Text\s*=\s*"((?:[^"\\]|\\.)*)"', body)
            n[blk] = mm.group(1).strip() if mm else ""
        nodes.append(n)
    return nodes


def radar_info(txt):
    g = lambda k: float(re.search(r'"%s"\s+"([-\d.]+)"' % k, txt, re.I).group(1))
    info = {"x": g("pos_x"), "y": g("pos_y"), "s": g("scale")}
    for k in ("CTSpawn_x", "CTSpawn_y", "TSpawn_x", "TSpawn_y", "bombA_x", "bombA_y", "bombB_x", "bombB_y"):
        try: info[k] = g(k)
        except Exception: pass
    m = re.search(r'"lower".*?"AltitudeMax"\s+"([-\d.]+)"', txt, re.S | re.I)
    info["lower"] = float(m.group(1)) if m else None
    return info


def to_radar(p, info):
    return [round((p[0] - info["x"]) / info["s"] / 1024, 4), round((info["y"] - p[1]) / info["s"] / 1024, 4)]


def technique(jump, text):
    t = text.lower(); tags = []
    if re.search(r"\bcrouch|\bduck", t): tags.append("Присев")
    if re.search(r"\brun|running|\bw\b|forward", t): tags.append("С разбега (W)")
    if re.search(r"\bwalk|shift", t): tags.append("Шагом")
    m = re.search(r"strafe (left|right)|step (left|right)", t)
    if m: tags.append("Шаг " + ("влево" if "left" in m.group(0) else "вправо"))
    if jump or re.search(r"jump", t): tags.append("Прыжок")
    if re.search(r"left\s*\+\s*right|left and right|both mouse|middle click|lmb\s*\+\s*rmb", t): tags.append("Обе кнопки мыши")
    elif re.search(r"right[\s-]*click|rmb|right mouse", t): tags.append("Правая кнопка (недалеко)")
    else: tags.append("Левая кнопка")
    if not jump and not any(x in tags for x in ("С разбега (W)", "Шагом", "Прыжок")): tags.insert(0, "Стоя")
    return tags


def place_ru(s):
    s = s or ""
    if s.startswith("#"):  # служебный код места, как на Train: #a_cross_main_title → A Cross Main
        s = re.sub(r"_title$", "", s[1:])
        return " ".join(w.upper() if len(w) <= 2 else w.capitalize() for w in s.split("_") if w)
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=of[A-Z])", " ", s or "").strip()


def _norm_team(s):
    s = (s or "").lower()
    if re.search(r"academy|\bnxt\b|junior|\bjr\b|\bfe\b|female|youth|\bex-", s): return ""
    s = re.sub(r"\b(team|esports?|gaming|clan|club)\b", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def tier1_set():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "tier1.txt")
    if not os.path.exists(p): return set()
    return {_norm_team(l) for l in open(p, encoding="utf-8") if l.strip() and not l.startswith("#")} - {""}


T1 = tier1_set()


def tier1_of(teams):
    """Какие из команд — тир-1 (по списку tools/tier1.txt)."""
    out = {}
    for t in teams:
        k = _norm_team(t)
        if k in T1 and (k not in out or len(t) > len(out[k])): out[k] = t
    return sorted(out.values())


def pro_lineups(m, info):
    """Ищет броски, которые про-игроки повторяют из матча в матч: та же точка, тот же угол, то же место падения."""
    path = os.path.join(OUT, "data", "pro", f"{m}.json")
    if not os.path.exists(path): return [], 0
    data = json.load(open(path, encoding="utf-8"))
    th = []
    for key, mt in data.get("matches", {}).items():
        for t in mt.get("throws", []):
            t = dict(t); t["m"] = key; th.append(t)
    nmatch = len(data.get("matches", {}))
    used = [False] * len(th); out = []
    def near(a, b):
        dy = abs((a["a"][1] - b["a"][1] + 180) % 360 - 180)
        return (a["t"] == b["t"] and abs(a["p"][0] - b["p"][0]) < 14 and abs(a["p"][1] - b["p"][1]) < 14
                and abs(a["p"][2] - b["p"][2]) < 24 and abs(a["a"][0] - b["a"][0]) < 1.2 and dy < 1.2
                and math.dist(a["l"][:2], b["l"][:2]) < 160)
    order = sorted(range(len(th)), key=lambda i: (th[i]["t"], th[i]["p"][0]))
    grid = {}
    for i, t in enumerate(th):
        grid.setdefault((t["t"], int(t["p"][0] // 32), int(t["p"][1] // 32)), []).append(i)
    def cand(i):
        t = th[i]; gx, gy = int(t["p"][0] // 32), int(t["p"][1] // 32)
        return [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in grid.get((t["t"], gx + dx, gy + dy), [])]
    for i in order:
        if used[i]: continue
        cl = [j for j in cand(i) if not used[j] and near(th[i], th[j])]
        # центр кластера — бросок, у которого больше всего соседей
        best = max(cl, key=lambda j: sum(near(th[j], th[k]) for k in cl))
        cl = [j for j in cl if near(th[best], th[j])]
        ms = {th[j]["m"] for j in cl}
        if len(cl) < (3 if nmatch >= 10 else 2) or len(ms) < (2 if nmatch >= 2 else 1): continue
        for j in cl: used[j] = True
        c = th[best]; grp = [th[j] for j in cl]
        jump = sum(t["j"] for t in grp) > len(grp) / 2
        v = sorted(t["v"] for t in grp)[len(grp) // 2]
        tech = (["С разбега (W)"] if v > 170 else ["Шагом"] if v > 40 else []) + (["Прыжок"] if jump else [])
        if not tech: tech = ["Стоя"]
        sides = [t["s"] for t in grp if t["s"]]
        side = max(set(sides), key=sides.count) if sides else ""
        teams = [t["tm"] for t in grp if t["tm"]]
        mteams = [x for t in grp for x in t.get("mt", [])]  # CS-1K: команды матча (сторона игрока неизвестна)
        top = sorted(set(teams), key=lambda x: -teams.count(x))[:4]
        lps = [t["lp"] for t in grp if t["lp"]]; fps = [t["fp"] for t in grp if t["fp"]]
        lp = max(set(lps), key=lps.count) if lps else ""; fp = max(set(fps), key=fps.count) if fps else ""
        land = [sum(t["l"][k] for t in grp) / len(grp) for k in range(3)]
        out.append({"src": "pro", "t": c["t"], "n": place_ru(lp) or "Без названия",
                    "stand": f"Позиция: {place_ru(fp)}" if fp else "", "aim": "", "tech": tech,
                    "p": to_radar(c["p"], info), "d": to_radar(land, info),
                    "low": 1 if info["lower"] is not None and land[2] < info["lower"] else 0,
                    "plow": 1 if info["lower"] is not None and c["p"][2] < info["lower"] else 0,
                    "cmd": f"setpos {c['p'][0]:.2f} {c['p'][1]:.2f} {c['p'][2]:.2f};setang {c['a'][0]:.2f} {c['a'][1]:.2f} 0",
                    "side": side, "pro": len(grp), "pm": len(ms), "teams": top, "t1": tier1_of(teams + mteams)[:5],
                    # примеры этого броска в матчах — по ним ищется кадр из видео (tools/pro_shots.py)
                    "ex": [[t["m"], t["tk"], t["pl"], t["tm"]] for t in sorted(grp, key=lambda t: math.dist(t["p"], c["p"]) + abs(t["a"][0] - c["a"][0]) * 20)
                           if "tk" in t][:12]})
    return out, nmatch


TYPE_RU = {"smoke": "smoke", "flash": "flash", "molotov": "molotov", "incendiary": "molotov", "fire": "molotov", "he": "he", "decoy": "decoy"}


def build():
    os.makedirs(os.path.join(OUT, "data"), exist_ok=True)
    os.makedirs(os.path.join(OUT, "radars"), exist_ok=True)
    maps_out = []
    total = 0
    for m, name in MAPS.items():
        info_txt = get(RADAR + f"data/radar_info/de_{m}.txt")
        if not info_txt: continue
        info = radar_info(info_txt.decode("utf-8", "ignore"))
        for lay, fn in (("", f"de_{m}_radar_psd.png"), ("_lower", f"de_{m}_lower_radar_psd.png")):
            if lay and info["lower"] is None: continue
            img = get(RADAR + "images/radars/" + fn)
            if img:
                open(os.path.join(OUT, "radars", f"{m}{lay}.png"), "wb").write(img)
        lineups = []
        for src, url in SRC.items():
            raw = get(url.format(m=m))
            if not raw: continue
            nodes = parse_kv3(raw.decode("utf-8-sig", "ignore"))
            by_master = {}
            for n in nodes:
                if n.get("MasterNodeId"):
                    by_master.setdefault(n["MasterNodeId"], {})[n.get("SubType")] = n
            for n in nodes:
                if n.get("SubType") != "main" or n.get("Type") != "grenade" or not n.get("GrenadeType"):
                    continue
                kids = by_master.get(n.get("Id"), {})
                aim, dest = kids.get("aim_target"), kids.get("destination")
                if not aim or not dest or "Position" not in n:
                    continue
                pos = n["Position"]; ang = aim.get("Angles", n.get("Angles"))
                fix = lambda x: re.sub(r"\s*\\+n\s*", " — ", x or "").replace("\\", "").strip()
                title = fix(n.get("Title") or aim.get("Title")) or "Без названия"
                stand = fix(n.get("Desc")); aimd = fix(aim.get("Desc"))
                if stand.lower().startswith("setpos"): stand = ""
                if aimd.lower().startswith("setpos"): aimd = ""
                lu = {
                    "src": src, "t": TYPE_RU.get(n["GrenadeType"], n["GrenadeType"]), "n": title,
                    "stand": stand, "aim": aimd, "tech": technique(n.get("JumpThrow", False), stand + " " + aimd),
                    "p": to_radar(pos, info), "d": to_radar(dest["Position"], info),
                    "low": 1 if info["lower"] is not None and dest["Position"][2] < info["lower"] else 0,
                    "plow": 1 if info["lower"] is not None and pos[2] < info["lower"] else 0,
                    "cmd": f"setpos {pos[0]:.2f} {pos[1]:.2f} {pos[2]:.2f};setang {ang[0]:.2f} {ang[1]:.2f} 0",
                }
                # сторона по месту броска: ближе к респауну T или CT
                if "TSpawn_x" in info and "CTSpawn_x" in info:
                    px, py = lu["p"]
                    dT = math.hypot(px - info["TSpawn_x"], py - info["TSpawn_y"])
                    dC = math.hypot(px - info["CTSpawn_x"], py - info["CTSpawn_y"])
                    r = dT / (dT + dC + 1e-9)
                    lu["side"] = "T" if r < 0.42 else "CT" if r > 0.58 else ""
                # куда летит: на плент A/B или в другое место
                site = ""
                for s in ("A", "B"):
                    if f"bomb{s}_x" in info and math.hypot(lu["d"][0] - info[f"bomb{s}_x"], lu["d"][1] - info[f"bomb{s}_y"]) < 0.11:
                        site = s
                lu["site"] = site
                # отбрасываем дубликаты (тот же бросок в обоих наборах — оставляем официальный)
                dup = any(x["t"] == lu["t"] and math.dist(x["p"], lu["p"]) < 0.012 and math.dist(x["d"], lu["d"]) < 0.03 for x in lineups)
                if not dup:
                    lineups.append(lu)
        # броски из про-матчей: если такой уже есть в наборе — помечаем, иначе добавляем новый
        pro, nmatch = pro_lineups(m, info)
        for lu in pro:
            site = ""
            for s_ in ("A", "B"):
                if f"bomb{s_}_x" in info and math.hypot(lu["d"][0] - info[f"bomb{s_}_x"], lu["d"][1] - info[f"bomb{s_}_y"]) < 0.11:
                    site = s_
            lu["site"] = site
            same = next((x for x in lineups if x["src"] != "pro" and x["t"] == lu["t"] and math.dist(x["p"], lu["p"]) < 0.012 and math.dist(x["d"], lu["d"]) < 0.04), None)
            if same:
                if lu["pro"] > same.get("pro", 0): same.update(pro=lu["pro"], pm=lu["pm"], teams=lu["teams"], ex=lu["ex"], pcmd=lu["cmd"])
                if lu.get("t1"): same["t1"] = tier1_of(same.get("t1", []) + lu["t1"])[:5]
            elif lu["pm"] >= (max(4, round(nmatch / 25)) if nmatch >= 20 else 2 if nmatch >= 2 else 1):  # при 200 матчах — минимум в 8  # новый бросок — минимум в 4 разных матчах (в 2, если матчей мало)
                lineups.append(lu)
        if pro: print(f"  про-матчи: {nmatch} матчей, повторяющихся бросков {len(pro)}")
        # броски Valve/сообщества, которые про кинули хотя бы раз точно так же — для кадра из видео
        ppath = os.path.join(OUT, "data", "pro", f"{m}.json")
        if os.path.exists(ppath):
            raw = [(k, t) for k, mt in json.load(open(ppath, encoding="utf-8")).get("matches", {}).items() for t in mt.get("throws", []) if "tk" in t]
            single = 0
            for lu in lineups:
                if lu["src"] == "pro" or lu.get("ex"): continue
                v = list(map(float, re.findall(r"-?\d+(?:\.\d+)?", lu["cmd"]))); pos, ang = v[:3], v[3:5]
                hits = [(k, t) for k, t in raw if t["t"] == lu["t"] and math.dist(t["p"][:2], pos[:2]) < 12
                        and abs(t["a"][0] - ang[0]) < 1.5 and abs((t["a"][1] - ang[1] + 180) % 360 - 180) < 1.5]
                if hits:
                    lu["ex"] = [[k, t["tk"], t["pl"], t["tm"]] for k, t in hits[:12]]
                    k0, t0 = hits[0]
                    lu["pcmd"] = f"setpos {t0['p'][0]:.2f} {t0['p'][1]:.2f} {t0['p'][2]:.2f};setang {t0['a'][0]:.2f} {t0['a'][1]:.2f} 0"
                    if not lu.get("pro"):
                        lu.update(pro=len(hits), pm=len({k for k, _ in hits}), teams=sorted({t["tm"] for _, t in hits if t["tm"]})[:4])
                    t1 = tier1_of([t["tm"] for _, t in hits] + [x for _, t in hits for x in t.get("mt", [])])
                    if t1: lu["t1"] = tier1_of(lu.get("t1", []) + t1)[:5]
                    single += 1
            if single: print(f"  бросков Valve/сообщества, найденных в матчах: {single}")
        # группируем по месту падения: одна цель — несколько мест броска
        groups = []
        for lu in lineups:
            g = next((g for g in groups if g["t"] == lu["t"] and math.dist(g["d"], lu["d"]) < 0.035), None)
            if g:
                g["items"].append(lu)
                k = len(g["items"]); g["d"] = [round((g["d"][0] * (k - 1) + lu["d"][0]) / k, 4), round((g["d"][1] * (k - 1) + lu["d"][1]) / k, 4)]
            else:
                groups.append({"t": lu["t"], "d": list(lu["d"]), "items": [lu]})
        for g in groups:
            names = ([x["n"] for x in g["items"] if x["src"] == "official"] or [x["n"] for x in g["items"] if x["src"] != "pro"]
                     or [x["n"] for x in g["items"]])
            g["n"] = clean_name(min(names, key=len))
        # одинаковые названия рядом — одна точка
        merged = []
        for g in groups:
            o = next((o for o in merged if o["t"] == g["t"] and o["n"].lower() == g["n"].lower() and math.dist(o["d"], g["d"]) < 0.07), None)
            if o: o["items"] += g["items"]
            else: merged.append(g)
        groups = merged
        seen = {}
        for g in groups:
            key = (g["t"], g["n"].lower())
            if key in seen:
                site = g["items"][0].get("site")
                g["n"] += f" · плент {site}" if site and seen[key] != site else f" · {sum(1 for k in seen if k[0]==key)+2}"
            else:
                seen[key] = g["items"][0].get("site")
        for i, g in enumerate(groups):
            for lu in g["items"]: lu["g"] = i
        total += len(lineups)
        maps_out.append({"k": m, "n": name, "lower": info["lower"] is not None, "lowerZ": info["lower"],
                         "spawn": {"T": [info.get("TSpawn_x"), info.get("TSpawn_y")], "CT": [info.get("CTSpawn_x"), info.get("CTSpawn_y")]},
                         "sites": {s: [info.get(f"bomb{s}_x"), info.get(f"bomb{s}_y")] for s in "AB" if f"bomb{s}_x" in info},
                         "groups": [{"t": g["t"], "d": g["d"], "n": g["n"], "low": g["items"][0]["low"], **({"t1": 1} if any(x.get("t1") for x in g["items"]) else {})} for g in groups], "lineups": lineups,
                         "pm": nmatch})
        print(f"{name}: {len(lineups)} бросков, {len(groups)} точек падения")
    keep_shots(maps_out)
    json.dump({"maps": maps_out}, open(os.path.join(OUT, "data", "lineups.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    print("всего бросков:", total)
    finalize()


def _cmdv(cmd):
    v = list(map(float, re.findall(r"-?\d+(?:\.\d+)?", cmd))); return v[:3], v[3:5]


ARCHIVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots_archive")


def _move_shots(src, dst, pick):
    n = 0
    for m in sorted(os.listdir(src)) if os.path.isdir(src) else []:
        d = os.path.join(src, m)
        if not os.path.isdir(d): continue
        for f in os.listdir(d):
            if not f.endswith(".jpg") or not pick(m, f[:-4]): continue
            os.makedirs(os.path.join(dst, m), exist_ok=True)
            if os.path.exists(os.path.join(dst, m, f)) and dst != ARCHIVE: os.remove(os.path.join(d, f)); continue
            os.replace(os.path.join(d, f), os.path.join(dst, m, f)); n += 1
    return n


def restore_shots():
    """Кадры, которых нет на сайте, лежат в shots_archive/. На время сборки возвращаем их, чтобы они могли пригодиться."""
    _move_shots(ARCHIVE, os.path.join(OUT, "shots"), lambda m, i: True)


def archive_shots(data):
    """Кадры, которые сайт сейчас не показывает, убираем из docs/: у GitHub Pages лимит 1 ГБ."""
    used = {(M["k"], l["id"]) for M in data["maps"] for l in M["lineups"] if l.get("img")}
    n = _move_shots(os.path.join(OUT, "shots"), ARCHIVE, lambda m, i: (m, i) not in used)
    root = os.path.dirname(ARCHIVE)
    if os.path.isdir(os.path.join(root, ".git")):  # чтобы архив попал в коммит вместе с docs/, где бы сборка ни шла
        subprocess.run(["git", "-C", root, "add", "-A", "shots_archive"], check=False)
    print("кадров в архиве:", n)


def keep_shots(maps_out):
    """Кадры привязаны к id броска (хэш команды). Если с новыми данными точка броска чуть сдвинулась,
    переносим кадр со старого id на новый — чтобы картинки не терялись."""
    restore_shots()
    base = os.path.join(OUT, "shots")
    moved = 0
    for M in maps_out:
        m = M["k"]; d = os.path.join(base, m)
        if not os.path.isdir(d): continue
        have = {f[:-4] for f in os.listdir(d) if f.endswith(".jpg")}
        idx_path = os.path.join(OUT, "data", "shots_index", f"{m}.json")
        idx = json.load(open(idx_path, encoding="utf-8")) if os.path.exists(idx_path) else {}
        meta_path = os.path.join(OUT, "data", "shots_meta", f"{m}.json")
        meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
        # старые кадры, чьих id больше нет среди бросков
        new_ids = {lineup_id(m, l["cmd"]) for l in M["lineups"]}
        orphans = [(i, idx[i]) for i in have if i not in new_ids and i in idx]
        for l in M["lineups"]:
            nid = lineup_id(m, l["cmd"])
            if nid in have or not orphans: continue
            p, a = _cmdv(l["cmd"])
            best = None
            for k, (oid, (t, cmd)) in enumerate(orphans):
                if t != l["t"]: continue
                op, oa = _cmdv(cmd)
                dist = math.dist(p[:2], op[:2]); da = abs(a[0] - oa[0]) + abs((a[1] - oa[1] + 180) % 360 - 180)
                if dist < 12 and da < 1.5 and (best is None or dist + da * 10 < best[0]): best = (dist + da * 10, k)
            if best:
                oid = orphans.pop(best[1])[0]
                os.replace(os.path.join(d, oid + ".jpg"), os.path.join(d, nid + ".jpg"))
                if oid in meta: meta[nid] = meta.pop(oid)
                have.discard(oid); have.add(nid); moved += 1
        # запоминаем, какой бросок у каждого кадра (для следующей сборки)
        idx = {lineup_id(m, l["cmd"]): (l["t"], l["cmd"]) for l in M["lineups"] if lineup_id(m, l["cmd"]) in have}
        idx.update({i: v for i, v in json.load(open(idx_path, encoding="utf-8")).items() if i in have and i not in idx} if os.path.exists(idx_path) else {})
        os.makedirs(os.path.dirname(idx_path), exist_ok=True)
        json.dump(idx, open(idx_path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        if meta: json.dump(meta, open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    if moved: print("перенесено кадров на сдвинувшиеся броски:", moved)


def lineup_id(m, cmd):
    return hashlib.sha1(f"{m}|{cmd}".encode()).hexdigest()[:10]


def finalize():
    """Метки id и скринов + конфиги для съёмки скринов в игре (работает и без сети)."""
    path = os.path.join(OUT, "data", "lineups.json")
    data = json.load(open(path, encoding="utf-8"))
    restore_shots()
    cfg_dir = os.path.join(OUT, "cfg"); os.makedirs(cfg_dir, exist_ok=True)
    have = 0; total = 0
    shots_meta = {}; pro_ex = {}
    smd = os.path.join(OUT, "data", "shots_meta")
    if os.path.isdir(smd):
        for f in os.listdir(smd):
            if f.endswith(".json"): shots_meta[f[:-5]] = json.load(open(os.path.join(smd, f), encoding="utf-8"))
    for M in data["maps"]:
        m = M["k"]
        for lu in M["lineups"]:
            lu["id"] = lineup_id(m, lu["cmd"])
            shot = os.path.join(OUT, "shots", m, lu["id"] + ".jpg")
            if os.path.exists(shot): lu["img"] = 1; have += 1
            else: lu.pop("img", None)
            sm = shots_meta.get(m, {}).get(lu["id"])
            if sm and lu.get("img"): lu["sm"] = sm
            else: lu.pop("sm", None)
            if lu.get("ex"): pro_ex.setdefault(m, {})[lu["id"]] = {"ex": lu["ex"], "pcmd": lu.get("pcmd", lu["cmd"])}
            lu.pop("ex", None); lu.pop("pcmd", None)
            if os.path.exists(os.path.join(OUT, "renders", m, lu["id"] + ".jpg")): lu["rnd"] = 1
            else: lu.pop("rnd", None)
        # броски без картинки в точках, где картинка уже есть, не показываем
        framed0 = {l["g"] for l in M["lineups"] if l.get("img")}
        M["lineups"] = [l for l in M["lineups"] if l.get("img") or l["g"] not in framed0]
        total += len(M["lineups"])
        groups = M["groups"]
        framed = {l["g"] for l in M["lineups"] if l.get("img")}
        need = [l for l in M["lineups"] if not l.get("img") and l["g"] not in framed]
        for suffix, items in (("", M["lineups"]), ("_new", [l for l in M["lineups"] if not l.get("img")]), ("_need", need)):
            write_cfg(os.path.join(cfg_dir, f"cs2nades_{m}{suffix}.cfg"), M, items, groups, suffix)
        # индекс кадров: какой бросок у каждого кадра (чтобы не терять кадры, если точка броска сдвинется)
        ip = os.path.join(OUT, "data", "shots_index", f"{m}.json")
        idx = json.load(open(ip, encoding="utf-8")) if os.path.exists(ip) else {}
        idx.update({l["id"]: (l["t"], l["cmd"]) for l in M["lineups"] if l.get("img")})
        os.makedirs(os.path.dirname(ip), exist_ok=True)
        json.dump(idx, open(ip, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        M["shots"] = sum(1 for l in M["lineups"] if l.get("img") or l.get("rnd"))
        M["need"] = len(need)
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    if pro_ex:  # примеры про-бросков для поиска кадров (пишем, только когда они есть — после полной сборки)
        json.dump(pro_ex, open(os.path.join(OUT, "data", "pro_ex.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    archive_shots(data)
    print(f"скринов: {have} из {total}")


def write_cfg(path, M, items, groups, suffix):
    TY = {"smoke": "Smoke", "flash": "Flash", "molotov": "Molotov", "he": "HE", "decoy": "Decoy"}
    n = len(items); m = M["k"]
    out = [f"// CS2 Nades — съёмка скринов прицела: {M['n']}{' (только точки, где нет ни одной картинки)' if suffix == '_need' else ' (только без скринов)' if suffix else ''}, бросков: {n}",
           f"// Карта: de_{m}. Положи файл в ...\\Counter-Strike Global Offensive\\game\\csgo\\cfg\\ и введи в консоли: exec cs2nades_{m}{suffix}",
           "// P — следующий бросок, O — назад. После каждого P жми F12 (скрин Steam).",
           "// Ошибся и сделал лишний скрин — удали его из папки скринов, порядок важен.",
           "// order: " + ",".join(l["id"] for l in items),
           "sv_cheats 1", "mp_warmup_end", "bot_kick", "mp_roundtime_defuse 60", "mp_freezetime 0",
           "sv_infinite_ammo 1", "cl_drawhud 1", "r_drawviewmodel 0", "sv_grenade_trajectory_prac_pipreview 0",
           "cl_draw_only_deathnotices 1", "give weapon_smokegrenade"]
    for i, l in enumerate(items, 1):
        name = re.sub(r'[";]', "", f"{TY.get(l['t'], l['t'])} {groups[l['g']]['n']} — {l['n']}")[:90]
        nxt = f"cn{i+1}" if i < n else "cn_done"; prv = f"cn{i-1}" if i > 1 else "cn1"
        out.append(f'alias cn{i} "{l["cmd"]}; echo [{i}/{n}] {name}; alias cn_next {nxt}; alias cn_prev {prv}"')
    out += ['alias cn_done "echo Готово — все броски пройдены. Запусти tools/shots.py; alias cn_next cn_done"',
            'alias cn_next cn1', 'alias cn_prev cn1', 'bind p cn_next', 'bind o cn_prev',
            f'echo CS2 Nades: {n} бросков. Жми P, потом F12. O — назад.']
    open(path, "w", encoding="utf-8", newline="\r\n").write("\n".join(out) + "\n")


def clean_name(s):
    if s.strip().startswith("#"): s = place_ru(s.strip())
    s = re.sub(r"^(smoke|molo|molly|molotov|flash|he|nade|incendiary|inc)\s+", "", s.strip(), flags=re.I)
    s = re.sub(r"\s*\((?:from|jump|run|walk)[^)]*\)", "", s, flags=re.I)
    s = re.sub(r"\s+(smoke|flash|molotov|molly|incendiary|he|nade)\b.*$", "", s, flags=re.I)
    s = re.sub(r"\s+from\s+.*$", "", s, flags=re.I)
    s = s.strip(' "-')
    return (s[:1].upper() + s[1:]) if s else "Цель"


if __name__ == "__main__":
    finalize() if "--local" in sys.argv else build()
