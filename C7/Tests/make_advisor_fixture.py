"""Create a campaign with visible and hidden cities and established trade terms."""

from dataclasses import replace
from pathlib import Path
import sys

from civ3_console import native_api
from openciv3.cities import CityBuilding
from openciv3.deal_lifecycle import register_deal_state
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.savegame import save

from make_trade_fixture import create_trade_session


def main(path: Path) -> None:
    session, _ = native_api.execute(create_trade_session(), "end")
    session, _ = native_api.execute(session, "research automatic")
    game = session.game
    owner = game.human_player
    china = next(civ.index for civ in game.scenario.civilizations if civ.name == "China")
    rome = next(city for city in game.cities if city.owner == owner)
    beijing = next(city for city in game.cities if city.owner == china)
    nearby = next(city for city in game.cities if city.owner not in (owner, china))
    nearby.name = "Visible City"
    point = nearby.x, nearby.y
    knowledge = game.visibility[owner]
    knowledge.reveal(game.world, {point})
    knowledge.visible.add(point)
    assert (beijing.x, beijing.y) not in knowledge.visible
    for city, name in ((rome, "The Pyramids"), (beijing, "The Hanging Gardens")):
        index = next(i for i, building in enumerate(game.scenario.rules.buildings) if building.name == name)
        city.buildings.append(CityBuilding(index, city.owner, game.year))
        game.great_wonders_built.add(index)
    game.players[owner].gold = 37
    for deal in (
        RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.RIGHT_OF_PASSAGE, DealDirection.EXCHANGE,
                      start=game.turn),
        RecurringDeal(DealType.GOLD, DealKind.GOLD_PER_TURN, DealDirection.INBOUND, gold=7, start=game.turn),
        RecurringDeal(DealType.LUXURY, DealKind.LUXURY_PER_TURN, DealDirection.OUTBOUND,
                      resource="Silks", start=game.turn),
    ):
        game = register_deal_state(game, owner, china, deal)
    session.controller.game = game
    save(session.controller, path)

    airport = next(i for i, building in enumerate(game.scenario.rules.buildings) if building.name == "Airport")
    for city in (rome, beijing):
        city.buildings.append(CityBuilding(airport, city.owner, game.year))
    silk = next(i for i, resource in enumerate(game.scenario.rules.resources) if resource.name == "Silks")
    game.world = replace(game.world, tiles=tuple(
        replace(tile, resource=silk) if (tile.x, tile.y) == (rome.x, rome.y)
        else replace(tile, resource=-1) if tile.resource == silk else tile
        for tile in game.world.tiles))
    game.scenario.world = game.world
    save(session.controller, path.with_stem(path.stem + "-connected"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
