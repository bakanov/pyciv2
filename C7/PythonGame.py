"""Godot gameplay host for the typed engine and resumable turn controller."""
from pathlib import Path
from random import Random
from typing import cast

from civ3_ai.civilization_ai import AITradePause
from openciv3.advisor_reports import foreign_report
from openciv3.air_missions import can_rebase
from openciv3.autosave import Autosaves
from openciv3.bombardment import can_bombard
from openciv3.building_effects import culture_rates, effective_buildings
from openciv3.cities import Resident
from openciv3.citizen_orders import CitizenAssignment
from openciv3.city_economy import (
    city_commerce,
    city_food,
    city_maintenance,
    city_production,
)
from openciv3.city_labels import city_labels
from openciv3.combat import CombatResult, Promotion
from openciv3.corruption import corruption_levels
from openciv3.diplomacy_actions import (
    WarDeclaration,
    accepts_contact,
    declare_war,
    establish_contact,
)
from openciv3.godot_media import load_leader_portrait
from openciv3.government_transition import select_government, start_revolution
from openciv3.human_cities import CityRequest, HumanCities, ProductionOption
from openciv3.human_economy import HumanEconomy, SpendingRequest
from openciv3.human_research import HumanResearch, ResearchRequest
from openciv3.human_units import (
    DisbandRequest,
    FoundingRequest,
    HumanUnits,
    StopWorkRequest,
    WarMoveRequest,
)
from openciv3.hurry_production import HurryQuote
from openciv3.hydrology import Hydrology
from openciv3.research import (
    estimate_research_turns,
    remaining_research_cost,
    research_path,
)
from openciv3.runtime import services
from openciv3.savegame import save, suggested_filename
from openciv3.tile_info import tile_information
from openciv3.trade_network import TradeNetwork
from openciv3.trading import (
    TradeDeal,
    TradeOffer,
    affordable_gold_per_turn,
    can_offer_right_of_passage,
    embargo_targets,
    execute_deal,
    proposal_values,
    suggest_terms,
    tradable_technologies,
)
from openciv3.turn_controller import (
    BarbariansMoved,
    CivilizationMoved,
    HumanTurn,
    RoundAdvanced,
    TurnController,
    TurnEvent,
)
from openciv3.unit_entry import EntryIntent
from openciv3.unit_movement import MoveResult, MoveStatus, PathProgress
from openciv3.unit_rules import UnitDomain, UnitOrder
from openciv3.unit_turns import max_hit_points
from openciv3.victory import VictoryResult, victory_name
from openciv3.worker_jobs import JobCompletion, turns_to_finish
from openciv3.worker_rules import order_key
from py4godot.classes import gdclass
from py4godot.classes.AcceptDialog import AcceptDialog
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.Button import Button
from py4godot.classes.ConfirmationDialog import ConfirmationDialog
from py4godot.classes.Control import Control
from py4godot.classes.core import Vector2
from py4godot.classes.FileDialog import FileDialog
from py4godot.classes.InputEvent import InputEvent
from py4godot.classes.InputEventMouseButton import InputEventMouseButton
from py4godot.classes.InputEventMouseMotion import InputEventMouseMotion
from py4godot.classes.ItemList import ItemList
from py4godot.classes.Label import Label
from py4godot.classes.LineEdit import LineEdit
from py4godot.classes.Node import Node
from py4godot.classes.OptionButton import OptionButton
from py4godot.classes.PackedScene import PackedScene
from py4godot.classes.ResourceLoader import ResourceLoader
from py4godot.classes.RichTextLabel import RichTextLabel
from py4godot.classes.SpinBox import SpinBox
from py4godot.classes.TextureRect import TextureRect


@gdclass
class PythonGame(Node):
    _controller: TurnController
    _autosaves: Autosaves
    _units: HumanUnits
    _cities: HumanCities
    _residents: tuple[Resident, ...] = ()
    _assignments: tuple[CitizenAssignment, ...] = ()
    _research: HumanResearch
    _economy: HumanEconomy
    _diplomacy_request: tuple[int, int] | None = None
    _negotiation: tuple[int, int, bool] | None = None
    _spending_request: SpendingRequest | None = None
    _research_request: ResearchRequest | None = None
    _research_end_turn_prompt: bool = False
    _turn_report: str = ''
    _turn_report_unread: bool = False
    _pending_turn_news: list[str]
    _city_request: CityRequest | None = None
    _abandon_request: CityRequest | None = None
    _hurry_quote: HurryQuote | None = None
    _production_options: tuple[ProductionOption, ...] = ()
    _founding: FoundingRequest | None = None
    _disband_request: DisbandRequest | None = None
    _war_move_request: WarMoveRequest | None = None
    _stop_work_request: StopWorkRequest | None = None
    _unit_status: Label
    _human: HumanTurn | None = None
    _advance_requested: bool = False
    _wait_frames: int = 0
    _status: Label
    _end: BaseButton
    _map: Node
    _trade: ConfirmationDialog
    _bombard_mode: bool = False
    _rebase_mode: bool = False
    _preview_route: bool = False
    _failed: bool = False

    def _ready(self) -> None:
        game = services().pending_game
        if game is None:
            raise ValueError('Gameplay requires a committed scenario')
        restored = services().pending_controller
        self._controller = restored if restored is not None and restored.game is game else TurnController(game, Random(game.seed))
        services().pending_controller = None
        self._autosaves = Autosaves(services().settings.save_folder / 'Auto', fresh_game=self._controller is not restored)
        self._units = HumanUnits(self._controller, _routes_resumed_turn=game.turn if self._controller is restored else -1)
        self._cities = HumanCities(self._controller)
        self._research = HumanResearch(self._controller)
        self._economy = HumanEconomy(self._controller)
        self._unit_status = cast(Label, self.get_node("HUD/Units/UnitStatus"))
        self._status = cast(Label, self.get_node('HUD/Bar/Status'))
        self._end = cast(BaseButton, self.get_node('HUD/Bar/EndTurn'))
        self._map = self.get_node('Map')
        self._trade = cast(ConfirmationDialog, self.get_node('Trade'))
        self._advance_requested = False
        self._pending_turn_news = []
        self._failed = False
        self._human = None
        self.schedule_advance()

    def schedule_advance(self) -> None:
        self._end.disabled = True
        self._advance_requested = True
        self._wait_frames = 1
        self.refresh_units()

    def _process(self, delta: float) -> None:
        if not self._advance_requested or self._failed:
            return
        if self._wait_frames:
            self._wait_frames -= 1
            return
        self._advance_requested = False
        try:
            self.handle_event(self._controller.advance())
        except Exception as error:
            self.show_error(str(error))

    def handle_event(self, event: TurnEvent) -> None:
        game = self._controller.game
        self._map.call('refresh_city_labels')
        date = game.scenario.options.calendar.display(game.turn)
        player = game.players[game.human_player]
        if isinstance(event, HumanTurn):
            self._human = event
            if (not event.defeated and game.scenario.rules.governments[player.government].transition_type
                    and game.turn >= player.anarchy_until):
                self.call_deferred('open_static_report', 'show_domestic_advisor')
            automated_moves: list[MoveResult] = []
            continued = self._units.continue_routes(
                report_automated_move=automated_moves.append,
            ) if not event.defeated else ()
            movement_news = [notice for move in automated_moves for notice in self.movement_notices(move)]
            for _, progress in continued:
                movement_news.extend(self.show_route_results(progress))
            unit = self._units.begin_turn()
            if unit is not None:
                self._map.call('center_tile', unit.x, unit.y)
            self._map.call('refresh_city_labels')
            self._status.text = f'{date}   •   Turn {game.turn}   •   Treasury: {player.gold}' + ('   •   Defeated' if event.defeated else '')
            self._end.disabled = False
            stopped = sum(result.stopped is not None and result.stopped.status.name != 'EXHAUSTED'
                          for _, result in continued)
            messages = movement_news
            if stopped:
                messages.append(f'{stopped} movement order(s) stopped')
            if self._turn_report_unread:
                messages.append('New Turn Report in Game Menu')
            message = ' · '.join(messages)
            try:
                settings = services().settings
                autosaved = self._autosaves.perform(self._controller, settings.autosave_turns)
                if autosaved is not None and game.turn == 0:
                    settings.set('LastGame', 'LastWorldSave', str(autosaved))
                    try:
                        settings.save()
                    except OSError as error:
                        message += f' Autosave saved, but its initial-world location could not be remembered: {error}'
            except (OSError, ValueError) as error:
                message = f'{message}; ' if message else ''
                message += f'Autosave failed: {error}'
            self.refresh_units(message)
        elif isinstance(event, AITradePause):
            offer = event.offer
            name = game.scenario.civilizations[offer.proposer].name
            self._status.text = f'{name} proposes a trade'
            self._trade.dialog_text = f'{name} offers:\n{self.describe_offer(offer.gives)}\n\nIn exchange for:\n{self.describe_offer(offer.receives)}'
            self._trade.popup_centered()
        else:
            self._human = None
            self._status.text = f'{date}   •   Processing turns…'
            if isinstance(event, (CivilizationMoved, BarbariansMoved)):
                for unit_turn in event.units:
                    for move in unit_turn.moves:
                        self.show_attack(move)
                        self._pending_turn_news.extend(notice + '.' for notice in self.defeat_notices(move))
                        self._pending_turn_news.extend(notice + '.' for notice in self.movement_protection_notices(move))
                        self._pending_turn_news.extend(notice + '.' for notice in self.combat_notices(move.combat))
                        raid = move.raid
                        if raid is not None and raid.city_owner == game.human_player:
                            self._pending_turn_news.append(
                                f'Barbarians raided {raid.city_name} and took {raid.gold_taken} gold.')
            if isinstance(event, CivilizationMoved):
                for unit_turn in event.units:
                    if unit_turn.bombing is not None:
                        self._pending_turn_news.extend(notice + '.' for notice in
                            self.protection_notices(unit_turn.bombing.protection_wars))
            if isinstance(event, CivilizationMoved) and event.declaration is not None:
                declaration = event.declaration
                if declaration.defender == game.human_player:
                    aggressor = game.scenario.civilizations[declaration.aggressor].name
                    self._pending_turn_news.append(f'{aggressor} declared war on you.')
            if isinstance(event, RoundAdvanced):
                self.update_turn_report(event)
                if event.victory is not None:
                    self.show_victory_notice(event.victory)
            self.schedule_advance()

    def show_victory_notice(self, result: VictoryResult) -> None:
        name = victory_name(self._controller.game, result.owner)
        dialog = cast(AcceptDialog, self.get_node('Notice'))
        kind = result.kind
        dialog.dialog_text = f'{name} wins.' if kind is None else f'{name} wins by {kind.value.replace("_", " ")}.'
        dialog.popup_centered()

    def launch_spaceship(self) -> str:
        if self._human is None:
            return 'Wait for your turn to launch.'
        try:
            result = self._controller.launch_human_spaceship(turn=self._human.turn)
        except ValueError as error:
            return str(error)
        self.show_victory_notice(result)
        return ''

    def update_turn_report(self, event: RoundAdvanced) -> None:
        game = self._controller.game
        self._turn_report = ''
        self._turn_report_unread = False
        news = self._pending_turn_news
        self._pending_turn_news = []
        report = next((item for item in event.players if item.owner == game.human_player), None)
        if report is None:
            self._turn_report = '\n'.join(news)
            self._turn_report_unread = bool(news)
            return
        rules = game.scenario.rules
        cities = {city.id: city.name for city in game.cities if city.owner == report.owner}
        lines = news
        if report.discovery is not None:
            lines.append(f'Discovered {rules.technologies[report.discovery].name}.')
        for city_id, building in report.buildings_created:
            if city_id in cities:
                lines.append(f'{cities[city_id]} completed {rules.buildings[building].name}.')
        for city_id in report.expanded:
            if city_id in cities:
                lines.append(f'{cities[city_id]} expanded its borders.')
        units = [unit.name for unit in game.units if unit.id in report.units_created]
        if units:
            lines.append('New units: ' + ', '.join(units) + '.')
        lines.extend(f'{name} was lost to starvation.' for name in report.destroyed_city_names)
        treasury = report.treasury
        if treasury.removed_units:
            lines.append(f'Unit support costs forced the disbanding of {len(treasury.removed_units)} unit(s).')
        if treasury.science_cuts or treasury.luxury_cuts:
            lines.append('Your treasury redirected spending to taxes.')
        self._turn_report_unread = bool(lines)
        date = game.scenario.options.calendar.display(event.turn)
        self._turn_report = '\n'.join([f'{date} · Turn {event.turn}',
                                      f'Treasury change {treasury.net_gold:+d} gold', '', *lines]).rstrip()

    def open_turn_report(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        dialog = cast(AcceptDialog, self.get_node('TurnReport'))
        cast(Label, self.get_node('TurnReport/Scroll/Report')).text = self._turn_report
        self._turn_report_unread = False
        dialog.popup_centered()

    def close_static_reports(self) -> None:
        for name in ('WondersView', 'SpaceRaceView', 'DemographicsView', 'CulturalAdvisor', 'TradeAdvisor', 'MilitaryAdvisor', 'ForeignAdvisor', 'DomesticAdvisor', 'ScienceAdvisor'):
            path = 'HUD/' + name
            if self.has_node(path):
                self.get_node(path).call('hide')

    def open_static_report(self, action: str) -> None:
        reports = {
            'show_wonders_view': ('WondersView', 'wonders_view'),
            'show_space_race_view': ('SpaceRaceView', 'space_race_view'),
            'show_demographics_view': ('DemographicsView', 'demographics_view'),
            'show_science_advisor': ('ScienceAdvisor', 'science_advisor'),
            'show_domestic_advisor': ('DomesticAdvisor', 'domestic_advisor'),
            'show_cultural_advisor': ('CulturalAdvisor', 'cultural_advisor'),
            'show_trade_advisor': ('TradeAdvisor', 'trade_advisor'),
            'show_military_advisor': ('MilitaryAdvisor', 'military_advisor'),
            'show_foreign_advisor': ('ForeignAdvisor', 'foreign_advisor'),
        }
        if self._human is None or action not in reports:
            return
        self.close_static_reports()
        self.get_node('HUD/VictoryReport').call('hide')
        self.get_node('HUD/PalaceView').call('close_report')
        name, filename = reports[action]
        if not self.has_node('HUD/' + name):
            scene = cast(PackedScene, ResourceLoader.instance().load(
                'res://UIElements/' + ('Advisors/' if action.endswith('_advisor') else 'GameViews/') + filename + '.tscn'))
            report = cast(Control, scene.instantiate())
            report.name = name
            self.get_node('HUD').add_child(report)
        self.get_node('HUD/' + name).call('ShowAdvisor' if action.endswith('_advisor') else 'show_report')

    def open_palace(self) -> None:
        if self._human is not None:
            self.close_static_reports()
            self.get_node('HUD/VictoryReport').call('hide')
            self.get_node('HUD/PalaceView').call('ShowView')

    def open_victory_report(self) -> None:
        if self._human is not None:
            self.close_static_reports()
            self.get_node('HUD/PalaceView').call('close_report')
            self.get_node('HUD/VictoryReport').call('show_for', self._human.owner)

    def refresh_map_options(self) -> None:
        game = self._controller.game
        world = game.world
        controls = self._map.call('map_options')
        summary = cast(Label, self.get_node('MapOptions/Options/Summary'))
        size = game.scenario.world_size
        wrap = 'both axes' if world.wrap_x and world.wrap_y else 'horizontal' if world.wrap_x else 'vertical' if world.wrap_y else 'none'
        summary.text = (f'{controls}\nMap: {world.width} × {world.height}\n'
                        f'World size: {size.name if size else "Custom"}\nWrapping: {wrap}\n'
                        f'World seed: {game.seed}\nDifficulty: {game.scenario.selected_difficulty}')

    def open_map_options(self) -> None:
        self.refresh_map_options()
        cast(AcceptDialog, self.get_node('MapOptions')).popup_centered()

    def toggle_map_grid(self) -> None:
        self._map.call('toggle_grid')
        self.refresh_map_options()

    def toggle_map_zoom(self) -> None:
        self._map.call('toggle_camera_zoom')
        self.refresh_map_options()

    def toggle_map_animations(self) -> None:
        self._map.call('toggle_animations')
        self.refresh_map_options()

    def toggle_map_resources(self) -> None:
        self._map.call('toggle_undiscovered_resources')
        self.refresh_map_options()

    def open_tile_info(self, x: int, y: int) -> None:
        dialog = cast(AcceptDialog, self.get_node('TileInfo'))
        dialog.dialog_text = tile_information(self._controller.game, x, y)
        dialog.popup_centered()

    def toggle_bombard_mode(self) -> None:
        if self._bombard_mode:
            self.refresh_units()
            return
        unit = self._units.current()
        if self._failed or not self._units.active or unit is None:
            return
        prototype = self._controller.game.scenario.rules.units[unit.prototype]
        if not can_bombard(self._controller.game, unit):
            return
        self.refresh_units()
        self._bombard_mode = True
        self._preview_route = False
        self._map.call('clear_route_preview')
        self._map.call('show_bombard_targets', unit.id)
        order = 'Bombing Run' if prototype.domain == UnitDomain.AIR and prototype.orders & UnitOrder.BOMBING else 'Bombard'
        self._unit_status.text = f'{order}: click a marked target or press Esc'

    def toggle_rebase_mode(self) -> None:
        was_rebasing = self._rebase_mode
        self.refresh_units()
        unit = self._units.current()
        if (was_rebasing or self._failed or not self._units.active or unit is None
                or not can_rebase(self._controller.game, unit)):
            return
        self._rebase_mode = True
        self._preview_route = False
        self._map.call('clear_route_preview')
        self._map.call('show_rebase_targets', unit.id)
        self._unit_status.text = 'Rebase: click a marked air base or press Esc'

    def unit_keyboard_order(self, event: InputEvent) -> bool:
        unit = self._units.current()
        if not self._units.active or unit is None or self._failed:
            return False
        if event.is_action_pressed('unit_hold', exact_match=True) and unit in self._units.available_units():
            self.skip_unit()
            return True
        for action, command in (('unit_wait', self.wait_unit), ('unit_fortify', self.fortify_unit),
                                ('unit_disband', self.open_disband), ('unit_explore', self.explore_unit),
                                ('unit_automate', self.automate_worker)):
            if event.is_action_pressed(action, exact_match=True):
                command()
                return True
        prototype = self._controller.game.scenario.rules.units[unit.prototype]
        if event.is_action_pressed('unit_pillage', exact_match=True) and self._units.pillage_target() is not None:
            self.pillage_selected_unit()
            return True
        if event.is_action_pressed('unit_build_city', exact_match=True) and prototype.orders & UnitOrder.BUILD_CITY:
            self.open_founding()
            return True
        for action, order in (('unit_build_road', 'BuildRoad'), ('unit_build_mine', 'BuildMine'),
                              ('unit_irrigate', 'Irrigate')):
            if event.is_action_pressed(action, exact_match=True):
                jobs = self._controller.game.scenario.rules.worker_jobs
                job = next((choice.job for choice in self._units.worker_choices()
                            if order_key(jobs[choice.job]) == order), None)
                if job is None:
                    self._unit_status.text = 'This worker job is unavailable here'
                else:
                    self.perform_work(job)
                return True
        for direction, dx, dy in (('north', 0, -2), ('northeast', 1, -1), ('east', 2, 0),
                                  ('southeast', 1, 1), ('south', 0, 2), ('southwest', -1, 1),
                                  ('west', -2, 0), ('northwest', -1, -1)):
            if event.is_action_pressed(f'move_unit_{direction}', exact_match=True):
                self.step_unit(dx, dy)
                return True
        return False

    def step_unit(self, dx: int, dy: int) -> None:
        unit = self._units.current()
        if unit is None:
            return
        x, y = unit.x + dx, unit.y + dy
        try:
            if not self.prompt_war_move(x, y):
                self.finish_step(self._units.move_step(x, y))
        except ValueError as error:
            self.refresh_units(str(error))

    def prompt_war_move(self, x: int, y: int) -> bool:
        request = self._units.request_war_move(x, y)
        if request is None:
            return False
        self._war_move_request = request
        nation = self._controller.game.scenario.civilizations[request.opponent].name
        dialog = cast(ConfirmationDialog, self.get_node('WarMove'))
        dialog.dialog_text = f'Moving there will declare war on {nation}. Proceed?'
        dialog.popup_centered()
        return True

    def confirm_war_move(self) -> None:
        request = self._war_move_request
        self.cancel_war_move()
        if request is None or self._failed:
            return
        try:
            self.finish_step(self._units.confirm_war_move(request))
        except ValueError as error:
            self.refresh_units(str(error))

    def cancel_war_move(self) -> None:
        self._war_move_request = None

    def show_attack(self, result: MoveResult) -> None:
        attack = result.attack_cue
        if attack is None:
            return
        game = self._controller.game
        visible = game.visibility[game.human_player].visible
        battlefield_visible = attack.origin in visible and attack.target in visible
        bombarder = result.combat.bombarder if result.combat is not None else None
        for unit in game.units:
            if unit.owner != game.human_player and not battlefield_visible:
                continue
            point = unit.x, unit.y
            if unit.id == attack.unit and point in (attack.origin, attack.target):
                self._map.call('play_attack_animation', unit.id, *attack.origin, *attack.target)
            elif unit.id in (attack.defender, bombarder) and point == attack.target:
                self._map.call('play_attack_animation', unit.id, *attack.target, *attack.origin)

    def finish_step(self, result: MoveResult) -> None:
        self.show_attack(result)
        if result.status in (MoveStatus.MOVED, MoveStatus.COMBAT, MoveStatus.KILLED):
            unit = self._units.current()
            if unit is not None:
                self._map.call('center_tile', unit.x, unit.y)
            self.advance_unit_selection()
            self._map.call('refresh_city_labels')
            self.refresh_units(' · '.join(self.movement_notices(result)))
        else:
            reason = result.intent.name if result.status == MoveStatus.INTERACTION else result.status.name
            self.refresh_units(f'Movement stopped: {reason.lower().replace("_", " ")}')

    def promotion_notice(self, promotion: Promotion | None) -> str:
        if promotion is None or promotion.owner != self._controller.game.human_player:
            return ''
        return f'{promotion.unit_name} was promoted to {promotion.rank}'

    def movement_notices(self, result: MoveResult) -> list[str]:
        notices = []
        if result.camp_cleared:
            camp = 'Barbarian camp cleared'
            if result.camp_gold:
                camp += f' · {result.camp_gold} gold earned'
            notices.append(camp)
        return notices + self.combat_notices(result.combat) + self.defeat_notices(result) + self.movement_protection_notices(result)

    def combat_notices(self, combat: CombatResult | None) -> list[str]:
        if combat is None:
            return []
        notices = []
        promotion = self.promotion_notice(combat.promotion)
        if promotion:
            notices.append(promotion)
        if combat.golden_age_started == self._controller.game.human_player:
            notices.append('Your civilization has entered a Golden Age')
        return notices

    def movement_protection_notices(self, result: MoveResult) -> list[str]:
        combat_wars = result.combat.protection_wars if result.combat is not None else ()
        return self.protection_notices(combat_wars + result.protection_wars)

    def protection_notices(self, wars: tuple[WarDeclaration, ...]) -> list[str]:
        game = self._controller.game
        civilizations = game.scenario.civilizations
        return [
            (f'{civilizations[war.aggressor].name} declared war on you under a mutual protection pact'
             if war.defender == game.human_player
             else f'Your mutual protection pact brought you to war with {civilizations[war.defender].name}')
            for war in wars if game.human_player in (war.aggressor, war.defender)
        ]

    def defeat_notices(self, result: MoveResult) -> list[str]:
        combat = result.combat.removal if result.combat is not None else None
        city = result.city_destroyed
        combat_defeats = combat.defeated if combat is not None else ()
        city_defeats = city.defeated if city is not None else ()
        return self.civilization_defeat_notices(tuple(dict.fromkeys(combat_defeats + city_defeats)))

    def civilization_defeat_notices(self, defeated: tuple[int, ...]) -> list[str]:
        game = self._controller.game
        return [
            'Your civilization has been defeated' if owner == game.human_player
            else f'{game.scenario.civilizations[owner].name} has been defeated'
            for owner in defeated
        ]

    def show_route_results(self, progress: PathProgress) -> list[str]:
        moves = progress.moves
        if progress.stopped is not None:
            self.show_attack(progress.stopped)
            if not moves or moves[-1] is not progress.stopped:
                moves = (*moves, progress.stopped)
        return [notice for move in moves for notice in self.movement_notices(move)]

    def _unhandled_input(self, event: InputEvent) -> None:
        preferences = self.get_node_or_null('HUD/Preferences')
        if preferences is not None and cast(Control, preferences).visible:
            if event.is_action_pressed('ui_cancel'):
                cast(Control, preferences).hide()
            self.get_viewport().set_input_as_handled()
            return
        for action, command in (('open_game_menu', self.open_game_menu), ('save_game', self.open_save),
                                ('load_game', self.open_load), ('open_preferences', self.open_preferences),
                                ('retire', self.open_retire)):
            if event.is_action_pressed(action, exact_match=True):
                command()
                self.get_viewport().set_input_as_handled()
                return
        for action, order in (('unit_load', 'Load'), ('unit_unload', 'Unload')):
            if event.is_action_pressed(action, exact_match=True) and self._units.transport_order() == order:
                self.apply_transport_order()
                self.get_viewport().set_input_as_handled()
                return
        if self.unit_keyboard_order(event):
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('end_turn', exact_match=True):
            self.end_turn()
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('unit_bombard', exact_match=True):
            self.toggle_bombard_mode()
            self.get_viewport().set_input_as_handled()
            return
        if self._bombard_mode or self._rebase_mode:
            if event.is_action_pressed('ui_cancel'):
                self.refresh_units()
                self.get_viewport().set_input_as_handled()
                return
            if isinstance(event, InputEventMouseButton) and event.pressed and event.button_index in (1, 2):
                if event.button_index == 1:
                    point = cast(Vector2, self._map.call('tile_at_screen', event.position.x, event.position.y))
                    try:
                        attacker = self._units.current()
                        x, y = int(point.x), int(point.y)
                        if self._rebase_mode:
                            base = self._units.rebase(x, y)
                            self.advance_unit_selection()
                            self.refresh_units(f'Rebased to {base.name}')
                            self.get_viewport().set_input_as_handled()
                            return
                        result = self._units.bombard(x, y)
                        if attacker is not None:
                            self._map.call('play_attack_animation', attacker.id, attacker.x, attacker.y, x, y)
                        self.advance_unit_selection()
                        promotion = self.promotion_notice(result.promotion)
                        notices = [result.description]
                        if promotion:
                            notices.append(promotion)
                        if result.removal is not None:
                            notices.extend(self.civilization_defeat_notices(result.removal.defeated))
                        notices.extend(self.protection_notices(result.protection_wars))
                        self.refresh_units(' · '.join(notices))
                        self._map.call('refresh_city_labels')
                    except ValueError as error:
                        self._unit_status.text = str(error)
                else:
                    self.refresh_units()
                self.get_viewport().set_input_as_handled()
                return
        if event.is_action_pressed('unit_goto', exact_match=True) and self._units.active:
            self._preview_route = not self._preview_route
            if self._preview_route:
                self._unit_status.text = 'Go To preview: point at a tile, then right-click to move'
            else:
                self.refresh_units()
            self.get_viewport().set_input_as_handled()
            return
        if self._preview_route and event.is_action_pressed('ui_cancel'):
            self._preview_route = False
            self.refresh_units()
            self.get_viewport().set_input_as_handled()
            return
        if self._preview_route and isinstance(event, InputEventMouseMotion) and self._units.active:
            self._map.call('preview_route', event.position.x, event.position.y)
            turns = int(self._map.call('route_preview_turns'))
            if turns >= 0:
                duration = '1 turn' if turns == 1 else f'{turns} turns'
                risk = ' Shipwreck risk at marked stops.' if self._map.call('route_preview_shipwreck_risk') else ''
                self._unit_status.text = f'Go To estimate: {duration}.{risk} Right-click to move.'
            else:
                self._unit_status.text = 'Go To preview: point at a reachable tile'
            return
        if event.is_action_pressed('toggle_animations', exact_match=True):
            self.toggle_map_animations()
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('toggle_grid'):
            self.toggle_map_grid()
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('toggle_zoom'):
            self.toggle_map_zoom()
            self.get_viewport().set_input_as_handled()
            return
        for action in ('show_wonders_view', 'show_space_race_view', 'show_demographics_view',
                       'show_cultural_advisor', 'show_trade_advisor', 'show_military_advisor', 'show_foreign_advisor', 'show_domestic_advisor', 'show_science_advisor'):
            if event.is_action_pressed(action):
                self.open_static_report(action)
                self.get_viewport().set_input_as_handled()
                return
        if event.is_action_pressed('show_palace_view'):
            self.open_palace()
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('show_victory_status_view'):
            self.open_victory_report()
            self.get_viewport().set_input_as_handled()
            return
        if (isinstance(event, InputEventMouseButton) and event.pressed
                and event.button_index == 2 and event.alt_pressed and not self._failed):
            point = cast(Vector2, self._map.call('tile_at_screen', event.position.x, event.position.y))
            self.open_tile_info(int(point.x), int(point.y))
            self.get_viewport().set_input_as_handled()
            return
        if (isinstance(event, InputEventMouseButton) and event.pressed
                and event.button_index == 2 and event.shift_pressed and not self._failed):
            point = cast(Vector2, self._map.call('tile_at_screen', event.position.x, event.position.y))
            self.contact_tile(int(point.x), int(point.y))
            self.get_viewport().set_input_as_handled()
            return
        if not isinstance(event, InputEventMouseButton) or not event.pressed or not self._units.active or self._failed:
            return
        if event.button_index not in (1, 2):
            return
        point = cast(Vector2, self._map.call('tile_at_screen', event.position.x, event.position.y))
        try:
            if event.button_index == 1 and event.double_click:
                self.open_city(int(point.x), int(point.y))
                self.get_viewport().set_input_as_handled()
                return
            if event.button_index == 1:
                self.get_viewport().gui_release_focus()
                unit = self._units.select_tile(int(point.x), int(point.y))
                if unit is not None and unit.worker_job is not None:
                    self.open_stop_work()
                message = ''
            else:
                x, y = int(point.x), int(point.y)
                if self.prompt_war_move(x, y):
                    self.get_viewport().set_input_as_handled()
                    return
                progress = self._units.move_to(x, y)
                notices = self.show_route_results(progress)
                if (progress.stopped is not None and progress.stopped.intent is EntryIntent.WAR_DECLARATION
                        and progress.remaining.steps and self.prompt_war_move(*progress.remaining.steps[0])):
                    self._map.call('refresh_city_labels')
                    if notices:
                        self.refresh_units(' · '.join(notices))
                    self.get_viewport().set_input_as_handled()
                    return
                if progress.stopped:
                    notices.append('Movement stopped: ' + progress.stopped.status.name.lower())
                message = ' · '.join(notices)
                self.advance_unit_selection()
            self.refresh_units(message)
            self._map.call('refresh_city_labels')
        except ValueError as error:
            self.refresh_units(str(error))
        self.get_viewport().set_input_as_handled()

    def apply_transport_order(self) -> None:
        try:
            cargo = cast(OptionButton, self.get_node('HUD/Units/Cargo'))
            carrier = cargo.get_selected_id() if self._units.transport_order() == 'Load' and cargo.visible else -1
            self.refresh_units(self._units.apply_transport_order(None if carrier == -1 else carrier))
            self._map.call('refresh_city_labels')
        except ValueError as error:
            self.refresh_units(str(error))

    def upgrade_selected_unit(self) -> None:
        try:
            message = self._units.upgrade()
            self.advance_unit_selection()
            self.refresh_units(message)
        except ValueError as error:
            self.refresh_units(str(error))

    def pillage_selected_unit(self) -> None:
        try:
            message = self._units.pillage()
            self.advance_unit_selection()
            self.refresh_units(message)
        except ValueError as error:
            self.refresh_units(str(error))

    def join_selected_unit(self) -> None:
        try:
            city = self._units.join_city()
            self.advance_unit_selection()
            self._map.call('refresh_city_labels')
            self.refresh_units(f'Unit joined {city.name}')
        except ValueError as error:
            self.refresh_units(str(error))

    def select_transport_unit(self, index: int) -> None:
        if self._units.transport_order() == 'Load':
            return
        options = cast(OptionButton, self.get_node('HUD/Units/Cargo'))
        try:
            self._units.select_transport_unit(options.get_item_id(index))
            self.refresh_units()
        except ValueError as error:
            self.refresh_units(str(error))

    def center_selected_unit(self) -> None:
        unit = self._units.current()
        if unit is not None and self._units.active:
            self._map.call('center_tile', unit.x, unit.y)

    def refresh_units(self, message: str = '') -> None:
        if self._bombard_mode:
            self._bombard_mode = False
            self._map.call('show_bombard_targets', -1)
        if self._rebase_mode:
            self._rebase_mode = False
            self._map.call('show_rebase_targets', -1)
        unit = self._units.current()
        active = self._units.active and not self._failed
        cast(BaseButton, self.get_node('HUD/Bar/Save')).disabled = not self.awaiting_human()
        available = self._units.available_units() if active else ()
        cast(BaseButton, self.get_node('HUD/Units/Next')).disabled = not bool(available)
        cast(BaseButton, self.get_node('HUD/Units/Wait')).disabled = unit not in available
        cast(BaseButton, self.get_node("HUD/Bar/Research")).disabled = not active
        cast(BaseButton, self.get_node("HUD/Bar/Economy")).disabled = not active
        self._map.call('select_unit', unit.id if unit is not None and active else -1)
        for name in ('Skip', 'Fortify', 'Wake', 'Disband'):
            button = cast(BaseButton, self.get_node('HUD/Units/' + name))
            button.disabled = not active or unit is None
            if name == 'Disband' and unit is not None:
                button.disabled |= not bool(self._controller.game.scenario.rules.units[unit.prototype].orders & UnitOrder.DISBAND)
            if name == 'Fortify' and unit is not None:
                button.disabled |= not bool(self._controller.game.scenario.rules.units[unit.prototype].orders & UnitOrder.FORTIFY)
        bombard = cast(Button, self.get_node('HUD/Units/Bombard'))
        prototype = self._controller.game.scenario.rules.units[unit.prototype] if unit is not None else None
        bombard.visible = prototype is not None and prototype.bombardment_range > 0
        bombard.text = ('Bombing Run' if prototype is not None and prototype.domain == UnitDomain.AIR
                        and prototype.orders & UnitOrder.BOMBING else 'Bombard')
        bombard.disabled = not active or unit is None or not can_bombard(self._controller.game, unit)
        rebase = cast(Button, self.get_node('HUD/Units/Rebase'))
        rebase.visible = prototype is not None and prototype.domain == UnitDomain.AIR and bool(prototype.orders & UnitOrder.REBASE)
        rebase.disabled = not active or unit is None or not can_rebase(self._controller.game, unit)
        explore = cast(Button, self.get_node('HUD/Units/Explore'))
        explore.visible = unit is not None and bool(
            self._controller.game.scenario.rules.units[unit.prototype].orders & UnitOrder.EXPLORE)
        explore.text = 'Stop Exploring' if unit is not None and unit.exploring else 'Explore'
        explore.disabled = not active or unit is None or (
            not unit.exploring and (unit.movement_remaining <= 0 or unit.transported_by is not None))
        automate = cast(Button, self.get_node('HUD/Units/Automate'))
        automate.visible = unit is not None and bool(
            self._controller.game.scenario.rules.units[unit.prototype].orders & UnitOrder.AUTOMATE)
        automate.text = 'Stop Automation' if unit is not None and unit.automating else 'Automate'
        automate.disabled = not active or unit is None or (
            not unit.automating and (unit.transported_by is not None
                                     or (unit.worker_job is None and unit.movement_remaining <= 0)))
        found = cast(BaseButton, self.get_node('HUD/Units/FoundCity'))
        found.visible = unit is not None and bool(self._controller.game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY)
        found.disabled = not active or not self._units.can_found()
        upgrade = cast(Button, self.get_node('HUD/Units/Upgrade'))
        quote = self._units.available_upgrade() if active else None
        upgrade.visible = quote is not None
        cast(Button, self.get_node('HUD/Units/Pillage')).visible = active and self._units.pillage_target() is not None
        cast(Button, self.get_node('HUD/Units/JoinCity')).visible = active and self._units.joinable_city() is not None
        if quote is not None:
            game = self._controller.game
            upgrade.text = f'Upgrade ({quote.gold} gold)'
            upgrade.tooltip_text = game.scenario.rules.units[quote.prototype].name
            upgrade.disabled = game.players[game.human_player].gold < quote.gold
        transport = cast(Button, self.get_node('HUD/Units/TransportOrder'))
        order = self._units.transport_order() if active else ''
        transport.visible = bool(order)
        transport.text = order
        cast(BaseButton, self.get_node('HUD/Units/CenterUnit')).disabled = not active or unit is None
        game = self._controller.game
        player = game.players[game.human_player]
        rules = game.scenario.rules
        government = rules.governments[player.government].name
        technology = 'None' if player.researching is None else rules.technologies[player.researching].name
        self._status.tooltip_text = (
            f'{game.scenario.civilizations[game.human_player].name} · {government}\n'
            f'Research: {technology}\nLast turn: {player.last_gold_per_turn:+d} gold'
        )
        cargo = cast(OptionButton, self.get_node('HUD/Units/Cargo'))
        previous_cargo = cargo.get_selected_id()
        cargo.clear()
        choices_to_board = self._units.boarding_options() if order == 'Load' else ()
        roster = self._units.transport_roster() if active and order != 'Load' else ()
        cargo.visible = len(choices_to_board) > 1 or bool(roster)
        if len(choices_to_board) > 1:
            cargo.tooltip_text = 'Choose a transport to board'
            for carrier in choices_to_board:
                cargo.add_item(carrier.name, carrier.id)
            cargo.select(next((i for i, carrier in enumerate(choices_to_board) if carrier.id == previous_cargo), 0))
        elif roster:
            cargo.tooltip_text = 'Select the transport or a passenger'
            carrier = roster[0]
            capacity = self._controller.game.scenario.rules.units[carrier.prototype].capacity
            cargo.add_item(f'{carrier.name} ({len(roster) - 1}/{capacity})', carrier.id)
            for passenger in roster[1:]:
                cargo.add_item(passenger.name, passenger.id)
            cargo.select(next((i for i, member in enumerate(roster) if member is unit), 0))
        jobs = cast(OptionButton, self.get_node('HUD/Units/Jobs'))
        previous = jobs.get_selected_id()
        jobs.clear()
        if not active:
            self._preview_route = False
        choices = self._units.worker_choices() if active else ()
        for index, choice in enumerate(choices):
            duration = f'{choice.turns} turns' if choice.turns is not None else 'no progress'
            jobs.add_item(f'{choice.name} ({duration})', choice.job)
            if choice.job == previous:
                jobs.select(index)
        jobs.visible = bool(choices)
        work = cast(BaseButton, self.get_node('HUD/Units/Work'))
        work.visible = bool(choices)
        work.disabled = not bool(choices)
        if not active:
            text = 'Waiting for your turn'
        elif unit is None:
            text = 'Click a unit; right-click to move; double-click a city'
        else:
            text = f'{unit.name}  •  HP {unit.hit_points}/{max_hit_points(self._controller.game, unit)}  •  Moves {unit.movement_remaining:g}'
        if unit is not None and unit.automating:
            text += '  •  Automated'
        if unit is not None and unit.exploring:
            text += '  •  Exploring'
        if unit is not None and unit.goto_destination is not None:
            text += f'  •  Destination: {unit.goto_destination}'
        if unit is not None and unit.worker_job is not None:
            job = self._controller.game.scenario.rules.worker_jobs[unit.worker_job]
            remaining = turns_to_finish(self._controller.game, unit, unit.worker_job)
            text += f'  •  {job.name}: {remaining} turns' if remaining is not None else f'  •  {job.name}: no progress'
        self._unit_status.text = text + ('  •  ' + message if message else '')

    def domestic_spending(self, value: int, science: bool) -> str:
        try:
            request = self._economy.open()
            new_science = value if science else min(request.science, 10 - value)
            new_luxury = min(request.luxury, 10 - value) if science else value
            self._economy.apply(request, new_science, new_luxury)
            self._map.call('refresh_city_labels')
            return ''
        except ValueError as error:
            return str(error)

    def domestic_revolution(self) -> str:
        try:
            player = self._economy.player(self._controller.game.turn)
            start_revolution(self._controller.game, player.civilization, rng=self._controller.rng)
            self._map.call('refresh_city_labels')
            return ''
        except ValueError as error:
            return str(error)

    def domestic_government(self, government: int) -> str:
        try:
            player = self._economy.player(self._controller.game.turn)
            select_government(self._controller.game, player.civilization, government)
            self._map.call('refresh_city_labels')
            return ''
        except ValueError as error:
            return str(error)

    def open_economy(self) -> None:
        if self._failed:
            return
        try:
            request = self._economy.open()
            self._spending_request = request
            player = self._economy.player(request.turn)
            forecast = self._economy.forecast(request)
            for name, value in (('Science', request.science), ('Luxury', request.luxury)):
                options = cast(OptionButton, self.get_node('Economy/Contents/' + name))
                options.clear()
                for rate in range(11):
                    options.add_item(f'{rate * 10}%', rate)
                options.select(value)
            text = (f'Treasury: {player.gold}   •   Net gold per turn: {forecast.net_gold:+d}\n'
                    f'Science per turn: {forecast.beakers}   •   Luxury output: {forecast.happiness}\n'
                    f'Building maintenance: {forecast.maintenance}   •   Unit support: {forecast.unit_support}')
            cast(Label, self.get_node('Economy/Contents/Forecast')).text = text
            cast(Label, self.get_node('Economy/Contents/Error')).text = ''
            self.preview_spending(0)
            cast(ConfirmationDialog, self.get_node('Economy')).popup_centered()
        except ValueError as error:
            self.refresh_units(str(error))

    def preview_spending(self, index: int) -> None:
        science = cast(OptionButton, self.get_node('Economy/Contents/Science')).get_selected_id()
        luxury = cast(OptionButton, self.get_node('Economy/Contents/Luxury')).get_selected_id()
        tax = 10 - science - luxury
        cast(Label, self.get_node('Economy/Contents/Taxes')).text = f'Taxes: {tax * 10}%' if tax >= 0 else 'Combined spending exceeds 100%'
        cast(ConfirmationDialog, self.get_node('Economy')).get_ok_button().disabled = tax < 0

    def confirm_spending(self) -> None:
        if self._spending_request is None or self._failed:
            return
        try:
            science = cast(OptionButton, self.get_node('Economy/Contents/Science')).get_selected_id()
            luxury = cast(OptionButton, self.get_node('Economy/Contents/Luxury')).get_selected_id()
            self._economy.apply(self._spending_request, science, luxury)
            self._map.call('refresh_city_labels')
            self.open_economy()
        except ValueError as error:
            cast(Label, self.get_node('Economy/Contents/Error')).text = str(error)

    def cancel_spending(self) -> None:
        self._spending_request = None

    def advisor_research(self, technology: int, append: bool) -> str:
        try:
            request = self._research.open()
            self._research.choose(request, technology, append=append)
            self.refresh_units('Research updated')
            return ''
        except ValueError as error:
            return str(error)

    def open_research(self) -> None:
        if self._failed:
            return
        try:
            request = self._research.open()
            self._research_request = request
            player = self._research.player(request)
            game = self._controller.game
            technologies = game.scenario.rules.technologies
            choices = cast(OptionButton, self.get_node('Research/Contents/Technology'))
            choices.clear()
            options = self._research.options(request)
            target = player.research_queue[-1] if player.research_queue else player.researching
            for index, technology in enumerate(options):
                choices.add_item(technologies[technology].name, technology)
                if technology == target:
                    choices.select(index)
            current = technologies[player.researching].name if player.researching is not None else 'None'
            text = f'Current research: {current}\nInvested science: {player.beakers}   •   Free discoveries: {player.free_technologies}'
            cast(Label, self.get_node('Research/Contents/Status')).text = text
            dialog = cast(ConfirmationDialog, self.get_node('Research'))
            dialog.ok_button_text = 'Claim Discovery' if request.free else 'Set Research'
            cast(Button, self.get_node('Research/Contents/Defer')).visible = self._research_end_turn_prompt
            dialog.get_ok_button().disabled = not bool(options)
            cast(Label, self.get_node('Research/Contents/Error')).text = ''
            self.preview_research(choices.selected)
            if not dialog.visible:
                dialog.popup_centered()
        except ValueError as error:
            self.refresh_units(str(error))

    def preview_research(self, index: int) -> None:
        if self._research_request is None:
            return
        choices = cast(OptionButton, self.get_node('Research/Contents/Technology'))
        target = choices.get_selected_id()
        label = cast(RichTextLabel, self.get_node('Research/Contents/Preview'))
        if target < 0:
            label.text = 'No technologies available in the current era.'
            return
        try:
            player = self._research.player(self._research_request)
            game = self._controller.game
            if self._research_request.free:
                label.text = 'Choose one free discovery. Prerequisites are waived.'
            else:
                path = research_path(game, player, target)
                names = ' → '.join(game.scenario.rules.technologies[item].name for item in path)
                turns = estimate_research_turns(game, player, path[0])
                cost = remaining_research_cost(game, player, path[0])
                estimate = f"{turns} turns" if turns is not None else "no science income"
                label.text = f"Research order: {names}\nNext discovery: {cost} science remaining; {estimate}\nChanging targets resets invested science."
        except ValueError as error:
            label.text = str(error)

    def confirm_research(self) -> None:
        if self._research_request is None or self._failed:
            return
        try:
            target = cast(OptionButton, self.get_node('Research/Contents/Technology')).get_selected_id()
            free_discovery = self._research_request.free
            self._research.choose(self._research_request, target)
            self._map.call('refresh_city_labels')
            if free_discovery and self.should_prompt_for_research():
                self.open_research()
                return
            self.cancel_research()
            cast(ConfirmationDialog, self.get_node('Research')).hide()
        except ValueError as error:
            cast(Label, self.get_node('Research/Contents/Error')).text = str(error)

    def cancel_research(self) -> None:
        self._research_request = None
        self._research_end_turn_prompt = False

    def should_prompt_for_research(self) -> bool:
        if self._human is None or self._human.defeated:
            return False
        if not services().settings.boolean("Preferences", "PromptForResearch", True):
            return False
        request = self._research.open()
        player = self._research.player(request)
        return (request.free or player.researching is None) and bool(self._research.options(request))

    def defer_research(self) -> None:
        if not self._research_end_turn_prompt:
            return
        self.cancel_research()
        cast(ConfirmationDialog, self.get_node('Research')).hide()
        self.finish_turn()

    def open_city(self, x: int, y: int) -> None:
        if self._failed:
            return
        self._city_request = self._cities.open(x, y)
        city = self._cities.city(self._city_request)
        can_browse = sum(other.owner == city.owner and other.size > 0
                         for other in self._controller.game.cities) > 1
        for button in ('Previous', 'Next'):
            cast(BaseButton, self.get_node(f'City/Contents/Navigation/{button}')).disabled = not can_browse
        self._map.call('show_city_assignments', city.id)
        self._production_options = self._cities.options(self._city_request)
        choices = cast(OptionButton, self.get_node('City/Contents/Production'))
        choices.clear()
        labels = self._cities.production_labels(self._city_request, self._production_options)
        for index, (option, label) in enumerate(zip(self._production_options, labels, strict=True)):
            choices.add_item(label, index)
            if ((option.kind == 'unit' and city.producing_unit == option.index)
                    or (option.kind == 'building' and city.producing_building == option.index)
                    or (option.kind == 'wealth' and city.producing_inflow is not None)):
                choices.select(index)
        residents = cast(OptionButton, self.get_node('City/Contents/Residents'))
        residents.clear()
        self._residents = tuple(city.residents)
        kinds = self._controller.game.scenario.rules.citizens
        for index, resident in enumerate(self._residents):
            job = f'Tile {resident.tile_worked}' if resident.tile_worked is not None else kinds[resident.citizen_type].singular_name
            residents.add_item(f'Citizen {index + 1}: {job} ({resident.mood.name.lower()})', index)
        self.select_resident(0)
        self.refresh_city_summary(city.id)
        cast(Label, self.get_node('City/Contents/Error')).text = ''
        for child in self.get_node('City/Contents').get_children():
            if child is not None:
                child.size_flags_vertical = 0
        dialog = cast(ConfirmationDialog, self.get_node('City'))
        dialog.title = city.name
        if not dialog.visible:
            dialog.popup_centered()

    def previous_city(self) -> None:
        self.browse_city(-1)

    def next_city(self) -> None:
        self.browse_city(1)

    def browse_city(self, direction: int) -> None:
        if self._city_request is None or self._failed:
            return
        try:
            current = self._cities.city(self._city_request)
            cities = [city for city in self._controller.game.cities
                      if city.owner == current.owner and city.size > 0]
            position = next(index for index, city in enumerate(cities) if city.id == current.id)
            target = cities[(position + direction) % len(cities)]
            self.open_city(target.x, target.y)
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def refresh_city_summary(self, city_id: int) -> None:
        game = self._controller.game
        city = next(item for item in game.cities if item.id == city_id)
        rules = game.scenario.rules
        hydro = Hydrology.from_world(game.world)
        corruption = corruption_levels(game)[city.id]
        food = city_food(game, city, hydro)
        production = city_production(game, city, corruption, hydro)
        commerce = city_commerce(game, city, corruption, hydro)
        culture = culture_rates(game.cities, game.players, game.world, rules, game.year)[city.id]
        buildings = effective_buildings(city, game.cities, game.players, game.world, rules)
        label = city_labels(game)[city_id]
        growth = ' · shrinking' if food.surplus < 0 else '' if food.turns is None else f' · growth in {food.turns}'
        summary = cast(Label, self.get_node('City/Contents/Summary'))
        summary.text = (
            f'Population {city.size} · Food {city.food_stored}/{food.food_box} ({food.surplus:+d}/turn){growth}\n'
            f'Producing: {label.production} · {city.shields_stored} stored · {production.useful} shields/turn\n'
            f'Tax {commerce.taxes} · Science {commerce.beakers} · Luxury {commerce.happiness} · Corruption {commerce.corrupted}\n'
            f'Culture {city.culture.get(city.owner, 0)} ({culture:+d}/turn) · Maintenance {city_maintenance(game, city)} gold'
        )
        summary.tooltip_text = 'Buildings: ' + (', '.join(rules.buildings[item.building].name for item in buildings) or 'none')

    def select_resident(self, index: int) -> None:
        if self._city_request is None or not 0 <= index < len(self._residents):
            return
        try:
            self._assignments = self._cities.citizen_choices(self._city_request, self._residents[index])
            choices = cast(OptionButton, self.get_node('City/Contents/Assignment'))
            choices.clear()
            for item, choice in enumerate(self._assignments):
                kind = self._controller.game.scenario.rules.citizens[choice.citizen_type]
                name = f'Work tile {choice.tile}' if choice.tile is not None else f'{kind.singular_name} — science {kind.research}, tax {kind.taxes}, luxury {kind.luxuries}'
                choices.add_item(name, item)
                resident = self._residents[index]
                if (resident.citizen_type, resident.tile_worked) == (choice.citizen_type, choice.tile):
                    choices.select(item)
            cast(BaseButton, self.get_node('City/Contents/Assign')).disabled = not bool(self._assignments)
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def assign_resident(self) -> None:
        if self._city_request is None or self._failed:
            return
        try:
            index = cast(OptionButton, self.get_node('City/Contents/Residents')).get_selected_id()
            assignment = cast(OptionButton, self.get_node('City/Contents/Assignment')).get_selected_id()
            if not (0 <= index < len(self._residents) and 0 <= assignment < len(self._assignments)):
                raise ValueError('Select a resident and assignment')
            request = self._city_request
            self._cities.assign_resident(request, self._residents[index], self._assignments[assignment])
            city = self._cities.city(request)
            self.open_city(city.x, city.y)
            self._map.call('refresh_city_labels')
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def confirm_production(self) -> None:
        if self._city_request is None or self._failed:
            return
        try:
            index = cast(OptionButton, self.get_node('City/Contents/Production')).get_selected_id()
            if not 0 <= index < len(self._production_options):
                raise ValueError('Select an item to produce')
            self._cities.choose(self._city_request, self._production_options[index])
            self._city_request = None
            cast(ConfirmationDialog, self.get_node('City')).hide()
            self._map.call('refresh_city_labels')
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def request_abandon(self) -> None:
        if self._city_request is None or self._failed:
            return
        try:
            city = self._cities.city(self._city_request)
            game = self._controller.game
            garrison = sum(unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
                           for unit in game.units)
            message = f'Abandon {city.name} permanently?'
            if garrison:
                message += f'\nUnits in the city will be lost ({garrison}).'
            if (not any(other.owner == city.owner and other.id != city.id and other.size > 0
                        for other in game.cities)
                    and not any(unit.owner == city.owner and (unit.x, unit.y) != (city.x, city.y)
                                and game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY
                                for unit in game.units)):
                message += '\nThis will eliminate your civilization.'
            self._abandon_request = self._city_request
            dialog = cast(ConfirmationDialog, self.get_node('City/Abandon'))
            dialog.dialog_text = message
            dialog.popup_centered()
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def confirm_abandon(self) -> None:
        request = self._abandon_request
        self.cancel_abandon()
        if request is None or self._failed:
            return
        try:
            city = self._cities.city(request)
            result = self._cities.abandon(request)
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)
            return
        self.cancel_city()
        cast(ConfirmationDialog, self.get_node('City')).hide()
        self._human = self._controller.human_turn
        if city.owner in result.defeated:
            self._units.clear_selection()
            self._status.text += '   •   Defeated'
        elif self._units.current() is None:
            self.advance_unit_selection()
        self._map.call('refresh_city_labels')
        self.refresh_units(f'{city.name} abandoned')

    def cancel_abandon(self) -> None:
        self._abandon_request = None

    def request_hurry(self) -> None:
        if self._city_request is None or self._failed:
            return
        try:
            self._hurry_quote = self._cities.hurry_cost(self._city_request)
            quote = self._hurry_quote
            cost = f'{quote.gold} gold' if quote.gold else f'{quote.population} citizens and {quote.unhappiness} turns of rush unhappiness'
            dialog = cast(ConfirmationDialog, self.get_node('City/Hurry'))
            dialog.dialog_text = f'Hurry the current production for {cost}?'
            dialog.popup_centered()
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def confirm_hurry(self) -> None:
        if self._city_request is None or self._hurry_quote is None or self._failed:
            return
        try:
            request = self._city_request
            self._cities.hurry(request, self._hurry_quote)
            self._hurry_quote = None
            city = self._cities.city(request)
            self.open_city(city.x, city.y)
            self._map.call('refresh_city_labels')
            player = self._controller.game.players[self._controller.game.human_player]
            self._status.text = f'{self._controller.game.scenario.options.calendar.display(self._controller.game.turn)}   •   Turn {self._controller.game.turn}   •   Treasury: {player.gold}'
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def cancel_hurry(self) -> None:
        self._hurry_quote = None

    def city_dialog_visibility_changed(self) -> None:
        if not cast(ConfirmationDialog, self.get_node('City')).visible:
            self._map.call('show_city_assignments', -1)

    def cancel_city(self) -> None:
        self._city_request = None

    def open_disband(self) -> None:
        if self._failed:
            return
        try:
            request = self._units.request_disband()
            self._disband_request = request
            unit = self._units.current()
            assert unit is not None
            text = f'Disband {unit.name}? This removes the unit permanently.'
            if request.shields:
                text += f'\nThe city receives {request.shields} shields.'
            if request.cargo:
                text += f'\nIts {len(request.cargo)} transported unit(s) will also be lost.'
            if request.eliminates:
                text += '\nThis will eliminate your civilization.'
            dialog = cast(ConfirmationDialog, self.get_node('Disband'))
            dialog.dialog_text = text
            dialog.popup_centered()
        except ValueError as error:
            self.refresh_units(str(error))

    def confirm_disband(self) -> None:
        if self._disband_request is None or self._failed:
            return
        try:
            result = self._units.confirm_disband(self._disband_request)
            self._disband_request = None
            self.advance_unit_selection()
            self._map.call('refresh_city_labels')
            self.refresh_units(f'Unit disbanded; {result.shields} shields recovered')
        except ValueError as error:
            self.refresh_units(str(error))

    def cancel_disband(self) -> None:
        self._disband_request = None

    def open_founding(self) -> None:
        if self._failed:
            return
        try:
            self._founding = self._units.request_founding()
            name = cast(LineEdit, self.get_node('FoundCity/Contents/Name'))
            name.text = self._founding.suggested_name
            cast(Label, self.get_node('FoundCity/Contents/Error')).text = ''
            cast(ConfirmationDialog, self.get_node('FoundCity')).popup_centered()
            name.grab_focus()
            name.select_all()
        except ValueError as error:
            self.refresh_units(str(error))

    def confirm_founding(self) -> None:
        if self._founding is None or self._failed:
            return
        try:
            name = cast(LineEdit, self.get_node('FoundCity/Contents/Name')).text
            city = self._units.confirm_founding(self._founding, name)
            self._founding = None
            cast(ConfirmationDialog, self.get_node('FoundCity')).hide()
            self.advance_unit_selection()
            self._map.call('refresh_city_labels')
            game = self._controller.game
            date = game.scenario.options.calendar.display(game.turn)
            self.refresh_units(f'{city.name} founded in {date}')
        except ValueError as error:
            cast(Label, self.get_node('FoundCity/Contents/Error')).text = str(error)

    def cancel_founding(self) -> None:
        self._founding = None

    def start_work(self) -> None:
        if self._failed:
            return
        job = cast(OptionButton, self.get_node('HUD/Units/Jobs')).get_selected_id()
        self.perform_work(job)

    def perform_work(self, job: int) -> None:
        try:
            completed = self._units.work(job)
            self.advance_unit_selection()
            self._map.call('refresh_city_labels')
            message = ''
            if completed is not None:
                message = self.forest_shield_notice(completed) or 'Improvement completed'
            self.refresh_units(message)
        except ValueError as error:
            self.refresh_units(str(error))

    def automate_worker(self) -> None:
        if self._failed:
            return
        try:
            moves: list[MoveResult] = []
            message = self._units.toggle_worker_automation(report_move=moves.append)
            unit = self._units.current()
            if unit is not None and unit.automating:
                self.advance_unit_selection()
            self._map.call('refresh_city_labels')
            notices = [notice for move in moves for notice in self.movement_notices(move)]
            self.refresh_units(' · '.join([message, *notices]))
        except ValueError as error:
            self.refresh_units(str(error))

    def explore_unit(self) -> None:
        if self._failed:
            return
        try:
            moves: list[MoveResult] = []
            message = self._units.toggle_exploration(report_move=moves.append)
            unit = self._units.current()
            if unit is None or unit.exploring:
                self.advance_unit_selection()
            self._map.call('refresh_city_labels')
            notices = [notice for move in moves for notice in self.movement_notices(move)]
            self.refresh_units(' · '.join([message, *notices]))
        except ValueError as error:
            self.refresh_units(str(error))

    def skip_unit(self) -> None:
        self.unit_order('skip')

    def next_unit(self) -> None:
        self.select_next_unit(False)

    def advance_unit_selection(self) -> None:
        previous = self._units.selected
        unit = self._units.after_order()
        if unit is not None and unit.id != previous:
            self._map.call('center_tile', unit.x, unit.y)

    def wait_unit(self) -> None:
        self.select_next_unit(True)

    def select_next_unit(self, wait: bool) -> None:
        if self._failed:
            return
        try:
            unit = self._units.wait() if wait else self._units.next_unit()
            if unit is not None:
                self._map.call('center_tile', unit.x, unit.y)
            self.refresh_units('' if unit else 'No units need orders')
        except ValueError as error:
            self.refresh_units(str(error))

    def fortify_unit(self) -> None:
        self.unit_order('fortify')

    def wake_unit(self) -> None:
        unit = self._units.current()
        if unit is not None and unit.worker_job is not None:
            self.open_stop_work()
            return
        self.unit_order('wake')

    def open_stop_work(self) -> None:
        if self._failed:
            return
        try:
            request = self._units.request_stop_work()
            self._stop_work_request = request
            job = self._controller.game.scenario.rules.worker_jobs[request.job]
            duration = f'{request.turns} turns remaining' if request.turns is not None else 'no progress possible'
            dialog = cast(ConfirmationDialog, self.get_node('StopWork'))
            dialog.dialog_text = f'This worker is assigned to {job.name} ({duration}).\nStop this job? Its accumulated work will be lost.'
            dialog.popup_centered()
        except ValueError as error:
            self.refresh_units(str(error))

    def confirm_stop_work(self) -> None:
        if self._stop_work_request is None or self._failed:
            return
        try:
            self._units.confirm_stop_work(self._stop_work_request)
            unit = self._units.current()
            self.refresh_units('Work stopped; no movement remaining' if unit is not None and unit.movement_remaining <= 0 else 'Work stopped')
        except ValueError as error:
            self.refresh_units(str(error))
        self._stop_work_request = None

    def cancel_stop_work(self) -> None:
        self._stop_work_request = None

    def unit_order(self, order: str) -> None:
        if self._failed:
            return
        try:
            if order == 'skip':
                self._units.skip()
            elif order == 'fortify':
                self._units.fortify()
            elif order == 'wake':
                self._units.wake()
            if order != 'wake':
                self.advance_unit_selection()
            self.refresh_units()
        except ValueError as error:
            self.refresh_units(str(error))

    def selected_unit(self) -> int:
        unit = self._units.current()
        return unit.id if unit is not None else -1

    def describe_offer(self, offer: TradeOffer) -> str:
        rules = self._controller.game.scenario.rules
        parts = [rules.technologies[index].name for index in offer.technologies]
        parts.extend(f'{rules.resources[index].name} for {rules.deal_duration} turns' for index in offer.resources)
        if offer.gold:
            parts.append(f'{offer.gold} gold')
        if offer.gold_per_turn:
            parts.append(f'{offer.gold_per_turn} gold per turn for {rules.deal_duration} turns')
        return ', '.join(parts) or 'Nothing'

    def end_turn(self) -> None:
        if self._human is None or self._end.disabled:
            return
        if self.should_prompt_for_research():
            self._research_end_turn_prompt = True
            self.open_research()
            return
        self.finish_turn()

    def finish_turn(self) -> None:
        if self._human is None or self._end.disabled:
            return
        try:
            completed = self._controller.end_human_turn(turn=self._human.turn)
            for job in completed.jobs:
                notice = self.forest_shield_notice(job)
                if notice:
                    self._pending_turn_news.append(notice + '.')
            self._pending_turn_news.extend(f'{name} was lost at sea.' for name in completed.shipwrecks)
            self._units.clear_selection()
            self._human = None
            self._status.text = 'Processing turns…'
            self.schedule_advance()
        except Exception as error:
            self.show_error(str(error))

    def forest_shield_notice(self, job: JobCompletion) -> str:
        if not job.shields:
            return ''
        game = self._controller.game
        city = next((city for city in game.cities if city.id == job.shield_city
                     and city.owner == game.human_player), None)
        return f'Clearing forest added {job.shields} shields to {city.name}' if city is not None else ''

    def contact_tile(self, x: int, y: int) -> None:
        if self._human is None or self._human.defeated:
            return
        game = self._controller.game
        owner = self._human.owner
        tile = game.world.tile_at(x, y)
        if tile is None or (tile.x, tile.y) not in game.visibility[owner].visible:
            return
        civilizations = [city.owner for city in game.cities if city.size > 0 and (city.x, city.y) == (tile.x, tile.y)]
        civilizations.extend(unit.owner for unit in game.units
                             if (unit.x, unit.y) == (tile.x, tile.y) and unit.transported_by is None)
        target = next((candidate for candidate in civilizations
                       if candidate not in (0, owner) and game.players[candidate].included
                       and not game.players[candidate].defeated), None)
        if target is None:
            self.refresh_units('No foreign civilization on this tile.')
            return
        establish_contact(game, owner, target)
        self.show_diplomacy(target)

    def open_diplomacy(self) -> None:
        self.show_diplomacy()

    def show_diplomacy(self, preferred: int | None = None) -> None:
        if self._human is None or self._human.defeated:
            return
        game = self._controller.game
        contacts = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts'))
        previous = contacts.get_selected_id() if preferred is None else preferred
        contacts.clear()
        for row in foreign_report(game, self._human.owner):
            state = 'War' if row.at_war else 'Peace'
            contacts.add_item(f'{row.name} · {state}', row.civilization)
            if row.civilization == previous:
                contacts.select(contacts.item_count - 1)
        if previous < 0 and contacts.item_count > 0:
            contacts.select(0)
        self.update_diplomacy(contacts.selected)
        target = contacts.get_selected_id()
        portrait = (load_leader_portrait(game.scenario.civilizations[target].civilopedia_entry,
                                        game.players[target].era, target) if target >= 0 else None)
        leader = cast(TextureRect, self.get_node('Diplomacy/LeaderFrame/Leader'))
        leader.visible = portrait is not None
        if portrait is not None:
            leader.texture = portrait
            leader.set_position(Vector2.new3(0, 0))
            leader.set_size(Vector2.new3(115, 115))
            leader.set_scale(Vector2.new3(1.7, 1.7))
        dialog = cast(AcceptDialog, self.get_node('Diplomacy'))
        if target >= 0:
            dialog.title = f'Diplomacy with {game.scenario.civilizations[target].name}'
        if not dialog.visible:
            dialog.popup_centered()
        self.get_node('Diplomacy/LeaderFrame').set_position(Vector2.new3(414, 81))
        self.get_node('Diplomacy/LeaderFrame').set_size(Vector2.new3(196, 196))

    def update_diplomacy(self, _index: int) -> None:
        if self._human is None:
            return
        game = self._controller.game
        owner = self._human.owner
        target = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts')).get_selected_id()
        action = cast(Button, self.get_node('Diplomacy/Contents/Action'))
        status = cast(Label, self.get_node('Diplomacy/Contents/Status'))
        negotiate = cast(Button, self.get_node('Diplomacy/Contents/Negotiate'))
        action.disabled = True
        negotiate.disabled = True
        negotiate.text = 'Negotiate'
        if target < 0:
            status.text = 'No known civilizations.'
            return
        at_war = game.diplomacy.at_war(owner, target)
        negotiate.text = 'Negotiate Peace' if at_war else 'Negotiate Trade'
        action.disabled = at_war or game.diplomacy.locked_peace(owner, target)
        negotiate.disabled = not accepts_contact(game, target, owner)
        status.text = ''
        if game.diplomacy.locked_war(owner, target):
            status.text = 'This scenario locks these civilizations at war.'
        elif game.diplomacy.locked_peace(owner, target):
            status.text = 'This scenario locks these civilizations at peace.'
        elif negotiate.disabled:
            status.text = 'Their leader refuses to negotiate.'

    def request_diplomacy(self) -> None:
        if self._human is None:
            return
        contacts = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts'))
        self.update_diplomacy(contacts.selected)
        if cast(Button, self.get_node('Diplomacy/Contents/Action')).disabled:
            return
        game = self._controller.game
        target = contacts.get_selected_id()
        self._diplomacy_request = (game.turn, target)
        dialog = cast(ConfirmationDialog, self.get_node('Diplomacy/Confirm'))
        dialog.dialog_text = f'Declare war on {game.scenario.civilizations[target].name}?'
        dialog.popup_centered()

    def cancel_diplomacy(self) -> None:
        self._diplomacy_request = None

    def confirm_diplomacy(self) -> None:
        request = self._diplomacy_request
        self.cancel_diplomacy()
        if request is None or self._human is None or self._human.defeated:
            return
        turn, target = request
        game = self._controller.game
        owner = self._human.owner
        if turn != game.turn or target not in game.players[owner].contacts:
            return
        try:
            declare_war(game, owner, target, rng=self._controller.rng)
            self.open_diplomacy()
            self.refresh_units()
        except ValueError as error:
            cast(Label, self.get_node('Diplomacy/Contents/Status')).text = str(error)

    def open_negotiation(self) -> None:
        if self._human is None or self._human.defeated:
            return
        contacts = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts'))
        self.update_diplomacy(contacts.selected)
        if cast(Button, self.get_node('Diplomacy/Contents/Negotiate')).disabled:
            return
        game = self._controller.game
        owner, target = self._human.owner, contacts.get_selected_id()
        peace = game.diplomacy.at_war(owner, target)
        duration = game.scenario.rules.deal_duration
        network = TradeNetwork(game, owner=owner, trade_with=target) if not peace and duration > 0 else None
        self._negotiation = (game.turn, target, peace)
        passage = cast(BaseButton, self.get_node('Diplomacy/Negotiation/Contents/RightOfPassage'))
        passage.button_pressed = False
        passage.disabled = not can_offer_right_of_passage(game, owner, target)
        embargo = cast(OptionButton, self.get_node('Diplomacy/Negotiation/Contents/Embargo'))
        embargo.clear()
        embargo.add_item('No trade embargo', 0)
        eligible = embargo_targets(game, owner, target)
        for civilization in sorted(eligible, key=lambda index: game.scenario.civilizations[index].name):
            embargo.add_item(f'Embargo {game.scenario.civilizations[civilization].name} · {duration} turns',
                             civilization)
        embargo.select(0)
        embargo.visible = bool(eligible)
        for side, giver, recipient in (('Give', owner, target), ('Receive', target, owner)):
            path = f'Diplomacy/Negotiation/Contents/Terms/{side}'
            gold = cast(SpinBox, self.get_node(f'{path}/Gold'))
            gold.max_value = max(0, game.players[giver].gold)
            gold.value = 0
            recurring = cast(SpinBox, self.get_node(f'{path}/GoldPerTurn'))
            recurring.max_value = affordable_gold_per_turn(game, giver)
            recurring.value = 0
            technologies = cast(ItemList, self.get_node(f'{path}/Technologies'))
            technologies.clear()
            available = tradable_technologies(game, giver, recipient)
            rules = game.scenario.rules.technologies
            for technology in sorted(available, key=lambda index: rules[index].name):
                row = technologies.add_item(rules[technology].name)
                technologies.set_item_metadata(row, technology)
            if network is not None:
                resources = game.scenario.rules.resources
                for index in sorted(network.exportable_resources(giver, recipient), key=lambda index: resources[index].name):
                    row = technologies.add_item(f'{resources[index].name} · {duration} turns')
                    technologies.set_item_metadata(row, -index - 1)
        status = cast(Label, self.get_node('Diplomacy/Negotiation/Contents/Status'))
        status.text = 'Both sides offer a peace treaty.' if peace else ''
        portrait = load_leader_portrait(game.scenario.civilizations[target].civilopedia_entry,
                                        game.players[target].era, target)
        leader = cast(TextureRect, self.get_node('Diplomacy/Negotiation/LeaderFrame/Leader'))
        leader.visible = portrait is not None
        if portrait is not None:
            leader.texture = portrait
            leader.set_position(Vector2.new3(0, 0))
            leader.set_size(Vector2.new3(115, 115))
            leader.set_scale(Vector2.new3(1.7, 1.7))
        dialog = cast(ConfirmationDialog, self.get_node('Diplomacy/Negotiation'))
        title = 'Peace Treaty' if peace else 'Trade'
        dialog.title = f'{title} with {game.scenario.civilizations[target].name}'
        dialog.popup_centered()
        self.get_node('Diplomacy/Negotiation/LeaderFrame').set_position(Vector2.new3(414, 81))
        self.get_node('Diplomacy/Negotiation/LeaderFrame').set_size(Vector2.new3(196, 196))

    def negotiation_offer(self, side: str, peace: bool) -> TradeOffer:
        path = f'Diplomacy/Negotiation/Contents/Terms/{side}'
        gold = cast(SpinBox, self.get_node(f'{path}/Gold'))
        gold.apply()
        recurring = cast(SpinBox, self.get_node(f'{path}/GoldPerTurn'))
        recurring.apply()
        technologies = cast(ItemList, self.get_node(f'{path}/Technologies'))
        selected = tuple(int(technologies.get_item_metadata(row)) for row in range(technologies.item_count)
                         if technologies.is_selected(row))
        return TradeOffer(int(gold.value), tuple(index for index in selected if index >= 0), peace,
                          tuple(-index - 1 for index in selected if index < 0), int(recurring.value))

    def current_proposal(self) -> TradeDeal:
        if self._negotiation is None or self._human is None or self._human.defeated:
            raise ValueError('Open negotiations during your turn.')
        turn, target, peace = self._negotiation
        if turn != self._controller.game.turn:
            raise ValueError('The proposal has expired.')
        passage = cast(BaseButton, self.get_node('Diplomacy/Negotiation/Contents/RightOfPassage'))
        embargo = cast(OptionButton, self.get_node('Diplomacy/Negotiation/Contents/Embargo')).get_selected_id()
        return TradeDeal(self._human.owner, target, self.negotiation_offer('Give', peace),
                         self.negotiation_offer('Receive', peace), right_of_passage=passage.button_pressed,
                         embargo_target=embargo if embargo > 0 else None)

    def suggest_negotiation(self) -> None:
        status = cast(Label, self.get_node('Diplomacy/Negotiation/Contents/Status'))
        try:
            deal = suggest_terms(self._controller.game, self.current_proposal())
            for side, offer in (('Give', deal.gives), ('Receive', deal.receives)):
                path = f'Diplomacy/Negotiation/Contents/Terms/{side}'
                cast(SpinBox, self.get_node(f'{path}/Gold')).value = offer.gold
                technologies = cast(ItemList, self.get_node(f'{path}/Technologies'))
                for row in range(technologies.item_count):
                    if int(technologies.get_item_metadata(row)) in offer.technologies:
                        technologies.select(row, False)
            status.text = 'They would accept the terms shown.'
        except ValueError as error:
            status.text = str(error)

    def submit_negotiation(self) -> None:
        game = self._controller.game
        status = cast(Label, self.get_node('Diplomacy/Negotiation/Contents/Status'))
        try:
            deal = self.current_proposal()
            offered, requested = proposal_values(game, deal)
            if offered < requested:
                status.text = f'They value your offer at {offered} gold and want {requested} gold in return.'
                return
            execute_deal(game, deal)
        except ValueError as error:
            status.text = str(error)
            return
        self._negotiation = None
        cast(ConfirmationDialog, self.get_node('Diplomacy/Negotiation')).hide()
        self.open_diplomacy()
        cast(Label, self.get_node('Diplomacy/Contents/Status')).text = 'Agreement accepted.'
        date = game.scenario.options.calendar.display(game.turn)
        self._status.text = f'{date}   •   Turn {game.turn}   •   Treasury: {game.players[deal.proposer].gold}'
        self._map.call('refresh_city_labels')
        self.refresh_units()

    def accept_trade(self) -> None:
        self.answer_trade(True)

    def reject_trade(self) -> None:
        self.answer_trade(False)

    def answer_trade(self, accepted: bool) -> None:
        try:
            self.handle_event(self._controller.respond_to_trade(accept=accepted))
        except Exception as error:
            self.show_error(str(error))

    def show_error(self, message: str) -> None:
        self._failed = True
        self._end.disabled = True
        self._status.text = 'Turn processing stopped'
        self.refresh_units()
        dialog = cast(AcceptDialog, self.get_node('Notice'))
        dialog.dialog_text = message
        dialog.popup_centered()

    def pan_left(self) -> None:
        self._map.call('pan', -160.0, 0.0)

    def pan_right(self) -> None:
        self._map.call('pan', 160.0, 0.0)

    def pan_up(self) -> None:
        self._map.call('pan', 0.0, -100.0)

    def pan_down(self) -> None:
        self._map.call('pan', 0.0, 100.0)

    def open_game_menu(self) -> None:
        menu = cast(AcceptDialog, self.get_node('GameMenu'))
        cast(Button, self.get_node('GameMenu/Contents/Save')).disabled = not self.awaiting_human()
        cast(Button, self.get_node('GameMenu/Contents/TurnReport')).disabled = not self._turn_report
        menu.popup_centered()

    def open_load(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        dialog = cast(FileDialog, self.get_node('LoadDialog'))
        dialog.call('prefill_latest')
        dialog.popup_centered()

    def show_load_error(self, message: str) -> None:
        self.save_notice(message)

    def open_preferences(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        hud = self.get_node('HUD')
        panel = hud.get_node_or_null('Preferences')
        if panel is None:
            scene = cast(PackedScene, ResourceLoader.instance().load('res://UIElements/preferences.tscn'))
            panel = scene.instantiate()
            hud.add_child(panel)
        cast(Control, panel).show()

    def open_retire(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        game = self._controller.game
        civ = game.scenario.civilizations[game.human_player].name
        dialog = cast(ConfirmationDialog, self.get_node('Retire'))
        dialog.dialog_text = f'Retire as leader of {civ} and return to the main menu?'
        dialog.popup_centered()

    def back_to_menu(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        self.get_node('/root/GlobalSingleton').call('ResetLoadGameFields')
        self.get_tree().change_scene_to_file('res://UIElements/MainMenu/main_menu.tscn')

    def open_save(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        if not self.awaiting_human():
            return
        try:
            folder = services().settings.latest_save_directory
            folder.mkdir(parents=True, exist_ok=True)
            dialog = cast(FileDialog, self.get_node('SaveDialog'))
            dialog.current_dir = str(folder)
            dialog.current_file = suggested_filename(self._controller.game)
            dialog.popup_centered()
        except OSError as error:
            self.save_notice(f'Could not open the save folder: {error}')

    def save_game(self, path: str) -> None:
        if not self.awaiting_human():
            return
        destination = Path(path)
        try:
            if destination.suffix.lower() != '.c7py':
                raise ValueError('Use the .c7py extension for this game')
            save(self._controller, destination)
        except (OSError, ValueError) as error:
            self.save_notice(f'Could not save the game: {error}')
            return
        settings = services().settings
        settings.set('LastGame', 'LatestSave', str(destination.resolve()))
        try:
            settings.save()
        except OSError as error:
            self.save_notice(f'Game saved, but its location could not be remembered: {error}')
            return
        self.refresh_units(f'Saved {destination.name}')

    def save_notice(self, message: str) -> None:
        dialog = cast(AcceptDialog, self.get_node('Notice'))
        dialog.dialog_text = message
        dialog.popup_centered()

    def turn_number(self) -> int:
        return self._controller.game.turn

    def awaiting_human(self) -> bool:
        return self._human is not None and not self._failed

    def has_failed(self) -> bool:
        return self._failed
