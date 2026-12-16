"""Read a local Steam install and report static map, schedule and catalog statistics."""

import argparse
import hashlib
import itertools
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

import UnityPy

if __package__:
    from .names import bloon_label
else:
    from names import bloon_label

# These profiles select schedules. They do not apply runtime modifiers.
PROFILES = {
    "easy": ("Standard Easy", 1, 40),
    "medium": ("Standard Medium", 1, 60),
    "hard": ("Standard Hard", 3, 80),
    "impoppable": ("Impoppable", 6, 100),
    "chimps": ("CHIMPS", 6, 100),
    "abr": ("Alternate Bloons Rounds", 3, 80),
    "half-cash": ("Half Cash", 3, 80),
    "deflation": ("Deflation", 31, 60),
}


def profile(mode):
    name, start, end = PROFILES[mode]
    return {
        "id": mode,
        "name": name,
        "start": start,
        "end": end,
        "round_set": "AlternateRoundSet" if mode == "abr" else "DefaultRoundSet",
    }


DEFAULT_STEAMAPPS = Path(
    "D:/SteamLibrary/steamapps" if sys.platform == "win32" else "/mnt/d/SteamLibrary/steamapps"
)


def unique(items, label):
    values = list(items)
    if len(values) != 1:
        raise ValueError(f"Expected one {label}, found {len(values)}")
    return values[0]


def named_asset(bundle, kind, name):
    return unique(
        (o for o in bundle.objects if o.type.name == kind and o.peek_name() == name), name
    )


def schedule(data, first=3, last=80):
    """Keep source ordering for ties, including groups that overlap."""
    if data["scale"] != 1 or not 1 <= first <= last <= len(data["rounds"]):
        raise ValueError("Check round set scale and length")
    waves = []
    for number, raw in enumerate(data["rounds"][first - 1 : last], first):
        groups = []
        for index, group in enumerate(raw["bloonGroups"]):
            name, count = group["bloon"], group["count"]
            start, duration = group["start"], group["duration"]
            if not (
                name
                and isinstance(count, int)
                and count > 0
                and math.isfinite(start)
                and math.isfinite(duration)
                and duration >= 0
            ):
                raise ValueError(f"Invalid group {index} in round {number}")
            groups.append(
                {"index": index, "kind": name, "count": count, "start": start, "duration": duration}
            )
        if not groups:
            raise ValueError(f"Empty round {number}")
        groups.sort(key=lambda g: g["start"])
        waves.append({"round": number, "groups": groups, "count": sum(g["count"] for g in groups)})
    return waves


def scene_id(bundle):
    return unique(
        (Path(k).parent.name for k in bundle.container if k.endswith(".unity")), "Unity scene"
    )


def map_summary(bundle):
    names = {o.path_id: o.peek_name() for o in bundle.objects if o.type.name == "GameObject"}
    components = {
        o.path_id: o.read_typetree() for o in bundle.objects if o.type.name == "MonoBehaviour"
    }

    def label(component):
        return names[component["m_GameObject"]["m_PathID"]]

    paths = {i: c for i, c in components.items() if "exitSplitter" in c and "entrySplitter" in c}
    roots = [
        c["forwardSplitter"]["m_PathID"] for c in components.values() if "forwardSplitter" in c
    ]
    notes = set()

    def branches(split):
        splitter = components.get(split, {})
        refs = splitter.get("paths", [])
        tags = splitter.get("tagOnlyPath") or [""] * len(refs)
        if "tagOnlyPath" not in splitter and len(refs) > 1:
            notes.add("conditional or rotating path selection")
        if len(tags) != len(refs) or not refs:
            notes.add("unresolved splitter")
            return []
        return [p["m_PathID"] for p, tag in zip(refs, tags) if tag != "Boss"]

    def follow(i, seen=()):
        if i in seen or i not in paths:
            notes.add("cyclic or unresolved path")
            return []
        path = paths[i]
        if not path["isActive"]:
            notes.add("inactive path")
            return []
        edge = path["exitSplitter"]["m_PathID"]
        if not edge:
            return [(i,)]
        return [(i, *tail) for j in branches(edge) for tail in follow(j, (*seen, i))]

    if len(roots) > 1:
        notes.add("multiple route controllers")
    starts = (
        [i for root in roots for i in branches(root)]
        if roots
        else [i for i, path in paths.items() if not path["entrySplitter"]["m_PathID"]]
    )
    routes = [
        [label(paths[i]) for i in route]
        for route in dict.fromkeys(route for start in starts for route in follow(start))
    ]
    if not routes:
        notes.add("no static forward route")
    areas = [c for c in components.values() if "polygons" in c and not c["isDisabled"]]
    return {
        "id": scene_id(bundle),
        "routes": routes,
        "routing_notes": sorted(notes),
        "areas": len(areas),
        "blockers": sorted(label(c) for c in areas if c["isBlocker"]),
        "removal_costs": {
            label(c): c["removealCost"]
            for c in components.values()
            if "removealCost" in c and c["isActive"]
        },
    }


def catalog_records(blob, first, required):
    """Locate a counted list of model identifiers, checking every record boundary."""
    marker = bytes([len(first)]) + first
    for match in re.finditer(marker, blob):
        i = match.start()
        if i < 14:
            continue
        count = int.from_bytes(blob[i - 14 : i - 10], "little")
        if not 1 <= count <= 100_000:
            continue
        tag = blob[i - 10 : i - 5]
        ids = []
        for _ in range(count):
            if i >= len(blob) or blob[i - 10 : i - 5] != tag or blob[i] >= 128:
                break
            length = blob[i]
            value = blob[i + 1 : i + 1 + length]
            if len(value) != length or not value.isascii():
                break
            ids.append(value.decode())
            i += 11 + length
        else:
            if required.issubset(ids):
                return ids
    raise ValueError(f"Cannot validate the {first.decode()} identifier table")


def catalog_ids(blob, first, required):
    return sorted(set(catalog_records(blob, first, required)) - {""})


def candidates(blob):
    """Only accept families whose upgrade states are present in the model ID table."""
    towers = catalog_ids(blob, b"DartMonkey", {"DartMonkey-100", "BananaFarm"})
    bloons = catalog_ids(blob, b"Bad", {"Red", "Blue", "Moab", "DdtCamo", "Zomg"})
    found = defaultdict(set)
    for name in towers:
        if m := re.fullmatch(r"([A-Za-z][A-Za-z0-9]+)-([0-5]{3})", name):
            found[m[1]].add(m[2])
    tiers = {
        "".join(map(str, t))
        for t in itertools.product(range(6), repeat=3)
        if min(t) == 0 and sorted(t)[1] <= 2
    }
    families = sorted(k for k, v in found.items() if v == tiers - {"000"} and k in towers)
    if not {"DartMonkey", "BananaFarm"} <= set(families):
        raise ValueError("Model identifier format changed")
    edges = {}
    for state in sorted(tiers):
        edges[state] = [other for other in sorted(tiers) if int(other) - int(state) in (1, 10, 100)]
    return {
        "families": families,
        "next_tiers": edges,
        "tower_ids": towers,
        "bloon_ids": bloons,
        "other_id_counts": {k: len(v) for k, v in found.items() if k not in families},
    }


def installation(steamapps):
    manifest = (steamapps / "appmanifest_960090.acf").read_text(encoding="utf-8")
    fields = dict(re.findall(r'"(\w+)"\s+"([^"]*)"', manifest))
    if fields["appid"] != "960090":
        raise ValueError("Wrong Steam app")
    full = (
        steamapps
        / "common"
        / fields["installdir"]
        / "BloonsTD6_Data"
        / "StreamingAssets"
        / "aa"
        / "StandaloneWindows64"
        / "Full"
    )
    return fields["buildid"], full


def version_hint(full):
    # Keep the Steam build and asset hashes authoritative if Unity metadata changes.
    managers = UnityPy.load(str(full.parents[3] / "globalgamemanagers"))
    settings = unique(
        (o for o in managers.objects if o.type.name == "PlayerSettings"), "PlayerSettings"
    )
    matches = {
        m[2].decode()
        for m in re.finditer(
            rb"([\x03-\x0a])\0\0\0(\d{2,}\.\d+(?:\.\d+)?)", settings.get_raw_data()
        )
        if m[1][0] == len(m[2])
    }
    return next(iter(matches)) if len(matches) == 1 else None


def scenes(full):
    return {
        p.name[4:].split("_scenes_all_")[0]: p
        for p in sorted(full.glob("map_*_scenes_all_*.bundle"))
        if not p.name.startswith("map_baseeditormap_")
    }


def map_key(name):
    key = re.sub("[^a-z0-9]", "", name.lower())
    return {"monkeymeadow": "tutorial", "ouch": "-ouch", "springspringmap": "springspring"}.get(
        key, key
    )


def inspect_install(steamapps, map_name="DarkCastle", mode="hard"):
    build, full = installation(steamapps)
    config = profile(mode)
    key = map_key(map_name)
    if key not in scenes(full):
        raise ValueError(f"Unknown map {map_name!r}. See --list-maps")
    hashes = {}

    def load(prefix):
        path = unique(full.glob(prefix + "_*.bundle"), prefix)
        with path.open("rb") as file:
            hashes[path.name] = hashlib.file_digest(file, "sha256").hexdigest()
        return UnityPy.load(str(path))

    data = named_asset(load("game_data_assets_all"), "MonoBehaviour", config["round_set"])
    rounds = data.read_typetree()
    waves = schedule(rounds, config["start"], config["end"])
    first_ddt = next(
        (
            n
            for n, r in enumerate(rounds["rounds"], 1)
            if any(g["bloon"].startswith("Ddt") for g in r["bloonGroups"])
        ),
        None,
    )
    scene = map_summary(load(f"map_{key}_scenes_all"))
    model = named_asset(load("game_model_assets_all"), "TextAsset", "sim_model")
    catalog = candidates(model.get_raw_data())
    unknown = {g["kind"] for w in waves for g in w["groups"]} - set(catalog["bloon_ids"])
    if unknown:
        raise ValueError(f"Scheduled bloons absent from the installed catalog: {sorted(unknown)}")
    return {
        "schema": 2,
        "build": build,
        "version": version_hint(full),
        "profile": config,
        "sha256": hashes,
        "map": scene,
        "waves": waves,
        "first_ddt": first_ddt,
        "candidates": catalog,
    }


def scan_map(path):
    return map_summary(UnityPy.load(str(path)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steamapps", type=Path, default=DEFAULT_STEAMAPPS)
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--map", default="DarkCastle")
    parser.add_argument("--mode", choices=PROFILES, default="hard")
    parser.add_argument("--list-maps", action="store_true")
    parser.add_argument(
        "--scan-maps", action="store_true", help="audit every installed non-editor scene"
    )
    args = parser.parse_args()
    try:
        if args.scan_maps:
            from concurrent.futures import ProcessPoolExecutor

            build, full = installation(args.steamapps)
            with ProcessPoolExecutor(4) as pool:
                maps = list(pool.map(scan_map, scenes(full).values()))
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "maps.json").write_text(
                json.dumps({"build": build, "scenes": maps}, indent=2) + "\n", encoding="utf-8"
            )
            print(f"{len(maps)} scenes, {sum(bool(m['routes']) for m in maps)} with static routes")
            return
        if args.list_maps:
            print(*scenes(installation(args.steamapps)[1]), sep="\n")
            return
        report = inspect_install(args.steamapps, args.map, args.mode)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(f"Cannot inspect this installation. {exc}")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "inspection.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    template = Path(__file__).with_name("waves.html").read_text(encoding="utf-8")
    chart_data = {k: report[k] for k in ("build", "waves")}
    chart_data.update(map=report["map"]["id"], mode=report["profile"]["name"])
    chart_data["names"] = {
        g["kind"]: bloon_label(g["kind"]) for w in report["waves"] for g in w["groups"]
    }
    payload = json.dumps(chart_data).replace("<", r"\u003c")
    (args.out / "waves.html").write_text(template.replace("/*DATA*/", payload), encoding="utf-8")
    waves = report["waves"]
    print(
        f"Build {report['build']} | {len(waves)} rounds | "
        f"{sum(len(w['groups']) for w in waves)} groups | "
        f"{sum(w['count'] for w in waves)} spawns | "
        f"{len(report['candidates']['families'])} candidate tower families"
    )


if __name__ == "__main__":
    main()
