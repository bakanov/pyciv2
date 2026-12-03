"""Save a campaign with two carriers and an aircraft within range of another city."""
from dataclasses import replace
import os
from pathlib import Path
import sys

from civ3_console import native_api
from openciv3.civ3_paths import case_insensitive_file
from openciv3.city_founding import can_found_city, found_city_state
from openciv3.city_production import create_city_unit
from openciv3.hydrology import is_water
from openciv3.savegame import save
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
from openciv3.visibility import update_visibility
from openciv3.world import Overlay
from strategy.grid_geometry import distance


def main(path: Path) -> None:
    rules_path = case_insensitive_file(Path(os.environ["CIV3_HOME"]), "Conquests/conquests.biq")
    if rules_path is None:
        raise FileNotFoundError("Conquests/conquests.biq")
    definition = native_api.read_campaign_scenario(rules_path, rules_path, 67, None)
    names = [civilization.name for civilization in definition.playable]
    world = native_api.create_world_game(definition, names[0], definition.difficulties[0].name,
                                         0, 67, 1, 60, 4, 1, 1, 0, names[1:4], True, True)
    session, _ = native_api.advance(native_api.session_from_world(world))
    session, _ = native_api.execute(session, "found Rome")
    session, _ = native_api.execute(session, "research automatic")
    game = session.game
    city = next(city for city in game.cities if city.owner == game.human_player)
    rules = game.scenario.rules
    origin = game.world.tile_at(city.x, city.y)
    assert origin is not None
    settler_type = next(index for index, kind in enumerate(rules.units) if kind.orders & UnitOrder.BUILD_CITY)
    settler = create_city_unit(game, city, settler_type)
    for tile in game.world.tiles:
        if not 3 <= distance(game.world, origin, tile) <= 5:
            continue
        settler.x, settler.y = tile.x, tile.y
        if can_found_city(game, settler):
            game, _ = found_city_state(game, settler, "Neapolis", rng=session.controller.rng)
            break
    else:
        raise ValueError("No second city site within rebase range")
    session.controller.game = game

    passenger = next(index for index, kind in enumerate(rules.units)
                     if kind.domain == UnitDomain.LAND and kind.orders & UnitOrder.LOAD)
    carrier = next(index for index, kind in enumerate(rules.units)
                   if kind.capacity > 0 and kind.orders & UnitOrder.UNLOAD and kind.domain == UnitDomain.SEA)
    aircraft = next(index for index, kind in enumerate(rules.units)
                    if kind.domain == UnitDomain.AIR and kind.orders & UnitOrder.REBASE and kind.operational_range >= 2)
    for kind, name in ((passenger, "Cargo Scout"), (carrier, "First Transport"),
                       (carrier, "Second Transport"), (aircraft, "Test Aircraft"),
                       (aircraft, "Reserve Aircraft")):
        unit = create_city_unit(game, city, kind)
        unit.name = name
    aircraft_carrier = next(index for index, kind in enumerate(rules.units)
                            if kind.abilities & UnitAbility.CAN_CARRY_AIRCRAFT and kind.orders & UnitOrder.UNLOAD)
    air_carrier = create_city_unit(game, city, aircraft_carrier)
    air_carrier.name = "Air Carrier"
    centers = {(settlement.x, settlement.y) for settlement in game.cities}
    nearby = sorted(game.world.tiles, key=lambda tile: distance(game.world, origin, tile))
    sea = next(tile for tile in nearby if (tile.x, tile.y) not in centers and is_water(tile))
    air_carrier.x = air_carrier.previous_x = sea.x
    air_carrier.y = air_carrier.previous_y = sea.y
    visible = game.visibility[game.human_player].visible
    landing = next(tile for tile in nearby if (tile.x, tile.y) in visible and (tile.x, tile.y) not in centers
                   and rules.terrains[tile.overlay_terrain].allow_airfields)
    field = replace(landing, overlays=landing.overlays | Overlay.AIRFIELD, installation_owner=game.human_player)
    game.world = replace(game.world, tiles=tuple(
        field if (tile.x, tile.y) == (field.x, field.y) else tile for tile in game.world.tiles))
    game.scenario.world = game.world
    game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership,
                                        game.visibility, only_owner=game.human_player)
    save(session.controller, path)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
