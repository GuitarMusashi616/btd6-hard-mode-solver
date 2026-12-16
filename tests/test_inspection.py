import unittest

from tools.inspect_install import (
    DEFAULT_STEAMAPPS,
    candidates,
    inspect_install,
    schedule,
)


class InspectionTests(unittest.TestCase):
    def test_overlaps_and_source_order(self):
        groups = [
            {"bloon": k, "count": n, "start": t, "duration": d}
            for k, n, t, d in [("A", 3, 2, 0), ("B", 1, 0, 10), ("C", 2, 2, 1)]
        ]
        rows = schedule({"scale": 1, "rounds": [{"bloonGroups": groups}] * 80})
        self.assertEqual([w["round"] for w in rows], list(range(3, 81)))
        self.assertEqual([g["index"] for g in rows[0]["groups"]], [1, 0, 2])
        self.assertEqual(rows[0]["count"], 6)
        self.assertEqual(rows[-1]["groups"][0]["duration"], 10)

    def test_negative_start_is_preserved(self):
        group = {"bloon": "A", "count": 2, "start": -0.15, "duration": 21}
        waves = schedule({"scale": 1, "rounds": [{"bloonGroups": [group]}]}, 1, 1)
        self.assertEqual(waves[0]["groups"][0]["start"], -0.15)

    def test_reject_unusable_data(self):
        with self.assertRaises(ValueError):
            candidates(b"")
        for value in [-1, float("nan"), float("inf")]:
            group = {"bloon": "A", "count": 2, "start": 0, "duration": value}
            with self.assertRaises(ValueError):
                schedule({"scale": 1, "rounds": [{"bloonGroups": [group]}] * 80})

    @unittest.skipUnless(
        (DEFAULT_STEAMAPPS / "appmanifest_960090.acf").is_file(), "Requires local Steam install"
    )
    def test_installed_build(self):
        report = inspect_install(DEFAULT_STEAMAPPS)
        self.assertEqual(len(report["map"]["routes"]), 4)
        self.assertNotIn("PathBoss", [part for route in report["map"]["routes"] for part in route])
        graph = report["candidates"]["next_tiers"]
        self.assertEqual(len(graph), 64)
        self.assertEqual(graph["520"], [])
        self.assertEqual(set(graph["220"]), {"230", "320"})
        self.assertEqual({s for targets in graph.values() for s in targets}, set(graph) - {"000"})
        for state, targets in graph.items():
            for target in targets:
                self.assertEqual(sorted(int(b) - int(a) for a, b in zip(state, target)), [0, 0, 1])
        if report["build"] == "27219645":
            waves = report["waves"]
            self.assertEqual(sum(w["count"] for w in waves), 6160)
            self.assertEqual(sum(len(w["groups"]) for w in waves), 240)
            self.assertEqual(report["first_ddt"], 90)
            self.assertEqual(len(report["candidates"]["families"]), 27)
            self.assertEqual(
                [g["count"] for g in waves[63 - 3]["groups"] if g["kind"] == "Ceramic"],
                [40, 40, 42],
            )
