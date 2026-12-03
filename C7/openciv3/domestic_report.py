"""Domestic advisor snapshots using the same calculations as turn processing."""
from dataclasses import dataclass
from .cities import CitizenMood
from .citizen_moods import laborer_moods
from .city_economy import CityFood, CityProduction, city_food, city_production, city_commerce, city_maintenance
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology
from .player_economy import PlayerCommerce, player_commerce
from .trade_network import TradeNetwork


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
    ongoing: bool

    @property
    def production_caption(self) -> str:
        if not self.production_name:
            return 'No production selected'
        turns = self.production.turns
        status = 'Stalled'
        if self.ongoing:
            status = 'Ongoing'
        elif self.production.population_needed is not None:
            status = f'Needs pop. {self.production.population_needed}'
        elif turns is not None:
            status = '1 turn' if turns == 1 else f'{turns} turns'
        return f'{self.production_name}\n{status}'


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
    corruption = corruption_levels(game, owner=owner)
    network = TradeNetwork(game, owner=owner)
    rows: list[DomesticCity] = []
    for city in game.cities:
        if city.owner != owner:
            continue
        fraction = corruption[city.id]
        commerce = city_commerce(game, city, fraction, hydro)
        production_name = ""
        if city.producing_unit is not None:
            production_name = rules.units[city.producing_unit].name
        elif city.producing_building is not None:
            production_name = rules.buildings[city.producing_building].name
        else:
            production_name = city.producing_inflow.value if city.producing_inflow is not None else ''
        moods = laborer_moods(game, city, fraction, network.luxury_count(city), hydro)
        residents: list[tuple[int, CitizenMood]] = []
        laborer = 0
        for resident in city.residents:
            mood = resident.mood
            if rules.citizens[resident.citizen_type].default_citizen:
                mood = moods[laborer]
                laborer += 1
            residents.append((resident.citizen_type, mood))
        rows.append(DomesticCity(city.id, city.name, city.x, city.y,
            city_food(game, city, hydro), city_production(game, city, fraction, hydro), production_name,
            commerce.corrupted, commerce.taxes + commerce.beakers + commerce.happiness,
            commerce.beakers, commerce.taxes, city_maintenance(game, city),
            moods.count(CitizenMood.HAPPY), moods.count(CitizenMood.CONTENT), tuple(residents),
            city.producing_inflow is not None))
    return DomesticReport(rules.governments[player.government].name, player.gold,
                          player.science_rate, player.luxury_rate, player_commerce(game, player, hydro=hydro), tuple(rows))
