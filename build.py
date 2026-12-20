#!/usr/bin/env python3
"""Собирает лайнапы гранат CS2 в docs/data/lineups.json.

Источники:
  official  — аннотации, которые Valve кладёт в игру (SteamDatabase/GameTracking-CS2)
  community — открытый набор ReneRebsdorf/CS2-annotations (MIT)
Радары и координаты карт — MurkyYT/cs2-map-icons (из файлов игры).
"""
import json, math, os, re, sys, urllib.request

OUT = sys.argv[1] if len(sys.argv) > 1 else "docs"
MAPS = {"mirage": "Mirage", "inferno": "Inferno", "dust2": "Dust II", "nuke": "Nuke", "ancient": "Ancient",
        "anubis": "Anubis", "vertigo": "Vertigo", "overpass": "Overpass", "train": "Train", "cache": "Cache"}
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
            names = [x["n"] for x in g["items"] if x["src"] == "official"] or [x["n"] for x in g["items"]]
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
                         "groups": [{"t": g["t"], "d": g["d"], "n": g["n"], "low": g["items"][0]["low"]} for g in groups], "lineups": lineups})
        print(f"{name}: {len(lineups)} бросков, {len(groups)} точек падения")
    json.dump({"maps": maps_out}, open(os.path.join(OUT, "data", "lineups.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    print("всего бросков:", total)


def clean_name(s):
    s = re.sub(r"^(smoke|molo|molly|molotov|flash|he|nade|incendiary|inc)\s+", "", s.strip(), flags=re.I)
    s = re.sub(r"\s*\((?:from|jump|run|walk)[^)]*\)", "", s, flags=re.I)
    s = re.sub(r"\s+(smoke|flash|molotov|molly|incendiary|he|nade)\b.*$", "", s, flags=re.I)
    s = re.sub(r"\s+from\s+.*$", "", s, flags=re.I)
    s = s.strip(' "-')
    return (s[:1].upper() + s[1:]) if s else "Цель"


if __name__ == "__main__":
    build()
