"""Optimize fixed-price farm purchases for each proposed defense timeline."""

import json
import math
import sys

from ortools.sat.python import cp_model


def optimize(problem, steps, conflicts=None):
    model = cp_model.CpModel()
    items = problem["purchases"]
    farms = [i for i, p in enumerate(items) if p["farm_income"]]
    ids = {p["id"]: i for i, p in enumerate(items)}
    defenses = [p for i, p in enumerate(items) if any(mask & (1 << i) for mask in steps)]

    def overlap(first, second):
        if conflicts is not None:
            return bool(conflicts[ids[first["id"]]] & (1 << ids[second["id"]]))
        if first["site"] == second["site"]:
            return True
        if "footprint" not in first:
            return False
        a, b = first["footprint"], second["footprint"]
        return math.hypot(a["x"] - b["x"], a["z"] - b["z"]) < a["radius"] + b["radius"]

    blocked = {i for i in farms if any(overlap(items[i], p) for p in defenses)}
    pairs = [
        (i, j)
        for i in farms
        for j in farms
        if i < j and items[i]["site"] != items[j]["site"] and overlap(items[i], items[j])
    ]
    by_site = {}
    for i in farms:
        by_site.setdefault(items[i]["site"], []).append(i)
    cash = problem["starting_cash"]
    previous = {i: 0 for i in farms}
    timeline = []
    for r, (row, defense) in enumerate(zip(problem["rounds"], steps, strict=True)):
        owned = {i: model.new_bool_var(f"farm_{i}_{r}") for i in farms}
        timeline.append(owned)
        for i in farms:
            model.add(owned[i] >= previous[i])
            parent = items[i]["parent"]
            if parent is not None:
                model.add(owned[i] <= owned[ids[parent]])
        for i in blocked:
            model.add(owned[i] == 0)
        for i, j in pairs:
            model.add(owned[i] + owned[j] <= 1)
        for indices in by_site.values():
            # Only one root or child branch can be active per site and parent.
            for parent in {items[i]["parent"] for i in indices}:
                model.add(sum(owned[i] for i in indices if items[i]["parent"] == parent) <= 1)
        cost = sum(p["cost"] for i, p in enumerate(items) if defense & (1 << i))
        paid = sum(items[i]["cost"] * (owned[i] - previous[i]) for i in farms)
        model.add(cash >= cost + paid)
        revenue = sum(items[i]["farm_income"] * owned[i] for i in farms)
        end = model.new_int_var(0, 10**15, f"cash_{r}")
        model.add(end == cash - cost - paid + row["income"] + revenue)
        cash, previous = end, owned
    model.maximize(cash)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 5
    status = solver.solve(model)
    result = {"status": solver.status_name(status)}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        old = 0
        result["steps"] = []
        for defense, row in zip(steps, timeline, strict=True):
            new = sum(1 << i for i, var in row.items() if solver.value(var))
            result["steps"].append(defense | (new & ~old))
            old = new
    return result


if __name__ == "__main__":
    data = json.load(sys.stdin)
    json.dump(
        [optimize(data["problem"], steps, data["conflicts"]) for steps in data["defenses"]],
        sys.stdout,
    )
