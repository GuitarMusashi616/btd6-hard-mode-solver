"""Join the offline inspection, reference comparison and placement estimates."""

import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from .names import bloon_label
    from .towers import TOWERS
else:
    from names import bloon_label
    from towers import TOWERS


def build(folder, reference):
    ref = reference.read_bytes()
    report = json.loads((folder / "inspection.json").read_bytes())
    audit = json.loads((folder / "comparison.json").read_bytes())
    sites = json.loads((folder / "sites.json").read_bytes())
    if (
        audit["reference_sha256"] != hashlib.sha256(ref).hexdigest()
        or sites["reference_sha256"] != audit["reference_sha256"]
        or audit["sha256"] != report["sha256"]
        or sites["source"] != report["sha256"]
        or any(
            r["build"] != report["build"]
            or r["map"] != report["map"]["id"]
            or r["profile"] != report["profile"]
            for r in (audit, sites)
        )
    ):
        raise ValueError(
            "Mismatched inputs. Refresh the inspection, comparison and site estimates."
        )
    catalog = json.loads(ref)
    catalog.pop("schedules")
    first = {}
    for wave in report["waves"]:
        for group in wave["groups"]:
            first.setdefault(group["kind"], wave["round"])
    payload = json.dumps(
        {
            "ref": catalog,
            "audit": audit,
            "sites": sites,
            "first": first,
            "families": report["candidates"]["families"],
            "names": {key: value["name"] for key, value in TOWERS.items()},
            "bloon_names": {key: bloon_label(key) for key in catalog["bloons"]},
        },
        allow_nan=False,
        separators=(",", ":"),
    ).replace("<", r"\u003c")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    (folder / "catalog.html").write_text(template.replace("/*DATA*/", payload), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=Path("out"))
    parser.add_argument("--reference", type=Path, default=Path("out/reference-58.1.json"))
    args = parser.parse_args()
    build(args.folder, args.reference)
