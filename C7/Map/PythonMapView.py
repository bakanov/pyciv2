from collections import defaultdict, deque
from heapq import heappop, heappush
from math import log10
from random import uniform
from time import monotonic
from typing import cast
from py4godot.classes import gdclass
from py4godot.classes.Input import Input
from py4godot.classes.Node import Node
from py4godot.classes.Node2D import Node2D
from py4godot.classes.Texture2D import Texture2D
from py4godot.classes.core import Color, Rect2, Vector2

from Map.UnitPlayback import AnimationStage, RunningUnit, plan_animation, plan_unit_move
from openciv3.scenario_model import REVERSE_CAPTURE_THE_FLAG, VICTORY_POINT_SCORING
from openciv3.air_missions import rebase_destination
from openciv3.bombardment import bombard_target
from strategy.grid import axis_delta, distance
from openciv3.atlas import crop_region
from openciv3.godot_media import (
    load_border_texture, load_city_texture, load_descriptor, load_map_animation_frames, load_player_rgb,
    load_texture, load_trajectory_frame, load_unit_frame, unit_media,
)
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
from openciv3.naval_risk import SINKING_FLAGS, hazardous_waters, safe_sea_travel
from openciv3.pathfinding import find_goto_path
from openciv3.map_view import MapCamera, terrain_draws
from openciv3.media import TextureSpec
from openciv3.runtime import services
from openciv3.river_render import river_draws
from openciv3.resource_render import resource_draws
from openciv3.terrain_features import feature_draws
from openciv3.improvement_render import improvement_draws
from openciv3.fog_render import fog_draws
from openciv3.border_render import border_draws, player_colors
from openciv3.city_render import city_draws
from openciv3.unit_render import displayed_unit_owner, original_unit_art, unit_draws
from openciv3.unit_entry import EntryIntent, resolve_entry
from openciv3.unit_indicators import UnitIndicators, indicators
from openciv3.unit_animation import AnimationReplay, CombatReplay, UnitActionReplay, UnitAnimation, UnitMoveReplay, facing, frame_at
from openciv3.unit_rules import UnitOrder
from openciv3.city_labels import CityLabel, city_labels
from openciv3.city_economy import worked_tile_yields
from openciv3.citizen_orders import workable_tiles
from openciv3.rules import Yield
from openciv3.world import Overlay, WorldMap


@gdclass
class PythonMapView(Node2D):
    _camera: MapCamera
    _sheets: list[Texture2D]
    _draw_count: int = 0
    _river_count: int = 0
    _rivers: dict[str, Texture2D]
    _resources: Texture2D
    _resource_count: int = 0
    _features: dict[str, Texture2D]
    _feature_count: int = 0
    _improvement_count: int = 0
    _fog: Texture2D
    _fog_count: int = 0
    _border_count: int = 0
    _city_count: int = 0
    _unit_count: int = 0
    _unit_sprite_count: int = 0
    _route_target: tuple[int, int] | None = None
    _route_steps: tuple[tuple[int, int], ...] = ()
    _route_turns: int = -1
    _route_encounter: bool = False
    _route_hazards: frozenset[tuple[int, int]] = frozenset()
    _selected_unit: int = -1
    _tile_info_target: tuple[int, int] | None = None
    _tile_info_covered: frozenset[tuple[int, int]] = frozenset()
    _tile_info_labels: frozenset[tuple[int, int]] = frozenset()
    _cursor_locations: list[tuple[float, float]]
    _cursor_loaded: bool = False
    _cursor_placement_dirty: bool = False
    _animations: UnitAnimation
    _animation_frames: dict[int, int]
    _animation_stages: deque[AnimationStage]
    _running_units: dict[int, RunningUnit]
    _pending_unit_sounds: list[tuple[float, str, float, float]]
    _playing_replay: AnimationReplay | None = None
    _animation_stage_started: float = 0.0
    _animation_time: float = 0.0
    _last_animation_redraw: float = 0.0
    _animations_active: bool = False
    _animations_enabled: bool = True
    _rendering_unit_animations: bool = False
    _movement_led: Texture2D
    _labels: dict[int, CityLabel]
    _map_text: Node
    _capital_star: Texture2D
    _label_colors: dict[int, Color]
    _colors: dict[int, int]

    _bombard_unit: int = -1
    _bombard_hover: tuple[int, int] | None = None
    _bombard_cursor_allowed: bool | None = None
    _rebase_unit: int = -1
    _assignment_city: int = -1
    _assignment_tiles: frozenset[tuple[int, int]] = frozenset()
    _assignment_occupied: frozenset[tuple[int, int]] = frozenset()
    _assignment_yields: dict[tuple[int, int], Yield]
    _assignment_unpenalized: dict[tuple[int, int], Yield]
    _assignment_icons: tuple[Texture2D, ...]
    _show_grid: bool = False
    _show_coordinates: bool = False
    _show_undiscovered_resources: bool = False

    def _ready(self) -> None:
        game = services().pending_game
        if game is None:
            raise ValueError("Map view requires an initialized game")
        self._show_grid = services().settings.boolean('Preferences', 'ShowGrid', False)
        self._animations_enabled = services().settings.boolean('Preferences', 'AnimateUnits', True)
        self._animations = UnitAnimation()
        self._animation_stages = deque()
        self._running_units = {}
        self._pending_unit_sounds = []
        self._animation_frames = {}
        self._animation_time = self._last_animation_redraw = monotonic()
        self._cursor_locations = []
        self._cursor_loaded = False
        self._colors = player_colors(game.players)
        self._map_text = self.get_node('LabelFont')
        self._capital_star = load_texture('icons.capital_star')
        self._movement_led = load_texture('ui.unit_control.movement_indicators')
        self._label_colors = {owner: Color.new4(*(value / 255 for value in load_player_rgb(index)), 192 / 255)
                              for owner, index in self._colors.items()}
        self.refresh_city_labels()
        world = game.world
        size = self.get_viewport_rect().size
        self._camera = MapCamera(world.width, world.height, world.wrap_x, world.wrap_y, size.x, size.y)
        catalog = services().media
        self._sheets = [load_descriptor(TextureSpec(path, shadows=False), catalog)
                        for path in catalog.base_terrain_paths()]
        self._features = {}
        self._fog = load_texture("terrain.fog_of_war")
        self._rivers = {key: load_texture(key) for key in ("terrain.river", "terrain.river_delta")}
        resources = catalog.textures["resources"]
        assert isinstance(resources, dict)
        large = resources["large"]
        assert isinstance(large, dict)
        resource_extra = large["extra_data"]
        assert isinstance(resource_extra, dict) and isinstance(resource_extra["path"], str)
        self._resources = load_descriptor(TextureSpec(resource_extra["path"], shadows=False), catalog)
        owner = game.human_player
        city = max((city for city in game.cities if city.owner == owner and city.size > 0),
                   key=lambda city: city.capital, default=None)
        if city is not None:
            self._camera.center_on(city.x, city.y)
        else:
            prototypes = game.scenario.rules.units
            unit = max((unit for unit in game.units if unit.owner == owner and unit.hit_points > 0),
                       key=lambda unit: bool(prototypes[unit.prototype].orders & UnitOrder.BUILD_CITY), default=None)
            if unit is not None:
                self._camera.center_on(unit.x, unit.y)
        self.queue_redraw()

    def _process(self, _delta: float) -> None:
        self._place_selection_cursors()
        animate = self.unit_animations_enabled()
        if animate != self._rendering_unit_animations:
            self._rendering_unit_animations = animate
            self.queue_redraw()
        # Godot caps frame delta during slow rendering. Original clips use elapsed time.
        self._animation_time = monotonic()
        if self._animations_active and self._animation_time - self._last_animation_redraw >= 0.05:
            self._last_animation_redraw = self._animation_time
            self.queue_redraw()

    def _place_selection_cursors(self) -> None:
        if not self._cursor_placement_dirty:
            return
        self._cursor_placement_dirty = False
        layer = self.get_node('SelectionCursors')
        if self._cursor_locations and not self._cursor_loaded:
            for frame in load_map_animation_frames('cursor'):
                layer.call('add_frame_texture', frame)
            self._cursor_loaded = True
        layer.call('show_cursors', len(self._cursor_locations))
        for index, (x, y) in enumerate(self._cursor_locations):
            layer.call('place_cursor', index, x, y, self._camera.zoom)

    def pan(self, dx: float, dy: float) -> None:
        self._camera.set_location(self._camera.x + dx, self._camera.y + dy)
        self.queue_redraw()

    def zoom_at(self, zoom: float, x: float, y: float) -> None:
        self._camera.set_zoom(zoom, x, y)
        self.queue_redraw()

    def camera_zoom(self) -> float:
        return self._camera.zoom

    def adjust_zoom(self, delta: float, x: float, y: float) -> None:
        self.zoom_at(self._camera.zoom + delta, x, y)

    def draw_count(self) -> int:
        return self._draw_count

    def river_count(self) -> int:
        return self._river_count

    def refresh_city_labels(self) -> None:
        game = services().pending_game
        if game is not None:
            self._labels = city_labels(game)
            self.queue_redraw()

    def city_label_text(self, city_id: int) -> str:
        label = self._labels[city_id]
        return label.name + '\n' + label.production

    def show_bombard_targets(self, unit_id: int) -> None:
        self._bombard_unit = unit_id
        if unit_id < 0:
            self._bombard_hover = None
            self.clear_bombard_cursor()
        self.queue_redraw()

    def update_bombard_hover(self, x: float, y: float) -> None:
        game = services().pending_game
        if game is None or self._bombard_unit < 0:
            return
        unit = next((unit for unit in game.units if unit.id == self._bombard_unit), None)
        tile = game.world.tile_at(*self._camera.pick(x, y))
        allowed = unit is not None and tile is not None and bombard_target(game, unit, tile) is not None
        if allowed != self._bombard_cursor_allowed:
            key = 'ui.cursor.bombard' if allowed else 'ui.cursor.bombard_deny'
            texture = load_texture(key)
            hotspot = Vector2.new3(texture.get_width() / 2, texture.get_height() / 2)
            Input.instance().set_custom_mouse_cursor(texture, 0, hotspot)
            self._bombard_cursor_allowed = allowed
        point = (tile.x, tile.y) if allowed and tile is not None else None
        if point != self._bombard_hover:
            self._bombard_hover = point
            self.queue_redraw()

    def clear_bombard_cursor(self) -> None:
        if self._bombard_cursor_allowed is not None:
            Input.instance().call('set_custom_mouse_cursor', None)
            self._bombard_cursor_allowed = None

    def show_rebase_targets(self, unit_id: int) -> None:
        self._rebase_unit = unit_id
        self.queue_redraw()

    def show_city_assignments(self, city_id: int) -> None:
        game = services().pending_game
        if game is None:
            return
        city = next((item for item in game.cities if item.id == city_id), None)
        if city is None:
            self.hide()
            return
        if not hasattr(self, '_assignment_icons'):
            self._assignment_icons = tuple(load_texture('icons.' + key)
                                           for key in ('food', 'shield', 'commerce', 'wasted_shield'))
        self._assignment_tiles = frozenset((tile.x, tile.y) for tile in workable_tiles(game, city)) | {(city.x, city.y)}
        self._assignment_occupied = frozenset(resident.tile_worked for other in game.cities if other.id != city.id
                                              for resident in other.residents if resident.tile_worked is not None)
        hydro = Hydrology.from_world(game.world)
        self._assignment_yields = {(tile.x, tile.y): value for tile, value in worked_tile_yields(game, city, hydro)}
        government = game.scenario.rules.governments[game.players[city.owner].government]
        self._assignment_unpenalized = {(tile.x, tile.y): value for tile, value in
            worked_tile_yields(game, city, hydro, apply_tile_penalty=False)} if government.tile_penalty else {}
        if self._assignment_city != city_id:
            view = self.get_viewport_rect().size
            camera = self._camera
            camera.viewport_width, camera.viewport_height = view.x, view.y
            camera.zoom = 0.85
            camera.set_location((city.x + 1) * 64 * camera.zoom - view.x / 2,
                                (city.y + 1) * 32 * camera.zoom - view.y / 2, absolute=True)
        self._animations_enabled = False
        self._show_grid = False
        self.set_process(False)
        self._assignment_city = city_id
        self.show()
        self.refresh_city_labels()

    def toggle_grid(self) -> bool:
        self._show_grid = not self._show_grid
        settings = services().settings
        settings.set('Preferences', 'ShowGrid', self._show_grid)
        settings.save()
        self.queue_redraw()
        return self._show_grid

    def toggle_coordinates(self) -> None:
        self._show_coordinates = not self._show_coordinates
        self.queue_redraw()

    def toggle_camera_zoom(self) -> None:
        camera = self._camera
        self.zoom_at(0.5 if camera.zoom == 1 else 1.0,
                     camera.viewport_width / 2, camera.viewport_height / 2)

    def toggle_undiscovered_resources(self) -> None:
        self._show_undiscovered_resources = not self._show_undiscovered_resources
        self.queue_redraw()

    def unit_animations_enabled(self) -> bool:
        return (self._animations_enabled and not services().observer_mode
                and not Input.instance().is_action_pressed('enable_temp_animations'))

    def play_queued_animations(self) -> bool:
        runtime = services()
        game = runtime.pending_game
        enabled = self.unit_animations_enabled()
        if game is not None and game.unit_sound_cues:
            cues, game.unit_sound_cues = game.unit_sound_cues, []
            if enabled:
                for unit, action in cues:
                    try:
                        self._play_unit_sound(original_unit_art(game, unit, unit_media().pedia), action)
                    except (OSError, ValueError):
                        continue
        if game is None or not enabled:
            self._pending_unit_sounds.clear()
            runtime.animation_replays.clear()
            runtime.ai_move_replays.clear()
            if self._running_units:
                self._running_units.clear()
                self.queue_redraw()
            if self._playing_replay is not None:
                self._animation_stages.clear()
                self._end_replay()
            return False
        now = monotonic()
        if self._pending_unit_sounds and self._pending_unit_sounds[0][0] <= now:
            audio = self.get_node('/root/GlobalAudioManager')
            while self._pending_unit_sounds and self._pending_unit_sounds[0][0] <= now:
                _, path, pitch, volume = heappop(self._pending_unit_sounds)
                audio.call('play_sample', 'Sfx', path, pitch, volume)
        self._update_running_units(game)
        if self._animation_stages:
            if monotonic() - self._animation_stage_started < self._animation_stages[0].duration:
                return True
            self._animation_stages.popleft()
            if self._animation_stages:
                self._start_animation_stage()
                return True
            self._end_replay()
        while runtime.animation_replays:
            replay = runtime.animation_replays.popleft()
            self._animation_stages.extend(plan_animation(game, replay, unit_media()))
            if self._animation_stages:
                self._playing_replay = replay
                if isinstance(replay, CombatReplay):
                    origin = replay.attacker.x, replay.attacker.y
                    self.ensure_tile_in_view(*(origin if origin in replay.visible else replay.target))
                elif isinstance(replay, UnitActionReplay) or replay.unit.owner == game.human_player:
                    self.ensure_tile_in_view(*replay.point)
                self._start_animation_stage()
                return True
        return False

    def _update_running_units(self, game: GameState) -> None:
        pending = services().ai_move_replays
        running = self._running_units
        if not pending and not running:
            return
        units = {unit.id: unit for unit in game.units}
        now = monotonic()
        for unit_id, run in tuple(running.items()):
            unit = units.get(unit_id)
            if unit is None or now - run.started >= run.sprite.duration or not run.replay.matches(unit):
                del running[unit_id]
                self.queue_redraw()
        for unit_id, replay in pending.items():
            unit = units.get(unit_id)
            if unit is not None and replay.matches(unit):
                sprite = plan_unit_move(game, replay, unit_media())
                running[unit_id] = RunningUnit(replay, sprite, monotonic())
                self._play_unit_sound(sprite.art, 'RUN')
                self.queue_redraw()
        pending.clear()

    def _play_unit_sound(self, art: str, action: str) -> None:
        start = monotonic()
        for cue in unit_media().sound_cues(art, action):
            pitch = max(0.01, 1 + uniform(*cue.speed_percent) / 100)
            gain = uniform(*cue.volume_percent) / 100
            if gain <= 0:
                continue
            volume = 20 * log10(gain)
            if cue.delay > 0:
                heappush(self._pending_unit_sounds, (start + cue.delay, cue.path, pitch, volume))
            else:
                self.get_node('/root/GlobalAudioManager').call('play_sample', 'Sfx', cue.path, pitch, volume)

    def _start_animation_stage(self) -> None:
        self._animation_stage_started = monotonic()
        for sprite in self._animation_stages[0].units:
            if sprite.action in ('ATTACK1', 'BUILD', 'DEATH', 'VICTORY', 'RUN'):
                self._play_unit_sound(sprite.art, sprite.action)
        effect = self._animation_stages[0].effect
        if effect is not None:
            _, sound = unit_media().trajectory(effect)
            if sound:
                self.get_node('/root/GlobalAudioManager').call('play_path', 'Sfx', sound)
        self.queue_redraw()

    def _end_replay(self) -> None:
        self._playing_replay = None
        self.queue_redraw()

    def unit_playback_action(self, unit_id: int) -> str:
        if self._animation_stages:
            for sprite in self._animation_stages[0].units:
                if sprite.unit.id == unit_id:
                    return sprite.action
        return 'RUN' if unit_id in self._running_units else ''

    def combat_effect(self) -> str:
        return (self._animation_stages[0].effect or '') if self._animation_stages else ''

    def toggle_animations(self) -> None:
        self._animations_enabled = not self._animations_enabled
        settings = services().settings
        settings.set('Preferences', 'AnimateUnits', self._animations_enabled)
        settings.save()
        self.queue_redraw()

    def map_options(self) -> str:
        grid = 'On' if self._show_grid else 'Off'
        resources = 'On' if self._show_undiscovered_resources else 'Off'
        animations = 'On' if self._animations_enabled else 'Off'
        return (f'Grid (Ctrl+G): {grid}\nZoom (Z): {self._camera.zoom:.0%}\n'
                f'Unit animations: {animations}\nUndiscovered resources: {resources}')

    def minimap_view(self) -> Rect2:
        camera = self._camera
        width, height = camera.width * 64 * camera.zoom, camera.height * 32 * camera.zoom
        left, top = camera.x / width, camera.y / height
        if camera.wrap_x:
            left %= 1
        if camera.wrap_y:
            top %= 1
        return Rect2.new4(left, top, camera.viewport_width / width, camera.viewport_height / height)

    def center_tile(self, x: int, y: int) -> None:
        self._camera.center_on(x, y)
        self.queue_redraw()

    def ensure_tile_in_view(self, x: int, y: int) -> None:
        if not services().observer_mode and self._camera.center_if_outside_focus(x, y):
            self.queue_redraw()

    def clear_route_preview(self) -> None:
        self._route_target = None
        self._route_steps = ()
        self._route_turns = -1
        self._route_encounter = False
        self._route_hazards = frozenset()
        self.queue_redraw()

    def preview_route(self, x: float, y: float) -> int:
        game = services().pending_game
        if game is None:
            return 0
        unit = next((u for u in game.units if u.id == self._selected_unit
                     and u.owner == game.human_player), None)
        tile = game.world.tile_at(*self._camera.pick(x, y))
        if unit is None or tile is None:
            self.clear_route_preview()
            return 0
        point = (tile.x, tile.y)
        if point != self._route_target:
            self._route_target = point
            path = find_goto_path(game, unit, tile)
            self._route_steps = ((unit.x, unit.y), *path.steps) if path.reachable and path.steps else ()
            self._route_turns, stops = path.estimate(game, unit)
            self._route_encounter = (point in game.visibility[unit.owner].visible and resolve_entry(game, unit, tile) in (
                EntryIntent.FIGHT, EntryIntent.WAR_DECLARATION, EntryIntent.NOTICE_CITY,
                EntryIntent.NOTICE_UNIT, EntryIntent.NOTICE_ALLIANCE))
            kind = game.scenario.rules.units[unit.prototype]
            self._route_hazards = frozenset()
            if stops and kind.abilities & SINKING_FLAGS:
                safe_sea = safe_sea_travel(game, unit.owner)
                known = game.visibility[unit.owner].known
                self._route_hazards = frozenset(stop for stop in stops
                    if stop in known and (target := game.world.tile_at(*stop)) is not None
                    and hazardous_waters(kind, target, safe_sea=safe_sea))
            self.queue_redraw()
        return max(0, len(self._route_steps) - 1)

    def route_preview_turns(self) -> int:
        return self._route_turns

    def route_preview_shipwreck_risk(self) -> bool:
        return bool(self._route_hazards)

    def select_unit(self, unit_id: int) -> None:
        self.clear_route_preview()
        self._selected_unit = unit_id
        self.queue_redraw()

    def tile_at_screen(self, x: float, y: float) -> Vector2:
        tx, ty = self._camera.pick(x, y)
        return Vector2.new3(tx, ty)

    def tile_screen_position(self, x: int, y: int) -> Vector2:
        return Vector2.new3(*self._camera.screen_position(x, y))

    def set_tile_info_focus(self, tile_x: int, tile_y: int, screen_x: float, screen_y: float) -> None:
        self._tile_info_target = (tile_x, tile_y)
        x, y = self._camera.pick(screen_x, screen_y)
        self._tile_info_covered = frozenset(((x, y), (x - 1, y + 1), (x, y + 2), (x + 1, y + 1)))
        self._tile_info_labels = frozenset(((x - 1, y - 1), (x, y - 2), (x + 1, y - 1)))
        self.queue_redraw()

    def clear_tile_info_focus(self) -> None:
        if self._tile_info_target is not None:
            self._tile_info_target = None
            self._tile_info_covered = self._tile_info_labels = frozenset()
            self.queue_redraw()

    def animation_frame(self, unit_id: int) -> int:
        return self._animation_frames.get(unit_id, -1)

    def unit_count(self) -> int:
        return self._unit_count

    def unit_sprite_count(self) -> int:
        return self._unit_sprite_count

    def city_count(self) -> int:
        return self._city_count

    def border_count(self) -> int:
        return self._border_count

    def fog_count(self) -> int:
        return self._fog_count

    def improvement_count(self) -> int:
        return self._improvement_count

    def feature_count(self) -> int:
        return self._feature_count

    def resource_count(self) -> int:
        return self._resource_count

    def _draw(self) -> None:
        runtime = services()
        game = runtime.pending_game
        if game is None or not hasattr(self, "_sheets"):
            return
        self._cursor_locations.clear()
        self._cursor_placement_dirty = True
        size = self.get_viewport_rect().size
        self._camera.viewport_width, self._camera.viewport_height = size.x, size.y
        knowledge = runtime.map_knowledge(game)
        observer = runtime.observer_mode
        draws = terrain_draws(game.world, self._camera, knowledge.known)
        self._draw_count = len(draws)
        scale = self._camera.zoom
        for draw in draws:
            source = Rect2.new4(*crop_region("terrain", draw.sprite))
            target = Rect2.new4(draw.x, draw.y, 128 * scale * 1.001, 64 * scale * 1.001)
            self.draw_texture_rect_region(self._sheets[draw.sheet], target, source, Color.new4(1, 1, 1, 1))
        rivers = river_draws(game.world, self._camera, knowledge.known)
        self._river_count = len(rivers)
        for river in rivers:
            source = Rect2.new4(river.sprite % 4 * 128, river.sprite // 4 * 64, 128, 64)
            target = Rect2.new4(river.x, river.y, 128 * scale, 64 * scale)
            self.draw_texture_rect_region(self._rivers[river.texture], target, source, Color.new4(1, 1, 1, 1))
        features = feature_draws(game.world, self._camera, knowledge.known,
                                 known_terrain=knowledge.known_terrain)
        self._feature_count = len(features)
        for feature in features:
            sprite = feature.sprite
            if sprite.texture not in self._features:
                self._features[sprite.texture] = load_texture(sprite.texture)
            source = Rect2.new4(sprite.column * 128, sprite.row * sprite.height, 128, sprite.height)
            target = Rect2.new4(feature.x, feature.y, 128 * scale, sprite.height * scale)
            self.draw_texture_rect_region(self._features[sprite.texture], target, source, Color.new4(1, 1, 1, 1))
        improvements = improvement_draws(game.world, self._camera, game.seed,
            knowledge.known_overlays, {(city.x, city.y) for city in game.cities},
            ruins=frozenset(knowledge.known_ruins),
            draw_order=game.scenario.rules.global_rules[0].improvement_draw_order)
        self._improvement_count = len(improvements)
        for improvement in improvements:
            if improvement.texture not in self._features:
                self._features[improvement.texture] = load_texture(improvement.texture)
            source = Rect2.new4(*improvement.source)
            target = Rect2.new4(improvement.x, improvement.y, improvement.source[2] * scale, improvement.source[3] * scale)
            self.draw_texture_rect_region(self._features[improvement.texture], target, source, Color.new4(1, 1, 1, 1))
        resources = resource_draws(game.world, self._camera, game.scenario.rules.resources,
                                   game.players[game.human_player].known_technologies,
                                   knowledge.known, show_undiscovered=observer or self._show_undiscovered_resources)
        self._resource_count = len(resources)
        for resource in resources:
            source = Rect2.new4(*crop_region("resource", resource.icon))
            target = Rect2.new4(resource.x, resource.y, 50 * scale, 50 * scale)
            self.draw_texture_rect_region(self._resources, target, source, Color.new4(1, 1, 1, 1))

        if game.scenario.options.victory_flags & (VICTORY_POINT_SCORING | REVERSE_CAPTURE_THE_FLAG):
            badge = Color.new4(0.98, 0.78, 0.28, 0.95)
            for tile, marker_x, marker_y in self._camera.visible_tiles(game.world):
                if tile.victory_point and (tile.x, tile.y) in knowledge.known:
                    marker_cx, marker_cy = self._camera.screen_position(marker_x, marker_y)
                    self.draw_arc(Vector2.new3(marker_cx, marker_cy - 16 * scale), max(4, 9 * scale), 0, 6.283185307,
                                  5, badge, 2.0, True)
        borders = border_draws(game.world, self._camera, game.cities, game.ownership, knowledge.known)
        self._border_count = len(borders)
        for border in borders:
            texture = load_border_texture(border.direction, border.hilly, self._colors[border.owner])
            target = Rect2.new4(border.x, border.y, 128 * scale, 72 * scale)
            self.draw_texture_rect(texture, target, False, Color.new4(1, 1, 1, 1))
        cities = city_draws(game, self._camera, observer=observer, covered=self._tile_info_covered)
        self._city_count = len(cities)
        for city in cities:
            details = city.graphics
            texture = load_city_texture(details.size_rank, details.era, details.walls)
            target = Rect2.new4(city.x, city.y, 166 * scale, 95 * scale)
            self.draw_texture_rect(texture, target, False, Color.new4(1, 1, 1, 1))
        cities_by_id = {city.id: city for city in game.cities}
        self._animations_active = False
        for city_draw in cities:
            label = self._labels[city_draw.city]
            city_model = cities_by_id[city_draw.city]
            center_x = city_draw.x + 83 * scale
            center_y = city_draw.y + 47.5 * scale
            if not self._tile_info_labels or self._camera.pick(center_x, center_y) not in self._tile_info_labels:
                self._draw_city_label(label, self._label_colors[city_model.owner], center_x, center_y + 24 * scale, scale)
            if city_model.disorder:
                disorder_frames = load_map_animation_frames('disorder')
                # The C# SpriteFrames plays at 5 FPS with half-duration frames.
                texture = disorder_frames[int(self._animation_time * 10) % len(disorder_frames)]
                width, height = texture.get_width() * scale, texture.get_height() * scale
                target = Rect2.new4(center_x - width / 2, center_y - 32 * scale - height / 2, width, height)
                self.draw_texture_rect(texture, target, False, Color.new4(1, 1, 1, 1))
                self._animations_active = True
        replay = self._playing_replay
        moving_unit = replay.unit.id if isinstance(replay, UnitMoveReplay) else None
        units_by_id = {unit.id: unit for unit in game.units}
        animate = self.unit_animations_enabled()
        running_units = {
            unit_id: run for unit_id, run in self._running_units.items()
            if (live := units_by_id.get(unit_id)) is not None and run.replay.matches(live)
        } if animate else {}
        units = unit_draws(game, self._camera, unit_media().pedia, selected=self._selected_unit,
                          observer=observer, moving_unit=moving_unit, running_units=running_units.keys(),
                          covered=self._tile_info_covered)
        self._unit_count = len(units)
        self._unit_sprite_count = 0
        self._animations.prune(set(units_by_id))
        self._animations_active |= replay is not None
        self._animation_frames = {}
        if isinstance(replay, CombatReplay):
            actors = (replay.attacker, replay.defender, replay.bombarder)
            participants = {unit.id for unit in actors if unit is not None}
            positions = {(unit.x, unit.y) for unit in actors if unit is not None} & replay.visible
            units = [draw for draw in units if draw.unit not in participants
                     and (units_by_id[draw.unit].x, units_by_id[draw.unit].y) not in positions]
        elif isinstance(replay, UnitActionReplay):
            units = [draw for draw in units if (units_by_id[draw.unit].x, units_by_id[draw.unit].y) != replay.point]
        run_positions: dict[int, tuple[float, float]] = {}
        for unit in units:
            model = units_by_id[unit.unit]
            x, y = unit.x, unit.y
            run = running_units.get(unit.unit)
            if run is None:
                job = game.scenario.rules.worker_jobs[model.worker_job] if model.worker_job is not None else None
                pose = self._animations.pose(model, self._animation_time, job)
                action, direction = pose.action, facing(model, game.world)
                animation = unit_media().animation(unit.art, action)
                frames = len(animation.animations[0])
                index, active = frame_at(pose, self._animation_time, frames, animation.speed, animate=animate)
            else:
                world = game.world
                age = max(0.0, self._animation_time - run.started)
                remaining = max(0.0, 1.0 - age / run.sprite.duration)
                dx = axis_delta(model.x, run.replay.origin[0], world.width, world.wrap_x)
                dy = axis_delta(model.y, run.replay.origin[1], world.height, world.wrap_y)
                x -= dx * 64 * scale * remaining
                y -= dy * 32 * scale * remaining
                run_positions[unit.unit] = x, y
                action, direction = run.sprite.action, run.sprite.direction
                index, active = run.sprite.frame(age), remaining > 0
            if unit.unit == self._selected_unit:
                self._cursor_locations.append((x, y))
            self._animations_active |= active
            self._animation_frames[unit.unit] = index
            self._draw_unit_sprite(unit.art, action, direction, index, unit.owner, x, y, scale)
        if self._animation_stages:
            self._draw_animation(game, self._animation_stages[0])
        # Draw status after every sprite so overlapping units cannot cover it.
        for unit_draw in units:
            x, y = run_positions.get(unit_draw.unit, (unit_draw.x, unit_draw.y))
            status = indicators(game, units_by_id[unit_draw.unit], x, y, scale, unit_draw.stack_size)
            self._draw_unit_status(status)
        width, height = self._fog.get_width() / 9, self._fog.get_height() / 9
        visible = knowledge.visible | replay.visible if replay is not None else knowledge.visible
        fog = () if observer else fog_draws(game.world, self._camera, knowledge.known, visible,
                                            target=self._tile_info_target, sprite_width=width, sprite_height=height)
        self._fog_count = len(fog)
        for fog_draw in fog:
            source = Rect2.new4(fog_draw.column * width, fog_draw.row * height, width * 0.999, height * 0.999)
            target = Rect2.new4(fog_draw.x, fog_draw.y, width * scale, height * scale)
            self.draw_texture_rect_region(self._fog, target, source, Color.new4(1, 1, 1, 1))

        if self._bombard_unit >= 0:
            self._draw_bombard_range(game)
        elif self._rebase_unit >= 0:
            targeting_unit = units_by_id.get(self._rebase_unit)
            if targeting_unit is not None:
                marker = Color.new4(0.3, 0.8, 1.0, 0.9)
                for tile, x, y in self._camera.visible_tiles(game.world):
                    if rebase_destination(game, targeting_unit, tile) is None:
                        continue
                    cx, cy = self._camera.screen_position(x, y)
                    self.draw_arc(Vector2.new3(cx, cy), max(5, 17 * scale), 0, 6.283185307, 24,
                                  marker, 2.0, True)

        if self._route_target is not None:
            self._draw_route(game.world, self._route_target)

        if self._assignment_city >= 0:
            self._draw_city_assignments(game.world, knowledge.known)

        if self._show_grid:
            color = Color.new4(0.2, 0.2, 0.2, 0.6)
            coordinates = observer and self._show_coordinates
            font_size = max(1, round(16 * scale))
            label_color = Color.new4(0.95, 0.25, 0.15, 1)
            for tile, x, y in self._camera.visible_tiles(game.world):
                if (tile.x, tile.y) not in knowledge.known:
                    continue
                cx, cy = self._camera.screen_position(x, y)
                top = Vector2.new3(cx, cy - 32 * scale)
                self.draw_line(Vector2.new3(cx - 64 * scale, cy), top, color, 1.0)
                self.draw_line(top, Vector2.new3(cx + 64 * scale, cy), color, 1.0)
                if coordinates:
                    self._map_text.call('draw_centered_text', f'{tile.x},{tile.y}', Vector2.new3(cx, cy),
                                        font_size, label_color, False)

    def _draw_bombard_range(self, game: GameState) -> None:
        unit = next((unit for unit in game.units if unit.id == self._bombard_unit), None)
        if unit is None:
            return
        world = game.world
        attack_range = game.scenario.rules.units[unit.prototype].bombardment_range
        red = Color.new4(200 / 255, 0, 0, 225 / 255)
        for tile, x, y in self._camera.visible_tiles(world):
            if distance(world, unit, tile) <= attack_range:
                cx, cy = self._camera.screen_position(x, y)
                self._draw_bombard_tile(cx, cy, 0, red)
                if (tile.x, tile.y) == self._bombard_hover:
                    self._draw_bombard_tile(cx, cy, 10, red)

    def _draw_bombard_tile(self, x: float, y: float, inset: int, color: Color) -> None:
        width = (64 - inset) * self._camera.zoom
        height = width / 2
        left, right = Vector2.new3(x - width, y), Vector2.new3(x + width, y)
        top, bottom = Vector2.new3(x, y - height), Vector2.new3(x, y + height)
        self.draw_line(left, top, color, 1.0)
        self.draw_line(top, right, color, 1.0)
        self.draw_line(right, bottom, color, 1.0)
        self.draw_line(bottom, left, color, 1.0)

    def _draw_route(self, world: WorldMap, target: tuple[int, int]) -> None:
        camera = self._camera
        scale = camera.zoom
        positions: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        for tile, x, y in camera.visible_tiles(world):
            positions[tile.x, tile.y].append((x, y))
        red = Color.new4(1, 0, 0, 1)
        adjacent_encounter = self._route_encounter and len(self._route_steps) <= 2
        if not adjacent_encounter:
            for start, finish in zip(self._route_steps, self._route_steps[1:]):
                dx = axis_delta(finish[0], start[0], world.width, world.wrap_x)
                dy = axis_delta(finish[1], start[1], world.height, world.wrap_y)
                for x, y in positions.get(start, ()):
                    origin = Vector2.new3(*camera.screen_position(x, y))
                    end = Vector2.new3(*camera.screen_position(x + dx, y + dy))
                    self.draw_line(origin, end, red, max(1.0, scale), True)
        for point in self._route_hazards:
            for x, y in positions.get(point, ()):
                self.draw_circle(Vector2.new3(*camera.screen_position(x, y)), max(2, 5 * scale), red)
        copies = positions.get(target)
        if not copies:
            return
        frames = load_map_animation_frames('cursor')
        cursor = frames[min(1, len(frames) - 1)]
        width, height = cursor.get_width() * scale, cursor.get_height() * scale
        white = Color.new4(1, 1, 1, 1)
        for x, y in copies:
            cx, cy = camera.screen_position(x, y)
            self.draw_texture_rect(cursor, Rect2.new4(cx - width / 2, cy - height / 2, width, height), False, white)
            if self._route_turns >= 0 and not adjacent_encounter:
                self._map_text.call('draw_centered_text', str(self._route_turns), Vector2.new3(cx, cy),
                                    max(1, round(20 * scale)), white, True)

    def _draw_unit_sprite(self, art: str, action: str, direction: str, index: int, owner: int,
                          x: float, y: float, scale: float) -> None:
        frame = load_unit_frame(art, action, direction, index)
        target = Rect2.new4(x + frame.left * scale, y + frame.top * scale, frame.width * scale, frame.height * scale)
        self.draw_texture_rect(frame.base, target, False, Color.new4(1, 1, 1, 1))
        tint = Color.new4(*(value / 255 for value in load_player_rgb(self._colors[owner])), 1)
        self.draw_texture_rect(frame.clothing, target, False, tint)
        self._unit_sprite_count += 1

    def _draw_unit_status(self, status: UnitIndicators) -> None:
        if status.background is not None:
            self.draw_rect(Rect2.new4(*status.background), Color.new4(0, 0, 0, 1))
        color = Color.new4(*(value / 255 for value in status.health_color), 1)
        for rect in status.health:
            self.draw_rect(Rect2.new4(*rect), color)
        if status.fortified is not None:
            self.draw_rect(Rect2.new4(*status.fortified), Color.new4(1, 1, 1, 1), False, status.line_width)
        if status.movement is not None and status.movement_source is not None:
            self.draw_texture_rect_region(self._movement_led, Rect2.new4(*status.movement),
                Rect2.new4(*status.movement_source), Color.new4(1, 1, 1, 1))
        for x, y, width, height in status.stack:
            self.draw_rect(Rect2.new4(x, y + height, width, height), Color.new4(75/255, 75/255, 75/255, 1))
            self.draw_rect(Rect2.new4(x, y, width, height), Color.new4(1, 1, 1, 1))

    def _draw_animation(self, game: GameState, stage: AnimationStage) -> None:
        scale = self._camera.zoom
        age = max(0.0, self._animation_time - self._animation_stage_started)
        tiles = self._camera.visible_tiles(game.world)
        stats: list[UnitIndicators] = []
        for fighter in stage.units:
            unit = fighter.unit
            index = fighter.frame(age)
            for tile, x, y in tiles:
                if (tile.x, tile.y) != (unit.x, unit.y):
                    continue
                sx, sy = self._camera.screen_position(x, y)
                if fighter.destination is not None:
                    progress = min(1.0, age / fighter.duration)
                    dx = axis_delta(fighter.destination[0], unit.x, game.world.width, game.world.wrap_x)
                    dy = axis_delta(fighter.destination[1], unit.y, game.world.height, game.world.wrap_y)
                    sx += progress * dx * 64 * scale
                    sy += progress * dy * 32 * scale
                if unit.id == self._selected_unit:
                    self._cursor_locations.append((sx, sy))
                owner = displayed_unit_owner(game, unit, observer=game.observer_mode)
                self._draw_unit_sprite(fighter.art, fighter.action, fighter.direction, index, owner, sx, sy, scale)
                self._animation_frames[unit.id] = index
                stats.append(indicators(game, unit, sx, sy, scale, 1))
        for status in stats:
            self._draw_unit_status(status)
        if stage.effect is not None and isinstance(self._playing_replay, CombatReplay):
            clip, _ = unit_media().trajectory(stage.effect)
            index = min(len(clip.animations[0]) - 1, int(max(0.0, age) * 1_000 / max(1, clip.speed)))
            frame = load_trajectory_frame(stage.effect, index)
            for tile, x, y in tiles:
                if (tile.x, tile.y) == self._playing_replay.target:
                    sx, sy = self._camera.screen_position(x, y)
                    target = Rect2.new4(sx - frame.width * scale / 2, sy - frame.height * scale / 2,
                                        frame.width * scale, frame.height * scale)
                    self.draw_texture_rect(frame.base, target, False, Color.new4(1, 1, 1, 1))
                    self.draw_texture_rect(frame.clothing, target, False, Color.new4(1, 1, 1, 1))

    def _draw_city_assignments(self, world: WorldMap, known: set[tuple[int, int]]) -> None:
        scale = self._camera.zoom
        outline = Color.new4(1, 1, 1, 0.95)
        occupied = Color.new4(0.65, 0.46, 0.34, 1)
        penalty_color = Color.new4(0.9, 0.12, 0.12, 1)
        for tile, x, y in self._camera.visible_tiles(world):
            point = tile.x, tile.y
            if point not in known:
                continue
            cx, cy = self._camera.screen_position(x, y)
            if point not in self._assignment_tiles:
                self._map_text.call('draw_city_tile_shade', Vector2.new3(cx, cy), scale)
                continue
            blocked = point in self._assignment_occupied
            for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                neighbor = world.tile_at(tile.x + dx, tile.y + dy)
                if neighbor is None or (neighbor.x, neighbor.y) not in self._assignment_tiles:
                    self.draw_line(Vector2.new3(cx + dx * 64 * scale, cy),
                                   Vector2.new3(cx, cy + dy * 32 * scale), outline, 1.5, True)
                if blocked:
                    self.draw_line(Vector2.new3(cx + dx * 57 * scale, cy),
                                   Vector2.new3(cx, cy + dy * 28 * scale), occupied, 3.0, True)
            value = self._assignment_yields.get(point)
            if value is not None:
                food, shields, commerce, spoiled = self._assignment_icons
                full = self._assignment_unpenalized.get(point, value)
                icons = [(spoiled, False)] if tile.overlays & Overlay.POLLUTION else (
                    [(food, False)] * value.food + [(food, True)] * (full.food - value.food)
                    + [(shields, False)] * value.shields + [(shields, True)] * (full.shields - value.shields)
                    + [(commerce, False)] * value.commerce + [(commerce, True)] * (full.commerce - value.commerce))
                total_width = sum(icon.get_width() for icon, _ in icons)
                if total_width > 0:
                    icon_scale = scale * min(1.0, 110 / total_width)
                    left = cx - total_width * icon_scale / 2
                    for icon, crossed_out in icons:
                        size = icon.get_size()
                        width, height = size.x * icon_scale, size.y * icon_scale
                        top = cy - height / 2
                        self.draw_texture_rect(icon, Rect2.new4(left, top, width, height), False, outline)
                        if crossed_out:
                            self.draw_line(Vector2.new3(left, top), Vector2.new3(left + width, top + height), penalty_color, 2, True)
                            self.draw_line(Vector2.new3(left, top + height), Vector2.new3(left + width, top), penalty_color, 2, True)
                        left += width

    def _draw_city_label(self, label: CityLabel, color: Color, center_x: float, y: float, scale: float) -> None:
        text_width = max(60.0, float(self._map_text.call('text_width', label.name, 11)),
                         float(self._map_text.call('text_width', label.production, 11))) + 8
        height = 32.0
        width = text_width + 24 + (24 if label.capital else 0)
        x = center_x - width * scale / 2
        self.draw_rect(Rect2.new4(x, y, width * scale, height * scale), Color.new4(64/255, 64/255, 64/255, 192/255))
        self.draw_rect(Rect2.new4(x, y, 24 * scale, height * scale), color)
        self.draw_rect(Rect2.new4(x + 24 * scale, y + 16 * scale, text_width * scale, scale), color)
        white = Color.new4(1, 1, 1, 1)
        population_color = Color.new4(1, 0, 0, 1) if label.starving else white
        self._map_text.call('draw_map_text', label.population, Vector2.new3(x, y + 23 * scale),
                            24 * scale, max(1, round(18 * scale)), population_color)
        for line, text in enumerate((label.name, label.production)):
            self._map_text.call('draw_map_text', text, Vector2.new3(x + 28 * scale, y + (12 + 16 * line) * scale),
                                (text_width - 8) * scale, max(1, round(11 * scale)), white)
        if label.capital:
            star_x = x + (24 + text_width) * scale
            self.draw_rect(Rect2.new4(star_x, y, 24 * scale, height * scale), color)
            self.draw_texture_rect(self._capital_star, Rect2.new4(star_x + 3 * scale, y + 7 * scale,
                                   18 * scale, 18 * scale), False, white)

    def _exit_tree(self) -> None:
        self.clear_bombard_cursor()
        self._sheets = []
        self._rivers = {}
        self._features = {}
        for name in ('_resources', '_fog', '_movement_led', '_capital_star', '_assignment_icons'):
            if hasattr(self, name):
                delattr(self, name)
