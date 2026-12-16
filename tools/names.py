"""Common in-game names for bloon IDs, such as "Camo Regrow Rainbow Bloon"."""

import re

# Display words that differ from the ID. Everything else splits on capitals.
WORDS = {"Moab": "MOAB", "Bfb": "BFB", "Zomg": "ZOMG", "Ddt": "DDT", "Bad": "BAD"}
MOAB_CLASS = set(WORDS)
MODIFIERS = ("Camo", "Regrow", "Fortified")


def bloon_label(kind, words=WORDS):
    """Name a bloon ID the way the game does: modifiers first, then the base."""
    base, found = kind, set()
    changed = True
    while changed:
        changed = False
        for mod in MODIFIERS:
            if base.endswith(mod) and len(base) > len(mod):
                base = base[: -len(mod)]
                found.add(mod)
                changed = True
    word = words.get(base) or WORDS.get(base) or re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base)
    out = [m for m in MODIFIERS if m in found and not (m == "Camo" and base == "Ddt")]
    out.append(word if base in MOAB_CLASS or word.endswith("Bloon") else f"{word} Bloon")
    return " ".join(out)
