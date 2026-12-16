import json
import unittest
from importlib.util import find_spec
from pathlib import Path

from tools.inspect_install import DEFAULT_STEAMAPPS, inspect_install, map_key, profile
from tools.prepare import compile_scenario, worksheet
from tools.reference import compare, trajectory
from tools.towers import TOWERS

# Full-pop cash plus the end-of-round bonus (100 + round) on Hard, rounds 3-45.
INCOME_3_TO_45 = 24432


class CatalogTests(unittest.TestCase):
    def test_profiles_and_identity(self):
        self.assertEqual(map_key("Monkey Meadow"), "tutorial")
        self.assertEqual(map_key("#Ouch"), "-ouch")
        self.assertEqual(profile("abr")["round_set"], "AlternateRoundSet")
        report = {
            "schema": 2,
            "build": "A",
            "sha256": {},
            "map": {"id": "Logs"},
            "profile": profile("medium"),
            "waves": [{"round": 1}],
            "candidates": {"families": ["A"], "next_tiers": {"000": []}},
        }
        sheet = worksheet(report)
        sheet.update(
            starting_cash=300,
            positions={"one": {"x": 3, "z": 4}},
            purchases=[{"id": "first", "family": "A", "tier": "000", "cost": 50, "site": "one"}],
        )
        sheet["rounds"][0].update(income=20, any_of=[["first"]])
        for field, value in [("profile", profile("abr")), ("map", {"id": "Other"})]:
            with self.assertRaises(ValueError):
                compile_scenario(dict(report, **{field: value}), sheet)

    def test_distinguish_trajectory_and_unknown(self):
        def model(name, **attrs):
            return {"$type": f"Namespace.{name}Model, Assembly", **attrs}

        curve = model("FollowPath", path=[{"x": x, "y": y} for x, y in [(0, 0), (1, 1), (2, 0)]])
        self.assertEqual(trajectory([curve]), ["curved"])
        self.assertEqual(trajectory([model("TravelStrait")]), ["straight"])
        self.assertEqual(trajectory([model("Unknown")]), ["unclassified"])

    @unittest.skipUnless(find_spec("shapely"), "optional spatial screen")
    def test_occlusion_and_clearance(self):
        from shapely import LineString, box

        from tools.placement import grid, shortlist

        lines = [LineString([(0, 0), (20, 0)])]
        areas = [
            (0, False, box(0, -10, 1, 10)),
            (0, False, box(19, -10, 20, 10)),
            (0, False, box(0, -1, 20, 1)),
            (3, True, box(0, -3, 20, -2)),
        ]
        data = grid(lines, areas, 5)
        sites = shortlist(data, 1, [2], 20, False, limit=100)
        unblocked = shortlist(data, 1, [2], 20, True, limit=100)
        self.assertTrue(sites)
        self.assertTrue(all(s["z"] > 0 for s in sites))
        self.assertTrue(any(s["z"] < 0 for s in unblocked))
        self.assertFalse(shortlist(data, 1, [1], 20, False))

    def test_placement_uses_polygon_edges_water_and_bounds(self):
        from shapely import LineString, box

        from tools.placement import check_positions

        areas = [
            (0, False, box(-50, -50, -45, 50)),
            (0, False, box(-50, -2, 50, 2)),
            (1, False, box(10, 10, 40, 40)),
            (3, False, box(-40, 10, -30, 20)),
            (2, True, box(-40, -30, -30, -10)),
        ]
        coords = [
            (0, 0),
            (0, 7),
            (0, 9),
            (15, 20),
            (25, 25),
            (-35, 15),
            (-35, -20),
            (90, 80),
        ]
        sites = check_positions({i: {"x": x, "z": z} for i, (x, z) in enumerate(coords)}, areas)
        self.assertEqual([s["clearance"] for s in sites.values()], [0, 5, 7, 5, 15, 0, 0, 0])
        self.assertEqual([s["area_type"] for s in sites.values()], [2, 2, 2, 1, 1, 2, 2, 2])
        route = [LineString([(-10, 10), (-10, 20)])]
        on_route = check_positions({"a": {"x": -10, "z": 15}}, areas, route)
        self.assertEqual(on_route["a"]["clearance"], 0)
        for x in (None, True, "1", float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                check_positions({"a": {"x": x, "z": 0}}, areas)

    @unittest.skipUnless(
        Path("out/reference-58.1.json").is_file()
        and Path("out/combat-58.1.json").is_file()
        and (DEFAULT_STEAMAPPS / "appmanifest_960090.acf").is_file(),
        "Optional local install, pinned reference and combat data required",
    )
    def test_dark_castle_sites_names_and_example(self):
        import xml.etree.ElementTree as ET

        import UnityPy

        from tools.combat_scenario import load_combat
        from tools.inspect_install import installation, named_asset
        from tools.placement import load_geometry
        from tools.tutorial import tutorial

        report = inspect_install(DEFAULT_STEAMAPPS)
        if report["build"] != "27219645":
            self.skipTest("different build")
        _, full = installation(DEFAULT_STEAMAPPS)
        local = UnityPy.load(str(next(full.glob("localization_assets_all_*.bundle"))))
        english = named_asset(local, "TextAsset", "English").read().m_Script
        names = {t.get("id"): t.text for t in ET.fromstring(english).find(".//TowerNames")}
        self.assertEqual(
            {key: v["name"] for key, v in TOWERS.items()},
            {key: names[key] for key in report["candidates"]["families"]},
        )
        ref = json.loads(Path("out/reference-58.1.json").read_bytes())
        example = tutorial(report, ref, load_combat(), load_geometry(report, full))
        self.assertEqual(example, json.loads(Path("examples/tutorial.json").read_bytes()))
        self.assertEqual(sum(row["income"] for row in example["rounds"]), INCOME_3_TO_45)
        first = {k: v for k, v in example["purchases"][0].items() if k != "footprint"}
        sheet = worksheet(report)
        sheet.update(
            starting_cash=650,
            purchases=[dict(first, site="bridge")],
            rounds=example["rounds"][:1],
        )
        for x, z, error in [
            (0, 0, "clearance"),
            (9, -26, "clearance"),
            (56, -38, "terrain"),
            (-140, 70, "clearance"),
            (900, 40, "clearance"),
        ]:
            sheet["positions"] = {"bridge": {"x": x, "z": z}}
            with self.subTest(x=x, z=z), self.assertRaisesRegex(ValueError, error):
                compile_scenario(report, sheet, ref)
        sheet["purchases"] = [
            {
                "id": "sub",
                "family": "MonkeySub",
                "site": "bridge",
                "tier": "000",
                "cost": 350,
            }
        ]
        sheet["positions"] = {"bridge": {"x": 56, "z": -38}}
        sheet["rounds"][0]["any_of"] = [["sub"]]
        self.assertEqual(compile_scenario(report, sheet, ref)["sites"]["bridge"]["area_type"], 1)
        sheet["positions"]["bridge"] = {"x": 9, "z": -30}
        with self.assertRaisesRegex(ValueError, "terrain"):
            compile_scenario(report, sheet, ref)

    @unittest.skipUnless(
        Path("out/reference-58.1.json").is_file()
        and (DEFAULT_STEAMAPPS / "appmanifest_960090.acf").is_file(),
        "Optional local install and pinned reference required",
    )
    def test_local_numeric_checks_and_negative_control(self):
        from tools.static_checks import check_install

        report = inspect_install(DEFAULT_STEAMAPPS)
        if report["build"] != "27219645":
            self.skipTest("different build")
        ref = json.loads(Path("out/reference-58.1.json").read_bytes())
        comparison = compare(report, ref)
        self.assertEqual(comparison["mismatched_rounds"], [])
        self.assertEqual(comparison["mismatched_transitions"], [])
        self.assertEqual(comparison["referenced_upgrade_edges"], 2997)
        ref["towers"]["DartMonkey"]["range"] += 1
        ref["bloons"]["Red"]["speed"] += 1
        ref["bloons"]["ZomgFortified"]["fortified"] = False
        ref["schedules"]["DefaultRoundSet"]["3"][0][2] += 1
        self.assertEqual(compare(report, ref)["mismatched_rounds"], [3])
        results = check_install(DEFAULT_STEAMAPPS, report, ref)
        self.assertEqual(results["bloons"]["checked"], 235)
        self.assertEqual(results["towers"]["checked"], 1728)
        self.assertEqual(results["towers"]["differences"], {"DartMonkey": ["range"]})
        self.assertEqual(
            results["bloons"]["differences"],
            {"Red": ["speed"], "ZomgFortified": ["fortified"]},
        )
