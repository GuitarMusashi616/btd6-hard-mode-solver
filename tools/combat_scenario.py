"""Build the combat and map sections of a scenario from local data.

The combat section is self-contained: tracks from the installed map, bloon and
tower models from the pinned export, the installed round schedule, and the
difficulty rules. The map section carries simplified polygons for drawing.
"""

import json
import math
import subprocess
import tempfile
from pathlib import Path

import shapely as geo
from shapely.ops import substring

if __package__:
    from .reference import VERSION
else:
    from reference import VERSION

COMBAT = Path(f"out/combat-{VERSION}.json")
PLANNER = Path("target/release/castle-planner")

# Approximate visible play area in scene units. Placement polygons on most maps
# end near x = ±190 and Dark Castle's removable trees reach about ±146 in Z.
# A 4:3 frame of 380 × 285 units matches both within a few percent.
FRAME = {"left": -190.0, "right": 190.0, "top": 142.5, "bottom": -142.5}

DIFFICULTY = {
    "easy": "easy",
    "medium": "medium",
    "hard": "hard",
    "impoppable": "hard",
    "chimps": "hard",
    "abr": "hard",
    "half-cash": "hard",
    "deflation": "medium",
}


def load_combat(path=COMBAT):
    if not Path(path).is_file():
        raise ValueError(f"Missing {path}. Run tools/combat_data.py --fetch first")
    return json.loads(Path(path).read_bytes())


def state_id(family, tier):
    return family if tier == "000" else f"{family}-{tier}"


def waves(report):
    return [
        {
            "round": w["round"],
            "groups": [
                {k: g[k] for k in ("kind", "count", "start", "duration")} for g in w["groups"]
            ],
        }
        for w in report["waves"]
    ]


def round_income(data, wave, mode="hard"):
    """End-of-round bonus plus full-pop cash, rounded down to whole dollars."""
    rules = data["modes"][DIFFICULTY[mode]]
    multiplier = next(
        (m for limit, m in data["income"]["thresholds"] if wave["round"] <= limit),
        data["income"]["final"],
    )
    pops = sum(g["count"] * data["bloons"][g["kind"]]["total_cash"] for g in wave["groups"])
    bonus = rules["bonus"]["base"] + rules["bonus"]["per_round"] * wave["round"]
    return math.floor(pops * multiplier + bonus + 1e-9)


def combat_section(report, data, geometry, states, ladders=(), rounds=None):
    """Self-contained combat input for the planner or the simulate command."""
    rules = data["modes"][DIFFICULTY[report["profile"]["id"]]]
    rows = [w for w in waves(report) if rounds is None or w["round"] in rounds]
    return {
        "mode": {"speed": rules["speed"], "lives": rules["lives"]},
        "income": data["income"],
        "tracks": geometry["tracks"],
        "bloons": reachable(data["bloons"], rows),
        "towers": {s: data["towers"][s] for s in sorted(states)},
        "waves": rows,
        "ladders": list(ladders),
        "blockers": blockers(geometry),
    }


def reachable(bloons, rows):
    """Bloons that can appear: spawned kinds, their children and regrow targets."""
    todo = [g["kind"] for w in rows for g in w["groups"]]
    seen = set()
    while todo:
        kind = todo.pop()
        if kind in seen:
            continue
        seen.add(kind)
        spec = bloons[kind]
        todo.extend(spec["children"])
        if spec.get("regrow") and spec["regrow"].get("to"):
            todo.append(spec["regrow"]["to"])
    return {k: bloons[k] for k in sorted(seen)}


def blockers(geometry):
    """Line-of-sight blocker outlines. Holes are ignored, which can only hide more."""
    out = []
    for _, _, blocks, shape in geometry["named_areas"]:
        if not blocks:
            continue
        for part in getattr(shape, "geoms", [shape]):
            ring = part.exterior.simplify(0.25).coords[:-1]
            if len(ring) >= 3:
                out.append([[round(x, 3), round(z, 3)] for x, z in ring])
    return out


def kind_of(name, area_type, blocker):
    lowered = name.lower()
    if area_type == 0:
        return "track"
    if area_type == 1:
        return "water"
    if "tree" in lowered:
        return "trees"
    if "castle" in lowered or "wall" in lowered:
        return "castle"
    return "blocked" if blocker or area_type == 3 else "land"


def map_section(geometry, frame=FRAME):
    box = geo.box(frame["left"], frame["bottom"], frame["right"], frame["top"])
    shapes = []
    for name, area_type, blocker, shape in geometry["named_areas"]:
        clipped = shape.intersection(box).simplify(0.6)
        polygons = getattr(clipped, "geoms", [clipped])
        for poly in polygons:
            if poly.is_empty or poly.geom_type != "Polygon" or poly.area < 4:
                continue
            shapes.append(
                {
                    "name": name,
                    "kind": kind_of(name, area_type, blocker),
                    "points": [[round(x, 1), round(z, 1)] for x, z in poly.exterior.coords],
                }
            )
    # Paint order: water under the track, trees and castle on top.
    order = {"land": 0, "water": 1, "track": 2, "blocked": 3, "trees": 4, "castle": 5}
    shapes.sort(key=lambda a: order[a["kind"]])
    routes = []
    leak = []
    for track in geometry["tracks"]:
        line = geo.LineString(track["points"])
        ends = {x for span in track["spans"] for x in (span["start"], span["end"])}
        cuts = sorted({0.0, track["leak"]} | {min(x, track["leak"]) for x in ends})
        pieces = []
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 0.5:
                continue
            mid = (a + b) / 2
            hidden = any(
                sp["invulnerable"] and sp["start"] <= mid < sp["end"] for sp in track["spans"]
            )
            part = substring(line, a, b).intersection(box)
            for seg in getattr(part, "geoms", [part]):
                if not seg.is_empty and seg.geom_type == "LineString":
                    coords = seg.simplify(0.3).coords
                    points = [[round(x, 1), round(z, 1)] for x, z in coords]
                    pieces.append({"hidden": hidden, "points": points})
        routes.append(pieces)
        # The leak point is where bloons cost lives.
        p = line.interpolate(track["leak"])
        leak.append([round(p.x, 1), round(p.y, 1)])
    return {"frame": frame, "areas": shapes, "routes": routes, "leak": leak[0]}


def percent(x, z, frame=FRAME):
    """Screen position as percentages from the left and from the top."""
    across = (x - frame["left"]) / (frame["right"] - frame["left"]) * 100
    down = (frame["top"] - z) / (frame["top"] - frame["bottom"]) * 100
    return round(across), round(down)


def simulate(combat, cases, planner=PLANNER):
    """Run batches of fixed tower sets through rounds with the Rust engine.

    Each case is {"towers": [...], "rounds": [...], "stop_on_leak": bool}.
    """
    payload = {"combat": combat, "cases": cases}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(payload, f)
        name = f.name
    try:
        out = subprocess.run([str(planner), "simulate", name], capture_output=True, text=True)
    finally:
        Path(name).unlink()
    if out.returncode:
        raise ValueError(f"Simulation failed: {out.stderr.strip()}")
    return json.loads(out.stdout)
