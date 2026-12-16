"""Independent consistency checks of selected static fields on known Steam builds.

Only mismatch IDs and counts leave this module. The offsets are empirical layout
hypotheses, not a supported game API. Never use them to infer live behavior.
"""

import hashlib
import math
import re
import struct
from collections import Counter
from itertools import pairwise
from pathlib import Path

import UnityPy

if __package__:
    from .inspect_install import catalog_records, installation, named_asset, unique
else:
    from inspect_install import catalog_records, installation, named_asset, unique


KNOWN_MODEL = "75bc3072821f39acf21f2aac80de7b23c23af7f510074cb301c7ca5f99b532fc"


def check_bloons(blob, ref):
    names = catalog_records(blob, b"Bad", {"Red", "Blue", "Moab", "DdtCamo"})
    markers = list(
        re.finditer(rb"([A-Za-z0-9_]+)\x00.([A-Za-z0-9_]+) [a-f0-9]{32}", blob, re.DOTALL)
    )
    ids = set(names)
    markers = [m for m in markers if m[1].decode() in ids]
    if [m[1].decode() for m in markers] != names:
        raise ValueError("Bloon record order differs from ID table")
    ends = [m.start() - 1 for m in markers[1:]]
    count = blob.index(len(names).to_bytes(4, "little"), markers[-1].end())
    ends.append(count - 3)
    flags = {"moab": 85, "boss": 84, "camo": 83, "regrow": 81, "fortified": 80, "slow_immune": 74}
    differences = {}
    for name, marker, end in zip(names, markers, ends, strict=True):
        if end - marker.end() < max(flags.values()):
            raise ValueError(f"Truncated record for {name}")
        values = {k: blob[end - offset] for k, offset in flags.items()}
        if any(v not in (0, 1) for v in values.values()):
            raise ValueError(f"Unrecognized flag layout at {name}")
        values["speed"] = struct.unpack_from("<f", blob, end - 20)[0]
        expected = ref["bloons"].get(name)
        diff = (
            ["missing"]
            if expected is None
            else [k for k, v in values.items() if not math.isclose(v, expected[k], abs_tol=1e-5)]
        )
        if diff:
            differences[name] = diff
    return {"checked": len(names), "fields": ["speed", *flags], "differences": differences}


def check_towers(blob, ref, families, tiers):
    names = catalog_records(blob, b"DartMonkey", {"BananaFarm", "DartMonkey-100"})
    regular = {f if t == "000" else f"{f}-{t}" for f in families for t in tiers}
    # Keep the ordered auxiliary records, including duplicate IDs. Removing
    # them would shift the range and cost comparison for later families.
    markers = [bytes([len(n)]) + n.encode() + b"\0" for n in names[-2:]]
    tail = unique(
        re.finditer(re.escape(markers[0]) + rb".{9}" + re.escape(markers[1]), blob, re.DOTALL),
        "tower index terminator",
    )
    start = tail.end() + 8
    boundaries = re.compile(rb"\x00\x00\x80\x3f\x00\x00\x00.\xff\xff\xff\xff", re.DOTALL)
    offsets = [start] + [m.end() for m in boundaries.finditer(blob, start)]
    last = max(i for i, n in enumerate(names) if n in regular)
    if len(offsets) <= last or any(
        not 100 < b - a < 1500 for a, b in pairwise(offsets[: last + 1])
    ):
        raise ValueError("Unexpected tower record alignment")
    counts = Counter(names)
    differences = {}
    checked = 0
    for name, offset in zip(names, offsets):
        if name not in regular:
            continue
        if counts[name] != 1:
            raise ValueError(f"Ambiguous tower ID {name}")
        checked += 1
        values = dict(zip(("cost", "range"), struct.unpack_from("<ff", blob, offset)))
        expected = ref["towers"].get(name)
        diff = (
            ["missing"]
            if expected is None
            else [k for k, v in values.items() if not math.isclose(v, expected[k], abs_tol=1e-4)]
        )
        if diff:
            differences[name] = diff
    if checked != len(regular):
        raise ValueError("Incomplete tower comparison")
    return {"checked": checked, "fields": ["base cost", "range"], "differences": differences}


def check_install(steamapps: Path, report, ref):
    build, full = installation(steamapps)
    path = unique(full.glob("game_model_assets_all_*.bundle"), "model")
    blob = path.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    if report["build"] != build or report["sha256"].get(path.name) != digest:
        raise ValueError("Reinspect this installation before comparing")
    if digest != KNOWN_MODEL:
        return {"status": "unknown layout", "runtime_verified": False}
    env = UnityPy.load(blob)
    raw = named_asset(env, "TextAsset", "sim_model").get_raw_data()
    catalog = report["candidates"]
    return {
        "status": "empirical field comparison",
        "runtime_verified": False,
        "bloons": check_bloons(raw, ref),
        "towers": check_towers(raw, ref, catalog["families"], catalog["next_tiers"]),
    }
