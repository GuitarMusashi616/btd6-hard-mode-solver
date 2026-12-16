"""Rank spatial opportunities using local map geometry and reference ranges.

All geometry stays in memory. Return only a shortlist, in Unity scene X/Z.
This is a static screen, not a prediction of hits or legal in-game placement.
"""

import argparse
import hashlib
import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
import shapely as geo
import UnityPy

if __package__:
    from .inspect_install import DEFAULT_STEAMAPPS, installation, scene_id, unique
    from .reference import COMMIT
    from .towers import radius_for
else:
    from inspect_install import DEFAULT_STEAMAPPS, installation, scene_id, unique
    from reference import COMMIT
    from towers import radius_for


def bezier(points, step=1.0):
    """Sample a straight, quadratic or cubic segment at roughly `step` units."""
    points = np.asarray(points, dtype=float)
    length = float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())
    n = max(2, math.ceil(length / step) + 1)
    t = np.linspace(0, 1, n)[:, None]
    if len(points) == 2:
        return (1 - t) * points[0] + t * points[1]
    if len(points) == 3:
        return (1 - t) ** 2 * points[0] + 2 * (1 - t) * t * points[1] + t**2 * points[2]
    if len(points) == 4:
        return (
            (1 - t) ** 3 * points[0]
            + 3 * (1 - t) ** 2 * t * points[1]
            + 3 * (1 - t) * t**2 * points[2]
            + t**3 * points[3]
        )
    raise ValueError("Unsupported path segment with more than two tangent anchors")


def scene_geometry(bundle, routes):
    """Read placement areas and the bloon routes in Unity scene X/Z.

    Paths are chains of LineNode points joined by straight lines or Bézier curves
    through TangentAnchor control points. A modifier applies between two
    consecutive nodes when both carry it, for example the invulnerable forest.
    """
    names = {o.path_id: o.peek_name() for o in bundle.objects if o.type.name == "GameObject"}
    transforms = {
        o.path_id: o.read_typetree() for o in bundle.objects if o.type.name == "Transform"
    }
    owners = {t["m_GameObject"]["m_PathID"]: i for i, t in transforms.items()}

    def label(i):
        return names[transforms[i]["m_GameObject"]["m_PathID"]]

    @lru_cache(None)
    def world(i):
        if not i:
            return np.identity(4)
        t = transforms[i]
        x, y, z, w = [t["m_LocalRotation"][k] for k in "xyzw"]
        if not math.isclose(x * x + y * y + z * z + w * w, 1, abs_tol=1e-5):
            raise ValueError(f"Invalid rotation at {label(i)}")
        rotation = np.array(
            [
                [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
            ]
        )
        local = np.identity(4)
        local[:3, :3] = rotation * [t["m_LocalScale"][k] for k in "xyz"]
        local[:3, 3] = [t["m_LocalPosition"][k] for k in "xyz"]
        return world(t["m_Father"]["m_PathID"]) @ local

    def descendants(i):
        for child in transforms[i]["m_Children"]:
            j = child["m_PathID"]
            yield j
            yield from descendants(j)

    path_ids = defaultdict(list)
    modifiers = {}
    areas = []
    named = []
    for obj in bundle.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        data = obj.read_typetree()
        owner = data["m_GameObject"]["m_PathID"]
        if "entrySplitter" in data and "exitSplitter" in data:
            i = owners[owner]
            path_ids[label(i)].append(i)
        if "bloonsInvulnerable" in data:
            modifiers[owners[owner]] = {
                "invulnerable": bool(data["bloonsInvulnerable"]),
                "speed": data["bloonSpeedMultiplier"],
            }
        if "polygons" not in data or data["isDisabled"]:
            continue
        i = owners[owner]
        transform = world(i)
        # Approximate ground projection for elevated occluders. This does not
        # resolve the elevation of a tower standing on an overlapping region.
        for polygon in data["polygons"]:
            vertices = []
            for p in polygon["points"]:
                x, y, z, _ = transform @ [p["x"], p["y"], p["z"], 1]
                vertices.append((x, z + y / math.sqrt(3)))
            if len(vertices) >= 3:
                shape = geo.Polygon(vertices).buffer(0)
                areas.append((data["type"], bool(data["isBlocker"]), shape))
                named.append((label(i), data["type"], bool(data["isBlocker"]), shape))
    lines = []
    tracks = []
    for route in routes:
        samples = []
        spans = []
        leak = None
        for segment in route:
            root = unique(path_ids[segment], segment)
            nodes = []
            controls = []
            for i in descendants(root):
                name = label(i)
                if name == "Path":
                    continue
                point = world(i)[[0, 2], 3]
                if name.startswith("TangentAnchor"):
                    controls.append(point)
                    continue
                if nodes:
                    curve = bezier([nodes[-1][1], *controls, point])
                    a, b = modifiers.get(nodes[-1][0]), modifiers.get(i)
                    if samples:
                        start = len(samples) - 1
                        curve = curve[1:]
                    else:
                        start = 0
                    samples.extend(curve)
                    if a and b and (a["invulnerable"] or a["speed"] != 1):
                        spans.append([start, len(samples) - 1, a["invulnerable"], a["speed"]])
                elif samples:
                    # Join consecutive path objects with a short straight link.
                    samples.extend(bezier([samples[-1], point])[1:])
                else:
                    samples.append(point)
                controls = []
                nodes.append((i, point))
                if leak is None and "leak point" in name.lower():
                    leak = len(samples) - 1
        if len(samples) < 2:
            raise ValueError("Insufficient route samples")
        samples = np.asarray(samples)
        distance = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(samples, axis=0), axis=1))])
        end = leak if leak is not None else len(samples) - 1
        lines.append(geo.LineString(samples[: end + 1]))
        tracks.append(
            {
                "segments": route,
                "points": samples.round(3).tolist(),
                "leak": round(float(distance[end]), 3),
                "length": round(float(distance[-1]), 3),
                "spans": [
                    {
                        "start": round(float(distance[a]), 3),
                        "end": round(float(distance[b]), 3),
                        "invulnerable": inv,
                        "speed": speed,
                    }
                    for a, b, inv, speed in spans
                ],
            }
        )
    return {"lines": lines, "areas": areas, "named_areas": named, "tracks": tracks}


def unpack_scene(bundle, routes):
    geometry = scene_geometry(bundle, routes)
    return geometry["lines"], geometry["areas"]


def terrain_layers(areas):
    def terrain(k):
        return geo.union_all([p for t, _, p in areas if t == k])

    track, water, forbidden = terrain(0), terrain(1), terrain(3)
    blockers = geo.union_all([p for _, blocks, p in areas if blocks])
    if track.is_empty or track.area <= 0:
        raise ValueError("No usable track polygon")
    return track, water, forbidden, blockers


def clearances(sites, layers, lines):
    track, water, forbidden, blockers = layers
    points = geo.points(sites)
    # Restrict the static screen to the same bounded region as the site picker.
    # The track envelope is conservative and is not a playable-area polygon.
    bounds = track.envelope
    # Include route segments in case they extend past the track polygons.
    solid = geo.union_all([track, forbidden, blockers, bounds.boundary, *lines])
    clearance = np.where(geo.contains(bounds, points), geo.distance(points, solid), 0)
    in_water = geo.contains(water, points)
    if not water.is_empty:
        clearance = np.minimum(clearance, geo.distance(points, water.boundary))
    # Normalize floating-point noise when a circle is exactly tangent.
    return clearance.round(9), in_water


def check_positions(positions, areas, lines=()):
    coords = [[p["x"], p["z"]] for p in positions.values()]
    if not coords or not all(
        type(v) in (int, float) and math.isfinite(v) for pair in coords for v in pair
    ):
        raise ValueError("Supply finite numeric X/Z positions for all sites")
    clearance, water = clearances(np.array(coords, dtype=float), terrain_layers(areas), lines)
    return {
        key: {
            "x": x,
            "z": z,
            "clearance": float(distance),
            "area_type": 1 if wet else 2,
        }
        for key, (x, z), distance, wet in zip(positions, coords, clearance, water, strict=True)
    }


def grid(lines, areas, step):
    layers = terrain_layers(areas)
    track, _, _, blockers = layers
    if not lines:
        raise ValueError("No usable routes")
    left, low, right, high = track.bounds
    if (right - left + step) * (high - low + step) / step**2 > 12000:
        raise ValueError("Too many sites. Increase the grid step")
    x, z = np.meshgrid(np.arange(left, right, step), np.arange(low, high, step))
    # Check the exact coordinates that will be shown and copied into a plan.
    sites = np.column_stack((x.ravel(), z.ravel())).round(2)
    clearance, in_water = clearances(sites, layers, lines)
    keep = clearance > 0
    sites, clearance, in_water = sites[keep], clearance[keep], in_water[keep]
    if len(sites) == 0:
        raise ValueError("No grid candidates")
    # Estimate exposed length by sampling clipped route segments at midpoints.
    routes = []
    for line in lines:
        clipped = geo.intersection(line, track.envelope)
        n = math.ceil(clipped.length / 3)
        if n == 0:
            raise ValueError("Unusable track centerline")
        samples = np.array(
            [clipped.interpolate((i + 0.5) / n, normalized=True).coords[0] for i in range(n)]
        )
        distance = np.linalg.norm(sites[:, None, :] - samples, axis=2)
        visible = distance.copy()
        if not blockers.is_empty:
            geo.prepare(blockers)
            for start in range(0, len(sites), 100):
                group = sites[start : start + 100]
                origins, ends = np.broadcast_arrays(group[:, None, :], samples[None, :, :])
                rays = geo.linestrings(np.stack((origins, ends), axis=2))
                visible[start : start + 100][geo.intersects(blockers, rays)] = np.inf
        routes.append((distance, visible, clipped.length / n))
    return sites, clearance, in_water, routes


def shortlist(table, radius, area_types, attack_range, ignores_blockers, limit=3):
    sites, clearance, in_water, routes = table
    eligible = (clearance >= radius) & (
        (in_water & (1 in area_types)) | (~in_water & (2 in area_types))
    )
    lengths = np.array(
        [
            ((full if ignores_blockers else visible) <= attack_range).sum(axis=1) * weight
            for full, visible, weight in routes
        ]
    )
    mean = lengths.mean(axis=0)
    least = lengths.min(axis=0)
    order = np.lexsort((-clearance, -mean, -least))
    best = []
    for i in order:
        if not eligible[i] or mean[i] == 0:
            continue
        if any(np.linalg.norm(sites[i] - sites[j]) < 2 * radius for j in best):
            continue
        best.append(i)
        if len(best) == limit:
            break
    return [
        {
            "x": round(float(sites[i, 0]), 2),
            "z": round(float(sites[i, 1]), 2),
            "terrain": "water" if in_water[i] else "land",
            "minimum_length": round(float(least[i]), 2),
            "mean_length": round(float(mean[i]), 2),
        }
        for i in best
    ]


def load_geometry(report, full):
    map_file = unique((n for n in report["sha256"] if n.startswith("map_")), "map bundle")
    source = unique(
        (p for p in full.glob("map_*_scenes_all_*.bundle") if p.name == map_file),
        map_file,
    )
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != report["sha256"][map_file]:
        raise ValueError("Map hash changed")
    bundle = UnityPy.load(raw)
    if scene_id(bundle) != report["map"]["id"]:
        raise ValueError("Wrong map")
    return scene_geometry(bundle, report["map"]["routes"])


def load_scene(report, full):
    map_file = unique((n for n in report["sha256"] if n.startswith("map_")), "map bundle")
    source = unique(
        (p for p in full.glob("map_*_scenes_all_*.bundle") if p.name == map_file),
        map_file,
    )
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != report["sha256"][map_file]:
        raise ValueError("Map hash changed")
    bundle = UnityPy.load(raw)
    if scene_id(bundle) != report["map"]["id"]:
        raise ValueError("Wrong map")
    return unpack_scene(bundle, report["map"]["routes"])


def inspect_positions(report, positions, steamapps):
    build, full = installation(steamapps)
    if build != report["build"]:
        raise ValueError("Steam build changed")
    lines, areas = load_scene(report, full)
    return check_positions(positions, areas, lines)


def screen(report, ref, full, step):
    if ref["commit"] != COMMIT:
        raise ValueError("Unexpected reference revision")
    table = grid(*load_scene(report, full), step)
    cache = {}
    results = {}
    for family in report["candidates"]["families"]:
        for tier in report["candidates"]["next_tiers"]:
            name = family if tier == "000" else f"{family}-{tier}"
            tower = ref["towers"].get(name)
            if tower is None:
                results[name] = {"status": "missing reference"}
                continue
            ranges = sorted({a["range"] for a in tower["attacks"] if a["range"] and a["range"] > 0})
            motion = sorted({m for a in tower["attacks"] for m in a["motion"]})
            row = {"range": tower["range"], "motion": motion, "direct_ranges": ranges}
            try:
                radius = radius_for(family, tower)
            except ValueError as exc:
                results[name] = dict(row, status=str(exc))
                continue
            if tower["global_range"]:
                row.update(status="global range")
            elif not ranges or family == "BananaFarm":
                row.update(status="no direct range screen")
            else:
                keys = []
                for reach in ranges:
                    key = (
                        radius,
                        tuple(tower["area_types"] or []),
                        reach,
                        tower["ignores_blockers"],
                    )
                    if key not in cache:
                        cache[key] = shortlist(table, *key)
                    keys.append({"range": reach, "sites": cache[key]})
                row.update(status="geometric estimate", candidates=keys)
            results[name] = row
    return {
        "map": report["map"]["id"],
        "source": report["sha256"],
        "profile": report["profile"],
        "build": report["build"],
        "reference": ref["version"],
        "runtime_verified": False,
        "notes": report["map"]["routing_notes"],
        "step": step,
        "positions": len(table[0]),
        "range_queries": len(cache),
        "states": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspection", type=Path, default=Path("out/inspection.json"))
    parser.add_argument("--reference", type=Path, default=Path("out/reference-58.1.json"))
    parser.add_argument("--out", type=Path, default=Path("out/sites.json"))
    parser.add_argument("--steamapps", type=Path, default=DEFAULT_STEAMAPPS)
    parser.add_argument("--step", type=int, default=8, choices=range(2, 41), metavar="2..40")
    args = parser.parse_args()
    report = json.loads(args.inspection.read_bytes())
    build, full = installation(args.steamapps)
    if build != report["build"]:
        parser.error("Steam build changed")
    data = args.reference.read_bytes()
    result = screen(report, json.loads(data), full, args.step)
    result["reference_sha256"] = hashlib.sha256(data).hexdigest()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"{result['map']} | {result['positions']} grid centers | {result['range_queries']} distinct range queries"
    )


if __name__ == "__main__":
    main()
