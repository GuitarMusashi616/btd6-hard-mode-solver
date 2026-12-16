"""Normalize the pinned Mod Helper export into combat specs for the Rust simulator.

Each tower state is translated into attacks, weapons, emissions and projectiles.
Every behavior has one of four classifications:

* modeled: the simulator implements it from the model's own numbers.
* cosmetic: display, sound, rotation and similar fields with no combat effect.
* omitted: not simulated, but it can only help the defense (knockback, stuns,
  bonus damage, buffs to other towers, manual abilities, sub-towers and income).
  A state with omissions is simulated as a lower bound on its real strength.
* unsafe: not simulated and it could restrict the tower (unknown filters,
  minimum ranges, moving air units, player-aimed targeting). The planner rejects
  these states so a predicted clear is never based on overstated towers.
"""

import argparse
import hashlib
import json
import tarfile
import urllib.request
from collections import Counter
from pathlib import Path

if __package__:
    from .reference import COMMIT, URL, VERSION
    from .towers import TOWERS
else:
    from reference import COMMIT, URL, VERSION
    from towers import TOWERS

ARCHIVE = Path(f"out/cache/btd6-game-data-{COMMIT}.tar.gz")

# Bloon property bits in BloonModel.bloonProperties and DamageModel immunities.
LEAD, BLACK, WHITE, PURPLE, FROZEN = 1, 2, 4, 8, 16

TARGETS = {"First", "Last", "Close", "Strong"}

COSMETIC_WORDS = (
    "Display",
    "Sound",
    "Effect",
    "Animation",
    "Animate",
    "Audio",
    "Emote",
    "Icon",
    "Rotat",
    "Vector",
    "Reference",
    "Asset",
    "Curve",
)
COSMETIC = {
    "ThrowMarkerOffsetModel",
    "FlipFollowPathModel",
    "ShowTextOnHitModel",
    "HeightOffsetProjectileModel",
    "ScaleProjectileModel",
    "FadeProjectileModel",
    "IgnoreThrowMarkerModel",
    "CanBuffIndicatorModel",
    "ApplyModModel",
    "CheckTargetsWithoutOffsetsModel",
    "SyncTargetPriorityWithSubTowersModel",
    "CreditPopsToParentTowerModel",
    "DestroyProjectileIfTowerDestroyedModel",
    "ExpireProjectileOnBossSpawnedModel",
    "EndOfRoundClearBypassModel",
    "CircleFootprintModel",
    "RectangleFootprintModel",
    "UpgradePathModel",
    "TargetType",
    "String",
    "DrawSubtowerRangeCircleModel",
    "SelectParentOnSelectedModel",
    "DontDestroyOnContinueModel",
    "SavedSubTowerModel",
    "FollowTouchSettingModel",
    "LockInPlaceSettingModel",
    "PatrolPointsSettingModel",
    "PursuitSettingModel",
    "TowerRadiusModel",
    "KeepTowerZAtTerrainHeightModel",
    "CreateEffectOnContactModel",
    "ResetRateOnInitialiseModel",
    "PrioritiseRotationModel",
    "CantBeReflectedModel",
}
# Omitting these can only weaken the simulated defense.
OMITTED = {
    "AbilityModel",
    "KnockbackModel",
    "WindModel",
    "PushBackModel",
    "MoabShoveZoneModel",
    "SlowModifierForTagModel",
    "SlowForBloonModel",
    "SlowOnPopModel",
    "SlowBloonsZoneModel",
    "SlowMaimMoabModel",
    "DamageModifierForBloonStateModel",
    "DamageModifierForBloonStateAndTypeModel",
    "DamageModifierForBloonTypeModel",
    "AddBonusDamagePerHitToBloonModel",
    "CritMultiplierModel",
    "CritRollWithDistanceModel",
    "RemoveBloonModifiersModel",
    "RemoveMutatorsFromBloonModel",
    "RemoveDamageTypeModifierModel",
    "GrowBlockModel",
    "AddBehaviorToBloonInZoneModel",
    "TranceBloonModel",
    "CashModel",
    "PerRoundCashBonusTowerModel",
    "GiveCashOnPopModel",
    "CashIncreaseModel",
    "DiscountZoneModel",
    "BankModel",
    "SendToBankModel",
    "ImfLoanModel",
    "ImfLoanCollectionModel",
    "CentralMarketBuffModel",
    "MonkeyCityIncomeSupportModel",
    "CashbackZoneModel",
    "MerchantShipModel",
    "TradeEmpireBuffModel",
    "BonusLivesPerRoundModel",
    "LivesModel",
    "CreateTowerModel",
    "CreateTypedTowerModel",
    "TowerCreateTowerModel",
    "EmitOnPopModel",
    "EmitOnDamageModel",
    "EmitOnDestroyModel",
    "StartOfRoundRateBuffModel",
    "FreeUpgradeSupportModel",
    "AbilityCooldownScaleSupportModel",
    "ProjectileSpeedSupportModel",
    "AddBehaviorToTowerSupportModel",
    "SupportShinobiTacticsModel",
    "SupportStackingRangeModel",
    "PoplustSupportModel",
    "DamageModifierSupportModel",
    "TargetSupplierSupportModel",
    "SubCommanderSupportModel",
    "OverclockModel",
    "OverclockPermanentModel",
    "MonkeyFanClubModel",
    "CallToArmsModel",
    "BerserkerBrewModel",
    "AddBerserkerBrewToProjectileModel",
    "BerserkerBrewCheckModel",
    "AcidicMixtureModel",
    "AddAcidicMixtureToProjectileModel",
    "AcidicMixtureCheckModel",
    "BrewTargettingModel",
    "TargetFriendlyModel",
    "PickupModel",
    "CollectCashZoneModel",
    "AddTagToBloonModel",
    "MarkedToPopModel",
    "AddHeatToBloonModel",
    "SupportRemoveFilterOutTagModel",
    "ActivateAbilitiesOnAbilityModel",
    "AbilityShareCooldownWithAbilityModel",
    "BonusLivesOnAbilityModel",
    "EmissionCamoIfTargetIsCamoModel",
    "FreezeNearbyWaterModel",
    "TrackTargetWithinTimeModel",
    "DamageSupportModel",
    "PierceSupportModel",
}
# Containers handled by the translator below.
MODELED = {
    "TowerModel",
    "AttackModel",
    "WeaponModel",
    "ProjectileModel",
    "AttackFilterModel",
    "ProjectileFilterModel",
    "FilterInvisibleModel",
    "FilterInvisibleSubIntelModel",
    "FilterAllModel",
    "FreezeModifierForTagsModel",
    "FilterOutTagModel",
    "FilterMoabModel",
    "FilterAllExceptTargetModel",
    "FilterBloonIfDamageTypeModel",
    "FilterFrozenBloonsModel",
    "FilterGlueLevelModel",
    "FilterOfftrackModel",
    "FilterOutOffscreenModel",
    "FilterMutatedTargetModel",
    "FilterOveridingMutatedTargetModel",
    "DamageModel",
    "DamageModifierForTagModel",
    "TravelStraitModel",
    "AgeModel",
    "InstantModel",
    "FollowPathModel",
    "ArriveAtTargetModel",
    "TrackTargetModel",
    "RetargetOnContactModel",
    "CreateProjectileOnContactModel",
    "CreateProjectileOnExhaustFractionModel",
    "CreateProjectileOnExpireModel",
    "SlowModel",
    "FreezeModel",
    "AddBehaviorToBloonModel",
    "DamageOverTimeModel",
    "ClearHitBloonsModel",
    "RefreshPierceModel",
    "LinkProjectileRadiusToTowerRangeModel",
    "SingleEmissionModel",
    "ArcEmissionModel",
    "RandomEmissionModel",
    "RandomArcEmissionModel",
    "InstantDamageEmissionModel",
    "EmissionWithOffsetsModel",
    "SingleEmmisionTowardsTargetModel",
    "ParallelEmissionModel",
    "RangeSupportModel",
    "RateSupportModel",
    "VisibilitySupportModel",
    "DamageTypeSupportModel",
    "OverrideCamoDetectionModel",
    "CollideExtraPierceReductionModel",
    "WeaponRateMinModel",
    "CollideOnlyWithTargetModel",
}


def kind(d):
    return d.get("$type", "").split(",")[0].split(".")[-1] if isinstance(d, dict) else ""


class Audit:
    """Collect the classification of every typed model reached during translation."""

    def __init__(self):
        self.omitted = Counter()
        self.unsafe = Counter()

    def classify(self, name):
        if name in MODELED:
            return "modeled"
        if name in COSMETIC or any(w in name for w in COSMETIC_WORDS):
            return "cosmetic"
        if name in OMITTED or name.startswith("Target") or name.endswith("SettingModel"):
            # Target suppliers are read by the attack translator. Unused ones
            # (air units, pets) only matter if their attack is unsafe anyway.
            return "omitted" if name in OMITTED else "cosmetic"
        return "unsafe"

    def note(self, item, context=""):
        name = kind(item)
        if not name:
            return
        verdict = self.classify(name)
        if verdict == "omitted":
            self.omitted[name] += 1
        elif verdict == "unsafe":
            self.unsafe[f"{name}{context}"] += 1


def filters(items, audit):
    """Return a projectile or attack filter and whether camo is visible."""
    spec = {"exclude_tags": [], "skip_props": 0}
    camo = True
    for f in items or []:
        name = kind(f)
        audit.note(f)
        if name in ("FilterInvisibleModel", "FilterInvisibleSubIntelModel"):
            camo = camo and not f.get("isActive", True)
        elif name == "FilterAllModel":
            spec["none"] = True
        elif name == "FilterOutTagModel":
            if f.get("disableWhenSupportMutatorIDs"):
                audit.unsafe["FilterOutTagModel(support toggle)"] += 1
            spec["exclude_tags"].append(f["tag"])
        elif name == "FilterMoabModel":
            spec["moab"] = "exclude" if f.get("flip") else "only"
        elif name == "FilterAllExceptTargetModel":
            spec["target_only"] = True
        elif name == "FilterBloonIfDamageTypeModel":
            spec["skip_props"] |= f["ifCantHitBloonProperties"]
        elif name == "FilterFrozenBloonsModel":
            spec["skip_frozen"] = True
        elif name == "FilterGlueLevelModel":
            spec["glue_level"] = f["glueLevel"]
        elif name in (
            "FilterOfftrackModel",
            "FilterOutOffscreenModel",
            "FilterMutatedTargetModel",
            "FilterOveridingMutatedTargetModel",
        ):
            # Every simulated bloon is on track and on screen. The mutation
            # filters only refer to effects the simulator never applies.
            pass
    spec["exclude_tags"].sort()
    return spec, camo


def emission(e, audit):
    name = kind(e)
    audit.note(e)
    for b in e.get("behaviors") or []:
        audit.note(b, "(emission)")
    if name in ("SingleEmissionModel", "SingleEmmisionTowardsTargetModel", ""):
        return {"kind": "single", "count": 1, "angle": 0.0}
    if name == "ArcEmissionModel":
        return {"kind": "arc", "count": e["count"], "angle": e["angle"], "offset": e["offset"]}
    if name == "RandomArcEmissionModel":
        return {"kind": "arc", "count": e["count"], "angle": e["angle"], "offset": e["offset"]}
    if name == "RandomEmissionModel":
        return {"kind": "random", "count": e["count"], "angle": e["angle"]}
    if name == "InstantDamageEmissionModel":
        return {"kind": "instant", "count": 1, "angle": 0.0}
    if name == "EmissionWithOffsetsModel":
        if e.get("randomRotationCone"):
            audit.unsafe["EmissionWithOffsetsModel(cone)"] += 1
        return {"kind": "single", "count": e["projectileCount"], "angle": 0.0}
    if name == "ParallelEmissionModel":
        return {
            "kind": "parallel",
            "count": e["count"],
            "angle": 0.0,
            "spread": e["spreadLength"],
        }
    audit.unsafe[name] += 1
    return {"kind": "single", "count": 1, "angle": 0.0}


def damage_of(d):
    return {
        "damage": d["damage"],
        "immune": d["immuneBloonProperties"],
        "max_damage": d.get("maxDamage") or 0.0,
        "carry": bool(d.get("distributeToChildren", True)),
    }


def projectile(p, audit, depth=0):
    if depth > 6:
        audit.unsafe["ProjectileModel(recursion)"] += 1
        return None
    audit.note(p)
    spec_filter, camo = filters(p.get("filters"), audit)
    out = {
        "id": p.get("id") or "",
        "pierce": p["pierce"],
        "max_pierce": p.get("maxPierce") or 0.0,
        "radius": p.get("radius") or 0.0,
        "camo": camo,
        "filter": spec_filter,
        "damage": None,
        "tag_mods": [],
        "motion": {"kind": "static", "speed": 0.0, "lifespan": None},
        "on_contact": [],
        "on_exhaust": [],
        "on_expire": [],
        "collide": bool(p.get("canCollideWithBloons", True)),
        "ignore_blockers": bool(p.get("ignoreBlockers")),
    }
    motion = out["motion"]
    for b in p.get("behaviors") or []:
        name = kind(b)
        audit.note(b)
        if name == "DamageModel":
            out["damage"] = damage_of(b)
        elif name == "DamageModifierForTagModel":
            out["tag_mods"].append(
                {
                    "tags": b.get("tags") or [b["tag"]],
                    "all": bool(b.get("mustIncludeAllTags")),
                    "mult": b["damageMultiplier"],
                    "add": b["damageAddative"],
                    "ignore": bool(b.get("ignoreTag")),
                }
            )
        elif name == "TravelStraitModel":
            motion.update(kind="straight", speed=b["speed"], lifespan=b["lifespan"])
        elif name == "AgeModel":
            if motion["lifespan"] is None or motion["kind"] in ("static", "path", "instant"):
                motion["lifespan"] = b["lifespan"]
        elif name == "InstantModel":
            motion["kind"] = "instant"
        elif name == "FollowPathModel":
            motion.update(
                kind="path",
                speed=b["speed"],
                points=[[q.get("x", 0.0), q.get("y", 0.0)] for q in b["path"]],
            )
        elif name == "ArriveAtTargetModel":
            motion.update(
                kind="arrive",
                time=b.get("timeToTake") or 0.0,
                speed=b.get("altSpeed") or 0.0,
                expire_on_arrival=bool(b.get("expireOnArrival", True)),
                collide_while_moving=not b.get("filterCollisionWhileMoving", False),
            )
        elif name == "TrackTargetModel":
            out["track"] = {"turn_rate": b.get("turnRate", 360.0), "distance": b["distance"]}
        elif name == "RetargetOnContactModel":
            out["retarget"] = {
                "distance": b["distance"],
                "bounces": b["maxBounces"],
                "target": (b.get("targetType") or {}).get("id") or "First",
            }
        elif name in (
            "CreateProjectileOnContactModel",
            "CreateProjectileOnExhaustFractionModel",
            "CreateProjectileOnExpireModel",
        ):
            if b.get("useChance") or b.get("durationfraction", -1) not in (-1, -1.0):
                audit.unsafe[f"{name}(chance or duration)"] += 1
            child = projectile(b["projectile"], audit, depth + 1)
            if child is None:
                continue
            item = {"projectile": child, "emission": emission(b.get("emission") or {}, audit)}
            key = {
                "CreateProjectileOnContactModel": "on_contact",
                "CreateProjectileOnExhaustFractionModel": "on_exhaust",
                "CreateProjectileOnExpireModel": "on_expire",
            }[name]
            out[key].append(item)
        elif name == "SlowModel":
            out["slow"] = {
                "multiplier": b["multiplier"],
                "lifespan": b["lifespan"],
                "layers": b["layers"],
                "glue_level": b.get("glueLevel", 0),
                "exceptions": [
                    {"tag": mod["tag"], "negate": bool(mod.get("makeNotTag")),
                     "prevent": bool(mod.get("preventMutation")),
                     "lifespan": mod.get("lifespanOverride", 0)}
                    for mod in p.get("behaviors") or []
                    if kind(mod) == "SlowModifierForTagModel"
                    and mod.get("slowId") == b.get("mutationId")
                ],
            }
        elif name == "FreezeModel":
            out["freeze"] = {
                "lifespan": b["lifespan"],
                "layers": b["layers"],
                "speed": b["speed"],
            }
            if b.get("damageModel") and out["damage"] is None:
                out["damage"] = damage_of(b["damageModel"])
        elif name == "FreezeModifierForTagsModel":
            out.setdefault("freeze_tag_time", []).append(
                {"tags": b["tags"], "multiplier": b["freezeTimeMultiplier"]}
            )
        elif name == "AddBehaviorToBloonModel":
            for inner in b.get("behaviors") or []:
                audit.note(inner)
                if kind(inner) == "DamageOverTimeModel":
                    out["dot"] = {
                        "damage": inner["damage"],
                        "interval": inner["interval"],
                        "immune": inner["immuneBloonProperties"],
                        "lifespan": b["lifespan"],
                        "layers": b["layers"],
                        "immediate": bool(inner.get("triggerImmediate")),
                    }
                elif kind(inner) != "DamageOverTimeModel":
                    audit.unsafe[f"AddBehaviorToBloonModel({kind(inner)})"] += 1
        elif name == "ClearHitBloonsModel":
            out["clear_hits"] = b["interval"]
        elif name == "RefreshPierceModel":
            out["refresh_pierce"] = b["interval"]
        elif name == "CollideExtraPierceReductionModel":
            out.setdefault("extra_pierce", []).append(
                {"tags": b.get("bloonTags") or [b["bloonTag"]], "amount": b["extraAmount"]}
            )
        elif name == "CollideOnlyWithTargetModel":
            out["filter"]["target_only"] = True
        elif name == "ProjectileFilterModel":
            more, see = filters(b.get("filters"), audit)
            # Both lists normally match. Combine them conservatively.
            out["camo"] = out["camo"] and see
            out["filter"]["exclude_tags"] = sorted(
                set(out["filter"]["exclude_tags"]) | set(more["exclude_tags"])
            )
            out["filter"]["skip_props"] |= more["skip_props"]
            for k in ("moab", "target_only", "skip_frozen", "glue_level", "none"):
                if k in more:
                    out["filter"][k] = more[k]
    if motion["lifespan"] is None:
        motion["lifespan"] = 10.0 if motion["kind"] != "instant" else 0.0
    return out


def attack(a, audit, tower_range):
    spec_filter = {"exclude_tags": [], "skip_props": 0}
    camo = True
    targets = []
    special = []
    prio_camo = False
    out = {
        "range": a.get("range") or tower_range,
        "weapons": [],
        "through_walls": bool(a.get("attackThroughWalls")),
    }
    for b in a.get("behaviors") or []:
        name = kind(b)
        if name == "AttackFilterModel":
            audit.note(b)
            spec_filter, camo = filters(b.get("filters"), audit)
            continue
        if name.startswith("Target") and name.endswith("Model"):
            base = name[len("Target") : -len("Model")]
            if base.endswith("PrioCamo"):
                prio_camo = True
                base = base[: -len("PrioCamo")]
            if base.endswith("SharedRange"):
                # Shared intel only adds targets seen by other towers.
                if b.get("isSharedRangeEnabled"):
                    audit.omitted["SharedRangeTargeting"] += 1
                base = base[: -len("SharedRange")]
            if base in TARGETS:
                targets.append(base)
            else:
                special.append(name)
            continue
        audit.note(b)
        if name == "AttackMinimumRangeModel":
            out["min_range"] = b["minimumRange"]
    if special and not targets:
        # Only a player-steered or special target supplier is available.
        for name in special:
            audit.unsafe[name] += 1
    out.update(
        camo=camo,
        filter=spec_filter,
        targets=targets or ["First"],
        prio_camo=prio_camo,
        fire_without_target=bool(a.get("fireWithoutTarget")),
    )
    for w in a.get("weapons") or []:
        audit.note(w)
        weapon = {
            "rate": w["rate"],
            "emission": emission(w.get("emission") or {}, audit),
            "projectile": projectile(w["projectile"], audit),
        }
        for b in w.get("behaviors") or []:
            audit.note(b, "(weapon)")
            if kind(b) == "WeaponRateMinModel":
                weapon["rate_min"] = b["min"]
        out["weapons"].append(weapon)
    return out


def tower(d):
    audit = Audit()
    out = {
        "id": d["name"],
        "family": d["baseId"],
        "tier": "".join(map(str, d["tiers"] or [0, 0, 0])),
        "range": d["range"],
        "attacks": [],
        "supports": [],
        "camo_detection": False,
    }
    linked = []
    for b in d.get("behaviors") or []:
        name = kind(b)
        if name == "AttackModel":
            item = attack(b, audit, d["range"])
            # A weaponless attack is a range indicator, for example a village.
            if item["weapons"]:
                out["attacks"].append(item)
        elif name == "RangeSupportModel":
            audit.note(b)
            if b.get("filters") or b.get("isCustomRadius") or b.get("isGlobal"):
                audit.omitted["RangeSupportModel(filtered)"] += 1
            else:
                out["supports"].append(
                    {"kind": "range", "multiplier": b["multiplier"], "add": b.get("additive", 0.0)}
                )
        elif name == "RateSupportModel":
            audit.note(b)
            if b.get("filters") or b.get("isCustomRadius") or b.get("isGlobal"):
                audit.omitted["RateSupportModel(filtered)"] += 1
            else:
                out["supports"].append({"kind": "rate", "multiplier": b["multiplier"]})
        elif name in ("VisibilitySupportModel", "DamageTypeSupportModel"):
            audit.note(b)
            if b.get("filters") or b.get("isCustomRadius") or b.get("isGlobal"):
                audit.omitted[f"{name}(filtered)"] += 1
            elif name == "VisibilitySupportModel":
                out["supports"].append({"kind": "camo"})
            else:
                immune = b["immuneBloonProperties"]
                out["supports"].append({"kind": "damage_type", "immune": immune})
        elif name == "OverrideCamoDetectionModel":
            audit.note(b)
            out["camo_override"] = bool(b["detectCamo"])
        elif name == "LinkProjectileRadiusToTowerRangeModel":
            audit.note(b)
            linked.append(b["projectileModel"].get("id"))
        else:
            audit.note(b, "(tower)" if audit.classify(name) == "unsafe" else "")
    if d.get("ignoreBlockers"):
        for a in out["attacks"]:
            a["through_walls"] = True
    if out.get("camo_override"):
        for a in out["attacks"]:
            a["camo"] = True
            for w in a["weapons"]:
                w["projectile"]["camo"] = True
    for a in out["attacks"]:
        for w in a["weapons"]:
            if w["projectile"] and w["projectile"]["id"] in linked:
                w["projectile"]["linked_range"] = True
    out["camo_detection"] = any(a["camo"] for a in out["attacks"])
    if any(w["projectile"] is None for a in out["attacks"] for w in a["weapons"]):
        audit.unsafe["ProjectileModel(missing)"] += 1
    out["omitted"] = sorted(audit.omitted)
    out["unsafe"] = sorted(audit.unsafe)
    if d["baseId"] == "BananaFarm":
        # Income is handled by the economic model, not the combat engine.
        out["attacks"] = []
        out["status"] = "economy"
    elif audit.unsafe:
        out["status"] = "unsupported"
    elif audit.omitted:
        out["status"] = "lower_bound"
    else:
        out["status"] = "exact"
    return out


def bloon_name(d, names):
    base = names.get(d["baseId"], d["baseId"])
    words = []
    if d["isCamo"] and d["baseId"] != "Ddt":
        words.append("Camo")
    if d["isGrow"]:
        words.append("Regrow")
    if d["isFortified"]:
        words.append("Fortified")
    plain = d["isMoab"] or d["isBoss"] or base.endswith("Bloon")
    words.append(base if plain else f"{base} Bloon")
    return " ".join(words)


def bloon(d, names):
    behaviors = {kind(b): b for b in d.get("behaviors") or []}
    grow = behaviors.get("GrowModel")
    cash = behaviors.get("DistributeCashModel")
    return {
        "name": bloon_name(d, names),
        "base": d["baseId"],
        "health": d["maxHealth"],
        "speed": d["speed"],
        "radius": d["radius"],
        "props": d["bloonProperties"],
        "camo": d["isCamo"],
        "fortified": d["isFortified"],
        "moab": d["isMoab"],
        "boss": d["isBoss"],
        "regrow": {"rate": grow["rate"], "to": grow["growToId"] or None} if grow else None,
        "children": (behaviors.get("SpawnChildrenModel") or {}).get("children") or [],
        "cash": 0.0 if not cash or cash.get("giveNoCash") else cash["cash"],
        "leak": d["leakDamage"],
        "carry": bool(d["distributeDamageToChildren"]),
        "layer": d["layerNumber"],
        "danger": d.get("danger", 0.0),
        "tags": d.get("tags") or [],
        "slow_immune": d["isImmuneToSlow"],
    }


def totals(bloons):
    """Add red bloon equivalents, full-pop cash and lives lost on a leak."""
    memo = {}

    def walk(key):
        if key not in memo:
            b = bloons[key]
            parts = [walk(c) for c in b["children"]]
            memo[key] = (
                b["health"] + sum(p[0] for p in parts),
                b["cash"] + sum(p[1] for p in parts),
                b["leak"] + sum(p[2] for p in parts),
            )
        return memo[key]

    for key, b in bloons.items():
        b["rbe"], b["total_cash"], b["total_leak"] = walk(key)


def mode_rules(mods):
    """Read cost, speed, lives and cash rules for each standard difficulty."""
    rules = {}
    for difficulty in ("Easy", "Medium", "Hard"):
        r = {"speed": 1.0, "cost": 1.0, "lives": None, "cash": None, "bonus": None}
        for m in mods[difficulty]["mutatorMods"]:
            name = kind(m)
            if name == "GlobalSpeedModModel":
                r["speed"] = m["multiplier"]
            elif name == "GlobalCostModModel":
                r["cost"] = m["multiplier"]
            elif name == "StartingHealthModModel":
                r["lives"] = m["addition"]
            elif name == "StartingCashModModel":
                r["cash"] = m["changeBase"]
            elif name == "BonusCashPerRoundModModel":
                r["bonus"] = {"base": m["baseCash"], "per_round": m["roundMultiple"]}
        rules[difficulty.lower()] = r
    return rules


def read_archive(stream):
    raw = {"Towers": {}, "Bloons": {}, "Mods": {}, "IncomeSets": {}}
    with tarfile.open(fileobj=stream, mode="r|gz", bufsize=256 * 1024) as archive:
        for item in archive:
            if not item.isfile() or not item.name.endswith(".json"):
                continue
            parts = item.name[:-5].split("/")
            section = parts[1]
            if section not in raw:
                continue
            if section == "Towers" and (parts[2] not in TOWERS or "Paragon" in parts[-1]):
                continue
            if item.size > 16_000_000:
                raise ValueError(f"Oversize record {parts[-1]}")
            raw[section][parts[-1]] = json.loads(archive.extractfile(item).read())
    return raw


def build(raw, names, words=None):
    bloons = {d["id"]: bloon(d, names) for d in raw["Bloons"].values()}
    totals(bloons)
    towers = {}
    for d in raw["Towers"].values():
        if d.get("isSubTower") or d.get("isParagon"):
            continue
        spec = tower(d)
        towers[d["name"]] = spec
    income = raw["IncomeSets"]["DefaultIncomeSet"]
    words = words or {}
    upgrades = {
        u["upgrade"]: words.get(u["upgrade"], u["upgrade"])
        for d in raw["Towers"].values()
        for u in d.get("upgrades") or []
    }
    return {
        "version": VERSION,
        "commit": COMMIT,
        "ticks_per_second": 60,
        "modes": mode_rules(raw["Mods"]),
        "income": {
            "thresholds": [[t["threshold"], t["multiplier"]] for t in income["thresholds"]],
            "final": income["finalMultiplier"],
        },
        "bloons": bloons,
        "towers": towers,
        "upgrade_names": dict(sorted(upgrades.items())),
        "coverage": dict(Counter(t["status"] for t in towers.values())),
    }


def english_bloon_names(steamapps):
    """Read display words (bloons, upgrades) from the installed English localization."""
    import xml.etree.ElementTree as ET

    import UnityPy

    if __package__:
        from .inspect_install import installation, named_asset
    else:
        from inspect_install import installation, named_asset
    _, full = installation(steamapps)
    local = UnityPy.load(str(next(full.glob("localization_assets_all_*.bundle"))))
    english = named_asset(local, "TextAsset", "English").read().m_Script
    return {el.get("id"): el.text for el in ET.fromstring(english).iter("T") if el.get("id")}


FALLBACK_NAMES = {"Moab": "MOAB", "Bfb": "BFB", "Zomg": "ZOMG", "Ddt": "DDT", "Bad": "BAD"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="download the pinned export once")
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--steamapps", type=Path)
    parser.add_argument("--out", type=Path, default=Path(f"out/combat-{VERSION}.json"))
    args = parser.parse_args()
    if args.fetch and not args.archive.is_file():
        args.archive.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL, timeout=300) as stream:
            args.archive.write_bytes(stream.read())
    if not args.archive.is_file():
        parser.error(f"Missing {args.archive}. Run once with --fetch")
    payload = args.archive.read_bytes()
    with args.archive.open("rb") as stream:
        raw = read_archive(stream)
    names = dict(FALLBACK_NAMES)
    local = {}
    try:
        if __package__:
            from .inspect_install import DEFAULT_STEAMAPPS
        else:
            from inspect_install import DEFAULT_STEAMAPPS
        local = english_bloon_names(args.steamapps or DEFAULT_STEAMAPPS)
        bases = {b["baseId"] for b in raw["Bloons"].values()}
        names.update({k: local[k] for k in bases if k in local})
        source = "installed English localization"
    except (OSError, ValueError, StopIteration, ImportError):
        source = "built-in fallback"
    data = build(raw, names, local)
    data["names_source"] = source
    data["archive_sha256"] = hashlib.sha256(payload).hexdigest()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
    print(
        f"{len(data['towers'])} tower states: "
        + ", ".join(f"{v} {k}" for k, v in sorted(data["coverage"].items()))
        + f" | {len(data['bloons'])} bloons | names from {source}"
    )


if __name__ == "__main__":
    main()
