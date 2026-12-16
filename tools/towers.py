"""Ordinary tower IDs, Steam English names and fixed placement assumptions."""

import json
from pathlib import Path

TOWERS = json.loads(Path(__file__).with_suffix(".json").read_bytes())


def radius_for(family, model):
    # Reserve extra room for the non-circular farm, runway and helipad.
    tower = TOWERS[family]
    if model["radius"] != tower["radius"] or model["area_types"] != tower["area_types"]:
        raise ValueError(f"Unsupported footprint or terrain change for {tower['name']}")
    return tower.get("clearance", tower["radius"])
