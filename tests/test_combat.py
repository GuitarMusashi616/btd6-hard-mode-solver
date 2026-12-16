import json
import unittest
from pathlib import Path

from tools.combat_scenario import COMBAT, PLANNER, percent, round_income, simulate
from tools.names import bloon_label


class NameTests(unittest.TestCase):
    def test_common_bloon_names(self):
        for kind, name in [
            ("Red", "Red Bloon"),
            ("Zebra", "Zebra Bloon"),
            ("RainbowRegrowCamo", "Camo Regrow Rainbow Bloon"),
            ("CeramicRegrowFortifiedCamo", "Camo Regrow Fortified Ceramic Bloon"),
            ("LeadFortified", "Fortified Lead Bloon"),
            ("Moab", "MOAB"),
            ("BfbFortified", "Fortified BFB"),
            ("DdtCamo", "DDT"),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(bloon_label(kind), name)

    def test_screen_percentages(self):
        self.assertEqual(percent(0, 0), (50, 50))
        self.assertEqual(percent(-190, 142.5), (0, 0))
        self.assertEqual(percent(190, -142.5), (100, 100))
        self.assertEqual(percent(10.3, -30.4), (53, 61))


@unittest.skipUnless(COMBAT.is_file(), "Run tools/combat_data.py --fetch first")
class CombatDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(COMBAT.read_bytes())

    def test_published_totals(self):
        bloons = self.data["bloons"]
        for kind, rbe, cash in [
            ("Ceramic", 104, 95),
            ("Moab", 616, 381),
            ("Bfb", 3164, 1525),
            ("Zomg", 16656, 6101),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual((bloons[kind]["rbe"], bloons[kind]["total_cash"]), (rbe, cash))

    def test_weak_stun_excludes_moabs(self):
        attack = self.data["towers"]["BombShooter-402"]["attacks"][0]
        shot = attack["weapons"][0]["projectile"]
        slow = shot["on_contact"][0]["projectile"]["slow"]
        self.assertTrue(any(e["tag"] == "Moabs" and e["prevent"] for e in slow["exceptions"]))

    def test_names_match_helper(self):
        for kind in ("RainbowRegrowCamo", "ZebraRegrow", "MoabFortified", "Ceramic"):
            self.assertEqual(self.data["bloons"][kind]["name"], bloon_label(kind))

    def test_hard_rules_and_income(self):
        hard = self.data["modes"]["hard"]
        self.assertEqual((hard["speed"], hard["lives"]), (1.25, 100))
        wave = {"round": 3, "groups": [{"kind": "Red", "count": 25}, {"kind": "Blue", "count": 5}]}
        self.assertEqual(round_income(self.data, wave), 138)
        self.assertEqual(self.data["upgrade_names"]["Metal Freeze"], "Cold Snap")

    def test_coverage_is_audited(self):
        statuses = {t["status"] for t in self.data["towers"].values()}
        self.assertLessEqual(statuses, {"exact", "lower_bound", "unsupported", "economy"})
        for tower in self.data["towers"].values():
            if tower["status"] == "exact":
                self.assertEqual((tower["omitted"], tower["unsafe"]), ([], []))
            if tower["status"] in ("exact", "lower_bound"):
                self.assertEqual(tower["unsafe"], [])


@unittest.skipUnless(
    Path("examples/tutorial.json").is_file() and PLANNER.is_file(), "Build the planner first"
)
class SimulateTests(unittest.TestCase):
    def test_example_rounds(self):
        combat = json.loads(Path("examples/tutorial.json").read_bytes())["combat"]
        empty, guarded = simulate(
            combat,
            [
                {"towers": [], "rounds": [3]},
                {
                    "towers": [
                        {"label": "F", "spec": "EngineerMonkey", "x": 10.3, "z": -30.4},
                        {"label": "I", "spec": "EngineerMonkey", "x": 10.3, "z": 23.6},
                    ],
                    "rounds": [3, 4],
                },
            ],
        )
        self.assertEqual((empty[0]["lives_lost"], empty[0]["leaked"]), (35, 30))
        self.assertTrue(all(o["cleared"] for o in guarded))
        unknown = {"label": "x", "spec": "Nope", "x": 0, "z": 0}
        with self.assertRaisesRegex(ValueError, "no combat model"):
            simulate(combat, [{"towers": [unknown], "rounds": [3]}])


if __name__ == "__main__":
    unittest.main()
