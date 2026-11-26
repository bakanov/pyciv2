from typing import cast
from py4godot.classes import gdclass
from py4godot.classes.Font import Font
from py4godot.classes.Label import Label
from py4godot.classes.Input import Input
from py4godot.classes.Node2D import Node2D
from py4godot.classes.Texture2D import Texture2D
from py4godot.classes.core import Color, Rect2, Vector2

from openciv3.scenario_model import VICTORY_POINT_SCORING
from openciv3.air_missions import rebase_destination
from openciv3.bombardment import bombard_target
from strategy.grid import axis_delta
from openciv3.atlas import crop_region
from openciv3.godot_media import load_descriptor, load_texture, load_border_texture, load_city_texture, load_player_rgb, load_unit_frame, unit_media
from openciv3.naval_risk import SINKING_FLAGS, hazardous_waters, safe_sea_travel
from openciv3.pathfinding import find_path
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
from openciv3.unit_render import unit_draws
from openciv3.unit_rules import UnitAbility
from openciv3.unit_indicators import indicators
from openciv3.unit_animation import Pose, UnitAnimation, facing, facing_toward, frame_at
from openciv3.city_labels import CityLabel, city_labels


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
    _route_target: tuple[int, int] | None = None
    _route_steps: frozenset[tuple[int, int]] = frozenset()
    _route_turns: int = -1
    _route_hazards: frozenset[tuple[int, int]] = frozenset()
    _selected_unit: int = -1
    _animations: UnitAnimation
    _animation_frames: dict[int, int]
    _attack_expiration: float = 0.8
    _animation_time: float = 0.0
    _animation_refresh: float = 0.0
    _animations_active: bool = False
    _animations_enabled: bool = True
    _preview_animations: bool = False
    _movement_led: Texture2D
    _labels: dict[int, CityLabel]
    _font: Font
    _capital_star: Texture2D
    _label_colors: dict[int, Color]
    _colors: dict[int, int]

    _bombard_unit: int = -1
    _rebase_unit: int = -1
    _assignment_city: int = -1
    _show_grid: bool = False
    _show_undiscovered_resources: bool = False

    def _ready(self) -> None:
        game = services().pending_game
        if game is None:
            raise ValueError("Map view requires an initialized game")
        self._show_grid = services().settings.boolean('Preferences', 'ShowGrid', False)
        self._animations_enabled = services().settings.boolean('Preferences', 'AnimateUnits', True)
        self._animations = UnitAnimation()
        self._attack_animations: dict[int, tuple[float, tuple[int, int], tuple[int, int]]] = {}
        self._animation_frames = {}
        self._colors = player_colors(game.players)
        self._font = cast(Label, self.get_node('LabelFont')).get_theme_font('font')
        self._capital_star = load_texture('icons.capital_star')
        self._movement_led = load_texture('ui.unit_control.movement_indicators')
        self._label_colors = {owner: Color.new4(*(value / 255 for value in load_player_rgb(index)), 192 / 255)
                              for owner, index in self._colors.items()}
        self.refresh_city_labels()
        world = game.world
        size = self.get_viewport_rect().size
        self._camera = MapCamera(world.width, world.height, world.wrap_x, world.wrap_y, size.x, size.y)
        catalog = services().media
        terrain = catalog.textures["terrain"]
        assert isinstance(terrain, dict)
        base = terrain["base"]
        assert isinstance(base, dict)
        extra = base["extra_data"]
        assert isinstance(extra, dict)
        paths = extra["triple_sheets"]
        assert isinstance(paths, list) and all(isinstance(path, str) for path in paths)
        self._sheets = [load_descriptor(TextureSpec(str(path), shadows=False), catalog) for path in paths]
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
        location = next(((city.x, city.y) for city in game.cities if city.owner == game.human_player),
                        next(((unit.x, unit.y) for unit in game.units if unit.owner == game.human_player), (0, 0)))
        self._camera.center_on(*location)
        self.queue_redraw()

    def _process(self, delta: float) -> None:
        preview = not self._animations_enabled and Input.instance().is_action_pressed('enable_temp_animations')
        if preview != self._preview_animations:
            self._preview_animations = preview
            self.queue_redraw()
        self._animation_time += delta
        self._animation_refresh += delta
        if self._animations_active and self._animation_refresh >= 0.05:
            self._animation_refresh = 0.0
            self.queue_redraw()

    def pan(self, dx: float, dy: float) -> None:
        self._camera.set_location(self._camera.x + dx, self._camera.y + dy)
        self.queue_redraw()

    def zoom_at(self, zoom: float, x: float, y: float) -> None:
        self._camera.set_zoom(zoom, x, y)
        self.queue_redraw()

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
        self.queue_redraw()

    def show_rebase_targets(self, unit_id: int) -> None:
        self._rebase_unit = unit_id
        self.queue_redraw()

    def show_city_assignments(self, city_id: int) -> None:
        self._assignment_city = city_id
        self.queue_redraw()

    def toggle_grid(self) -> bool:
        self._show_grid = not self._show_grid
        settings = services().settings
        settings.set('Preferences', 'ShowGrid', self._show_grid)
        settings.save()
        self.queue_redraw()
        return self._show_grid

    def toggle_camera_zoom(self) -> None:
        camera = self._camera
        self.zoom_at(0.5 if camera.zoom == 1 else 1.0,
                     camera.viewport_width / 2, camera.viewport_height / 2)

    def toggle_undiscovered_resources(self) -> None:
        self._show_undiscovered_resources = not self._show_undiscovered_resources
        self.queue_redraw()

    def play_attack_animation(self, unit_id: int, origin_x: int, origin_y: int, target_x: int, target_y: int) -> None:
        if not (self._animations_enabled or self._preview_animations):
            return
        self._attack_animations[unit_id] = (self._animation_time, (origin_x, origin_y), (target_x, target_y))
        self.queue_redraw()

    def toggle_animations(self) -> None:
        self._animations_enabled = not self._animations_enabled
        self._preview_animations = False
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

    def clear_route_preview(self) -> None:
        self._route_target = None
        self._route_steps = frozenset()
        self._route_turns = -1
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
            path = find_path(game, unit, tile)
            self._route_steps = frozenset(path.steps) if path.reachable else frozenset()
            self._route_turns, stops = path.estimate(game, unit)
            kind = game.scenario.rules.units[unit.prototype]
            self._route_hazards = frozenset()
            if stops and kind.abilities & SINKING_FLAGS:
                safe_sea = safe_sea_travel(game, unit.owner)
                known = game.visibility[unit.owner].known
                self._route_hazards = frozenset(stop for stop in stops
                    if stop in known and (target := game.world.tile_at(*stop)) is not None
                    and hazardous_waters(kind, target, safe_sea=safe_sea))
            self.queue_redraw()
        return len(self._route_steps)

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

    def animation_frame(self, unit_id: int) -> int:
        return self._animation_frames.get(unit_id, -1)

    def unit_count(self) -> int:
        return self._unit_count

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
        game = services().pending_game
        if game is None or not hasattr(self, "_sheets"):
            return
        size = self.get_viewport_rect().size
        self._camera.viewport_width, self._camera.viewport_height = size.x, size.y
        draws = terrain_draws(game.world, self._camera, game.visibility[game.human_player].known)
        self._draw_count = len(draws)
        scale = self._camera.zoom
        for draw in draws:
            source = Rect2.new4(*crop_region("terrain", draw.sprite))
            target = Rect2.new4(draw.x, draw.y, 128 * scale * 1.001, 64 * scale * 1.001)
            self.draw_texture_rect_region(self._sheets[draw.sheet], target, source, Color.new4(1, 1, 1, 1))
        rivers = river_draws(game.world, self._camera, game.visibility[game.human_player].known)
        self._river_count = len(rivers)
        for river in rivers:
            source = Rect2.new4(river.sprite % 4 * 128, river.sprite // 4 * 64, 128, 64)
            target = Rect2.new4(river.x, river.y, 128 * scale, 64 * scale)
            self.draw_texture_rect_region(self._rivers[river.texture], target, source, Color.new4(1, 1, 1, 1))
        knowledge = game.visibility[game.human_player]
        features = feature_draws(game.world, self._camera, game.seed, knowledge.known,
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
            game.visibility[game.human_player].known_overlays, {(city.x, city.y) for city in game.cities},
            ruins=frozenset(game.visibility[game.human_player].known_ruins),
            show_installations=not services().settings.standalone,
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
                                   game.visibility[game.human_player].known,
                                   show_undiscovered=self._show_undiscovered_resources)
        self._resource_count = len(resources)
        for resource in resources:
            source = Rect2.new4(*crop_region("resource", resource.icon))
            target = Rect2.new4(resource.x, resource.y, 50 * scale, 50 * scale)
            self.draw_texture_rect_region(self._resources, target, source, Color.new4(1, 1, 1, 1))

        knowledge = game.visibility[game.human_player]
        if game.scenario.options.victory_flags & VICTORY_POINT_SCORING:
            badge = Color.new4(0.98, 0.78, 0.28, 0.95)
            for tile, marker_x, marker_y in self._camera.visible_tiles(game.world):
                if tile.victory_point and (tile.x, tile.y) in knowledge.known:
                    marker_cx, marker_cy = self._camera.screen_position(marker_x, marker_y)
                    self.draw_arc(Vector2.new3(marker_cx, marker_cy - 16 * scale), max(4, 9 * scale), 0, 6.283185307,
                                  5, badge, 2.0, True)
        borders = border_draws(game.world, self._camera, game.cities, game.ownership, game.seed, knowledge.known)
        self._border_count = len(borders)
        for border in borders:
            texture = load_border_texture(border.direction, border.hilly, self._colors[border.owner])
            target = Rect2.new4(border.x, border.y, 128 * scale, 72 * scale)
            self.draw_texture_rect(texture, target, False, Color.new4(1, 1, 1, 1))
        cities = city_draws(game, self._camera)
        self._city_count = len(cities)
        for city in cities:
            details = city.graphics
            texture = load_city_texture(details.size_rank, details.era, details.walls)
            target = Rect2.new4(city.x, city.y, 166 * scale, 95 * scale)
            self.draw_texture_rect(texture, target, False, Color.new4(1, 1, 1, 1))
        city_owners = {city.id: city.owner for city in game.cities}
        for city_draw in cities:
            label = self._labels[city_draw.city]
            owner = city_owners[city_draw.city]
            self._draw_city_label(label, self._label_colors[owner], city_draw.x + 83 * scale,
                                  city_draw.y + (47.5 + 24) * scale, scale)
        units = unit_draws(game, self._camera, unit_media().pedia, selected=self._selected_unit,
                           standalone=services().settings.standalone)
        self._unit_count = len(units)
        units_by_id = {unit.id: unit for unit in game.units}
        self._animations.prune(set(units_by_id))
        self._animations.prune_motion({draw.unit for draw in units})
        self._animations_active = False
        self._animation_frames = {}
        animate = self._animations_enabled or self._preview_animations
        self._attack_animations = {
            unit_id: cue for unit_id, cue in self._attack_animations.items()
            if animate and unit_id in units_by_id and self._animation_time - cue[0] < self._attack_expiration
        }
        offsets: dict[int, tuple[float, float]] = {}
        for unit in units:
            model = units_by_id[unit.unit]
            job = game.scenario.rules.worker_jobs[model.worker_job] if model.worker_job is not None else None
            pose = self._animations.pose(model, self._animation_time, job.order if job else '',
                                         job_animation=job.animation if job else '')
            previous = model.previous_x, model.previous_y
            run = self._animations.motion(model, game.world, self._animation_time,
                                          animate=animate and (model.owner == game.human_player or previous in knowledge.visible))
            direction = facing(model, game.world)
            attack = self._attack_animations.get(model.id)
            dx, dy = 0.0, 0.0
            if attack is not None and (model.x, model.y) not in attack[1:]:
                del self._attack_animations[model.id]
                attack = None
            if attack is not None:
                started, origin, target_point = attack
                pose = Pose('ATTACK1', started, False, True)
                prototype = game.scenario.rules.units[model.prototype]
                direction = facing_toward(
                    game.world, origin, target_point,
                    rotate_before_attack=bool(prototype.abilities & UnitAbility.TURN_TO_ATTACK),
                )
                dx = axis_delta(origin[0], model.x, game.world.width, game.world.wrap_x) * 64 * scale
                dy = axis_delta(origin[1], model.y, game.world.height, game.world.wrap_y) * 32 * scale
                run = None
            action = pose.action if run is None else 'RUN'
            animation = unit_media().animation(unit.art, action)
            frames = len(animation.animations[0])
            if run is None:
                index, active = frame_at(pose, self._animation_time, frames, animation.speed, animate=animate)
            else:
                progress = run.progress(self._animation_time)
                dx = -run.dx * (1 - progress) * 64 * scale
                dy = -run.dy * (1 - progress) * 32 * scale
                index, active = min(int(progress * frames), frames - 1), True
            offsets[unit.unit] = dx, dy
            x, y = unit.x + dx, unit.y + dy
            if unit.unit == self._selected_unit:
                self.draw_arc(Vector2.new3(x, y), 24 * scale, 0, 6.283185, 32,
                              Color.new4(1, 1, 1, 1), 2 * scale)
            self._animations_active |= active or attack is not None
            self._animation_frames[unit.unit] = index
            frame = load_unit_frame(unit.art, action, direction, index)
            target = Rect2.new4(x + frame.left * scale, y + frame.top * scale,
                                frame.width * scale, frame.height * scale)
            self.draw_texture_rect(frame.base, target, False, Color.new4(1, 1, 1, 1))
            tint = Color.new4(*(value / 255 for value in load_player_rgb(self._colors[unit.owner])), 1)
            self.draw_texture_rect(frame.clothing, target, False, tint)
        # Draw status after every sprite so overlapping units cannot cover it.
        for unit_draw in units:
            dx, dy = offsets[unit_draw.unit]
            status = indicators(game, units_by_id[unit_draw.unit], unit_draw.x + dx, unit_draw.y + dy, scale, unit_draw.stack_size)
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
        width, height = self._fog.get_width() / 9, self._fog.get_height() / 9
        fog = fog_draws(game.world, self._camera, knowledge.known, knowledge.visible,
                        sprite_width=width, sprite_height=height)
        self._fog_count = len(fog)
        for fog_draw in fog:
            source = Rect2.new4(fog_draw.column * width, fog_draw.row * height, width * 0.999, height * 0.999)
            target = Rect2.new4(fog_draw.x, fog_draw.y, width * scale, height * scale)
            self.draw_texture_rect_region(self._fog, target, source, Color.new4(1, 1, 1, 1))

        rebasing = self._rebase_unit >= 0
        targeting_id = self._rebase_unit if rebasing else self._bombard_unit
        if targeting_id >= 0:
            targeting_unit = next((unit for unit in game.units if unit.id == targeting_id), None)
            if targeting_unit is not None:
                marker = Color.new4(0.3, 0.8, 1.0, 0.9) if rebasing else Color.new4(0.95, 0.22, 0.15, 0.9)
                target_at = rebase_destination if rebasing else bombard_target
                for tile, x, y in self._camera.visible_tiles(game.world):
                    if target_at(game, targeting_unit, tile) is None:
                        continue
                    cx, cy = self._camera.screen_position(x, y)
                    self.draw_arc(Vector2.new3(cx, cy), max(5, 17 * scale), 0, 6.283185307, 24,
                                  marker, 2.0, True)

        if self._route_steps:
            marker = Color.new4(1, 0.85, 0.3, 0.9)
            warning = Color.new4(0.95, 0.22, 0.15, 0.9)
            for tile, x, y in self._camera.visible_tiles(game.world):
                point = tile.x, tile.y
                if point in self._route_steps:
                    cx, cy = self._camera.screen_position(x, y)
                    color = warning if point in self._route_hazards else marker
                    self.draw_circle(Vector2.new3(cx, cy), max(2, 5 * scale), color)

        if self._assignment_city >= 0:
            assignment = next((item for item in game.cities if item.id == self._assignment_city), None)
            if assignment is not None:
                worked = {resident.tile_worked for resident in assignment.residents}
                marker = Color.new4(1, 0.85, 0.34, 0.95)
                for tile, x, y in self._camera.visible_tiles(game.world):
                    if (tile.x, tile.y) in worked and (tile.x, tile.y) in knowledge.known:
                        cx, cy = self._camera.screen_position(x, y)
                        self.draw_arc(Vector2.new3(cx, cy), 13 * scale, 0, 6.283185307, 24, marker, 2.0, True)

        if self._show_grid:
            color = Color.new4(0.2, 0.2, 0.2, 0.6)
            for tile, x, y in self._camera.visible_tiles(game.world):
                if (tile.x, tile.y) not in knowledge.known:
                    continue
                cx, cy = self._camera.screen_position(x, y)
                top = Vector2.new3(cx, cy - 32 * scale)
                self.draw_line(Vector2.new3(cx - 64 * scale, cy), top, color, 1.0)
                self.draw_line(top, Vector2.new3(cx + 64 * scale, cy), color, 1.0)

    def _draw_city_label(self, label: CityLabel, color: Color, center_x: float, y: float, scale: float) -> None:
        text_width = max(60.0, self._font.get_string_size(label.name, font_size=11).x,
                          self._font.get_string_size(label.production, font_size=11).x) + 8
        height = 32.0
        width = text_width + 24 + (24 if label.capital else 0)
        x = center_x - width * scale / 2
        self.draw_rect(Rect2.new4(x, y, width * scale, height * scale), Color.new4(64/255, 64/255, 64/255, 192/255))
        self.draw_rect(Rect2.new4(x, y, 24 * scale, height * scale), color)
        self.draw_rect(Rect2.new4(x + 24 * scale, y + 16 * scale, text_width * scale, scale), color)
        white = Color.new4(1, 1, 1, 1)
        population_color = Color.new4(1, 0, 0, 1) if label.starving else white
        self.draw_string(self._font, Vector2.new3(x, y + 23 * scale), label.population,
                         1, 24 * scale, max(1, round(18 * scale)), population_color)
        for line, text in enumerate((label.name, label.production)):
            self.draw_string(self._font, Vector2.new3(x + 28 * scale, y + (12 + 16 * line) * scale), text,
                             1, (text_width - 8) * scale, max(1, round(11 * scale)), white)
        if label.capital:
            star_x = x + (24 + text_width) * scale
            self.draw_rect(Rect2.new4(star_x, y, 24 * scale, height * scale), color)
            self.draw_texture_rect(self._capital_star, Rect2.new4(star_x + 3 * scale, y + 7 * scale,
                                   18 * scale, 18 * scale), False, white)

    def _exit_tree(self) -> None:
        self._sheets = []
        self._rivers = {}
        self._features = {}
        for name in ('_resources', '_fog', '_movement_led', '_capital_star', '_font'):
            if hasattr(self, name):
                delattr(self, name)
