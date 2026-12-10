"""Godot-independent initialized game state shared by controllers and engine code."""
from dataclasses import dataclass, field, replace

from .borders import calculate_ownership
from .building_effects import culture_rates
from .cities import CITY_FOUNDING_LIMIT, VILLAGE_POPULATION_LIMIT, City, built_great_wonders, initialize_cities
from .citizen_allocation import allocate_citizens_result
from .city_roads import connect_city_roads
from .diplomacy import Diplomacy, initialize_diplomacy_state
from .harbor_trade_state import HarborTrade
from .players import Player, initialize_players
from .scenario_model import ScenarioDefinition
from .trade_network import TradeRouteCache
from .units import Unit, initialize_units
from .visibility import TileKnowledge, update_visibility
from .world import WorldMap, resolve_owner
from .history import HistoryRecord
from .victory import VictoryResult


@dataclass(frozen=True)
class CivilizationDefeat:
    owner: int
    was_at_war_with_human: bool


@dataclass
class GameState:
    scenario: ScenarioDefinition
    world: WorldMap
    players: list[Player]
    units: list[Unit]
    cities: list[City]
    ownership: dict[tuple[int, int], int]
    visibility: dict[int, TileKnowledge]
    great_wonders_built: set[int]
    diplomacy: Diplomacy
    human_player: int
    difficulty: int
    seed: int
    year: int
    turn: int = 0
    next_unit_id: int = 0
    cleared_forests: set[tuple[int, int]] = field(default_factory=set)
    next_city_id: int = 0
    barbarian_activity: int = 1  # Legacy BIQ initialization defaults to roaming.
    history: dict[int, list[HistoryRecord]] = field(default_factory=dict)
    game_over: bool = False
    winner: VictoryResult | None = None
    player_order: tuple[int, ...] = ()
    harbor_trade: HarborTrade | None = None
    city_foundings: dict[int, int] = field(default_factory=dict)
    # Runtime seats are restored from the experimental roster when loading a save.
    harbor_learned_owners: frozenset[int] = field(default=frozenset(), init=False, repr=False, compare=False)
    # Turn notifications describe current play and are not part of a saved position.
    civilization_defeats: list[CivilizationDefeat] = field(default_factory=list, init=False, repr=False, compare=False)
    unit_sound_cues: list[tuple[Unit, str]] | None = field(default=None, init=False, repr=False, compare=False)
    # Derive trade routes from the current game after loading.
    trade_route_cache: TradeRouteCache = field(default_factory=TradeRouteCache, init=False, repr=False, compare=False)
    # Saved games resume with their designated human player in control.
    observer_mode: bool = field(default=False, init=False, repr=False, compare=False)
    autopilot_mode: bool = field(default=False, init=False, repr=False, compare=False)
    # Older native checkpoints replay their original settlement rules before resuming.
    legacy_city_founding: bool = field(default=False, init=False, repr=False, compare=False)
    legacy_village_yields: bool = field(default=False, init=False, repr=False, compare=False)
    legacy_village_borders: bool = field(default=False, init=False, repr=False, compare=False)
    legacy_village_planning: bool = field(default=False, init=False, repr=False, compare=False)
    legacy_human_production: bool = field(default=False, init=False, repr=False, compare=False)

    @property
    def automating_player(self) -> bool:
        return self.observer_mode or self.autopilot_mode

    def is_human_controlled(self, player: Player) -> bool:
        return player.human and not self.automating_player

    def players_in_order(self) -> list[Player]:
        if not self.player_order:
            return self.players
        listed = set(self.player_order)
        return [*(self.players[owner] for owner in self.player_order),
                *(player for player in self.players if player.civilization not in listed)]

    def __post_init__(self) -> None:
        for player in self.players:
            if not player.barbarian:
                self.history.setdefault(player.civilization, [])
        self.next_city_id = max(self.next_city_id, max((city.id for city in self.cities), default=-1) + 1)
        self.next_unit_id = max(self.next_unit_id, max((unit.id for unit in self.units), default=-1) + 1)
        if not self.city_foundings:
            self.city_foundings = infer_city_foundings(self)

    def will_found_village(self, owner: int) -> bool:
        return not self.legacy_city_founding and self.city_foundings.get(owner, 0) >= CITY_FOUNDING_LIMIT

    def plans_village(self, owner: int) -> bool:
        return not self.legacy_village_planning and self.will_found_village(owner)

    def uses_village_economy(self, city: City) -> bool:
        return city.is_village and not self.legacy_village_yields

    def allocate_city_id(self) -> int:
        self.next_city_id = max(self.next_city_id, max((city.id for city in self.cities), default=-1) + 1)
        result = self.next_city_id
        self.next_city_id += 1
        return result

    def allocate_unit_id(self) -> int:
        _, unit_id = self.allocate_unit_id_state()
        return unit_id

    def allocate_unit_id_state(self) -> tuple["GameState", int]:
        self.next_unit_id = max(self.next_unit_id, max((unit.id for unit in self.units), default=-1) + 1)
        result = self.next_unit_id
        self.next_unit_id += 1
        return self, result

    @classmethod
    def from_scenario(cls, definition: ScenarioDefinition) -> "GameState":
        generated = definition.world is None
        barbarian_activity = 1  # Authored maps use the C# BIQ import default.
        if generated:
            from .new_game import generate_scenario_map
            definition, barbarian_activity = generate_scenario_map(definition)
        world_map = definition.world
        assert world_map is not None
        # Own selection metadata: reopening/changing a setup draft must not alter
        # the civilization or difficulty recorded in an already initialized game.
        scenario = replace(definition, portrait_paths=dict(definition.portrait_paths))
        players = initialize_players(scenario)
        diplomacy, players = initialize_diplomacy_state(scenario.options, players)
        units = initialize_units(scenario, expansionist_scout=generated and not scenario.slots)
        cities = initialize_cities(scenario)
        world = connect_city_roads(world_map, cities, players, scenario.rules)
        scenario.world = world
        rates = culture_rates(cities, players, world, scenario.rules, scenario.options.start_year)
        ownership = calculate_ownership(world, cities, 13, rates)
        cities = allocate_citizens_result(scenario, cities, players, ownership)
        visibility = {player.civilization: TileKnowledge() for player in players}
        revealed = {(tile.x, tile.y) for tile in world.tiles if scenario.options.map_visible or tile.fog_of_war != 0}
        if revealed:
            for owner, knowledge in visibility.items():
                visibility[owner] = knowledge.reveal(world, revealed)
        visibility = update_visibility(world, cities, units, scenario.rules, ownership, visibility)
        state = cls(scenario, world, players, units, cities, ownership, visibility,
                    built_great_wonders(cities, scenario), diplomacy, next(player.civilization for player in players if player.human),
                    next(i for i, level in enumerate(scenario.difficulties) if level.name == scenario.selected_difficulty),
                    scenario.seed, scenario.options.start_year, barbarian_activity=barbarian_activity)
        state.validate()
        # Import after the state type is defined: economy helpers consume it.
        from .citizen_moods import recalculate_all_moods_state
        from .naval_risk import movement_allowance
        from .unit_turns import skip_initial_unit_turns
        for unit in state.units:
            unit.movement_remaining = float(movement_allowance(state, unit))
        skip_initial_unit_turns(state)
        return recalculate_all_moods_state(state)

    def validate(self) -> None:
        from .treasure import is_treasure

        if self.harbor_trade is not None:
            self.harbor_trade.validate(len(self.players), len(self.scenario.rules.resources))

        if len(set(self.player_order)) != len(self.player_order) or any(
                not 0 <= owner < len(self.players) for owner in self.player_order):
            raise ValueError('Invalid saved player order')
        if [player.civilization for player in self.players] != list(range(len(self.players))):
            raise ValueError("Player indices must match civilization indices")
        if [player.civilization for player in self.players if player.human] != [self.human_player]:
            raise ValueError("Game must contain exactly the selected human player")
        winner = self.winner
        if winner is not None and (
                not self.game_over or not 0 < winner.owner < len(self.players)
                or not self.players[winner.owner].included
                or (winner.turn is not None and not 0 <= winner.turn <= self.turn)):
            raise ValueError('Invalid saved victory result')
        if any(player.cities_lost < 0 or player.victory_points < 0 for player in self.players):
            raise ValueError('Conquered city counts and victory points must be nonnegative')
        if any(player.anarchy_until < 0 for player in self.players):
            raise ValueError('Anarchy deadlines must be nonnegative')
        if any(not 0 <= owner < len(self.players) or not 1 <= count <= CITY_FOUNDING_LIMIT
               for owner, count in self.city_foundings.items()):
            raise ValueError('Invalid city founding counts')
        units_by_id = {unit.id: unit for unit in self.units}
        if len(units_by_id) != len(self.units) or any(unit.id < 0 for unit in self.units):
            raise ValueError("Unit IDs must be unique and nonnegative")
        cities_by_id = {city.id: city for city in self.cities}
        if len(cities_by_id) != len(self.cities) or any(city.id < 0 for city in self.cities):
            raise ValueError("City IDs must be unique and nonnegative")
        centers = {(city.x, city.y) for city in self.cities}
        worked: set[tuple[int, int]] = set()
        for city in self.cities:
            city.validate_production(len(self.scenario.rules.units), len(self.scenario.rules.buildings))
            if city.is_village and (city.size > VILLAGE_POPULATION_LIMIT or city.disorder):
                raise ValueError('Invalid village population or disorder')
            if any(item.unit_production_progress < 0 for item in city.buildings):
                raise ValueError('Building unit production progress cannot be negative')
            if city.size and self.ownership.get((city.x, city.y)) != city.id:
                raise ValueError(f"City {city.id} does not own its center")
            for resident in city.residents:
                if resident.city != city.id:
                    raise ValueError("Resident refers to the wrong city")
                point = resident.tile_worked
                if point is None:
                    if self.scenario.rules.citizens[resident.citizen_type].default_citizen:
                        raise ValueError("Default citizen has no assigned tile")
                    continue
                if point in worked or point in centers:
                    raise ValueError("Worked tile is duplicated or contains a city")
                owner = self.ownership.get(point)
                if owner is None or owner not in cities_by_id or cities_by_id[owner].owner != city.owner:
                    raise ValueError("Resident works foreign or unowned territory")
                worked.add(point)
        for unit in self.units:
            if unit.transported_by is not None:
                transport = units_by_id.get(unit.transported_by)
                if transport is None or transport.id == unit.id or transport.owner != unit.owner or (transport.x, transport.y) != (unit.x, unit.y):
                    raise ValueError("Unit has invalid transport reference")
                seen = {unit.id}
                ancestor = transport
                while True:
                    if ancestor.id in seen:
                        raise ValueError("Transport references contain a cycle")
                    seen.add(ancestor.id)
                    if ancestor.transported_by is None:
                        break
                    parent = units_by_id.get(ancestor.transported_by)
                    if parent is None:
                        raise ValueError("Unit has invalid transport reference")
                    ancestor = parent
            passengers = sum(other.transported_by == unit.id and not is_treasure(self, other) for other in self.units)
            if passengers > self.scenario.rules.units[unit.prototype].capacity:
                raise ValueError("Transport capacity exceeded")
            if unit.escorting is not None:
                settler = units_by_id.get(unit.escorting)
                if settler is None or settler.owner != unit.owner or settler.settler_mission is None or settler.settler_mission.escort != unit.id:
                    raise ValueError("Invalid reciprocal escort assignment")
            mission = unit.settler_mission
            if mission is not None:
                if mission.remaining_steps and (
                        mission.goal != 'build_city' or mission.remaining_steps[-1] != mission.destination):
                    raise ValueError("Settler route does not lead to its founding site")
                if mission.escort is not None:
                    escort = units_by_id.get(mission.escort)
                    if escort is None or escort.owner != unit.owner or escort.escorting != unit.id:
                        raise ValueError("Invalid reciprocal escort assignment")
            if not 0 <= unit.owner < len(self.players) or self.world.tile_at(unit.x, unit.y) is None:
                raise ValueError("Unit has invalid ownership or position")
            if (unit.x, unit.y) not in self.visibility[unit.owner].visible:
                raise ValueError("Unit owner cannot see its unit")


def infer_city_foundings(game: GameState) -> dict[int, int]:
    """Count authored cities and recover surviving foundations in older saves."""
    counts: dict[int, int] = {}
    placed = game.world.cities
    for location in placed:
        owner = resolve_owner(location.owner_kind, location.owner, game.scenario.assigned_civilizations,
                              len(game.players))
        if owner is not None and location.size > 0:
            counts[owner] = min(CITY_FOUNDING_LIMIT, counts.get(owner, 0) + 1)
    for city in game.cities:
        if city.id >= len(placed) and not city.is_village and city.size > 0:
            # Founding adds the first culture entry even at zero culture. A
            # conquest adds the new owner's entry without removing the old one.
            founder = next(iter(city.culture), city.owner)
            counts[founder] = min(CITY_FOUNDING_LIMIT, counts.get(founder, 0) + 1)
    return counts
