"""Extend the portable merchant roster with civilization-specific units."""

from dataclasses import replace
from functools import cache
from pathlib import Path

from .json_rules import decode_standalone_scenario
from .scenario_model import ScenarioDefinition
from .standalone import MERCHANT_UNIT_SPRITES, load_ruleset
from .unit_rules import UnitOrder, UnitPrototype


@cache
def _stock_scenario() -> ScenarioDefinition:
    project = Path(__file__).resolve().parents[1]
    definition, _ = decode_standalone_scenario(load_ruleset(project), project / 'GameModes/civ3/ruleset.json')
    return definition


def install_merchant_units(definition: ScenarioDefinition) -> None:
    """Append supported prototypes to a portable campaign, keeping saved IDs valid."""
    if definition.scenario.title != 'Standalone' or definition.source.name.casefold() != 'ruleset.json':
        return
    rules = definition.rules
    unit_ids = {unit.name: index for index, unit in enumerate(rules.units)}
    missing = [name for name, sprite in MERCHANT_UNIT_SPRITES.items() if name not in unit_ids and sprite in unit_ids]
    if not missing:
        return
    stock = _stock_scenario()
    if (tuple(civ.name for civ in definition.civilizations) != tuple(civ.name for civ in stock.civilizations)
            or tuple(tech.name for tech in rules.technologies) != tuple(tech.name for tech in stock.rules.technologies)
            or tuple(resource.name for resource in rules.resources) != tuple(r.name for r in stock.rules.resources)):
        return

    size = len(rules.units)
    new_ids = {name: size + index for index, name in enumerate(missing)}
    combined_ids = unit_ids | new_ids
    originals = {unit.name: unit for unit in stock.rules.units}
    remap = {index: combined_ids[unit.name] for index, unit in enumerate(stock.rules.units) if unit.name in combined_ids}

    units: list[UnitPrototype] = []
    for existing in rules.units:
        original = originals.get(existing.name)
        if original is not None and existing.upgrade_branches is not None:
            added_branches = tuple(remap[index] for index in original.upgrade_branches or ()
                                   if index in remap and remap[index] >= size)
            if added_branches:
                existing = replace(existing, upgrade_branches=existing.upgrade_branches + added_branches,
                                   upgrade_to=existing.upgrade_to if existing.upgrade_to >= 0 else added_branches[0],
                                   orders=existing.orders | UnitOrder.UPGRADE_UNIT)
        units.append(existing)

    for name in missing:
        original = originals[name]
        sprite = rules.units[unit_ids[MERCHANT_UNIT_SPRITES[name]]]
        branches = tuple(remap[index] for index in original.upgrade_branches or () if index in remap)
        successor = remap.get(original.upgrade_to, branches[0] if branches else -1)
        orders = original.orders if branches else original.orders & ~UnitOrder.UPGRADE_UNIT
        units.append(replace(original, upgrade_to=successor, upgrade_branches=branches, orders=orders,
                             icon=sprite.icon, icon_variants=sprite.icon_variants,
                             animation_name=sprite.animation_name, animation_variants=sprite.animation_variants))
    definition.rules = replace(rules, units=tuple(units))
