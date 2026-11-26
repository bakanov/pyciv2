"""Domestic advisor snapshots using the same calculations as turn processing."""
from dataclasses import dataclass
from .cities import CitizenMood
from .city_economy import CityFood, CityProduction, city_food, city_production, city_commerce, city_maintenance
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology
from .player_economy import PlayerCommerce, player_commerce


@dataclass(frozen=True)
class DomesticCity:
    id: int
    name: str
    x: int
    y: int
    food: CityFood
    production: CityProduction
    production_name: str
    corrupted: int
    useful_commerce: int
    beakers: int
    taxes: int
    maintenance: int
    happy: int
    content: int
    residents: tuple[tuple[int, CitizenMood], ...]


@dataclass(frozen=True)
class DomesticReport:
    government: str
    treasury: int
    science_rate: int
    luxury_rate: int
    commerce: PlayerCommerce
    cities: tuple[DomesticCity, ...]

    @property
    def city_income(self) -> int:
        c = self.commerce
        return c.corrupted + c.taxes + c.beakers + c.happiness + c.wealth

    @property
    def income(self) -> int:
        c = self.commerce
        return self.city_income + c.specialist_taxes + c.from_other_civilizations + c.interest

    @property
    def expenses(self) -> int:
        c = self.commerce
        return c.corrupted + c.beakers + c.happiness + c.to_other_civilizations + c.maintenance + c.unit_support


def domestic_report(game: GameState, owner: int) -> DomesticReport:
    player = game.players[owner]
    rules = game.scenario.rules
    hydro = Hydrology.from_world(game.world)
    corruption = corruption_levels(game)
    rows: list[DomesticCity] = []
    for city in game.cities:
        if city.owner != owner:
            continue
        commerce = city_commerce(game, city, corruption[city.id], hydro)
        if city.producing_unit is not None:
            production_name = rules.units[city.producing_unit].name
        elif city.producing_building is not None:
            production_name = rules.buildings[city.producing_building].name
        else:
            production_name = city.producing_inflow.value if city.producing_inflow is not None else ''
        citizens = [resident for resident in city.residents if rules.citizens[resident.citizen_type].default_citizen]
        rows.append(DomesticCity(city.id, city.name, city.x, city.y,
            city_food(game, city, hydro), city_production(game, city, corruption[city.id], hydro), production_name,
            commerce.corrupted, commerce.taxes + commerce.beakers + commerce.happiness,
            commerce.beakers, commerce.taxes, city_maintenance(game, city),
            sum(resident.mood == CitizenMood.HAPPY for resident in citizens),
            sum(resident.mood == CitizenMood.CONTENT for resident in citizens),
            tuple((resident.citizen_type, resident.mood) for resident in city.residents)))
    return DomesticReport(rules.governments[player.government].name, player.gold,
                          player.science_rate, player.luxury_rate, player_commerce(game, player), tuple(rows))
