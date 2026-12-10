"""Human city production commands with turn and ownership validation."""
from dataclasses import dataclass, replace
from typing import Literal

from .cities import City, Resident
from .city_economy import city_production, production_forecast
from .corruption import corruption_levels
from .production_cost import city_building_cost, city_unit_cost
from .citizen_orders import CitizenAssignment, assignments, assignments_at, assign_citizen_at_state, assign_citizen_state, assign_city_tile
from .hydrology import Hydrology
from .inflows import Inflow, WealthRule
from .hurry_production import HurryQuote, hurry_quote, hurry_production_state
from .production_eligibility import can_build, can_train
from .trade_network import TradeNetwork
from .turn_controller import TurnController
from .unit_rules import UnitStrategy


@dataclass(frozen=True)
class CityRequest:
    city: int
    turn: int


@dataclass(frozen=True)
class ProductionOption:
    kind: Literal['unit', 'building', 'wealth']
    index: int
    name: str


@dataclass(frozen=True)
class ProductionDetails:
    caption: str
    cost: int | None
    estimate: str
    population_needed: int | None = None

    def label(self) -> str:
        if self.cost is not None:
            estimate = self.estimate if self.population_needed is None else f'needs population {self.population_needed}'
            return f'{self.caption} · {self.cost} shields · {estimate}'
        return f'{self.caption} · {self.estimate}' if self.estimate else self.caption


@dataclass
class HumanCities:
    controller: TurnController

    def _city_at(self, x: int, y: int) -> City | None:
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        if tile is None:
            return None
        return next((city for city in game.cities if (city.x, city.y) == (tile.x, tile.y)), None)

    def owned_city_at(self, x: int, y: int) -> City | None:
        game = self.controller.game
        city = self._city_at(x, y)
        return city if city is not None and city.owner == game.human_player and city.size > 0 else None

    def city(self, request: CityRequest) -> City:
        game = self.controller.game
        turn = self.controller.human_turn
        city = next((city for city in game.cities if city.id == request.city), None)
        if (game.automating_player or turn is None or turn.defeated or turn.turn != request.turn or game.turn != request.turn
                or game.players[game.human_player].has_played_current_turn
                or city is None or city.owner != game.human_player or city.size <= 0):
            raise ValueError('City management requires an owned city during your current turn')
        return city

    def open(self, x: int, y: int) -> CityRequest:
        game = self.controller.game
        city = self._city_at(x, y)
        if city is None:
            raise ValueError('No city on this tile')
        request = CityRequest(city.id, game.turn)
        self.city(request)
        return request

    def options(self, request: CityRequest) -> tuple[ProductionOption, ...]:
        city = self.city(request)
        if city.is_village:
            return (ProductionOption('wealth', -1, Inflow.WEALTH.value),)
        game = self.controller.game
        network = TradeNetwork(game, owner=city.owner)
        hydro = Hydrology.from_world(game.world)
        units: list[ProductionOption] = []
        prototypes = game.scenario.rules.units
        gameplay_strategies = UnitStrategy.TERRAFORM | UnitStrategy.FLAG
        by_name: dict[str, list[int]] = {}
        for index, unit in enumerate(prototypes):
            if not can_train(game, city, index, network=network):
                continue
            previous = by_name.get(unit.name, [])
            # BIQ data can repeat a unit so the AI can build it for different roles.
            if any((prototypes[other].strategies & gameplay_strategies) == (unit.strategies & gameplay_strategies)
                   and replace(prototypes[other], strategies=unit.strategies, other_strategy=unit.other_strategy) == unit
                   for other in previous):
                continue
            by_name[unit.name] = [*previous, index]
            units.append(ProductionOption('unit', index, unit.name))
        buildings = tuple(ProductionOption('building', index, building.name)
                          for index, building in enumerate(game.scenario.rules.buildings)
                          if can_build(game, city, index, network=network, hydro=hydro))
        if game.scenario.rules.global_rules[0].wealth is WealthRule.UNAVAILABLE:
            return (*units, *buildings)
        return (*units, *buildings, ProductionOption('wealth', -1, Inflow.WEALTH.value))

    def production_labels(self, request: CityRequest,
                          options: tuple[ProductionOption, ...]) -> tuple[str, ...]:
        return tuple(details.label() for details in self.production_details(request, options))

    def production_details(self, request: CityRequest,
                           options: tuple[ProductionOption, ...]) -> tuple[ProductionDetails, ...]:
        city = self.city(request)
        game = self.controller.game
        rules = game.scenario.rules
        useful = city_production(game, city, corruption_levels(game)[city.id]).useful
        details: list[ProductionDetails] = []
        for option in options:
            name = option.name
            cost = 0
            population_cost = 0
            if option.kind == 'unit':
                unit = rules.units[option.index]
                attack = f'{unit.attack} ({unit.bombard_strength})' if unit.bombard_strength else str(unit.attack)
                name = f'{name} [{attack}/{unit.defense}/{unit.movement}]'
                cost = city_unit_cost(game, city, unit)
                population_cost = unit.population_cost
            elif option.kind == 'building':
                building = rules.buildings[option.index]
                cost = city_building_cost(game, city, building)
                population_cost = building.population_cost
            else:
                estimate = ''
                if rules.global_rules[0].wealth is WealthRule.COMMERCE:
                    estimate = ('1 gold per turn' if game.uses_village_economy(city)
                                else 'converts production to gold')
                details.append(ProductionDetails(name, None, estimate))
                continue
            turns, population_needed = production_forecast(city, cost, population_cost, useful)
            estimate = (f'Pop. {population_needed}+' if population_needed is not None
                        else 'stalled' if turns is None else '1 turn' if turns == 1 else f'{turns} turns')
            details.append(ProductionDetails(name, cost, estimate, population_needed))
        return tuple(details)

    def choose(self, request: CityRequest, option: ProductionOption) -> TurnController:
        city = self.city(request)
        # Recompute eligibility: resources, advances, and competing wonders can
        # change while a dialog is open. Invalid choices never alter production.
        if option not in self.options(request):
            raise ValueError('This item can no longer be produced in this city')
        if option.kind == 'unit':
            city = city.select_unit(option.index)
        elif option.kind == 'building':
            city = city.select_building(option.index)
        else:
            city = city.select_inflow(Inflow.WEALTH)
        game = self.controller.game
        city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
        game.cities[city_index] = city
        self.controller.game = game
        return self.controller

    def hurry_cost(self, request: CityRequest) -> HurryQuote:
        return hurry_quote(self.controller.game, self.city(request))

    def hurry(self, request: CityRequest, quote: HurryQuote) -> None:
        self.hurry_state(request, quote)

    def hurry_state(self, request: CityRequest, quote: HurryQuote) -> TurnController:
        city = self.city(request)
        self.controller.game = hurry_production_state(self.controller.game, city, quote)
        return self.controller

    def citizen_choices(self, request: CityRequest, resident: Resident) -> tuple[CitizenAssignment, ...]:
        return assignments(self.controller.game, self.city(request), resident)

    def assign_tile(self, request: CityRequest, x: int, y: int) -> None:
        assign_city_tile(self.controller.game, self.city(request), (x, y))

    def citizen_choices_at(self, request: CityRequest, resident_index: int) -> tuple[CitizenAssignment, ...]:
        return assignments_at(self.controller.game, self.city(request), resident_index)

    def assign_resident_at_state(self, request: CityRequest, resident_index: int,
                                 choice: CitizenAssignment) -> TurnController:
        city = self.city(request)
        self.controller.game = assign_citizen_at_state(self.controller.game, city, resident_index, choice)
        return self.controller

    def assign_resident(self, request: CityRequest, resident: Resident, choice: CitizenAssignment) -> None:
        self.assign_resident_state(request, resident, choice)

    def assign_resident_state(self, request: CityRequest, resident: Resident,
                              choice: CitizenAssignment) -> TurnController:
        city = self.city(request)
        self.controller.game = assign_citizen_state(self.controller.game, city, resident, choice)
        return self.controller
