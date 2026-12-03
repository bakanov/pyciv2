"""Save wonder progress, an expiring Golden Age, and two unit-producing wonders."""

from pathlib import Path
import sys

from civ3_console.native_api import advance, create_session, execute
from openciv3.cities import CityBuilding
from openciv3.city_economy import city_production
from openciv3.corruption import corruption_levels
from openciv3.savegame import save


def main(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for fixture in ("wonder", "expiry", "scheduled"):
        session, _ = advance(create_session("Rome", "Chieftain"))
        for command in ("select 0", "found Rome", "research Pottery", "economy 10 0"):
            session, _ = execute(session, command)
        game = session.game
        city = game.cities[0]
        if fixture == "wonder":
            buildings = game.scenario.rules.buildings
            wall = next(index for index, kind in enumerate(buildings) if kind.name == "The Great Wall")
            colossus = next(index for index, kind in enumerate(buildings) if kind.name == "The Colossus")
            city.buildings.append(CityBuilding(colossus, city.owner, game.year))
            game.great_wonders_built.add(colossus)
            city.select_building(wall)
            production = city_production(game, city, corruption_levels(game)[city.id])
            assert production.cost is not None
            city.shields_stored = production.cost - 2 * production.useful
        elif fixture == "expiry":
            game.players[game.human_player].golden_age_turns = 1
        else:
            buildings = game.scenario.rules.buildings
            for name in ("The Statue of Zeus", "Knights Templar"):
                index = next(i for i, building in enumerate(buildings) if building.name == name)
                progress = buildings[index].unit_frequency - 2
                city.buildings.append(CityBuilding(index, city.owner, game.year, unit_production_progress=progress))
                game.great_wonders_built.add(index)
        save(session.controller, directory / f"{fixture}.c7py", overwrite=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
