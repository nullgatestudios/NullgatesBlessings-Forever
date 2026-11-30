"""Builds Data/Blessings.lua from the Forever client's tables on wago.tools.

The paladin's blessings (single and Greater, every trainer rank with the level it's learned at and its
duration, and the Greater blessings' reagent) and auras (every rank). Blessing of Salvation is called
"Salvation" in Forever and its Greater form "Mass Salvation"; Blessing of Sanctuary doesn't exist.
Also Oath of Light, Forever's Holy talent (one ally at a time; no trainer level), and the camp
benefits that stand in for a blessing (Lodestone for Might, Mana Well for Wisdom, Fish Bowl for Kings):
their hidden aura, and how much they give by the player's level, read from the camp feature's tooltip.

Usage:
  python tools/generate_blessing_data.py [--build 1.60.1.71139] [--data DIR]
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import urllib.request
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "NullgatesBlessings-Forever", "Data", "Blessings.lua")
TABLES = ("SpellName", "SpellLevels", "SpellMisc", "SpellDuration", "SpellReagents", "SkillLineAbility", "Spell", "SpellEffect")
PALADIN_LINES = {"594", "267", "184"}
BLESSINGS = [  # key, single, greater
    ("might", "Blessing of Might", "Greater Blessing of Might"),
    ("wisdom", "Blessing of Wisdom", "Greater Blessing of Wisdom"),
    ("kings", "Blessing of Kings", "Greater Blessing of Kings"),
    ("light", "Blessing of Light", "Greater Blessing of Light"),
    ("salvation", "Salvation", "Mass Salvation"),
]
AURAS = [("devotion", "Devotion Aura"), ("retribution", "Retribution Aura"), ("concentration", "Concentration Aura"),
         ("shadow", "Shadow Resistance Aura"), ("frost", "Frost Resistance Aura"), ("fire", "Fire Resistance Aura")]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "NullgatesBlessings-generator"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return resp.read().decode("utf-8")


def latest_build():
    # Forever is the "wowf" product on wago.tools (newest build first).
    return json.loads(fetch("https://wago.tools/api/builds"))["wowf"][0]["version"]


def load(name, build, data_dir):
    if data_dir:
        with open(os.path.join(data_dir, name + ".csv"), encoding="utf-8") as f:
            text = f.read()
    else:
        text = fetch("https://wago.tools/db2/%s/csv?build=%s" % (name, build))
    return list(csv.DictReader(io.StringIO(text)))


def to_int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def build(t):
    names = {r["ID"]: r["Name_lang"] for r in t["SpellName"]}
    levels = {r["SpellID"]: to_int(r.get("SpellLevel")) or to_int(r.get("BaseLevel")) for r in t["SpellLevels"]}
    misc = {r["SpellID"]: r for r in t["SpellMisc"]}
    durations = {r["ID"]: to_int(r["Duration"]) for r in t["SpellDuration"]}
    reagents = {r["SpellID"]: to_int(r.get("Reagent_0")) for r in t["SpellReagents"]}
    amounts = {}  # the first effect's value: attack power, mana per 5 seconds, or percent of stats
    for r in sorted(t["SpellEffect"], key=lambda r: to_int(r["EffectIndex"]), reverse=True):
        amounts[r["SpellID"]] = to_int(r["EffectBasePointsF"])
    by_name = defaultdict(set)
    for r in t["SkillLineAbility"]:
        if r["SkillLine"] in PALADIN_LINES and levels.get(r["Spell"]):
            by_name[names.get(r["Spell"], "")].add(r["Spell"])

    def ranks(name):
        out = []
        for spell in sorted(by_name.get(name, []), key=lambda s: levels[s]):
            m = misc.get(spell)
            out.append((to_int(spell), levels[spell], durations.get(m["DurationIndex"], 0) // 1000 if m else 0,
                        amounts.get(spell, 0)))
        return out

    blessings = []
    for key, single, greater in BLESSINGS:
        s, g = ranks(single), ranks(greater)
        if not s:
            print("not in this build:", single)  # Blessing of Light was removed in 1.60.1.71037
            continue
        blessings.append({"key": key, "single": s, "greater": g, "reagent": reagents.get(str(g[0][0]), 0) if g else 0,
                          "name": single})
    oath = None
    for r in t["SkillLineAbility"]:
        if r["SkillLine"] in PALADIN_LINES and names.get(r["Spell"]) == "Oath of Light":
            m = misc.get(r["Spell"])
            oath = (to_int(r["Spell"]), durations.get(m["DurationIndex"], 0) // 1000 if m else 0)
    auras = []
    for key, name in AURAS:
        r = ranks(name)
        if r:
            auras.append({"key": key, "ranks": r, "name": name})
        for i, rank in enumerate(r):
            r[i] = rank[:3]
    # Camp features: "... mutually exclusive with Blessing of Might." The amount below each level is in
    # the tooltip ("$?$PL<12[12]?$PL<22[20]...[$1230164s1]"), the top amount is the hidden aura's value.
    camp, benefits = [], None
    for r in t["Spell"]:
        text = r.get("Description_lang") or ""
        if names.get(r["ID"]) == "Camp Benefits" and "Gained the following camp benefits" in (r.get("AuraDescription_lang") or ""):
            benefits = to_int(r["ID"])
        for key, single, _ in BLESSINGS:
            if "mutually exclusive with %s." % single in text:
                aura = re.search(r"\$(\d+)s1", text)
                if aura:
                    steps = [(to_int(a), to_int(b)) for a, b in re.findall(r"\$PL<(\d+)\[(\d+)\]", text)]
                    camp.append({"key": key, "aura": to_int(aura.group(1)), "feature": to_int(r["ID"]), "steps": steps,
                                 "top": amounts.get(aura.group(1), 0), "name": names.get(r["ID"], "")})
    camp.sort(key=lambda c: [b[0] for b in BLESSINGS].index(c["key"]))
    return blessings, auras, oath, camp, benefits


def write(build_id, blessings, auras, oath, camp, benefits):
    def fmt(lst):
        return ", ".join("{ %s }" % ", ".join("%d" % v for v in x) for x in lst)
    lines = [
        "-- Generated by tools/generate_blessing_data.py from the Forever client data. Do not edit by hand.",
        "local _, ns = ...",
        "",
        'ns.BLESSING_DATA_BUILD = "%s"' % build_id,
        "",
        "-- Blessings: single and Greater ranks ({ spell ID, level learned, duration in seconds, amount }) and",
        "-- the Greater blessings' reagent. The amount is attack power (Might), mana every 5 seconds (Wisdom)",
        "-- or percent of stats (Kings).",
        "ns.BLESSINGS = {",
    ]
    for b in blessings:
        lines.append('    { key = "%s", single = { %s }, greater = { %s }, reagent = %d }, -- %s' % (
            b["key"], fmt(b["single"]), fmt(b["greater"]), b["reagent"], b["name"]))
    lines += ["}", "", "-- Auras: every rank ({ spell ID, level learned, duration }).", "ns.AURAS = {"]
    for a in auras:
        lines.append('    { key = "%s", ranks = { %s } }, -- %s' % (a["key"], fmt(a["ranks"]), a["name"]))
    lines.append("}")
    if oath:
        lines += ["", "-- Oath of Light (Holy talent): { spell ID, duration in seconds }.",
                  "ns.OATH_OF_LIGHT = { %d, %d }" % oath]
    if camp:
        lines += ["", "-- Camp benefits that stand in for a blessing (the game doesn't let both be on a player). aura: the",
                  "-- hidden aura; feature: the camp feature (for its name); steps: { below this level, amount }; top:",
                  "-- the amount from the last step's level up. benefits: the visible \"Camp Benefits\" aura.",
                  "ns.CAMP_BENEFITS = %d" % (benefits or 0), "ns.CAMP = {"]
        for c in camp:
            steps = "{ %s }" % fmt(c["steps"]) if c["steps"] else "{}"
            lines.append('    { key = "%s", aura = %d, feature = %d, steps = %s, top = %d }, -- %s' % (
                c["key"], c["aura"], c["feature"], steps, c["top"], c["name"]))
        lines.append("}")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build")
    parser.add_argument("--data")
    args = parser.parse_args()
    build_id = args.build or latest_build()
    blessings, auras, oath, camp, benefits = build({name: load(name, build_id, args.data) for name in TABLES})
    write(build_id, blessings, auras, oath, camp, benefits)
    for b in blessings:
        print("%-10s %d single (%ds), %d greater (%ds), reagent %d" % (b["key"], len(b["single"]), b["single"][-1][2],
              len(b["greater"]), b["greater"][-1][2] if b["greater"] else 0, b["reagent"]))
    print("auras:", ", ".join(a["key"] for a in auras))
    print("oath of light:", oath)
    print("camp:", ", ".join("%s %d (%d steps, top %d)" % (c["key"], c["aura"], len(c["steps"]), c["top"]) for c in camp),
          "benefits", benefits)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
