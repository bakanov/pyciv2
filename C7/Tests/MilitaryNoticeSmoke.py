"""Original Rise of Rome data with deterministic openings for gameplay notices."""
from base64 import b64decode
from dataclasses import replace

from openciv3.city_lifecycle import destroy_city, raze_cities
from openciv3.hydrology import is_water
from openciv3.pcx import Pcx
from openciv3.runtime import services
from openciv3.unit_rules import UnitDomain
from openciv3.visibility import update_visibility
from openciv3.world import Overlay, Tile
from py4godot.classes import gdclass
from py4godot.classes.core import Vector2
from py4godot.classes.Marshalls import Marshalls
from py4godot.classes.Node import Node
from py4godot.classes.Texture2D import Texture2D


@gdclass
class MilitaryNoticeSmoke(Node):
    _attacker: int
    _raid_city: int
    _raiders: tuple[int, int]

    def prepare(self) -> Vector2:
        game = services().pending_game
        assert game is not None
        owner = game.human_player
        rules = game.scenario.rules
        game.turn = 1  # Barbarians skip the first movement phase.
        game.barbarian_activity = 3
        game.players[owner].gold = 75
        for player in game.players:
            player.has_played_current_turn = player.civilization not in (0, owner)
        capital = next(city for city in game.cities if city.owner == owner and city.capital)
        self._raid_city = capital.id
        nearest = min((city for city in game.cities if city.owner == owner), key=lambda city: city.y)
        centers = {(city.x, city.y) for city in game.cities}
        capital_tile = game.world.tile_at(capital.x, capital.y)
        camp_area = game.world.tile_at(nearest.x, nearest.y)
        assert capital_tile is not None and camp_area is not None

        def land(tile: Tile) -> bool:
            return (tile.x, tile.y) not in centers and not is_water(tile) and not rules.terrains[tile.base_terrain].impassable

        raid_origin = next(tile for tile in game.world.neighbors(capital_tile) if land(tile))
        origin, camp = next((origin, tile) for origin in game.world.neighbors(camp_area) if land(origin)
                            for tile in game.world.neighbors(origin) if land(tile))
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=tile.overlays | Overlay.BARBARIAN_CAMP) if tile == camp
            else replace(tile, overlays=tile.overlays & ~Overlay.BARBARIAN_CAMP) if tile == raid_origin
            else tile for tile in game.world.tiles))
        game.scenario.world = game.world
        attacker = next(unit for unit in game.units if unit.owner == owner and rules.units[unit.prototype].attack > 0
                        and rules.units[unit.prototype].domain == UnitDomain.LAND)
        attacker.x, attacker.y = attacker.previous_x, attacker.previous_y = origin.x, origin.y
        attacker.fortified = False
        self._attacker = attacker.id
        self._raiders = game.allocate_unit_id(), game.allocate_unit_id()
        prototype = rules.global_rules[0].basic_barbarian_unit_type
        raiders = [replace(attacker, id=unit_id, prototype=prototype, owner=0, nationality=0,
                           name=rules.units[prototype].name, x=raid_origin.x, y=raid_origin.y,
                           previous_x=raid_origin.x, previous_y=raid_origin.y, movement_remaining=1.0)
                   for unit_id in self._raiders]
        game.units = [attacker, *raiders]
        game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership, game.visibility)
        return Vector2.new3(camp.x - origin.x, camp.y - origin.y)

    def fixed_raid_results(self) -> bool:
        game = services().pending_game
        assert game is not None
        return (game.players[game.human_player].gold == 57
                and any(city.id == self._raid_city for city in game.cities)
                and all(unit.id not in self._raiders for unit in game.units))

    def prepare_enemy_attack(self) -> Vector2:
        game = services().pending_game
        assert game is not None
        enemy = next(city for city in game.cities if city.owner != 0 and city.capital
                     and game.diplomacy.at_war(game.human_player, city.owner))
        raze_cities(game, [city for city in game.cities if city.owner == enemy.owner and city.id != enemy.id])
        game.units[:] = [unit for unit in game.units if unit.owner != enemy.owner]
        attacker = next(unit for unit in game.units if unit.id == self._attacker)
        target = game.world.tile_at(enemy.x, enemy.y)
        assert target is not None
        origin = next(tile for tile in game.world.neighbors(target) if not is_water(tile)
                      and not game.scenario.rules.terrains[tile.base_terrain].impassable)
        attacker.x, attacker.y = attacker.previous_x, attacker.previous_y = origin.x, origin.y
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                            game.ownership, game.visibility)
        return Vector2.new3(enemy.x - origin.x, enemy.y - origin.y)

    def defeat_peaceful_civilization(self) -> str:
        game = services().pending_game
        assert game is not None
        victim = next(city for city in game.cities if city.owner not in (0, game.human_player) and city.capital
                      and not game.diplomacy.at_war(game.human_player, city.owner))
        raze_cities(game, [city for city in game.cities if city.owner == victim.owner and city.id != victim.id])
        game.units[:] = [unit for unit in game.units if unit.owner != victim.owner]
        assert destroy_city(game, victim).defeated == (victim.owner,)
        return game.scenario.civilizations[victim.owner].name

    def matches_portrait(self, texture: Texture2D, mood: str) -> bool:
        runtime = services()
        game = runtime.pending_game
        assert game is not None
        era = game.players[game.human_player].era
        crop = (1 + ('Happy', 'Angry', 'Sad').index(mood) * 150, (era + 1) * 150 - 110, 149, 110)
        path = runtime.media.resolve('Art/SmallHeads/popupMILITARY.pcx')
        assert runtime.settings.civ3_root is not None and path.is_relative_to(runtime.settings.civ3_root)
        width, height, rgba = Pcx.decode(path.read_bytes()).rgba(crop, shadows=False)
        image = texture.get_image()
        return (image.get_width(), image.get_height()) == (width, height) and rgba == b64decode(
            Marshalls.instance().raw_to_base64(image.get_data()))
