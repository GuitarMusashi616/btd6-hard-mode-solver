"""Build a self-contained plan viewer (map, ledger, combat) from a castle-planner report."""

import argparse
import json
from pathlib import Path

if __package__:
    from .towers import TOWERS
else:
    from towers import TOWERS


def render(data):
    if data["schema"] != 3 or data["verified_in_game"] is not False:
        raise ValueError("Regenerate the plan with the current solver (report schema 3)")
    if not data["strategies"]:
        raise ValueError(f"No strategies to display ({data['status']})")
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    names = {p["id"]: TOWERS[p["family"]]["name"] for p in data["scenario"]["purchases"]}
    payload = json.dumps(dict(data, tower_names=names), allow_nan=False).replace("<", r"\u003c")
    return template.replace("/*REPORT*/", payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != ".html":
        parser.error("Use an .html output filename")
    args.output.write_text(
        render(json.loads(args.report.read_text(encoding="utf-8"))), encoding="utf-8"
    )
