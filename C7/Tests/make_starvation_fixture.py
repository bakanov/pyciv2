"""Save a Rome capital about to starve and a nearby city able to inherit the Palace."""

import argparse
from dataclasses import replace
import gzip
import json
from pathlib import Path

from civ3_console.native_api import advance, create_session, execute
from openciv3.city_economy import city_food
from openciv3.city_founding import can_found_city, found_city
from openciv3.city_production import create_city_unit
from openciv3.savegame import dumps, save
from openciv3.unit_rules import UnitOrder
from openciv3.visibility import update_visibility
from openciv3.world_grid import within_rank


def main(path: Path, legacy_v40: bool = False) -> None:
    session, _ = advance(create_session("Rome", "Chieftain"))
    for command in ("select 0", "found Rome", "research Pottery", "economy 10 0"):
        session, _ = execute(session, command)
    game = session.game
    rome = game.cities[0]
    origin = game.world.tile_at(rome.x, rome.y)
    assert origin is not None
    rules = game.scenario.rules
    settler_type = next(index for index, kind in enumerate(rules.units) if kind.orders & UnitOrder.BUILD_CITY)
    settler = create_city_unit(game, rome, settler_type)
    for tile in within_rank(game.world, origin, 3):
        settler.x, settler.y = tile.x, tile.y
        if can_found_city(game, settler):
            break
    else:
        raise ValueError("No replacement capital site")
    replacement = found_city(game, settler, "Veii", rng=session.controller.rng)
    replacement.food_stored = 10

    rome = game.cities[0]
    rome.residents[0].citizen_type = next(index for index, kind in enumerate(rules.citizens)
                                          if kind.singular_name == "Entertainer")
    rome.residents[0].tile_worked = None
    rome.food_stored = 0
    # Keep both a global change and a building change in the saved catalog.
    palace_index = rome.buildings[0].building
    buildings = list(rules.buildings)
    buildings[palace_index] = replace(buildings[palace_index], maintenance_cost=2)
    limits = replace(rules.global_rules[0], food_consumption_per_citizen=3)
    rules = replace(rules, buildings=tuple(buildings), global_rules=(limits,))
    game.scenario.rules = rules
    game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership, game.visibility)
    assert city_food(game, rome).surplus < 0
    if not legacy_v40:
        save(session.controller, path, overwrite=True)
        return
    document = json.loads(dumps(session.controller))
    document["version"] = 40
    state = document["snapshot"]["fields"]["game"]["fields"]
    catalog = state["scenario"]["fields"]["rules"]["fields"]
    for building in catalog["buildings"]:
        del building["fields"]["extra_naval_movement"]
    for city in state["cities"]:
        for building in city["fields"]["buildings"]:
            del building["fields"]["unit_production_progress"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as output:
        json.dump(document, output, separators=(",", ":"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--legacy-v40", action="store_true", help="Use the older rule schema.")
    options = parser.parse_args()
    main(options.path, options.legacy_v40)
