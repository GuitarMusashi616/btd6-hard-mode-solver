"""Build numeric planner inputs and schematic maps. No textures or game files are served."""

import json
from combat_data import english_bloon_names
from pathlib import Path
import numpy as np
import UnityPy
from inspect_install import (
    DEFAULT_STEAMAPPS,
    installation,
    scenes,
    map_summary,
    map_key,
)
from placement import scene_geometry, terrain_layers, clearances
from combat_scenario import blockers, map_section, reachable

root = Path("docs")


def save(name, obj):
    (root / name).write_text(json.dumps(obj, separators=(",", ":"), allow_nan=False))


def candidates(g):
    grid = np.mgrid[-175:176:5, -125:126:5].reshape(2, -1).T
    clearance, water = clearances(grid, terrain_layers(g["areas"]), g["lines"])
    if not ((clearance >= 7) & ~water).any():
        grid = np.mgrid[-175:176:3, -125:126:3].reshape(2, -1).T
        clearance, water = clearances(grid, terrain_layers(g["areas"]), g["lines"])
    aquatic = not ((clearance >= 7) & ~water).any()
    grid = grid[(clearance >= 7) & (water == aquatic)]
    score = np.zeros(len(grid))
    for line in g["lines"]:
        samples = np.array(
            [line.interpolate(i).coords[0] for i in range(0, int(line.length), 5)]
        )
        distance = np.linalg.norm(grid[:, None, :] - samples, axis=2)
        score += np.minimum(24, (distance < 42).sum(axis=1)) + 0.01 * (
            distance < 58
        ).sum(axis=1)
    chosen = []
    while len(chosen) < 20 and len(score) and score.max() > 0:
        i = score.argmax()
        p = grid[i]
        chosen.append(dict(x=int(p[0]), z=int(p[1]), water=aquatic))
        d = np.linalg.norm(grid - p, axis=1)
        score *= np.where(d < 19, 0, np.minimum(1, d / 55))
    return {chr(65 + i): p for i, p in enumerate(chosen)}


def expand_sites(g, sites):
    # Preserve old labels so saved replays still work. New sites have room
    # for a village or super monkey, or add water access for submarines.
    layers = terrain_layers(g["areas"])
    grid = np.mgrid[-175:176:3, -125:126:3].reshape(2, -1).T
    clearance, water = clearances(grid, layers, g["lines"])
    for p in sites.values():
        p["clearance"] = float(
            clearances(np.array([[p["x"], p["z"]]]), layers, g["lines"])[0][0]
        )
    for aquatic, limit in [(False, 4), (True, 3)]:
        eligible = grid[(water == aquatic) & (clearance >= (7 if aquatic else 11))]
        score = np.zeros(len(eligible))
        for line in g["lines"]:
            pts = np.array(
                [line.interpolate(i).coords[0] for i in range(0, int(line.length), 8)]
            )
            score += (np.linalg.norm(eligible[:, None, :] - pts, axis=2) < 52).sum(
                axis=1
            )
        for p in sites.values():
            score[np.linalg.norm(eligible - [p["x"], p["z"]], axis=1) < 21] = 0
        for _ in range(limit):
            if not len(score) or not score.max() or len(sites) >= 26:
                break
            k = next(k for k in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if k not in sites)
            point = eligible[score.argmax()]
            sites[k] = dict(
                x=int(point[0]),
                z=int(point[1]),
                water=aquatic,
                clearance=7 if aquatic else 11,
            )
            score[np.linalg.norm(eligible - point, axis=1) < 24] = 0


def maps():
    _, full = installation(DEFAULT_STEAMAPPS)
    assets = UnityPy.load(str(next(full.glob("game_data_assets_all_*.bundle"))))
    items = next(
        o
        for o in assets.objects
        if o.type.name == "MonoBehaviour" and o.peek_name() == "MapDetails"
    ).read_typetree()["Maps"]["items"]
    words = english_bloon_names(DEFAULT_STEAMAPPS)
    catalog = []
    paths = scenes(full)
    for m in items:
        if m["isDebug"] or m["isBrowserOnly"]:
            continue
        mid = m["id"]
        name = words.get(mid, mid)
        key = map_key(mid)
        row = dict(name=name, key=key, group=m["difficulty"])
        catalog.append(row)
        try:
            b = UnityPy.load(paths[key].read_bytes())
            summary = map_summary(b)
            g = scene_geometry(b, summary["routes"])
            sites = candidates(g)
            if mid == "DarkCastle":
                sites = {
                    k: dict(x=v["x"], z=v["z"])
                    for k, v in json.load(open("examples/tutorial.json"))[
                        "sites"
                    ].items()
                    if len(k) == 1 and v["clearance"] >= 7
                }
            if mid == "GlacialTrail":
                # The general envelope misses raised floor platforms.
                floors = [
                    p.representative_point()
                    for n, t, _, p in g["named_areas"]
                    if t == 2 and n.startswith("Floor")
                ]
                sites = {
                    chr(65 + i): dict(x=round(p.x, 2), z=round(p.y, 2))
                    for i, p in enumerate(floors)
                }
                summary["routing_notes"].append(
                    "Platform centers are estimates. Periodic freezing is omitted."
                )
            if mid != "GlacialTrail":
                expand_sites(g, sites)
            if not sites:
                raise ValueError("no screened sites")
            view = map_section(g)
            for a in view["areas"]:
                del a["name"]
            for t in g["tracks"]:
                t["segments"] = []
            save(
                "maps/" + key + ".json",
                dict(
                    sites=sites,
                    map=view,
                    tracks=g["tracks"],
                    blockers=blockers(g),
                    notes=summary["routing_notes"],
                ),
            )
        except Exception as e:
            row["disabled"] = True
            print(mid, e, flush=True)
    save("maps.json", catalog)


def models():
    ref = json.load(open("out/reference-58.1.json"))
    data = json.load(open("out/combat-58.1.json"))
    waves = []
    for i in range(1, 81):
        groups = [
            dict(kind=k, count=n, start=a / 60, duration=(b - a) / 60)
            for k, n, a, b in ref["schedules"]["DefaultRoundSet"][str(i)]
        ]
        waves.append(dict(round=i, groups=groups))
    waves[2:] = json.load(open("out/inspection.json"))["waves"]
    towers = {}
    for k, t in data["towers"].items():
        if t["status"] in ("unsupported", "economy"):
            continue
        r = ref["towers"][k]
        towers[k] = dict(
            t,
            cost=r["cost"],
            links=[
                [to, data["upgrade_names"].get(u, u), ref["upgrades"][u]]
                for to, u in r["upgrades"]
            ],
        )
    for t in towers.values():
        t["links"] = [v for v in t["links"] if v[0] in towers]
    save(
        "models.json",
        dict(
            modes=data["modes"],
            income=data["income"],
            waves=waves,
            bloons=reachable(data["bloons"], waves),
            towers=towers,
        ),
    )


if __name__ == "__main__":
    models()
    maps()
