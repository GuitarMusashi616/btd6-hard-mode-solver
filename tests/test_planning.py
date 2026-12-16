import unittest
from importlib.util import find_spec
from unittest.mock import patch

from tools.prepare import compile_scenario, worksheet
from tools.reference import COMMIT, VERSION


class PlanningTests(unittest.TestCase):
    @patch("tools.prepare.inspect_positions")
    def test_measurements(self, positions):
        report = {
            "schema": 2,
            "map": {"id": "A"},
            "profile": {"id": "hard", "name": "Standard Hard"},
            "build": "test",
            "sha256": {"a": "fake"},
            "waves": [{"round": 3}],
            "candidates": {"families": ["DartMonkey"], "next_tiers": {"000": ["010"]}},
        }
        data = worksheet(report)
        with self.assertRaises(ValueError):
            compile_scenario(report, data)
        data.update(
            starting_cash=650,
            purchases=[
                {
                    "id": "a",
                    "family": "DartMonkey",
                    "tier": "000",
                    "cost": 215,
                    "site": "1",
                },
                {
                    "id": "b",
                    "family": "DartMonkey",
                    "tier": "010",
                    "parent": "a",
                    "cost": 110,
                    "site": "1",
                },
            ],
        )
        data["rounds"][0].update(income=50, any_of=[["b"]])
        base = {
            "family": "DartMonkey",
            "tier": "000",
            "radius": 6,
            "area_types": [2],
            "cost": 200,
            "upgrades": [["DartMonkey-010", "Quick Shots"]],
        }
        ref = {
            "commit": COMMIT,
            "version": VERSION,
            "upgrades": {"Quick Shots": 100},
            "towers": {"DartMonkey": base, "DartMonkey-010": dict(base, tier="010")},
        }
        with self.assertRaisesRegex(ValueError, "positions"):
            compile_scenario(report, data, ref)
        data["positions"] = {"1": {"x": 0, "z": 1}}
        with self.assertRaisesRegex(ValueError, "reference"):
            compile_scenario(report, data)
        positions.return_value = {"1": {"x": 0, "z": 1, "clearance": 6, "area_type": 2}}
        scenario = compile_scenario(report, data, ref)
        self.assertEqual(scenario["source"]["build"], "test")
        self.assertEqual(scenario["purchases"][1]["footprint"], {"x": 0, "z": 1, "radius": 6})
        for item, field, invalid, message in [
            (data["purchases"][1], "tier", "020", "tier"),
            (data["purchases"][1], "cost", 5, "Hard cost"),
            (data["purchases"][1], "site", "other", "site"),
            (data, "starting_cash", 651, "650"),
            (data["source"], "build", "old", "build"),
            (positions.return_value["1"], "area_type", 1, "terrain"),
            (positions.return_value["1"], "clearance", 5.99, "clearance"),
        ]:
            with (
                self.subTest(field=field),
                patch.dict(item, {field: invalid}),
                self.assertRaisesRegex(ValueError, message),
            ):
                compile_scenario(report, data, ref)

    @unittest.skipUnless(find_spec("ortools"), "requires optional ortools")
    def test_scheduler_respects_cross_site_conflicts(self):
        from tools.farm_schedule import optimize

        problem = {
            "starting_cash": 100,
            "rounds": [{"income": 0}] * 3,
            "purchases": [
                {"id": key, "site": key, "cost": 10, "farm_income": pay, "parent": None}
                for key, pay in [("a", 50), ("b", 70)]
            ],
        }
        self.assertEqual(optimize(problem, [0, 0, 0], [2, 1])["steps"], [2, 0, 0])

    @unittest.skipUnless(find_spec("ortools"), "requires optional ortools")
    def test_farm_schedule_reserves_cash_and_future_sites(self):
        from tools.farm_schedule import optimize

        # A high-return site is needed by a future defense. A second farm
        # can pay back only if bought immediately without blocking round 2.
        problem = {
            "starting_cash": 100,
            "rounds": [{"income": 0}] * 4,
            "purchases": [
                {
                    "site": "east",
                    "cost": 70,
                    "farm_income": 0,
                    "parent": None,
                    "id": "d",
                },
                {
                    "site": "east",
                    "cost": 1,
                    "farm_income": 500,
                    "parent": None,
                    "id": "bad",
                },
                {
                    "site": "north",
                    "cost": 45,
                    "farm_income": 15,
                    "parent": None,
                    "id": "good",
                },
                {
                    "site": "south",
                    "cost": 100,
                    "farm_income": 40,
                    "parent": None,
                    "id": "late",
                },
            ],
        }
        self.assertEqual(
            optimize(problem, [0, 1, 0, 0]),
            {"status": "OPTIMAL", "steps": [4, 1, 0, 0]},
        )

    @unittest.skipUnless(find_spec("ortools"), "requires optional ortools")
    def test_farm_footprints(self):
        from tools.farm_schedule import optimize

        problem = {
            "starting_cash": 100,
            "rounds": [{"income": 0}] * 3,
            "purchases": [
                {
                    "site": str(x),
                    "id": str(x),
                    "cost": 10,
                    "farm_income": pay,
                    "parent": None,
                    "footprint": {"x": x, "z": 0, "radius": 5},
                }
                for x, pay in [(0, 0), (1, 90), (15, 15), (20, 30)]
            ],
        }
        self.assertEqual(optimize(problem, [0, 0, 1])["steps"], [8, 0, 1])
