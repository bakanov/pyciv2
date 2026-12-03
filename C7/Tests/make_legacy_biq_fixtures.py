"""Generate old Rise of Rome saves with raw rule masks and an unavailable source path."""

from dataclasses import replace
import gzip
import json
from pathlib import Path
import sys

from civ3_console.native_api import advance, create_scenario_session, read_campaign_scenario
from openciv3.cities import CityBuilding
from openciv3.city_founding import can_found_city
from openciv3.city_production import create_city_unit
from openciv3.savegame import dumps
from openciv3.world_grid import within_rank


def main(directory: Path, installation: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    conquests = installation / "Conquests"
    source = conquests / "Scenarios/2 MP Rise of Rome.biq"
    definition = read_campaign_scenario(source, conquests / "conquests.biq", 0, None)
    session, _ = advance(create_scenario_session(definition, "Rome", "Monarch"))
    game = session.game
    city = game.cities[0]
    rules = game.scenario.rules
    settler_kind = next(i for i, unit in enumerate(rules.units) if unit.civilopedia_entry == "PRTO_Settler")
    worker_kind = next(i for i, unit in enumerate(rules.units) if unit.civilopedia_entry == "PRTO_Worker")
    wonder = next(i for i, building in enumerate(rules.buildings) if building.civilopedia_entry == "BLDG_Great_Library")
    settler = create_city_unit(game, city, settler_kind)
    worker = create_city_unit(game, city, worker_kind)
    origin = game.world.tile_at(city.x, city.y)
    assert origin is not None
    for tile in within_rank(game.world, origin, 3):
        settler.x, settler.y = tile.x, tile.y
        if can_found_city(game, settler):
            settler.previous_x, settler.previous_y = tile.x, tile.y
            break
    else:
        raise ValueError("No site for the settler")
    city.buildings.append(CityBuilding(wonder, city.owner, game.year))
    game.great_wonders_built.discard(wonder)
    limits = replace(rules.global_rules[0], food_consumption_per_citizen=3)
    game.scenario.rules = replace(rules, global_rules=(limits,))
    game.scenario.source = directory.resolve() / "missing-original.biq"
    encoded = dumps(session.controller)
    for version in (34, 37):
        document = json.loads(encoded)
        document["version"] = version
        state = document["snapshot"]["fields"]["game"]["fields"]
        catalog = state["scenario"]["fields"]["rules"]["fields"]
        for section, group, mask, offset, width, indices in (
            ("PRTO", "units", "orders", 168, 20, (settler_kind, worker_kind)),
            ("BLDG", "buildings", "effects", 236, 16, (wonder,)),
        ):
            old = definition.scenario if section in definition.scenario.sections else definition.defaults
            for index in indices:
                bits = int.from_bytes(old.sections[section][index][offset:offset + width], "little")
                if section == "BLDG":
                    bits |= 1 << 128
                catalog[group][index]["fields"][mask] = bits
        for building in catalog["buildings"]:
            del building["fields"]["extra_naval_movement"]
        for saved_city in state["cities"]:
            for building in saved_city["fields"]["buildings"]:
                del building["fields"]["unit_production_progress"]
        if version < 37:
            for player in state["players"]:
                for field in ("golden_age_turns", "victory_points", "cities_lost"):
                    del player["fields"][field]
        with gzip.open(directory / f"authored-v{version}.c7py", "wt", encoding="utf-8") as output:
            json.dump(document, output, separators=(",", ":"))
    (directory / "expected.json").write_text(
        json.dumps({"city": city.id, "worker": worker.id, "settler": settler.id}), encoding="utf-8"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
