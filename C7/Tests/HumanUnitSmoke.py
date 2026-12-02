from dataclasses import replace

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.classes.core import Vector2
from openciv3.runtime import services
from openciv3.hydrology import is_water, land_strip
from openciv3.unit_entry import resolve_entry
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder


@gdclass
class HumanUnitSmoke(Node):
    _unit_id: int
    _target: tuple[int, int]

    def prepare(self) -> Vector2:
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if city.owner == game.human_player)
        unit = next(unit for unit in game.units if unit.owner == game.human_player and (unit.x, unit.y) == (city.x, city.y))
        assert game.scenario.rules.units[unit.prototype].orders & UnitOrder.FORTIFY
        self._unit_id = unit.id
        tile = game.world.tile_at(unit.x, unit.y)
        assert tile is not None
        target = next(tile for tile in game.world.neighbors(tile) if resolve_entry(game, unit, tile).peaceful)
        self._target = target.x, target.y
        return Vector2.new3(unit.x, unit.y)

    def destination(self) -> Vector2:
        return Vector2.new3(*self._target)

    def selected_id(self) -> int:
        return self._unit_id

    def prepare_naval_preview(self) -> Vector2:
        game = services().pending_game
        assert game is not None
        rules = game.scenario.rules
        index, prototype = next((i, item) for i, item in enumerate(rules.units) if item.domain == UnitDomain.SEA)
        prototype = replace(prototype, abilities=prototype.abilities | UnitAbility.SINK_IN_OCEAN)
        game.scenario.rules = replace(rules, units=rules.units[:index] + (prototype,) + rules.units[index + 1:])
        occupied = {(unit.x, unit.y) for unit in game.units}
        origin, target = next((origin, target) for origin in game.world.tiles if is_water(origin)
                              and (origin.x, origin.y) not in occupied
                              for target in game.world.neighbors(origin) if target.base_terrain == 13
                              and (target.x, target.y) not in occupied and not land_strip(game.world, origin, target))
        template = next(unit for unit in game.units if unit.owner == game.human_player)
        ship = replace(template, id=game.allocate_unit_id(), prototype=index, name=prototype.name,
                       x=origin.x, y=origin.y, previous_x=origin.x, previous_y=origin.y, movement_remaining=1)
        game.units.append(ship)
        self._unit_id = ship.id
        self._target = target.x, target.y
        game.visibility[ship.owner].observe(game.world, {(origin.x, origin.y), self._target})
        return Vector2.new3(origin.x, origin.y)

    def hide_naval_destination(self) -> None:
        game = services().pending_game
        assert game is not None
        knowledge = game.visibility[game.human_player]
        knowledge.known.discard(self._target)
        knowledge.visible.discard(self._target)

    def check_state(self, state: str) -> bool:
        game = services().pending_game
        assert game is not None
        unit = next(unit for unit in game.units if unit.id == self._unit_id)
        if state == 'fortified':
            return unit.fortified
        if state == 'awake':
            return not unit.fortified
        if state == 'moved':
            return (unit.x, unit.y) == self._target
        if state == 'skipped':
            return unit.movement_remaining == 0
        return False

    def prepare_worker(self) -> Vector2:
        from openciv3.city_production import create_city_unit
        from openciv3.visibility import update_visibility
        from openciv3.worker_rules import can_work, replaced_improvements
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if city.owner == game.human_player)
        prototype = next(index for index, kind in enumerate(game.scenario.rules.units)
                         if kind.orders & UnitOrder.BUILD_MINE)
        unit = create_city_unit(game, city, prototype)
        center = game.world.tile_at(city.x, city.y)
        assert center is not None
        index = self.mine_job()
        for tile in game.world.neighbors(center):
            unit.x, unit.y = tile.x, tile.y
            if can_work(game, unit, index) and replaced_improvements(tile, game.scenario.rules.worker_jobs[index]):
                self._unit_id = unit.id
                game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility)
                return Vector2.new3(unit.x, unit.y)
        raise ValueError('No irrigated tile near Rome can be mined')

    def mine_job(self) -> int:
        from openciv3.worker_rules import order_key
        game = services().pending_game
        assert game is not None
        return next(index for index, job in enumerate(game.scenario.rules.worker_jobs) if order_key(job) == 'BuildMine')

    def working(self, job: int) -> bool:
        game = services().pending_game
        assert game is not None
        unit = next(unit for unit in game.units if unit.id == self._unit_id)
        return unit.worker_job == job and unit.movement_remaining == 0

    def prepare_settler(self) -> Vector2:
        from openciv3.city_production import create_city_unit
        from openciv3.city_founding import can_found_city
        from openciv3.visibility import update_visibility
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if city.owner == game.human_player)
        prototype = next(index for index, kind in enumerate(game.scenario.rules.units)
                         if kind.orders & UnitOrder.BUILD_CITY)
        unit = create_city_unit(game, city, prototype)
        for tile in sorted(game.world.tiles, key=lambda tile: abs(tile.x-city.x)+abs(tile.y-city.y)):
            unit.x, unit.y = tile.x, tile.y
            if can_found_city(game, unit):
                self._unit_id = unit.id
                self._target = unit.x, unit.y
                game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility)
                return Vector2.new3(unit.x, unit.y)
        raise ValueError('No legal city site')

    def founded(self, name: str) -> bool:
        game = services().pending_game
        assert game is not None
        city = next((city for city in game.cities if (city.x, city.y) == self._target), None)
        valid = city is not None and city.name == name and not any(unit.id == self._unit_id for unit in game.units)
        if valid:
            game.validate()
        return valid

    def human_city(self) -> Vector2:
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if city.owner == game.human_player)
        self._target = city.x, city.y
        return Vector2.new3(city.x, city.y)

    def worked_tile(self) -> Vector2:
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if (city.x, city.y) == self._target)
        point = next(resident.tile_worked for resident in city.residents if resident.tile_worked is not None)
        return Vector2.new3(*point)

    def city_works_tile(self, x: int, y: int) -> bool:
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if (city.x, city.y) == self._target)
        game.validate()
        return any(resident.tile_worked == (x, y) for resident in city.residents)

    def city_stack_fortified(self) -> int:
        game = services().pending_game
        assert game is not None
        return sum(unit.owner == game.human_player and (unit.x, unit.y) == self._target and unit.fortified
                   for unit in game.units)

    def city_abandoned(self) -> bool:
        game = services().pending_game
        assert game is not None
        game.validate()
        tile = game.world.tile_at(*self._target)
        return (tile is not None and bool(tile.ruin)
                and all((city.x, city.y) != self._target for city in game.cities))

    def city_makes_wealth(self) -> bool:
        from openciv3.inflows import Inflow
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if (city.x, city.y) == self._target)
        game.validate()
        return city.producing_inflow == Inflow.WEALTH and city.producing_unit is None and city.producing_building is None

    def prepare_hurry(self) -> int:
        from dataclasses import replace
        from openciv3.hurry_production import hurry_quote
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if (city.x, city.y) == self._target)
        rules = game.scenario.rules
        city.food_stored = 12
        game.scenario.rules = replace(rules,governments=tuple(replace(g,hurrying=2) for g in rules.governments))
        self._hurry_gold = game.players[city.owner].gold
        self._hurry_cost = hurry_quote(game,city)
        return self._hurry_cost.gold

    def check_hurry(self) -> bool:
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if (city.x, city.y) == self._target)
        return (city.shields_stored == self._hurry_cost.shields
                and game.players[city.owner].gold == self._hurry_gold - self._hurry_cost.gold)

    def research_selected(self, technology: int) -> bool:
        game = services().pending_game
        assert game is not None
        player = game.players[game.human_player]
        return bool(player.research_queue and player.research_queue[-1] == technology and player.researching is not None)

    def grant_free_discovery(self) -> None:
        game = services().pending_game
        assert game is not None
        self._known_before_discovery = set().union(*(player.known_technologies for player in game.players))
        game.players[game.human_player].free_technologies = 1

    def discovery_claimed(self, technology: int) -> bool:
        game = services().pending_game
        assert game is not None
        player = game.players[game.human_player]
        game.validate()
        from openciv3.rules import TechnologyEffect
        bonus = bool(game.scenario.rules.technologies[technology].effects & TechnologyEffect.FIRST_DISCOVERY_BONUS
                     and technology not in self._known_before_discovery)
        return technology in player.known_technologies and player.free_technologies == int(bonus)

    def spending_matches(self, science: int, luxury: int) -> bool:
        game = services().pending_game
        assert game is not None
        player = game.players[game.human_player]
        game.validate()
        return (player.science_rate, player.luxury_rate, player.tax_rate) == (science, luxury, 10-science-luxury)

    def city_has_specialist(self) -> bool:
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if (city.x, city.y) == self._target)
        resident = city.residents[0]
        game.validate()
        return resident.tile_worked is None and not game.scenario.rules.citizens[resident.citizen_type].default_citizen

    def prepare_route(self) -> Vector2:
        from openciv3.pathfinding import find_path
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if city.owner == game.human_player)
        unit = next(unit for unit in game.units if unit.owner == game.human_player and (unit.x, unit.y) == (city.x, city.y))
        self._unit_id = unit.id
        occupied = {(item.x, item.y) for item in game.cities} | {(item.x, item.y) for item in game.units}
        for tile in game.world.tiles:
            point = (tile.x, tile.y)
            if (point in occupied or abs(tile.x - unit.x) > 6 or abs(tile.y - unit.y) > 8
                    or point not in game.visibility[unit.owner].visible):
                continue
            path = find_path(game,unit,tile)
            if path.reachable and 1.5 <= path.cost <= 3 and resolve_entry(game,unit,tile).peaceful:
                self._target = tile.x,tile.y
                return Vector2.new3(unit.x,unit.y)
        raise ValueError('No multi-turn route in the initial viewport')

    def fortify_route_unit(self) -> None:
        game = services().pending_game
        assert game is not None
        unit = next(unit for unit in game.units if unit.id == self._unit_id)
        unit.fortified = True

    def route_unit_awake_at(self, x: int, y: int) -> bool:
        game = services().pending_game
        assert game is not None
        unit = next(unit for unit in game.units if unit.id == self._unit_id)
        return (unit.x, unit.y) == (x, y) and not unit.fortified and unit.goto_destination is None

    def record_route(self) -> bool:
        game = services().pending_game
        assert game is not None
        unit = next(unit for unit in game.units if unit.id == self._unit_id)
        self._route_position = unit.x,unit.y
        return unit.goto_destination == self._target

    def route_resumed(self) -> bool:
        game = services().pending_game
        assert game is not None
        unit = next(unit for unit in game.units if unit.id == self._unit_id)
        game.validate()
        return (unit.x,unit.y) != self._route_position

    def unit_removed(self) -> bool:
        game = services().pending_game
        assert game is not None
        game.validate()
        return not any(unit.id == self._unit_id for unit in game.units)
