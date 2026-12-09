"""Save a small harbor campaign for the Godot exchange smoke test."""

from dataclasses import replace
from pathlib import Path
import sys

from make_trade_fixture import create_trade_session
from openciv3.cities import CityBuilding
from openciv3.harbor_trade import enable_harbor_trade
from openciv3.savegame import save
from openciv3.world import Overlay


def make_harbor_game(destination: Path) -> None:
    session = create_trade_session()
    game = session.game
    city = next(city for city in game.cities if city.owner == game.human_player)
    catalog = game.scenario.rules
    for name in ('Marketplace', 'Harbor'):
        index = next(i for i, building in enumerate(catalog.buildings) if building.name == name)
        city.buildings.append(CityBuilding(index, city.owner, game.year))
    iron = next(index for index, resource in enumerate(catalog.resources) if resource.name == 'Iron')
    player = game.players[city.owner]
    player.known_technologies.add(catalog.resources[iron].prerequisite)
    player.gold = 180
    center = game.world.tile_at(city.x, city.y)
    assert center is not None
    worked = {resident.tile_worked for resident in city.residents}
    coast = next((tile.x, tile.y) for tile in game.world.neighbors(center) if (tile.x, tile.y) not in worked)
    game.world = replace(game.world, tiles=tuple(
        replace(tile, base_terrain=11, overlay_terrain=11, overlays=Overlay(0), resource=-1)
        if (tile.x, tile.y) == coast else replace(tile, resource=-1)
        if tile.resource == iron and game.ownership.get((tile.x, tile.y)) == city.id else tile
        for tile in game.world.tiles))
    game.scenario.world = game.world
    enable_harbor_trade(game)
    save(session.controller, destination)


if __name__ == '__main__':
    make_harbor_game(Path(sys.argv[1]))
