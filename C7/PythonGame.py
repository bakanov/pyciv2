"""Godot gameplay host for the typed engine and resumable turn controller."""
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from random import Random
from typing import Literal, cast

from civ3_ai.civilization_ai import AITradePause, AIUnitTurn
from openciv3.advisor_reports import foreign_report
from openciv3.air_missions import can_rebase
from openciv3.autosave import Autosaves
from openciv3.bombardment import BombardResult, can_bombard
from openciv3.border_render import player_colors
from openciv3.borders import expansion_level
from openciv3.building_effects import building_culture_rate, effective_buildings
from openciv3.building_rules import BuildingEffect
from openciv3.cities import CitizenMood, City, CityBuilding, Resident
from openciv3.city_production import turns_until_building_unit
from openciv3.citizen_moods import first_unhappy_city, recalculate_moods
from openciv3.citizen_orders import CitizenAssignment
from openciv3.city_economy import (
    city_commerce,
    city_food,
    city_maintenance,
    city_production,
)
from openciv3.city_growth import forecast_growth
from openciv3.combat import CombatResult, Promotion
from openciv3.combat_strength import CombatRole, combat_strength
from openciv3.corruption import corruption_levels
from openciv3.diplomacy_actions import (
    WarDeclaration,
    accepts_contact,
    declare_war,
    establish_contact,
)
from openciv3.game_state import GameState
from openciv3.godot_media import (
    WORKER_BUTTONS,
    load_descriptor,
    load_leader_portrait,
    load_player_rgb,
    load_popup_background,
    load_texture,
    load_unit_frame,
    set_button_textures,
    unit_media,
)
from openciv3.government_transition import select_government, start_revolution
from openciv3.human_cities import CityRequest, HumanCities, ProductionOption
from openciv3.human_economy import HumanEconomy, SpendingRequest
from openciv3.human_research import HumanResearch, ResearchRequest
from openciv3.human_units import (
    DisbandRequest,
    FoundingRequest,
    HumanUnits,
    StopWorkRequest,
    UnitAlreadyMoved,
    WarBombardRequest,
    WarMoveRequest,
    WorkerRequest,
)
from openciv3.hurry_production import HurryQuote
from openciv3.hydrology import Hydrology
from openciv3.inflows import Inflow
from openciv3.media import TextureSpec
from openciv3.player_economy import player_commerce
from openciv3.research import (
    estimate_research_turns,
    remaining_research_cost,
)
from openciv3.rules import CitizenType, ResourceKind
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
from openciv3.unit_entry import EntryIntent, has_hidden_nationality, resolve_entry
from openciv3.unit_animation import record_unit_action
from openciv3.naval_risk import movement_allowance
from openciv3.unit_indicators import format_movement_points, selected_unit_status
from openciv3.unit_lifecycle import regicide_survival_after_removal
from openciv3.unit_media import unit_icon_index
from openciv3.unit_movement import MoveResult, MoveStatus, PathProgress
from openciv3.unit_render import original_prototype_art, original_unit_art
from openciv3.unit_rules import UnitDomain, UnitOrder
from openciv3.unit_turns import max_hit_points
from openciv3.units import Unit
from openciv3.treasure import is_treasure
from openciv3.victory import VictoryResult, victory_alliance, victory_name
from openciv3.worker_jobs import JobCompletion, turns_to_finish
from openciv3.worker_rules import order_key
from openciv3.world import Overlay, WorldMap
from py4godot.classes import gdclass
from py4godot.classes.AcceptDialog import AcceptDialog
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.Button import Button
from py4godot.classes.ConfirmationDialog import ConfirmationDialog
from py4godot.classes.Control import Control
from py4godot.classes.core import Callable, Color, Rect2i, Vector2, Vector2i
from py4godot.classes.FileDialog import FileDialog
from py4godot.classes.Input import Input
from py4godot.classes.InputEvent import InputEvent
from py4godot.classes.InputEventKey import InputEventKey
from py4godot.classes.InputEventMagnifyGesture import InputEventMagnifyGesture
from py4godot.classes.InputEventMouseButton import InputEventMouseButton
from py4godot.classes.InputEventMouseMotion import InputEventMouseMotion
from py4godot.classes.ItemList import ItemList
from py4godot.classes.Label import Label
from py4godot.classes.LineEdit import LineEdit
from py4godot.classes.NinePatchRect import NinePatchRect
from py4godot.classes.Node import Node
from py4godot.classes.OptionButton import OptionButton
from py4godot.classes.PopupMenu import PopupMenu
from py4godot.classes.RichTextLabel import RichTextLabel
from py4godot.classes.SpinBox import SpinBox
from py4godot.classes.Texture2D import Texture2D
from py4godot.classes.TextureButton import TextureButton
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.Tree import Tree
from py4godot.classes.VBoxContainer import VBoxContainer
from py4godot.classes.Window import Window
from py4godot.enums.enums import Key


ADVISOR_REPORTS = {
    'show_domestic_advisor': ('DomesticAdvisor', 'Advisors/domestic_advisor'),
    'show_trade_advisor': ('TradeAdvisor', 'Advisors/trade_advisor'),
    'show_military_advisor': ('MilitaryAdvisor', 'Advisors/military_advisor'),
    'show_foreign_advisor': ('ForeignAdvisor', 'Advisors/foreign_advisor'),
    'show_cultural_advisor': ('CulturalAdvisor', 'Advisors/cultural_advisor'),
    'show_science_advisor': ('ScienceAdvisor', 'Advisors/science_advisor'),
}
ADVISOR_ACTIONS = tuple(ADVISOR_REPORTS)

REPORTS = {
    **ADVISOR_REPORTS,
    'show_wonders_view': ('WondersView', 'GameViews/wonders_view'),
    'show_victory_status_view': ('VictoryReport', ''),
    'show_palace_view': ('PalaceView', ''),
    'show_space_race_view': ('SpaceRaceView', 'GameViews/space_race_view'),
    'show_demographics_view': ('DemographicsView', 'GameViews/demographics_view'),
}

MOVEMENT_DENIALS = {
    EntryIntent.NOTICE_UNIT: 'Non-combat units cannot attack.',
    EntryIntent.NOTICE_CITY: 'Only combat units can capture cities and improvements.',
    EntryIntent.NOTICE_ALLIANCE: 'You cannot attack a member of your alliance.',
    EntryIntent.NOTICE_AMPHIBIOUS: 'Only amphibious units can attack from a transport at sea.',
}


@dataclass(frozen=True)
class Negotiation:
    turn: int
    initial: TradeDeal
    incoming: TradeDeal | None


@dataclass(frozen=True)
class MilitaryNotice:
    message: str
    mood: Literal['Happy', 'Angry', 'Sad']
    position: tuple[int, int] | None = None


@dataclass(frozen=True)
class PendingFounding:
    request: FoundingRequest
    name: str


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
    _negotiation: Negotiation | None = None
    _ai_trade_partner: int | None = None
    _spending_request: SpendingRequest | None = None
    _research_request: ResearchRequest | None = None
    _research_picture_open: bool = False
    _research_picture_claim: tuple[ResearchRequest, int] | None = None
    _shown_report: tuple[str, Control] | None = None
    _turn_report: str = ''
    _turn_report_unread: bool = False
    _pending_turn_news: list[str]
    _dawn_pending: bool = False
    _dawn_dialog: AcceptDialog
    _military_dialog: AcceptDialog
    _military_notices: deque[MilitaryNotice]
    _turn_start_dialog: Literal['government', 'research'] | None = None
    _victory_notice: VictoryResult | None = None
    _victory_dialog: AcceptDialog
    _trade_to_present: TradeDeal | None = None
    _trade_declaration_reported: bool = False
    _animation_playing: bool = False
    _pending_map_notice: tuple[str, int, int] | None = None
    _pending_unit_order: PendingFounding | DisbandRequest | None = None
    _city_request: CityRequest | None = None
    _abandon_request: CityRequest | None = None
    _abandon_dialog: ConfirmationDialog
    _hurry_order: tuple[CityRequest, HurryQuote] | None = None
    _hurry_dialog: ConfirmationDialog
    _production_options: tuple[ProductionOption, ...] = ()
    _founding: FoundingRequest | None = None
    _disband_request: DisbandRequest | None = None
    _war_order_request: WarMoveRequest | WarBombardRequest | None = None
    _stop_work_request: StopWorkRequest | None = None
    _worker_request: WorkerRequest | None = None
    _worker_buttons: dict[int, TextureButton]
    _riot_warning_turn: int | None = None
    _unit_status: Label
    _status_panel: Control
    _status_hydrology: tuple[WorldMap, Hydrology] | None = None
    _human: HumanTurn | None = None
    _advance_requested: bool = False
    _wait_frames: int = 0
    _observer_turns: int = 0
    _status: Label
    _end: Button
    _map: Node
    _trade: ConfirmationDialog
    _bombard_mode: bool = False
    _rebase_mode: bool = False
    _preview_route: bool = False
    _map_right_click: bool = False
    _map_drag_origin: tuple[float, float] | None = None
    _map_dragging: bool = False
    _map_production_request: CityRequest | None = None
    _map_production_options: tuple[ProductionOption, ...] = ()
    _map_context: tuple[int, int, int, Vector2] | None = None
    _map_context_actions: dict[int, tuple[str, int]]
    _failed: bool = False

    def _ready(self) -> None:
        runtime = services()
        game = runtime.pending_game
        if game is None:
            raise ValueError('Gameplay requires a committed scenario')
        game.unit_sound_cues = []
        runtime.set_observer_mode(False)
        self._observer_turns = 0
        restored = runtime.pending_controller
        self._controller = restored if restored is not None and restored.game is game else TurnController(game, Random(game.seed))
        runtime.pending_controller = None
        self._dawn_pending = runtime.dawn_game is game
        runtime.dawn_game = None
        self._autosaves = Autosaves(runtime.settings.save_folder / 'Auto', fresh_game=self._controller is not restored)
        self._units = HumanUnits(self._controller, _routes_resumed_turn=game.turn if self._controller is restored else -1)
        self._cities = HumanCities(self._controller)
        self._abandon_dialog = cast(ConfirmationDialog, self.get_node('Abandon'))
        self._hurry_dialog = cast(ConfirmationDialog, self.get_node('Hurry'))
        cast(Label, self._hurry_dialog.call('get_label')).hide()
        self._research = HumanResearch(self._controller)
        self._economy = HumanEconomy(self._controller)
        self._unit_status = cast(Label, self.get_node("HUD/Units/UnitStatus"))
        self._status_panel = cast(Control, self.get_node('HUD/StatusPanel'))
        self._status = cast(Label, self._status_panel.get_node('Status'))
        self._status_panel.call('set_turn_art', *(load_texture('lower_right_infobox.next_turn.' + key)
                                                   for key in ('off', 'on', 'blink')))
        self._end = cast(Button, self.get_node('HUD/Bar/EndTurn'))
        self._map = self.get_node('Map')
        self.get_window().connect('focus_exited', Callable.create(self, 'cancel_map_drag'))
        self._trade = cast(ConfirmationDialog, self.get_node('Trade'))
        self._trade.get_ok_button().hide()
        self._trade.get_cancel_button().hide()
        self._dawn_dialog = cast(AcceptDialog, self.get_node('DawnOfCivilization'))
        self._dawn_dialog.get_ok_button().hide()
        self._military_dialog = cast(AcceptDialog, self.get_node('MilitaryNotice'))
        self._military_dialog.get_ok_button().hide()
        self._military_notices = deque()
        self._victory_dialog = cast(AcceptDialog, self.get_node('VictoryNotice'))
        self._victory_dialog.get_ok_button().hide()
        runtime.animation_replays.clear()
        runtime.ai_move_replays.clear()
        self._animation_playing = False
        self._advance_requested = False
        self._pending_turn_news = []
        self._map_context_actions = {}
        self._failed = False
        self._human = None
        self._shown_report = None
        advisor_menu = cast(PopupMenu, self.get_node('AdvisorMenu'))
        for index, action in enumerate(ADVISOR_ACTIONS):
            label = action.removeprefix('show_').replace('_', ' ').title()
            advisor_menu.add_item(label, index, Key.KEY_F1 + index)
        self.add_worker_buttons()
        self.schedule_advance()
        self.get_node('/root/GlobalAudioManager').call('stop_music')
        if self._dawn_pending:
            self.call_deferred('show_dawn')

    def show_dawn(self) -> None:
        game = self._controller.game
        player = game.players[game.human_player]
        civilization = game.scenario.civilizations[player.civilization]
        year = game.scenario.options.calendar.display(game.turn)
        technologies = game.scenario.rules.technologies
        known = [technologies[index].name for index in sorted(player.known_technologies)]
        message = (
            f'{year}. Your people have learned farming, road-building, and irrigation. '
            'They are ready to settle down.\n\n'
            f'{civilization.leader}, you lead the {civilization.name} civilization.'
        )
        if civilization.traits:
            message += '\nTraits: ' + ', '.join(civilization.traits)
        if known:
            message += '\nStarting technologies: ' + ', '.join(known)
        message += '\n\nYour people trust you to build a civilization that will stand the test of time.'
        dialog = self._dawn_dialog
        cast(Label, dialog.get_node('Contents/Message')).text = message
        cast(NinePatchRect, dialog.get_node('Contents/Background')).texture = load_popup_background()
        dialog.popup_centered()
        cast(BaseButton, dialog.get_node('Contents/Acknowledge')).grab_focus()
        self.get_node('/root/GlobalAudioManager').call('play_sound', 'UI', 'popups.info')

    def close_dawn(self) -> None:
        if self._dawn_pending:
            self._dawn_dialog.hide()
            self._dawn_pending = False
            self.get_node('/root/GlobalAudioManager').call('play_sound', 'UI', 'buttons.button_ok')

    def schedule_advance(self) -> None:
        self._end.disabled = True
        self._advance_requested = True
        self._wait_frames = 1
        self.refresh_units()

    def _process(self, delta: float) -> None:
        if self._failed or self._dawn_pending:
            return
        try:
            was_playing = self._animation_playing
            self._animation_playing = bool(self._map.call('play_queued_animations'))
            if self._animation_playing:
                return
            if self._pending_unit_order is not None:
                self._finish_unit_order()
            elif was_playing and self._human is not None:
                unit = self._units.current()
                if unit is not None:
                    self._map.call('ensure_tile_in_view', unit.x, unit.y)
            if self._pending_map_notice is not None:
                notice, self._pending_map_notice = self._pending_map_notice, None
                self.show_map_notice(*notice)
            self.collect_civilization_defeats()
            if self.show_pending_dialogs():
                return
            if self._observer_turns > 0 and self.awaiting_human() and self.visible_report() is None:
                preferences = cast(Control | None, self.get_node_or_null('HUD/Preferences'))
                if (preferences is None or not preferences.visible) and not self.game_dialog_visible():
                    self.end_turn()
                    return
            if not self._advance_requested:
                return
            if self._wait_frames:
                self._wait_frames -= 1
                return
            self._advance_requested = False
            self.handle_event(self._controller.advance())
        except Exception as error:
            self.show_error(str(error))

    def handle_event(self, event: TurnEvent) -> None:
        game = self._controller.game
        runtime = services()
        runtime.pending_game = game
        observer = runtime.observer_mode
        self._map.call('refresh_city_labels')
        date = game.scenario.options.calendar.display(game.turn)
        if isinstance(event, HumanTurn):
            self._human = event
            messages = self.prepare_units_for_turn() if not observer else []
            self.refresh_city_displays()
            self._end.disabled = False
            self.prepare_turn_start_dialog()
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
            self.show_pending_dialogs()
        elif isinstance(event, AITradePause):
            self._trade_to_present = event.offer
            declaration = self._controller.pending_declaration
            if declaration is not None and not self._trade_declaration_reported:
                self.report_ai_declaration(declaration)
                self._trade_declaration_reported = True
            self.show_pending_dialogs()
        else:
            self._human = None
            mode = 'Observer Mode   •   ' if observer else ''
            self._status.text = f'{date}   •   {mode}Processing turns…'
            if isinstance(event, CivilizationMoved):
                if event.declaration is not None and not self._trade_declaration_reported:
                    self.report_ai_declaration(event.declaration)
                self._trade_declaration_reported = False
                self._pending_turn_news.extend(notice + '.' for notice in self.show_forest_awards(event.jobs))
            if isinstance(event, (CivilizationMoved, BarbariansMoved)):
                for unit_turn in event.units:
                    for move in unit_turn.moves:
                        self.report_ai_move(move)
                    if isinstance(unit_turn, AIUnitTurn) and unit_turn.bombing is not None:
                        if unit_turn.bombing.replay is not None:
                            services().animation_replays.append(unit_turn.bombing.replay)
                        self._pending_turn_news.extend(notice + '.' for notice in
                            self.protection_notices(unit_turn.bombing.protection_wars))
                        if unit_turn.bombing.protection_wars:
                            self._observer_turns = 0
            if isinstance(event, RoundAdvanced):
                for report in event.players:
                    if report.owner == game.human_player:
                        for loss in report.city_destructions:
                            self._map.call('center_tile', *loss.position)
                self.collect_civilization_defeats()
                self.update_turn_report(event)
                self.queue_victory_notice(event.victory)
            if runtime.animation_replays and self._map.call('unit_animations_enabled'):
                self._status.text += '\nHold Shift to skip animations.'
            self._status.tooltip_text = self._status.text
            self.schedule_advance()

    def prepare_units_for_turn(self) -> list[str]:
        automated_moves: list[MoveResult] = []
        automated_jobs: list[JobCompletion] = []
        continued = self._units.continue_routes(report_automated_move=automated_moves.append,
                                                report_automated_job=automated_jobs.append) if self._units.active else ()
        messages = [notice for move in automated_moves for notice in self.movement_notices(move)]
        for _, progress in continued:
            messages.extend(self.show_route_results(progress))
        stopped = sum(progress.stopped is not None and progress.stopped.status != MoveStatus.EXHAUSTED
                      for _, progress in continued)
        if stopped:
            messages.append(f'{stopped} movement order(s) stopped')
        unit = self._units.begin_turn()
        if unit is not None:
            self._map.call('ensure_tile_in_view', unit.x, unit.y)
        messages.extend(self.show_forest_awards(automated_jobs))
        return messages

    def refresh_turn_status(self) -> None:
        game = self._controller.game
        rules = game.scenario.rules
        date = game.scenario.options.calendar.display(game.turn)
        player = game.players[game.human_player]
        if self._status_hydrology is None or self._status_hydrology[0] is not game.world:
            self._status_hydrology = game.world, Hydrology.from_world(game.world)
        commerce = player_commerce(game, player, hydro=self._status_hydrology[1])
        target = player.researching
        if target is None:
            research = 'Research: None'
        else:
            turns = estimate_research_turns(game, player, target, beakers_per_turn=commerce.beakers)
            duration = '-- turns' if turns is None else '1 turn' if turns == 1 else f'{turns} turns'
            research = f'{rules.technologies[target].name} ({duration})'
        mode = '  •  Observer Mode' if services().observer_mode else ''
        defeated = '  •  Defeated' if player.defeated else ''
        treasury = f'{date}  ·  Turn {game.turn}  ·  {player.gold} gold ({commerce.net_gold:+d}/turn)'
        civilization = game.scenario.civilizations[game.human_player].name
        government = rules.governments[player.government].name
        self._status.text = f'{civilization} · {government}\n{treasury}\n{research}{mode}{defeated}'
        self._status.tooltip_text = self._status.text

    def refresh_city_displays(self) -> None:
        self._map.call('refresh_city_labels')
        if self.awaiting_human():
            self.refresh_turn_status()

    def prepare_turn_start_dialog(self) -> None:
        if self._human is None or self._human.defeated or services().observer_mode:
            return
        game = self._controller.game
        player = game.players[self._human.owner]
        if game.scenario.rules.governments[player.government].transition_type and game.turn >= player.anarchy_until:
            self._turn_start_dialog = 'government'
        elif self.prepare_research():
            self._turn_start_dialog = 'research'

    def report_ai_declaration(self, declaration: WarDeclaration) -> None:
        self._observer_turns = 0
        game = self._controller.game
        civilizations = game.scenario.civilizations
        target = ('you' if declaration.defender == game.human_player and not services().observer_mode
                  else civilizations[declaration.defender].name)
        message = f'{civilizations[declaration.aggressor].name} declared war on {target}.'
        self._military_notices.append(MilitaryNotice(message, 'Sad'))
        self._pending_turn_news.append(message)

    def report_ai_move(self, move: MoveResult) -> None:
        self.queue_move_animations(move, wait_for_move=False)
        if move.treasure_delivery is not None:
            self.queue_victory_notice(move.treasure_delivery.victory)
        if move.protection_wars:
            self._observer_turns = 0
        self._pending_turn_news.extend(notice + '.' for notice in self.movement_protection_notices(move))
        self._pending_turn_news.extend(notice + '.' for notice in self.combat_notices(move.combat))
        owner = self._controller.game.human_player
        loss = move.city_destroyed
        if loss is not None and loss.city_owner == owner:
            self._map.call('center_tile', *loss.position)
            self._pending_turn_news.append(f'{loss.city_name} was destroyed.')
        raid = move.raid
        if raid is not None and raid.city_owner == owner:
            message = f'Barbarians raided {raid.city_name} and took {raid.gold_taken} gold.'
            self._military_notices.append(MilitaryNotice(message, 'Angry', raid.position))
            self._pending_turn_news.append(message)

    def collect_civilization_defeats(self) -> None:
        game = self._controller.game
        if not game.civilization_defeats:
            return
        self._observer_turns = 0
        for defeat in game.civilization_defeats:
            if defeat.owner == game.human_player:
                message = 'Your civilization has been defeated.'
                if self._human is not None and not self._human.defeated:
                    self._human = self._controller.human_turn
                    self.refresh_turn_status()
                    self.refresh_units()
            else:
                message = f'{game.scenario.civilizations[defeat.owner].name} has been defeated.'
            self._military_notices.append(MilitaryNotice(message, 'Happy' if defeat.was_at_war_with_human else 'Sad'))
            self._pending_turn_news.append(message)
        game.civilization_defeats.clear()

    def game_dialog_visible(self) -> bool:
        return bool(self.get_node('HUD').call('game_dialog_visible'))

    def show_pending_dialogs(self) -> bool:
        if self.playing_unit_animation() or self._military_dialog.visible or self._victory_dialog.visible:
            return True
        if not (self._military_notices or self._turn_start_dialog is not None or self._victory_notice is not None
                or self._trade_to_present is not None):
            return False
        if self.game_dialog_visible():
            return True
        if self._military_notices:
            notice = self._military_notices.popleft()
            if notice.position is not None:
                self._map.call('center_tile', *notice.position)
            self.show_advisor_notice(notice.message, notice.mood)
        elif self._victory_notice is not None:
            victory, self._victory_notice = self._victory_notice, None
            self.show_victory_notice(victory)
        elif self._trade_to_present is not None:
            offer, self._trade_to_present = self._trade_to_present, None
            name = self._controller.game.scenario.civilizations[offer.proposer].name
            self._status.text = f'{name} proposes a trade'
            self.show_trade(offer.reversed(), incoming=offer)
        else:
            turn_start_dialog, self._turn_start_dialog = self._turn_start_dialog, None
            if turn_start_dialog == 'government':
                self.open_static_report('show_domestic_advisor')
            elif turn_start_dialog == 'research':
                self.open_research()
        return True

    def populate_advisor_popup(self, dialog: AcceptDialog, message: str, mood: str,
                               advisor: Literal['Domestic', 'Foreign', 'Military']) -> None:
        game = self._controller.game
        era = game.players[game.human_player].era
        catalog = services().media
        dialog.title = f'{advisor} Advisor'
        cast(NinePatchRect, dialog.get_node('Contents/Background')).texture = load_popup_background()
        cast(TextureRect, dialog.get_node('Contents/Portrait')).texture = load_descriptor(
            catalog.atlas_texture('advisor_heads', era=era, kind=mood, path_key=f'{advisor.lower()}_path'), catalog)
        cast(Label, dialog.get_node('Contents/Message')).text = message

    def show_advisor_confirmation(self, dialog: ConfirmationDialog, message: str, mood: str,
                                  advisor: Literal['Domestic', 'Foreign', 'Military']) -> None:
        self.populate_advisor_popup(dialog, message, mood, advisor)
        cast(Label, dialog.get_node('Contents/Title')).text = dialog.title
        dialog.popup_centered()
        dialog.get_cancel_button().grab_focus()
        self.get_node('/root/GlobalAudioManager').call('play_sound', 'UI', 'popups.info')

    def show_advisor_notice(self, message: str, mood: str, *, advisor: Literal['Military', 'Foreign'] = 'Military') -> None:
        dialog = self._military_dialog
        self.populate_advisor_popup(dialog, message, mood, advisor)
        dialog.popup_centered()
        cast(BaseButton, dialog.get_node('Contents/Acknowledge')).grab_focus()
        self.get_node('/root/GlobalAudioManager').call('play_sound', 'UI', 'popups.info')

    def close_military_notice(self) -> None:
        self._military_dialog.hide()

    def queue_victory_notice(self, result: VictoryResult | None) -> None:
        if result is not None:
            self._victory_notice = result
            self._observer_turns = 0

    def show_victory_notice(self, result: VictoryResult) -> None:
        game = self._controller.game
        name = victory_name(game, result.owner)
        alliance = victory_alliance(game, result.owner)
        human_won = (result.owner == game.human_player or
                     alliance is not None and alliance == victory_alliance(game, game.human_player))
        dialog = self._victory_dialog
        kind = result.kind
        winner = f'{name} won.' if kind is None else f'{name} won by {kind.value.replace("_", " ")}.'
        dialog.title = 'Victory' if human_won else 'Game Over'
        cast(Label, dialog.get_node('Contents/Message')).text = f'{winner}\nThe final score is recorded even if you keep playing.'
        cast(NinePatchRect, dialog.get_node('Contents/Background')).texture = load_popup_background()
        dialog.popup_centered()
        cast(BaseButton, dialog.get_node('Contents/Continue')).grab_focus()

    def close_victory_notice(self) -> None:
        self._victory_dialog.hide()

    def retire_after_victory(self) -> None:
        self.close_victory_notice()
        self.back_to_menu()

    def launch_spaceship(self) -> str:
        if services().observer_mode:
            return 'Resume playing to launch the spaceship.'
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
        lines.extend(loss.message() for loss in report.wonder_race_losses)
        for city_id, building in report.buildings_created:
            if city_id in cities:
                lines.append(f'{cities[city_id]} completed {rules.buildings[building].name}.')
        if report.library_advances:
            advances = ', '.join(rules.technologies[index].name for index in report.library_advances)
            lines.append(f'A wonder granted {advances}.')
        if report.golden_age_started:
            lines.append('Your civilization has entered a Golden Age.')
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

    def visible_report(self) -> tuple[str, Control] | None:
        report = self._shown_report
        return report if report is not None and report[1].visible else None

    def hide_report(self) -> None:
        report, self._shown_report = self.visible_report(), None
        if report is None:
            return
        if report[0] == 'show_palace_view':
            report[1].call('close_report')
        else:
            report[1].hide()

    def close_active_report(self) -> None:
        report = self.visible_report()
        if report is not None and report[0] == 'show_science_advisor':
            report[1].call('RequestClose')
            return
        self.close_research_picture()
        self.hide_report()

    def open_static_report(self, action: str) -> None:
        if self._human is None or self._failed or action not in REPORTS:
            return
        advisor = action in ADVISOR_REPORTS
        if not advisor:
            self.close_research_picture()
        self.hide_report()
        self.cancel_map_drag()
        if self._preview_route or self._bombard_mode or self._rebase_mode:
            self.refresh_units()
        name, path = REPORTS[action]
        scene_path = f'res://UIElements/{path}.tscn' if path else ''
        report = cast(Control, self.get_node('HUD').call('get_or_create_panel', name, scene_path))
        self._shown_report = action, report
        if advisor:
            report.call('ShowAdvisor')
        elif action == 'show_victory_status_view':
            report.call('show_for', self._human.owner)
        elif action == 'show_palace_view':
            report.call('ShowView')
        else:
            report.call('show_report')

    def open_advisor_menu(self) -> None:
        if self._human is None or self._failed:
            return
        game_menu = cast(AcceptDialog, self.get_node('GameMenu'))
        if game_menu.visible:
            button = cast(Control, game_menu.get_node('Contents/Advisors'))
            origin = game_menu.position
            game_menu.hide()
        else:
            button = cast(Control, self.get_node('HUD/Bar/Advisors'))
            origin = Vector2i.new3(0, 0)
        rect = button.get_global_rect()
        menu = cast(PopupMenu, self.get_node('AdvisorMenu'))
        menu.popup_on_parent(Rect2i.new4(origin.x + round(rect.position.x),
                                         origin.y + round(rect.position.y + rect.size.y), 0, 0))

    def select_advisor(self, item: int) -> None:
        if 0 <= item < len(ADVISOR_ACTIONS):
            self.open_static_report(ADVISOR_ACTIONS[item])

    def open_palace(self) -> None:
        self.open_static_report('show_palace_view')

    def open_victory_report(self) -> None:
        self.open_static_report('show_victory_status_view')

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
        menu = cast(AcceptDialog, self.get_node('GameMenu'))
        cast(Button, self.get_node('MapOptions/Options/Back')).visible = menu.visible
        menu.hide()
        self.refresh_map_options()
        cast(AcceptDialog, self.get_node('MapOptions')).popup_centered()

    def back_from_map_options(self) -> None:
        cast(AcceptDialog, self.get_node('MapOptions')).hide()
        self.open_game_menu()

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
        info = tile_information(self._controller.game, x, y, observer=services().observer_mode)
        value = info.yields
        yields = f'Food: {value.food}\nShields: {value.shields}\nGold: {value.commerce}' if value is not None else ''
        position = self._map.call('tile_screen_position', x, y)
        panel = cast(Control, self.get_node('HUD/TileInfo'))
        terrain_window = cast(Vector2, panel.call('show_tile', position, self._map.call('camera_zoom'),
                                                  info.terrain, info.overlay, info.resource, yields, '\n'.join(info.notes)))
        self._map.call('set_tile_info_focus', x, y, terrain_window.x, terrain_window.y)

    def tile_info_visibility_changed(self) -> None:
        if not cast(Control, self.get_node('HUD/TileInfo')).visible:
            self.get_node('Map').call('clear_tile_info_focus')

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
        pointer = self.get_viewport().get_mouse_position()
        self._map.call('update_bombard_hover', pointer.x, pointer.y)
        order = 'Bombing Run' if prototype.domain == UnitDomain.AIR and prototype.orders & UnitOrder.BOMBING else 'Bombard'
        self._unit_status.text = f'{order}: aim at a tile and click to fire'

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

    def toggle_go_to(self) -> None:
        if self._failed or not self._units.can_go_to():
            return
        start = not self._preview_route
        self.refresh_units()
        if start:
            self._preview_route = True
            self._unit_status.text = 'Go To: point at a tile, then left-click to move'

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
        if event.is_action_pressed('unit_seize_treasure', exact_match=True) and self._units.treasure_target() is not None:
            self.seize_selected_treasure()
            return True
        if event.is_action_pressed('unit_pillage', exact_match=True) and self._units.pillage_target() is not None:
            self.pillage_selected_unit()
            return True
        if event.is_action_pressed('unit_build_city', exact_match=True) and prototype.orders & UnitOrder.BUILD_CITY:
            self.open_founding()
            return True
        for action, order in (('unit_build_road', 'BuildRoad'), ('unit_build_mine', 'BuildMine'),
                              ('unit_irrigate', 'Irrigate')):
            if event.is_action_pressed(action, exact_match=True):
                game = self._controller.game
                tile = game.world.tile_at(unit.x, unit.y)
                if (order == 'BuildRoad' and tile is not None and tile.overlays & Overlay.ROAD
                        and not tile.overlays & Overlay.RAILROAD):
                    order = 'BuildRailroad'
                jobs = game.scenario.rules.worker_jobs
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
                self.finish_step(self._units.move_step(x, y), x, y)
        except ValueError as error:
            self.refresh_units(str(error))

    def prompt_war_move(self, x: int, y: int) -> bool:
        request = self._units.request_war_move(x, y)
        if request is None:
            return False
        self.prompt_war_order(request)
        return True

    def prompt_war_order(self, request: WarMoveRequest | WarBombardRequest) -> None:
        self._war_order_request = request
        nation = self._controller.game.scenario.civilizations[request.opponent].name
        dialog = cast(ConfirmationDialog, self.get_node('WarOrder'))
        moving = isinstance(request, WarMoveRequest)
        action = 'Moving there' if moving else 'Bombarding this target'
        dialog.ok_button_text = 'Declare War and Move' if moving else 'Declare War and Bombard'
        self.show_advisor_confirmation(dialog, f'{action} will declare war on {nation}. Proceed?', 'Sad', 'Foreign')

    def confirm_war_order(self) -> None:
        request, self._war_order_request = self._war_order_request, None
        if request is None or self._failed:
            return
        try:
            if isinstance(request, WarMoveRequest):
                self.finish_step(self._units.confirm_war_move(request), *request.destination)
            else:
                self.finish_bombardment(self._units.confirm_war_bombardment(request), *request.target.point)
        except ValueError as error:
            self.refresh_units(str(error))

    def cancel_war_order(self) -> None:
        self._war_order_request = None

    def order_bombardment(self, x: int, y: int) -> None:
        request = self._units.request_war_bombardment(x, y)
        if request is None:
            self.finish_bombardment(self._units.bombard(x, y), x, y)
        else:
            self.refresh_units()
            self.prompt_war_order(request)

    def finish_bombardment(self, result: BombardResult, x: int, y: int) -> None:
        if result.replay is not None:
            services().animation_replays.append(result.replay)
        self.advance_unit_selection()
        notices = [result.description]
        promotion = self.promotion_notice(result.promotion)
        if promotion:
            notices.append(promotion)
        notices.extend(self.protection_notices(result.protection_wars))
        self.refresh_units(' · '.join(notices))
        self.refresh_city_displays()
        if result.replay is not None and self._map.call('unit_animations_enabled'):
            self._pending_map_notice = (result.description, x, y)
        else:
            self.show_map_notice(result.description, x, y)

    def playing_unit_animation(self) -> bool:
        return self._animation_playing or self._pending_unit_order is not None or bool(services().animation_replays)

    def queue_move_animations(self, result: MoveResult, *, wait_for_move: bool = True) -> None:
        runtime = services()
        combat = result.combat
        if combat is not None:
            if combat.replay is not None:
                runtime.animation_replays.append(combat.replay)
            if combat.retreat_camp_replay is not None:
                runtime.animation_replays.append(combat.retreat_camp_replay)
        if (move := result.move_replay) is not None:
            if wait_for_move or result.combat is not None or result.camp_replay is not None:
                runtime.animation_replays.append(move)
            else:
                runtime.ai_move_replays[move.unit.id] = move
        if result.camp_replay is not None:
            runtime.animation_replays.append(result.camp_replay)

    def show_movement_denial(self, intent: EntryIntent, x: int, y: int) -> str:
        message = MOVEMENT_DENIALS.get(intent)
        if message is None:
            return ''
        game = self._controller.game
        tile = game.world.tile_at(x, y)
        if tile is None or (tile.x, tile.y) not in game.visibility[game.human_player].visible:
            return ''
        if self.playing_unit_animation() and self._map.call('unit_animations_enabled'):
            self._pending_map_notice = (message, tile.x, tile.y)
        else:
            self.show_map_notice(message, tile.x, tile.y)
        return message

    def finish_step(self, result: MoveResult, x: int, y: int) -> None:
        if result.status in (MoveStatus.MOVED, MoveStatus.COMBAT, MoveStatus.KILLED):
            unit = self._units.current()
            if unit is not None:
                self._map.call('ensure_tile_in_view', unit.x, unit.y)
            self.advance_unit_selection()
            self.refresh_city_displays()
            self.refresh_units(' · '.join(self.movement_notices(result)))
        else:
            denial = self.show_movement_denial(result.intent, x, y)
            self.refresh_units(denial or f'Movement stopped: {result.status.name.lower()}')

    def promotion_notice(self, promotion: Promotion | None) -> str:
        if promotion is None or promotion.owner != self._controller.game.human_player:
            return ''
        return f'{promotion.unit_name} was promoted to {promotion.rank}'

    def movement_notices(self, result: MoveResult) -> list[str]:
        self.queue_move_animations(result)
        notices = [self.camp_clear_notice(result.camp_gold)] if result.camp_cleared else []
        if result.treasure_delivery is not None:
            notices.append(result.treasure_delivery.notice())
            self.queue_victory_notice(result.treasure_delivery.victory)
        elif result.treasure_seized is not None:
            notices.append(f'Seized {result.treasure_seized}')
        return notices + self.combat_notices(result.combat) + self.movement_protection_notices(result)

    def camp_clear_notice(self, gold: int) -> str:
        message = 'Barbarian camp cleared'
        if gold:
            message += f' and earned {gold} gold'
        self._military_notices.append(MilitaryNotice(message + '.', 'Happy'))
        return message

    def combat_notices(self, combat: CombatResult | None) -> list[str]:
        if combat is None:
            return []
        notices = []
        game = self._controller.game
        human = game.human_player
        if (combat.retreat_camp_gold is not None
                and combat.defender_state is not None and combat.defender_state.owner == human):
            notices.append(self.camp_clear_notice(combat.retreat_camp_gold))
        promotion = self.promotion_notice(combat.promotion)
        if promotion:
            notices.append(promotion)
        if combat.golden_age_started == human:
            notices.append('Your civilization has entered a Golden Age')
        if combat.captured_ship:
            ship = next((unit for unit in game.units if unit.id == combat.captured_unit and unit.owner == human), None)
            if ship is not None:
                notices.append(f'Captured {ship.name} and its treasure')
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

    def show_route_results(self, progress: PathProgress) -> list[str]:
        moves = progress.moves
        if progress.stopped is not None and (not moves or moves[-1] is not progress.stopped):
            moves = (*moves, progress.stopped)
        return [notice for move in moves for notice in self.movement_notices(move)]

    def order_move_to(self, x: int, y: int) -> None:
        if self.prompt_war_move(x, y):
            return
        unit = self._units.current()
        if unit is not None and self._units.can_go_to():
            game = self._controller.game
            intent = resolve_entry(game, unit, game.world.tile_at(x, y))
            denial = self.show_movement_denial(intent, x, y)
            if denial:
                self.refresh_units(denial)
                return
        progress = self._units.move_to(x, y)
        notices = self.show_route_results(progress)
        stopped = progress.stopped
        if stopped is not None and stopped.status is MoveStatus.EXHAUSTED:
            notices.append('Go To will continue next turn')
        elif stopped is not None and stopped.status in (MoveStatus.BLOCKED, MoveStatus.INTERACTION):
            denial = ''
            if progress.remaining.steps:
                blocked = progress.remaining.steps[0]
                if stopped.intent is EntryIntent.WAR_DECLARATION and self.prompt_war_move(*blocked):
                    self.refresh_city_displays()
                    if notices:
                        self.refresh_units(' · '.join(notices))
                    return
                denial = self.show_movement_denial(stopped.intent, *blocked)
            notices.append(denial or f'Movement stopped: {stopped.status.name.lower()}')
        self.advance_unit_selection()
        self.refresh_units(' · '.join(notices))
        self.refresh_city_displays()

    def _input(self, event: InputEvent) -> None:
        if self.playing_unit_animation():
            self.cancel_map_drag()
            if event.is_action_pressed('toggle_animations', exact_match=True):
                self.toggle_map_animations()
            self.get_viewport().set_input_as_handled()
            return
        origin = self._map_drag_origin
        if origin is not None:
            if not self.map_camera_available() or not isinstance(event, (InputEventMouseButton, InputEventMouseMotion)):
                self.cancel_map_drag()
            elif isinstance(event, InputEventMouseButton) and event.button_index == 1 and not event.pressed:
                dragging = self._map_dragging
                self.cancel_map_drag()
                if not dragging and self._units.active:
                    self.select_map_unit(*origin)
                self.get_viewport().set_input_as_handled()
                return
            elif isinstance(event, InputEventMouseMotion):
                x, y = event.position.x, event.position.y
                dx, dy = origin[0] - x, origin[1] - y
                if self._map_dragging or dx * dx + dy * dy >= 16:
                    self._map.call('pan', dx, dy)
                    self._map_drag_origin = x, y
                    self._map_dragging = True
                    self.get_viewport().set_input_as_handled()
                    return
        if isinstance(event, InputEventMouseButton) and event.button_index == 2 and event.pressed:
            self._map_right_click = False

    def cancel_map_drag(self) -> None:
        self._map_drag_origin = None
        self._map_dragging = False

    def map_camera_available(self) -> bool:
        return self.awaiting_human() and (self._units.active or services().observer_mode)

    def _unhandled_input(self, event: InputEvent) -> None:
        if self._dawn_pending:
            return
        preferences = self.get_node_or_null('HUD/Preferences')
        if preferences is not None and cast(Control, preferences).visible:
            if event.is_action_pressed('ui_cancel') or event.is_action_pressed('open_preferences', exact_match=True):
                cast(Control, preferences).hide()
            self.get_viewport().set_input_as_handled()
            return
        for action in REPORTS:
            if event.is_action_pressed(action, exact_match=True):
                self.open_static_report(action)
                self.get_viewport().set_input_as_handled()
                return
        if self.visible_report() is not None:
            if event.is_action_pressed('ui_cancel', exact_match=True):
                self.close_active_report()
            self.get_viewport().set_input_as_handled()
            return
        if self._preview_route:
            escape = event.is_action_pressed('ui_cancel', exact_match=True)
            if escape or (isinstance(event, InputEventKey) and event.pressed
                          and not event.is_action_pressed('unit_goto', exact_match=True)):
                self.refresh_units()
                if escape:
                    self.get_viewport().set_input_as_handled()
                    return
        for action, command in (('observe_game', self.toggle_observer),
                                ('open_game_menu', self.open_game_menu), ('save_game', self.open_save),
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
            if not self._units.available_units():
                self.end_turn()
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('unit_bombard', exact_match=True):
            self.toggle_bombard_mode()
            self.get_viewport().set_input_as_handled()
            return
        if self._bombard_mode or self._rebase_mode:
            if self._bombard_mode and isinstance(event, InputEventMouseMotion):
                self._map.call('update_bombard_hover', event.position.x, event.position.y)
                return
            if event.is_action_pressed('ui_cancel'):
                self.refresh_units()
                self.get_viewport().set_input_as_handled()
                return
            if isinstance(event, InputEventMouseButton) and event.pressed and event.button_index in (1, 2):
                if event.button_index == 1:
                    point = cast(Vector2, self._map.call('tile_at_screen', event.position.x, event.position.y))
                    try:
                        x, y = int(point.x), int(point.y)
                        if self._rebase_mode:
                            base = self._units.rebase(x, y)
                            self.advance_unit_selection()
                            self.refresh_units(f'Rebased to {base.name}')
                            self.get_viewport().set_input_as_handled()
                            return
                        self.order_bombardment(x, y)
                    except ValueError as error:
                        if self._bombard_mode:
                            self.refresh_units(str(error))
                        else:
                            self._unit_status.text = str(error)
                else:
                    self.refresh_units()
                self.get_viewport().set_input_as_handled()
                return
        if event.is_action_pressed('unit_goto', exact_match=True) and self._units.can_go_to():
            self.toggle_go_to()
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('ui_cancel', exact_match=True):
            self.open_quit()
            self.get_viewport().set_input_as_handled()
            return
        if self._preview_route and isinstance(event, InputEventMouseMotion) and self._units.active:
            self._map.call('preview_route', event.position.x, event.position.y)
            turns = int(self._map.call('route_preview_turns'))
            if turns >= 0:
                duration = '1 turn' if turns == 1 else f'{turns} turns'
                risk = ' Shipwreck risk at marked stops.' if self._map.call('route_preview_shipwreck_risk') else ''
                self._unit_status.text = f'Go To estimate: {duration}.{risk} Left-click to move.'
            else:
                self._unit_status.text = 'Go To preview: point at a reachable tile'
            return
        if event.is_action_pressed('toggle_animations', exact_match=True):
            self.toggle_map_animations()
            self.get_viewport().set_input_as_handled()
            return
        if services().observer_mode and event.is_action_pressed('toggle_coordinates', exact_match=True):
            self._map.call('toggle_coordinates')
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('toggle_grid', exact_match=True):
            self.toggle_map_grid()
            self.get_viewport().set_input_as_handled()
            return
        if event.is_action_pressed('toggle_zoom', exact_match=True):
            self.toggle_map_zoom()
            self.get_viewport().set_input_as_handled()
            return
        for action, command in (('center_selected_unit', self.center_selected_unit), ('center_capital', self.center_capital)):
            if event.is_action_pressed(action, exact_match=True):
                command()
                self.get_viewport().set_input_as_handled()
                return
        if self.map_camera_available():
            if isinstance(event, InputEventMouseButton) and event.pressed and event.button_index in (4, 5):
                self.zoom_map_at(event.position, 0.1 if event.button_index == 4 else -0.1)
                return
            if isinstance(event, InputEventMagnifyGesture) and event.factor != 1.0:
                zoom = float(self._map.call('camera_zoom')) * event.factor
                self._map.call('zoom_at', zoom, event.position.x, event.position.y)
                self.get_viewport().set_input_as_handled()
                return
        if not isinstance(event, InputEventMouseButton) or not self.awaiting_human():
            return
        if event.button_index == 2:
            # Opening an embedded popup on press can make its matching release
            # dismiss it when the popup was moved to fit the window.
            if event.pressed:
                if self._preview_route:
                    self.refresh_units()
                self._map_right_click = True
                self.get_viewport().set_input_as_handled()
                return
            if not self._map_right_click:
                return
            self._map_right_click = False
        elif event.button_index != 1 or not event.pressed:
            return
        point = cast(Vector2, self._map.call('tile_at_screen', event.position.x, event.position.y))
        x, y = int(point.x), int(point.y)
        try:
            if services().observer_mode:
                if event.button_index == 2:
                    self.cancel_map_drag()
                    self.inspect_map_tile(x, y, event)
                elif event.double_click:
                    self.cancel_map_drag()
                    self.open_tile_info(x, y)
                else:
                    self._map_drag_origin = event.position.x, event.position.y
            elif self._preview_route:
                self.refresh_units()
                self.order_move_to(x, y)
            elif event.button_index == 2:
                self.inspect_map_tile(x, y, event)
            elif not self._units.active:
                return
            elif event.double_click and self._cities.owned_city_at(x, y) is not None:
                self.cancel_map_drag()
                self.open_city(x, y)
            else:
                self._map_drag_origin = event.position.x, event.position.y
        except ValueError as error:
            self.refresh_units(str(error))
        self.get_viewport().set_input_as_handled()

    def inspect_map_tile(self, x: int, y: int, event: InputEventMouseButton) -> None:
        game = self._controller.game
        if game.world.tile_at(x, y) is None:
            return
        if not event.alt_pressed:
            if self._units.active and event.shift_pressed:
                if self.open_map_production(x, y, event.position):
                    return
            elif (self._units.active or game.observer_mode) and self.open_tile_context(x, y, event.position):
                return
        self.open_tile_info(x, y)

    def apply_transport_order(self) -> None:
        try:
            cargo = cast(OptionButton, self.get_node('HUD/Units/Cargo'))
            carrier = cargo.get_selected_id() if self._units.transport_order() == 'Load' and cargo.visible else -1
            self.refresh_units(self._units.apply_transport_order(None if carrier == -1 else carrier))
            self.refresh_city_displays()
        except ValueError as error:
            self.refresh_units(str(error))

    def upgrade_selected_unit(self) -> None:
        try:
            message = self._units.upgrade()
            self.advance_unit_selection()
            self.refresh_turn_status()
            self.refresh_units(message)
        except ValueError as error:
            self.refresh_units(str(error))

    def pillage_selected_unit(self) -> None:
        try:
            message = self._units.pillage()
            self.advance_unit_selection()
            self.refresh_city_displays()
            self.refresh_units(message)
        except ValueError as error:
            self.refresh_units(str(error))

    def seize_selected_treasure(self, escort: Unit | None = None) -> None:
        try:
            game = self._controller.game
            previous_winner = game.winner
            message = self._units.seize_treasure(escort)
            if previous_winner is None:
                self.queue_victory_notice(game.winner)
            self.refresh_city_displays()
            self.refresh_units(message)
        except ValueError as error:
            self.refresh_units(str(error))

    def join_selected_unit(self) -> None:
        try:
            city = self._units.join_city()
            self.advance_unit_selection()
            self.refresh_city_displays()
            self.refresh_units(f'Unit joined {city.name}')
        except ValueError as error:
            self.refresh_units(str(error))

    def select_transport_unit(self, unit_id: int) -> None:
        try:
            self._units.select_transport_unit(unit_id)
            self.center_selected_unit()
            self.refresh_units()
            unit = self._units.current()
            if unit is not None and unit.worker_job is not None:
                self.open_stop_work()
        except ValueError as error:
            self.refresh_units(str(error))

    def refresh_transport_roster(self, active: bool, selected: Unit | None) -> None:
        members = self._units.transport_roster() if active else ()
        panel = cast(Control, self.get_node('HUD/Transport'))
        panel.visible = bool(members)
        roster = panel.get_node('Roster')
        roster.call('clear_units')
        if not members:
            return
        game = self._controller.game
        carrier = members[0]
        capacity = game.scenario.rules.units[carrier.prototype].capacity
        cast(Label, panel.get_node('Capacity')).text = f'{carrier.name}  ·  {len(members) - 1}/{capacity}'
        for unit in members:
            base, clothing, tint = self.unit_thumbnail(game, unit)
            roster.call('add_unit', unit.id, unit.name, self.describe_stack_unit(unit),
                        base, clothing, tint, unit is carrier, unit is selected)

    def center_selected_unit(self) -> None:
        unit = self._units.current()
        if unit is not None and self._units.active:
            self._map.call('center_tile', unit.x, unit.y)

    def select_map_unit(self, screen_x: float, screen_y: float) -> None:
        point = cast(Vector2, self._map.call('tile_at_screen', screen_x, screen_y))
        x, y = int(point.x), int(point.y)
        self.get_viewport().gui_release_focus()
        try:
            unit = self._units.select_tile(x, y, activate=True)
            if unit is None:
                return
            self._map.call('ensure_tile_in_view', unit.x, unit.y)
            if unit.worker_job is not None:
                self.open_stop_work()
            self.refresh_units()
        except UnitAlreadyMoved as error:
            self.show_map_notice(str(error), x, y)
            self.refresh_units(str(error))
        except ValueError as error:
            self.refresh_units(str(error))

    def center_capital(self) -> None:
        game = self._controller.game
        capital = next((city for city in game.cities if city.owner == game.human_player and city.capital and city.size > 0), None)
        if capital is not None:
            self._map.call('center_tile', capital.x, capital.y)

    def zoom_map_at(self, position: Vector2, delta: float) -> None:
        self._map.call('adjust_zoom', delta, position.x, position.y)
        self.get_viewport().set_input_as_handled()

    def add_worker_buttons(self) -> None:
        self._worker_buttons = {}
        row = self.get_node('HUD/Units/WorkerOrders')
        jobs = self._controller.game.scenario.rules.worker_jobs
        priority = {key: position for position, key in enumerate(WORKER_BUTTONS)}
        for index in sorted(range(len(jobs)), key=lambda index: priority.get(order_key(jobs[index]), len(priority))):
            action = WORKER_BUTTONS.get(order_key(jobs[index]))
            if action is None:
                continue
            button = TextureButton.new()
            if not set_button_textures(button, 'ui.unit_control.' + action):
                button.queue_free()
                continue
            button.name = f'Job{index}'
            button.focus_mode = 0
            button.hide()
            row.add_child(button)
            button.pressed.connect(Callable.create(self, 'perform_work').bind(index))
            self._worker_buttons[index] = button

    def refresh_worker_buttons(self, active: bool) -> None:
        for button in self._worker_buttons.values():
            button.hide()
        jobs = cast(OptionButton, self.get_node('HUD/Units/Jobs'))
        previous = jobs.get_selected_id()
        jobs.clear()
        has_icons = False
        for choice in self._units.worker_choices() if active else ():
            turns = choice.turns
            duration = 'no progress' if turns is None else '1 turn' if turns == 1 else f'{turns} turns'
            label = f'{choice.name} ({duration})'
            button = self._worker_buttons.get(choice.job)
            if button is None:
                jobs.add_item(label, choice.job)
            else:
                button.tooltip_text = label
                button.show()
                has_icons = True
        cast(Control, self.get_node('HUD/Units/WorkerOrders')).visible = has_icons
        jobs.visible = jobs.item_count > 0
        if jobs.visible:
            index = jobs.get_item_index(previous)
            jobs.select(index if index >= 0 else 0)
        work = cast(BaseButton, self.get_node('HUD/Units/Work'))
        work.visible = jobs.visible
        work.disabled = not jobs.visible

    def refresh_units(self, message: str = '') -> None:
        self.cancel_map_drag()
        self._preview_route = False
        if self._bombard_mode:
            self._bombard_mode = False
            self._map.call('show_bombard_targets', -1)
        if self._rebase_mode:
            self._rebase_mode = False
            self._map.call('show_rebase_targets', -1)
        unit = self._units.current()
        active = self._units.active and not self._failed
        game = self._controller.game
        rules = game.scenario.rules
        prototype = rules.units[unit.prototype] if unit is not None else None
        orders = prototype.orders if prototype is not None else UnitOrder(0)
        cast(BaseButton, self.get_node('HUD/Bar/Save')).disabled = not self.awaiting_human()
        available = self._units.available_units() if active else ()
        self.refresh_status_panel(unit if active else None, bool(available))
        cast(BaseButton, self.get_node('HUD/Units/Next')).disabled = not bool(available)
        cast(BaseButton, self.get_node("HUD/Bar/Research")).disabled = not active
        cast(BaseButton, self.get_node("HUD/Bar/Economy")).disabled = not active
        self._map.call('select_unit', unit.id if unit is not None and active else -1)
        for name, order in (('Skip', UnitOrder.SKIP_TURN), ('Wait', UnitOrder.WAIT),
                            ('Fortify', UnitOrder.FORTIFY), ('Disband', UnitOrder.DISBAND)):
            button = cast(BaseButton, self.get_node('HUD/Units/' + name))
            button.visible = active and bool(orders & order)
            button.disabled = not button.visible or (order == UnitOrder.WAIT and unit not in available)
        cast(BaseButton, self.get_node('HUD/Units/Wake')).disabled = not active or unit is None
        goto = cast(BaseButton, self.get_node('HUD/Units/GoTo'))
        goto.visible = active and self._units.can_go_to()
        goto.disabled = not goto.visible
        bombard = cast(BaseButton, self.get_node('HUD/Units/Bombard'))
        bombard.visible = active and prototype is not None and prototype.bombardment_range > 0
        bombard.tooltip_text = ('Bombing Run (B)' if prototype is not None and prototype.domain == UnitDomain.AIR
                                and orders & UnitOrder.BOMBING else 'Bombard (B)')
        bombard.disabled = not active or unit is None or not can_bombard(game, unit)
        rebase = cast(Button, self.get_node('HUD/Units/Rebase'))
        rebase.visible = prototype is not None and prototype.domain == UnitDomain.AIR and bool(prototype.orders & UnitOrder.REBASE)
        rebase.disabled = not active or unit is None or not can_rebase(self._controller.game, unit)
        explore = cast(BaseButton, self.get_node('HUD/Units/Explore'))
        explore.visible = active and bool(orders & UnitOrder.EXPLORE)
        explore.tooltip_text = 'Stop Exploring (E)' if unit is not None and unit.exploring else 'Explore (E)'
        explore.disabled = not active or unit is None or (
            not unit.exploring and (unit.movement_remaining <= 0 or unit.transported_by is not None))
        automate = cast(BaseButton, self.get_node('HUD/Units/Automate'))
        automate.visible = active and bool(orders & UnitOrder.AUTOMATE)
        automate.tooltip_text = 'Stop Automation (A)' if unit is not None and unit.automating else 'Automate (A)'
        automate.disabled = not active or unit is None or (
            not unit.automating and (unit.transported_by is not None
                                     or (unit.worker_job is None and unit.movement_remaining <= 0)))
        found = cast(BaseButton, self.get_node('HUD/Units/FoundCity'))
        found.visible = active and self._units.can_found()
        found.disabled = not found.visible
        upgrade = cast(Button, self.get_node('HUD/Units/Upgrade'))
        quote = self._units.available_upgrade() if active else None
        upgrade.visible = quote is not None
        cast(Button, self.get_node('HUD/Units/Pillage')).visible = active and self._units.pillage_target() is not None
        cast(Button, self.get_node('HUD/Units/JoinCity')).visible = active and self._units.joinable_city() is not None
        if quote is not None:
            upgrade.text = f'Upgrade ({quote.gold} gold)'
            upgrade.tooltip_text = rules.units[quote.prototype].name
            upgrade.disabled = game.players[game.human_player].gold < quote.gold
        transport = self._units.transport_order() if active else ''
        for action in ('Load', 'Unload'):
            cast(BaseButton, self.get_node('HUD/Units/' + action)).visible = transport == action
        cast(BaseButton, self.get_node('HUD/Units/CenterUnit')).disabled = not active or unit is None
        cargo = cast(OptionButton, self.get_node('HUD/Units/Cargo'))
        previous_cargo = cargo.get_selected_id()
        cargo.clear()
        choices_to_board = self._units.boarding_options() if transport == 'Load' else ()
        cargo.visible = len(choices_to_board) > 1
        if len(choices_to_board) > 1:
            for carrier in choices_to_board:
                cargo.add_item(carrier.name, carrier.id)
            cargo.select(next((i for i, carrier in enumerate(choices_to_board) if carrier.id == previous_cargo), 0))
        self.refresh_transport_roster(active, unit)
        self.refresh_worker_buttons(active)
        if services().observer_mode:
            text = 'Right-click to inspect terrain and units' if self.awaiting_human() else 'The AI is playing'
        elif not active:
            text = 'Waiting for your turn'
        elif unit is None:
            text = 'Click a unit · Right-click for tile actions · Double-click a city'
        else:
            text = ''
        parts = [text] if text else []
        if unit is not None and unit.automating:
            parts.append('Automated')
        if unit is not None and unit.exploring:
            parts.append('Exploring')
        if unit is not None and unit.goto_destination is not None:
            parts.append(f'Destination: {unit.goto_destination}')
        if unit is not None and unit.worker_job is not None:
            job = self._controller.game.scenario.rules.worker_jobs[unit.worker_job]
            remaining = turns_to_finish(self._controller.game, unit, unit.worker_job)
            parts.append(f'{job.name}: {remaining} turns' if remaining is not None else f'{job.name}: no progress')
        if message:
            parts.append(message)
        self._unit_status.text = '  •  '.join(parts)

    def refresh_status_panel(self, unit: Unit | None, has_orders: bool) -> None:
        can_end = self.awaiting_human() and not self._end.disabled
        ready = can_end and unit is None and not has_orders
        self._status_panel.call('set_turn_state', can_end, ready, unit is not None)
        if unit is None:
            self._status_panel.call('clear_unit')
            return
        game = self._controller.game
        base, clothing, tint = self.unit_thumbnail(game, unit)
        self._status_panel.call('show_unit', selected_unit_status(game, unit), base, clothing, tint)

    def unit_thumbnail(self, game: GameState, unit: Unit) -> tuple[Texture2D | None, Texture2D | None, Color]:
        rgb = load_player_rgb(player_colors(game.players)[unit.owner])
        tint = Color.new4(*(channel / 255 for channel in rgb), 1)
        try:
            frame = load_unit_frame(original_unit_art(game, unit, unit_media().pedia))
        except (OSError, ValueError):
            return None, None, tint
        return frame.base, frame.clothing, tint

    def click_status_panel(self) -> None:
        if self._units.active and self._units.current() is not None:
            self.center_selected_unit()
        elif not self._units.available_units():
            self.end_turn()

    def domestic_spending(self, value: int, science: bool) -> str:
        if services().observer_mode:
            return 'Resume playing to adjust spending.'
        try:
            request = self._economy.open()
            new_science = value if science else min(request.science, 10 - value)
            new_luxury = min(request.luxury, 10 - value) if science else value
            self._economy.apply(request, new_science, new_luxury)
            self.refresh_city_displays()
            return ''
        except ValueError as error:
            return str(error)

    def domestic_revolution(self) -> str:
        if services().observer_mode:
            return 'Resume playing to start a revolution.'
        try:
            player = self._economy.player(self._controller.game.turn)
            start_revolution(self._controller.game, player.civilization, rng=self._controller.rng)
            self.refresh_city_displays()
            return ''
        except ValueError as error:
            return str(error)

    def domestic_government(self, government: int) -> str:
        if services().observer_mode:
            return 'Resume playing to choose a government.'
        try:
            player = self._economy.player(self._controller.game.turn)
            select_government(self._controller.game, player.civilization, government)
            self.refresh_city_displays()
            self.call_deferred('prompt_research')
            return ''
        except ValueError as error:
            return str(error)

    def open_economy(self) -> None:
        if self._failed or services().observer_mode:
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
            self.refresh_city_displays()
            self.open_economy()
        except ValueError as error:
            cast(Label, self.get_node('Economy/Contents/Error')).text = str(error)

    def cancel_spending(self) -> None:
        self._spending_request = None

    def advisor_research(self, technology: int, append: bool) -> str:
        if services().observer_mode:
            return 'Resume playing to choose research.'
        try:
            request = self._research.open()
            self._research.choose(request, technology, append=append, plan_only=self._research_picture_claim is not None)
            self.refresh_turn_status()
            self.refresh_units('Research updated')
            return ''
        except ValueError as error:
            return str(error)

    def open_research(self) -> None:
        if self._failed or services().observer_mode:
            return
        try:
            request = self._research.open()
            self._research_request = request
            player = self._research.player(request)
            game = self._controller.game
            technologies = game.scenario.rules.technologies
            choices = cast(OptionButton, self.get_node('Research/Contents/Form/Technology'))
            choices.clear()
            options = self._research.immediate_options(request)
            beakers_per_turn = player_commerce(game, player).beakers if options and not request.free else None
            for index, technology in enumerate(options):
                name = technologies[technology].name
                if not request.free:
                    turns = estimate_research_turns(game, player, technology, beakers_per_turn=beakers_per_turn)
                    estimate = '—' if turns is None else '1 turn' if turns == 1 else f'{turns} turns'
                    name = f'{name} ({estimate})'
                choices.add_item(name, technology)
                if not request.free and technology == player.researching:
                    choices.select(index)
            if request.free:
                text = 'You earned a free advance. Choose a technology.'
            elif player.researching is None:
                text = 'What shall we research next?'
            else:
                current = technologies[player.researching].name
                text = f'Current research: {current}\nInvested science: {player.beakers}'
            cast(Label, self.get_node('Research/Contents/Form/Status')).text = text
            dialog = cast(ConfirmationDialog, self.get_node('Research'))
            dialog.ok_button_text = 'Claim Discovery' if request.free else 'Set Research'
            dialog.get_ok_button().disabled = not bool(options)
            catalog = services().media
            portrait = catalog.atlas_texture('advisor_heads', era=player.era, kind='Happy', path_key='science_path')
            self.get_node('Research/Contents/Portrait').call('set_texture', load_descriptor(portrait, catalog))
            self.get_node('Research/Contents/Background').call('set_texture', load_popup_background())
            cast(Label, self.get_node('Research/Contents/Form/Error')).text = ''
            self.preview_research(choices.selected)
            if not dialog.visible:
                viewport = self.get_viewport().get_visible_rect().size
                left = max(0, round(viewport.x) - dialog.size.x - 10)
                top = min(60, max(0, round(viewport.y) - dialog.size.y - 8))
                dialog.popup_on_parent(Rect2i.new4(left, top, dialog.size.x, dialog.size.y))
                self.get_node('/root/GlobalAudioManager').call('play_sound', 'UI', 'popups.info')
        except ValueError as error:
            self.refresh_units(str(error))

    def preview_research(self, index: int) -> None:
        if self._research_request is None:
            return
        choices = cast(OptionButton, self.get_node('Research/Contents/Form/Technology'))
        target = choices.get_selected_id()
        label = cast(RichTextLabel, self.get_node('Research/Contents/Form/Preview'))
        if target < 0:
            label.text = 'No technologies available in the current era.'
            return
        try:
            player = self._research.player(self._research_request)
            game = self._controller.game
            if self._research_request.free:
                label.text = f'Free discoveries remaining: {player.free_technologies}.'
            else:
                cost = remaining_research_cost(game, player, target)
                label.text = f'{cost} science remaining.'
                if player.researching is not None and player.researching != target and (player.beakers or player.turns_researched):
                    label.text += '\nChanging targets resets research progress.'
        except ValueError as error:
            label.text = str(error)

    def confirm_research(self) -> None:
        if self._research_request is None or self._failed:
            return
        try:
            target = cast(OptionButton, self.get_node('Research/Contents/Form/Technology')).get_selected_id()
            free_discovery = self._research_request.free
            self._research.choose(self._research_request, target)
            self.refresh_city_displays()
            if free_discovery and self.prepare_research():
                self.open_research()
                return
            self.cancel_research()
            cast(ConfirmationDialog, self.get_node('Research')).hide()
        except ValueError as error:
            cast(Label, self.get_node('Research/Contents/Form/Error')).text = str(error)

    def cancel_research(self) -> None:
        self._research_request = None

    def prepare_research(self) -> bool:
        if self._human is None or self._human.defeated or self._failed:
            return False
        enabled = services().settings.boolean('Preferences', 'PromptForResearch', True)
        game = self._controller.game
        player = game.players[self._human.owner]
        target = player.researching
        prompt = self._research.prepare_prompt(enabled=enabled)
        if game.players[self._human.owner].researching != target:
            self.refresh_turn_status()
        return prompt

    def prompt_research(self) -> None:
        if self._turn_start_dialog is None and self.prepare_research():
            self._turn_start_dialog = 'research'
            self.show_pending_dialogs()

    def open_research_picture(self) -> None:
        request = self._research_request
        if request is None:
            return
        target = cast(OptionButton, self.get_node('Research/Contents/Form/Technology')).get_selected_id()
        self.cancel_research()
        cast(ConfirmationDialog, self.get_node('Research')).hide()
        self.open_static_report('show_science_advisor')
        self._research_picture_open = True
        if request.free and target >= 0:
            self._research_picture_claim = (request, target)

    def close_research_picture(self) -> bool:
        if not self._research_picture_open:
            return False
        self._research_picture_open = False
        claim, self._research_picture_claim = self._research_picture_claim, None
        if claim is not None:
            request, target = claim
            try:
                player = self._research.player(request)
                if player.research_queue:
                    target = player.research_queue[0]
                self._research.choose(request, target)
                self.refresh_city_displays()
            except ValueError as error:
                self.refresh_units(str(error))
        self.call_deferred('prompt_research')
        return True

    def open_tile_context(self, x: int, y: int, position: Vector2) -> bool:
        game = self._controller.game
        tile = game.world.tile_at(x, y)
        owner = game.human_player
        observing = game.observer_mode
        if tile is None or (not observing and (tile.x, tile.y) not in game.visibility[owner].visible):
            return False
        point = tile.x, tile.y
        city = next((city for city in game.cities if city.size > 0 and (city.x, city.y) == point), None)
        if observing:
            stack = tuple(unit for unit in game.units if (unit.x, unit.y) == point and unit.hit_points > 0)
            foreign = []
        else:
            stack = self._units.owned_stack(*point)
            foreign = [unit for unit in game.units if (unit.x, unit.y) == point and unit.owner != owner
                       and unit.hit_points > 0 and unit.transported_by is None]
        if not stack and not foreign and (observing or city is None or city.owner != owner):
            return False

        menu = cast(PopupMenu, self.get_node('MapContext'))
        menu.clear()
        actions = self._map_context_actions
        actions.clear()

        def add(text: str, action: str | None = None, target: int = -1) -> None:
            index = menu.item_count
            menu.add_item(text, index)
            if action is None:
                menu.set_item_disabled(index, True)
            else:
                actions[index] = action, target

        add('Terrain Info', 'info')
        if stack:
            menu.add_separator()
            prototypes = game.scenario.rules.units
            groups: dict[int | None, list[Unit]] = {}
            for unit in stack:
                carrier = unit.id if prototypes[unit.prototype].capacity > 0 else unit.transported_by
                groups.setdefault(carrier, []).append(unit)
            for group in groups.values():
                for unit in sorted(group, key=lambda member: member.transported_by is not None):
                    indent = '    ' if unit.transported_by is not None else ''
                    if observing:
                        nation = game.scenario.civilizations[unit.owner].name
                        add(f'{indent}{nation} · {self.describe_stack_unit(unit)}')
                    elif is_treasure(game, unit):
                        add(unit.name)
                    else:
                        order = 'Wake' if unit.fortified else 'Activate'
                        add(f'{indent}{order} {self.describe_stack_unit(unit)}', 'unit', unit.id)
        if stack and not observing:
            selected = self._units.current()
            escort = (selected if selected in stack and self._units.treasure_target(selected) is not None else
                      next((unit for unit in stack if self._units.treasure_target(unit) is not None), None))
            if escort is not None and (prize := self._units.treasure_target(escort)) is not None:
                add(f'Seize {prize.name} with {escort.name}', 'seize_treasure', escort.id)
            for name, fortify in (('Fortify', True), ('Wake', False)):
                count = len(self._units.stack_fortification_targets(*point, fortify=fortify))
                if count > 1:
                    add(f'{name} All ({count} units)', name)

        if not observing and city is not None and city.owner == owner:
            menu.add_separator()
            add(f'Zoom to {city.name}', 'city')
            add('Change Production', 'production')
            add('Hurry Production', 'hurry')
            add('Abandon City', 'abandon')
        if not observing and (foreign or (city is not None and city.owner != owner)):
            menu.add_separator()
            shown = foreign if city is None else sorted(
                foreign, key=lambda unit: combat_strength(game, unit, CombatRole.DEFENSE) * unit.hit_points, reverse=True)[:1]
            for unit in shown:
                hidden = has_hidden_nationality(game, unit)
                prefix = '' if hidden else game.scenario.civilizations[unit.owner].adjective + ' '
                add(prefix + self.describe_stack_unit(unit))
            contacts = dict.fromkeys(unit.owner for unit in shown if unit.owner != 0 and not has_hidden_nationality(game, unit))
            if city is not None and city.owner not in (0, owner):
                contacts[city.owner] = None
            for target in contacts:
                add(f'Contact {game.scenario.civilizations[target].name}', 'contact', target)
        self._map_context = (*point, game.turn, position)
        menu.popup_on_parent(Rect2i.new4(round(position.x), round(position.y), 0, 0))
        return True

    def describe_stack_unit(self, unit: Unit) -> str:
        game = self._controller.game
        rules = game.scenario.rules
        prototype = rules.units[unit.prototype]
        attack = f'{prototype.attack}({prototype.bombard_strength})' if prototype.bombard_strength else str(prototype.attack)
        movement = str(movement_allowance(game, unit))
        if game.observer_mode or unit.owner == game.human_player:
            movement = f'{format_movement_points(unit.movement_remaining)}/{movement}'
        name = unit.name
        if unit.nationality != unit.owner and (game.observer_mode or unit.owner == game.human_player
                                              or not has_hidden_nationality(game, unit)):
            name = game.scenario.civilizations[unit.nationality].adjective + ' ' + name
        rank = f'{rules.experience_levels[unit.experience].name} {unit.hit_points}/{max_hit_points(game, unit)} ' if (
            prototype.attack or prototype.defense) else ''
        return f'{rank}{name} ({attack}.{prototype.defense}.{movement})'

    def select_tile_context_action(self, item: int) -> None:
        request, self._map_context = self._map_context, None
        action = self._map_context_actions.get(item)
        self._map_context_actions.clear()
        if request is None or action is None or not self.awaiting_human():
            return
        x, y, turn, position = request
        game = self._controller.game
        order, target = action
        if turn != game.turn or (game.observer_mode and order != 'info'):
            return
        if not game.observer_mode and (not self._units.active or (x, y) not in game.visibility[game.human_player].visible):
            return
        try:
            if order == 'info':
                self.open_tile_info(x, y)
            elif order == 'unit':
                unit = self._units.activate_stack_unit(x, y, target)
                self._map.call('ensure_tile_in_view', unit.x, unit.y)
                self.refresh_units()
                if unit.worker_job is not None:
                    self.open_stop_work()
                elif Input.instance().is_key_pressed(Key.KEY_SHIFT):
                    self.call_deferred('open_tile_context', x, y, position)
            elif order in ('Fortify', 'Wake'):
                previous = self._units.selected
                count = self._units.set_stack_fortification(x, y, fortify=order == 'Fortify')
                unit = self._units.current()
                if unit is not None and unit.id != previous:
                    self._map.call('ensure_tile_in_view', unit.x, unit.y)
                self.refresh_units(f'{"Fortified" if order == "Fortify" else "Woke"} {count} units')
                if Input.instance().is_key_pressed(Key.KEY_SHIFT):
                    self.call_deferred('open_tile_context', x, y, position)
            elif order == 'contact':
                self.contact_tile(x, y, target)
            elif order == 'production':
                self.open_map_production(x, y, position)
            elif order == 'seize_treasure':
                escort = next((unit for unit in self._units.owned_stack(x, y) if unit.id == target), None)
                if escort is None:
                    raise ValueError('This unit is no longer available on the selected tile')
                self.seize_selected_treasure(escort)
            elif order == 'city':
                self.open_city(x, y)
            elif order in ('hurry', 'abandon'):
                cast(PopupMenu, self.get_node('MapContext')).hide()
                request = self._cities.open(x, y)
                if order == 'hurry':
                    self.show_hurry_prompt(request)
                else:
                    self.show_abandon_prompt(request)
        except UnitAlreadyMoved as error:
            self.show_map_notice(str(error), x, y)
            self.refresh_units(str(error))
        except ValueError as error:
            self.refresh_units(str(error))

    def open_map_production(self, x: int, y: int, position: Vector2) -> bool:
        if not self._units.active:
            return False
        game = self._controller.game
        tile = game.world.tile_at(x, y)
        if tile is None or (tile.x, tile.y) not in game.visibility[game.human_player].visible:
            return False
        city = self._cities.owned_city_at(tile.x, tile.y)
        if city is None:
            return False
        request = self._cities.open(tile.x, tile.y)
        options = self._cities.options(request)
        menu = cast(PopupMenu, self.get_node('MapProduction'))
        menu.clear()
        for index, (option, label) in enumerate(zip(options, self._cities.production_labels(request, options), strict=True)):
            icon = self.production_icon(city, option)
            if icon is None:
                menu.add_item(label, index)
            else:
                menu.add_icon_item(icon, label, index)
        if not options:
            menu.add_item('No production available')
            menu.set_item_disabled(0, True)
        self._map_production_request = request
        self._map_production_options = options
        menu.popup_on_parent(Rect2i.new4(round(position.x), round(position.y), 0, 0))
        return True

    def confirm_map_production(self, item: int) -> None:
        request, self._map_production_request = self._map_production_request, None
        if request is None or self._failed or not 0 <= item < len(self._map_production_options):
            return
        try:
            self._cities.choose(request, self._map_production_options[item])
        except ValueError as error:
            self._unit_status.text = str(error)
            return
        self.refresh_city_displays()

    def unit_icon_spec(self, prototype: int, owner: int) -> TextureSpec:
        game = self._controller.game
        pedia = unit_media().pedia
        kind = game.scenario.rules.units[prototype]
        era = game.scenario.era_identifier(game.players[owner].era)
        return services().media.atlas_texture('unit_icons', unit_icon_index(kind, pedia, era=era))

    def production_icon(self, city: City, option: ProductionOption, *, large: bool = False) -> Texture2D | None:
        game = self._controller.game
        catalog = services().media
        try:
            if option.kind == 'unit':
                spec = self.unit_icon_spec(option.index, city.owner)
            else:
                row = 29  # Wealth in the original building sheet.
                if option.kind == 'building':
                    building = game.scenario.rules.buildings[option.index]
                    row = building.icon_row if building.icon_row >= 0 else unit_media().pedia.building_row(
                        building.civilopedia_entry, option.index)
                spec = catalog.atlas_texture('building_icons.large' if large else 'building_icons.small', row)
            return load_descriptor(spec, catalog)
        except (OSError, ValueError):
            return None

    def open_city(self, x: int, y: int) -> None:
        if self._failed or services().observer_mode:
            return
        self._city_request = self._cities.open(x, y)
        city = self._cities.city(self._city_request)
        game = self._controller.game
        hydro = Hydrology.from_world(game.world)
        corruption = corruption_levels(game, owner=city.owner)[city.id]
        network = TradeNetwork(game, owner=city.owner)
        recalculate_moods(game, city, corruption, network.luxury_count(city), hydro)
        self.close_city_production()
        can_browse = sum(other.owner == city.owner and other.size > 0 for other in game.cities) > 1
        for button in ('Previous', 'Next'):
            cast(BaseButton, self.get_node(f'City/Contents/Navigation/{button}')).disabled = not can_browse
        self.get_node('City/Contents/Terrain/Viewport/Map').call('show_city_assignments', city.id)
        cast(Label, self.get_node('City/Contents/Navigation/Name')).text = city.name
        residents = cast(OptionButton, self.get_node('City/Contents/Residents'))
        residents.clear()
        self._residents = tuple(city.residents)
        kinds = game.scenario.rules.citizens
        for index, resident in enumerate(self._residents):
            job = f'Tile {resident.tile_worked}' if resident.tile_worked is not None else kinds[resident.citizen_type].singular_name
            residents.add_item(f'{index + 1}. {job} ({resident.mood.name.lower()})', index)
        self.select_resident(0)
        self.refresh_city_portraits(city)
        self.refresh_city_resources(city, network)
        self.refresh_city_summary(city, hydro=hydro, corruption=corruption)
        cast(Label, self.get_node('City/Contents/Error')).text = ''
        dialog = cast(Window, self.get_node('City'))
        dialog.title = city.name
        if not dialog.visible:
            area = self.get_viewport().get_visible_rect().size
            content = dialog.content_scale_size
            scale = min(1.0, area.x / content.x, area.y / content.y)
            dialog.popup_centered(Vector2i.new3(round(content.x * scale), round(content.y * scale)))

    def refresh_city_production(self, city: City) -> None:
        game = self._controller.game
        rules = game.scenario.rules
        production = cast(BaseButton, self.get_node('City/Contents/Production'))
        icon = cast(TextureRect, production.get_node('Icon'))
        clothing = cast(TextureRect, production.get_node('Clothing'))
        name = cast(Label, production.get_node('Name'))
        icon.hide()
        clothing.hide()
        option: ProductionOption | None = None
        if city.producing_unit is not None:
            unit = rules.units[city.producing_unit]
            option = ProductionOption('unit', city.producing_unit, unit.name)
            era = game.scenario.era_identifier(game.players[city.owner].era)
            try:
                art = original_prototype_art(unit, unit_media().pedia, era)
                frame = load_unit_frame(art)
            except (OSError, ValueError):
                pass
            else:
                icon.call('set_texture', frame.base)
                icon.show()
                clothing.call('set_texture', frame.clothing)
                color = load_player_rgb(player_colors(game.players)[city.owner])
                clothing.self_modulate = Color.new4(*(channel / 255 for channel in color), 1)
                clothing.show()
        elif city.producing_building is not None:
            building = rules.buildings[city.producing_building]
            option = ProductionOption('building', city.producing_building, building.name)
        elif city.producing_inflow is Inflow.WEALTH:
            option = ProductionOption('wealth', -1, Inflow.WEALTH.value)
        name.text = option.name if option is not None else 'Choose production'
        production.tooltip_text = 'Change Production' if option is None else f'{option.name}\nChange Production'
        if option is not None and not icon.visible:
            texture = self.production_icon(city, option, large=True)
            if texture is not None:
                icon.call('set_texture', texture)
                icon.show()

    def toggle_city_production(self) -> None:
        request = self._city_request
        if request is None or self._failed:
            return
        panel = cast(Control, self.get_node('City/Contents/ProductionPicker'))
        if panel.visible:
            self.close_city_production()
            return
        try:
            city = self._cities.city(request)
            self._production_options = self._cities.options(request)
            tree = cast(Tree, panel.get_node('Choices'))
            tree.clear()
            tree.set_column_expand(1, False)
            tree.set_column_custom_minimum_width(1, 66)
            root = tree.create_item()
            details = self._cities.production_details(request, self._production_options)
            for index, (option, detail) in enumerate(zip(self._production_options, details, strict=True)):
                row = tree.create_item(root)
                row.set_text(0, detail.caption)
                row.set_text(1, detail.estimate if detail.cost is not None else 'Ongoing')
                row.set_autowrap_mode(0, 3)
                row.set_tooltip_text(0, detail.label())
                row.set_tooltip_text(1, detail.label())
                row.set_text_alignment(1, 2)
                row.set_custom_minimum_height(39)
                row.set_metadata(0, index)
                texture = self.production_icon(city, option)
                if texture is not None:
                    row.set_icon(0, texture)
                    row.set_icon_max_width(0, 32)
            if not self._production_options:
                row = tree.create_item(root)
                row.set_text(0, 'No production available')
                row.set_selectable(0, False)
                row.set_selectable(1, False)
            panel.show()
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def close_city_production(self) -> None:
        cast(Control, self.get_node('City/Contents/ProductionPicker')).hide()
        self._production_options = ()

    def refresh_city_portraits(self, city: City) -> None:
        container = cast(Control, self.get_node('City/Contents/CitizenPortraits'))
        while container.get_child_count():
            child = container.get_child(0)
            container.remove_child(child)
            child.queue_free()
        game = self._controller.game
        catalog = services().media
        era = game.players[city.owner].era
        types = game.scenario.rules.citizens
        portraits = sorted(
            (int(resident.mood) if types[resident.citizen_type].default_citizen else len(CitizenMood),
             index, resident)
            for index, resident in enumerate(city.residents)
        )
        if not portraits:
            return
        slots = len(portraits) + len({group for group, _, _ in portraits}) - 1
        spacing = min(48.0, container.size.x / slots)
        left = (container.size.x - slots * spacing) / 2
        previous_group = portraits[0][0]
        for group, index, resident in portraits:
            if group != previous_group:
                left += spacing
                previous_group = group
            x = left
            left += spacing
            citizen = types[resident.citizen_type]
            kind = resident.mood.name.title() if citizen.default_citizen else 'specialist'
            spec = catalog.atlas_texture('popheads', resident.citizen_type, era=era, kind=kind)
            try:
                texture = load_descriptor(spec, catalog)
            except (OSError, ValueError):
                continue
            button = TextureButton.new()
            button.name = f'Citizen{index}'
            button.call('set_texture_normal', texture)
            button.ignore_texture_size = True
            button.stretch_mode = 5
            if citizen.default_citizen:
                button.tooltip_text = f'{resident.mood.name.title()} {citizen.singular_name} · Tile {resident.tile_worked}'
            else:
                self.show_specialist_effects(button, citizen, spacing)
            container.add_child(button)
            button.set_position(Vector2.new3(x, (48 - spacing) / 2))
            button.set_size(Vector2.new3(spacing, spacing))
            button.pressed.connect(Callable.create(self, 'click_city_portrait').bind(index))

    def show_specialist_effects(self, button: TextureButton, citizen: CitizenType, spacing: float) -> None:
        effects = (
            ('Luxury', citizen.luxuries, 'effect_smiley_face'),
            ('Gold', citizen.taxes, 'effect_good_gold'),
            ('Science', citizen.research, 'effect_beaker'),
            ('Corruption', citizen.corruption, 'effect_wasted_gold'),
            ('Construction', citizen.construction, 'effect_shield'),
        )
        yields = [f'{name} {value:+d}' for name, value, _ in effects if value]
        button.tooltip_text = ' · '.join([citizen.singular_name, *yields]) + '\nClick to cycle available specialties'
        keys = [key for _, value, key in effects for _ in range(min(6, max(0, value)))]
        if not keys:
            return
        width = min(16.0, spacing / len(keys))
        left = (spacing - width * len(keys)) / 2
        for index, key in enumerate(keys):
            icon = TextureRect.new()
            icon.call('set_texture', load_texture(f'icons.{key}'))
            icon.mouse_filter = 2
            icon.expand_mode = 1
            icon.stretch_mode = 5
            button.add_child(icon)
            icon.set_position(Vector2.new3(left + index * width, spacing - width / 2))
            icon.set_size(Vector2.new3(width, width))

    def click_city_portrait(self, index: int) -> None:
        if self._city_request is None or self._failed or not 0 <= index < len(self._residents):
            return
        request = self._city_request
        try:
            city = self._cities.city(request)
            resident = self._residents[index]
            kind = self._controller.game.scenario.rules.citizens[resident.citizen_type]
            if not kind.default_citizen:
                specialties = [choice for choice in self._cities.citizen_choices(request, resident) if choice.tile is None]
                if specialties:
                    current = next((i for i, choice in enumerate(specialties) if choice.citizen_type == resident.citizen_type), -1)
                    self._cities.assign_resident(request, resident, specialties[(current + 1) % len(specialties)])
                    self.open_city(city.x, city.y)
                    self.refresh_city_displays()
            cast(OptionButton, self.get_node('City/Contents/Residents')).select(index)
            self.select_resident(index)
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def refresh_city_resources(self, city: City, network: TradeNetwork) -> None:
        game = self._controller.game
        catalog = services().media
        resources = game.scenario.rules.resources
        counts = network.resources_available(city)
        for column, kind in (('Strategic', ResourceKind.STRATEGIC), ('Luxuries', ResourceKind.LUXURY)):
            icons = self.get_node(f'City/Contents/{column}/Scroll/Icons')
            while icons.get_child_count():
                child = icons.get_child(0)
                icons.remove_child(child)
                child.queue_free()
            for index in sorted(counts, key=lambda item: resources[item].name):
                resource = resources[index]
                if resource.kind != kind:
                    continue
                card = VBoxContainer.new()
                card.add_theme_constant_override('separation', 0)
                card.tooltip_text = f'{resource.name} · {counts[index]} connected'
                icons.add_child(card)
                icon = TextureRect.new()
                icon.expand_mode = 1
                icon.stretch_mode = 5
                icon.custom_minimum_size = Vector2.new3(32, 32)
                icon.mouse_filter = 2
                try:
                    icon.call('set_texture', load_descriptor(
                        catalog.atlas_texture('resources.large', resource.icon), catalog))
                except (OSError, ValueError):
                    pass
                card.add_child(icon)
                label = Label.new()
                label.text = str(counts[index])
                label.horizontal_alignment = 1
                card.add_child(label)

    def city_map_input(self, event: InputEvent) -> None:
        if (self._city_request is None or self._failed or not isinstance(event, InputEventMouseButton)
                or not event.pressed or event.button_index != 1):
            return
        terrain = cast(Control, self.get_node('City/Contents/Terrain'))
        point = cast(Vector2, terrain.get_node('Viewport/Map').call('tile_at_screen', event.position.x, event.position.y))
        terrain.accept_event()
        self.close_city_production()
        try:
            request = self._city_request
            self._cities.assign_tile(request, int(point.x), int(point.y))
            city = self._cities.city(request)
            self.open_city(city.x, city.y)
            self.refresh_city_displays()
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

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

    def refresh_city_summary(self, city: City, *, hydro: Hydrology | None = None,
                             corruption: float | None = None) -> None:
        game = self._controller.game
        rules = game.scenario.rules
        if hydro is None:
            hydro = Hydrology.from_world(game.world)
        if corruption is None:
            corruption = corruption_levels(game, owner=city.owner)[city.id]
        food = city_food(game, city, hydro)
        production = city_production(game, city, corruption, hydro)
        commerce = city_commerce(game, city, corruption, hydro)
        buildings = effective_buildings(city, game.cities, game.players, game.world, rules)
        culture_rate = building_culture_rate(buildings, rules, game.year)
        culture = city.culture.get(city.owner, 0)
        threshold = 10 ** expansion_level(city)
        contents = self.get_node('City/Contents')
        government = rules.governments[game.players[city.owner].government].name
        people = 'citizen' if city.size == 1 else 'citizens'
        details = f'{city.size} {people} · {government}'
        if city.disorder:
            details += ' · Civil disorder'
        cast(Label, contents.get_node('CityDetails')).text = details
        cast(Label, contents.get_node('CultureRate')).text = f'Culture · {culture_rate:+d} per turn'
        cast(Label, contents.get_node('CultureProgress')).text = f'{culture:,} / {threshold:,}'
        forecast = forecast_growth(game, city, food, hydro)
        growth = 'Stable'
        if food.surplus < 0:
            growth = 'Starving'
        elif forecast.blocked_by_size:
            growth = 'Growth blocked'
        elif forecast.turns is not None:
            unit = 'turn' if forecast.turns == 1 else 'turns'
            growth = f'Growth in {forecast.turns} {unit}'
            if forecast.population_gain > 1:
                growth += f' (+{forecast.population_gain})'
        cast(Label, contents.get_node('FoodDetail')).text = f'{food.surplus:+d} per turn · {growth}'
        cast(Label, contents.get_node('ShieldDetail')).text = f'{production.useful} per turn · {production.lost} lost'
        for field, amount in (('Tax', commerce.taxes), ('Science', commerce.beakers),
                              ('Luxury', commerce.happiness), ('Lost', commerce.corrupted)):
            cast(Label, contents.get_node(field)).text = f'{field} {amount}'
        tourism = f' · Tourism +{commerce.tourism}' if commerce.tourism else ''
        maintenance = city_maintenance(game, city)
        cast(Label, contents.get_node('CommerceDetail')).text = f'Maintenance {maintenance} gold{tourism}'
        if production.population_needed is not None:
            eta = f'Needs {production.population_needed} population'
        elif production.turns is not None:
            unit = 'turn' if production.turns == 1 else 'turns'
            eta = f'Complete in {production.turns} {unit}'
        elif production.cost is not None:
            eta = 'Production stalled'
        else:
            eta = 'Ongoing' if city.producing_inflow is not None else ''
        cast(Label, contents.get_node('ProductionEta')).text = eta
        contents.get_node('FoodYield').call('show_yield', food.consumed, food.surplus)
        contents.get_node('ShieldYield').call('show_yield', production.lost, production.useful)
        granary = any(rules.buildings[item.building].effects & BuildingEffect.DOUBLES_CITY_GROWTH_RATE
                      for item in buildings)
        retained = food.food_box // 2 if granary and city.food_stored >= food.food_box // 2 else 0
        self.get_node('City/Contents/FoodBox').call('show_amount', food.food_box, city.food_stored,
                                                  retained, max(0, -food.surplus))
        self.get_node('City/Contents/ShieldBox').call('show_amount', production.cost or 0, city.shields_stored, 0, 0)
        cast(Label, self.get_node('City/Contents/FoodBoxLabel')).text = f'Food {city.food_stored}/{food.food_box}'
        shield_text = ('No shield cost' if production.cost is None else f'Shields {city.shields_stored}/{production.cost}')
        cast(Label, self.get_node('City/Contents/ShieldBoxLabel')).text = shield_text
        self.refresh_city_inventory(city, buildings)
        self.refresh_city_production(city)

    def refresh_city_inventory(self, city: City, buildings: list[CityBuilding]) -> None:
        game = self._controller.game
        rules = game.scenario.rules
        catalog = services().media
        pedia = unit_media().pedia
        improvements = cast(ItemList, self.get_node('City/Contents/Improvements'))
        garrison = cast(ItemList, self.get_node('City/Contents/Garrison'))
        improvements.clear()
        garrison.clear()

        def add_row(list_: ItemList, text: str, spec: TextureSpec, details: str) -> None:
            try:
                icon = load_descriptor(spec, catalog)
            except (OSError, ValueError):
                icon = None
            row = list_.add_item(text, icon, False)
            list_.set_item_tooltip(row, details)

        for item in buildings:
            building = rules.buildings[item.building]
            row = building.icon_row if building.icon_row >= 0 else pedia.building_row(
                building.civilopedia_entry, item.building)
            details = building.name
            if item in city.buildings and (turns := turns_until_building_unit(game, city, item)) is not None:
                unit = rules.units[building.unit_produced].name
                details = f'{details}\nNext {unit} in {turns} {"turn" if turns == 1 else "turns"}'
            add_row(improvements, building.name, catalog.atlas_texture('building_icons.small', row), details)
        for unit in self._units.owned_stack(city.x, city.y):
            add_row(garrison, unit.name, self.unit_icon_spec(unit.prototype, unit.owner), self.describe_stack_unit(unit))

    def select_resident(self, index: int) -> None:
        if self._city_request is None or not 0 <= index < len(self._residents):
            return
        try:
            self._assignments = self._cities.citizen_choices(self._city_request, self._residents[index])
            choices = cast(OptionButton, self.get_node('City/Contents/Assignment'))
            choices.clear()
            for item, choice in enumerate(self._assignments):
                kind = self._controller.game.scenario.rules.citizens[choice.citizen_type]
                name = f'Work tile {choice.tile}' if choice.tile is not None else kind.singular_name
                choices.add_item(name, item)
                if choice.tile is None:
                    effects = (('Science', kind.research), ('Tax', kind.taxes), ('Luxury', kind.luxuries),
                               ('Corruption', kind.corruption), ('Construction', kind.construction))
                    description = ' · '.join(f'{label} {amount:+d}' for label, amount in effects if amount)
                    choices.get_popup().set_item_tooltip(item, description)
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
            self.refresh_city_displays()
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def confirm_production(self) -> None:
        if self._city_request is None or self._failed:
            return
        try:
            tree = cast(Tree, self.get_node('City/Contents/ProductionPicker/Choices'))
            row = tree.get_selected()
            if row is None:
                return
            index = row.get_metadata(0)
            if not isinstance(index, int) or not 0 <= index < len(self._production_options):
                return
            request = self._city_request
            self._cities.choose(request, self._production_options[index])
            self.refresh_city_summary(self._cities.city(request))
            self.refresh_city_displays()
            cast(Label, self.get_node('City/Contents/Error')).text = ''
        except ValueError as error:
            cast(Label, self.get_node('City/Contents/Error')).text = str(error)

    def request_abandon(self) -> None:
        if self._city_request is not None and not self._failed:
            self.show_abandon_prompt(self._city_request)

    def show_abandon_prompt(self, request: CityRequest) -> None:
        try:
            city = self._cities.city(request)
            game = self._controller.game
            garrison = {unit.id for unit in game.units
                        if unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)}
            message = f'Abandon {city.name} permanently?'
            if garrison:
                message += f'\nUnits in the city will be lost ({len(garrison)}).'
            survives = regicide_survival_after_removal(game, city.owner, garrison)
            if survives is None:
                survives = (any(other.owner == city.owner and other.id != city.id and other.size > 0
                                for other in game.cities)
                            or any(unit.owner == city.owner and unit.id not in garrison
                                   and game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY
                                   for unit in game.units))
            if not survives:
                message += '\nThis will eliminate your civilization.'
            self._abandon_request = request
            self.open_city_order_dialog(self._abandon_dialog, request, message)
        except ValueError as error:
            self.show_city_order_error(request, str(error))

    def confirm_abandon(self) -> None:
        request = self._abandon_request
        self.cancel_abandon()
        if request is None or self._failed:
            return
        try:
            city = self._cities.city(request)
            result = self._cities.abandon(request)
        except ValueError as error:
            self.show_city_order_error(request, str(error))
            return
        if self._city_request == request:
            self.close_city()
        self._human = self._controller.human_turn
        if city.owner in result.defeated:
            self._units.clear_selection()
        elif self._units.current() is None:
            self.advance_unit_selection()
        self._map.call('center_tile', *result.position)
        self.refresh_city_displays()
        self.refresh_units(f'{city.name} abandoned')

    def cancel_abandon(self) -> None:
        self._abandon_request = None

    def request_hurry(self) -> None:
        if self._city_request is not None and not self._failed:
            self.show_hurry_prompt(self._city_request)

    def show_hurry_prompt(self, request: CityRequest) -> None:
        self.cancel_hurry()
        try:
            city = self._cities.city(request)
            quote = self._cities.hurry_cost(request)
            game = self._controller.game
            rules = game.scenario.rules
            if quote.unit is not None:
                name = rules.units[quote.unit].name
            else:
                assert quote.building is not None
                name = rules.buildings[quote.building].name
            if quote.gold:
                cost = f'This will cost {quote.gold} gold.'
            else:
                citizens = 'citizen' if quote.population == 1 else 'citizens'
                turns = 'turn' if quote.unhappiness == 1 else 'turns'
                cost = f'This will sacrifice {quote.population} {citizens} and cause {quote.unhappiness} {turns} of unhappiness.'
            message = f'Hurry {name} in {city.name}?\n\n{cost}'
            warning = quote.completion_warning()
            if warning:
                message += f'\n{warning}'
            catalog = services().media
            portrait = catalog.atlas_texture('advisor_heads', era=game.players[city.owner].era,
                                             kind='Surprised' if quote.gold else 'Sad', path_key='domestic_path')
            cast(TextureRect, self._hurry_dialog.get_node('Contents/Portrait')).texture = load_descriptor(portrait, catalog)
            cast(Label, self._hurry_dialog.get_node('Contents/Message')).text = message
            self._hurry_order = request, quote
            self.open_city_order_dialog(self._hurry_dialog, request, message)
        except ValueError as error:
            self.show_city_order_error(request, str(error))

    def confirm_hurry(self) -> None:
        order = self._hurry_order
        self.cancel_hurry()
        if order is None or self._failed:
            return
        request, quote = order
        try:
            self._cities.hurry(request, quote)
        except ValueError as error:
            self.show_city_order_error(request, str(error))
            return
        if self._city_request == request:
            city = self._cities.city(request)
            self.open_city(city.x, city.y)
        self.refresh_city_displays()

    def cancel_hurry(self) -> None:
        self._hurry_order = None

    def open_city_order_dialog(self, dialog: ConfirmationDialog, request: CityRequest, message: str) -> None:
        parent = self.get_node('City') if self._city_request == request else self
        if dialog.get_parent().get_instance_id() != parent.get_instance_id():
            dialog.reparent(parent)
        dialog.dialog_text = message
        dialog.popup_centered()

    def show_city_order_error(self, request: CityRequest, message: str) -> None:
        if self._city_request == request:
            cast(Label, self.get_node('City/Contents/Error')).text = message
        else:
            dialog = cast(AcceptDialog, self.get_node('Notice'))
            dialog.dialog_text = message
            dialog.popup_centered()

    def close_city(self) -> None:
        self.close_city_production()
        self._city_request = None
        self.cancel_hurry()
        self.cancel_abandon()
        cast(Window, self.get_node('City')).hide()

    def city_window_input(self, event: InputEvent) -> None:
        window = cast(Window, self.get_node('City'))
        picker = cast(Control, window.get_node('Contents/ProductionPicker'))
        if event.is_action_pressed('ui_cancel', exact_match=True):
            if picker.visible:
                self.close_city_production()
            else:
                self.close_city()
        elif not picker.visible and event.is_action_pressed('ui_left', exact_match=True):
            self.previous_city()
        elif not picker.visible and event.is_action_pressed('ui_right', exact_match=True):
            self.next_city()
        else:
            return
        window.set_input_as_handled()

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
        request, self._disband_request = self._disband_request, None
        if request is None or self._failed or self.playing_unit_animation():
            return
        try:
            if self._units.request_disband() != request:
                raise ValueError('The unit or disband outcome changed; choose Disband again')
            unit = self._units.current()
            assert unit is not None
            self._pending_unit_order = request
            replay = record_unit_action(self._controller.game, unit, 'DEATH')
            if replay is not None:
                services().animation_replays.append(replay)
            cast(ConfirmationDialog, self.get_node('Disband')).hide()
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
        request = self._founding
        if request is None or self._failed or self.playing_unit_animation():
            return
        try:
            name = cast(LineEdit, self.get_node('FoundCity/Contents/Name')).text.strip()
            if not name:
                raise ValueError('City name cannot be empty')
            if self._units.request_founding() != request:
                raise ValueError('The settler or turn has changed; choose Found City again')
            unit = self._units.current()
            assert unit is not None
            self._pending_unit_order = PendingFounding(request, name)
            replay = record_unit_action(self._controller.game, unit, 'BUILD')
            if replay is not None:
                services().animation_replays.append(replay)
            self._founding = None
            cast(ConfirmationDialog, self.get_node('FoundCity')).hide()
        except ValueError as error:
            cast(Label, self.get_node('FoundCity/Contents/Error')).text = str(error)

    def _finish_unit_order(self) -> None:
        order, self._pending_unit_order = self._pending_unit_order, None
        try:
            if isinstance(order, PendingFounding):
                city = self._units.confirm_founding(order.request, order.name)
                self.advance_unit_selection()
                self.refresh_city_displays()
                game = self._controller.game
                date = game.scenario.options.calendar.display(game.turn)
                self.refresh_units(f'{city.name} founded in {date}')
                self.open_city(city.x, city.y)
            elif order is not None:
                result = self._units.confirm_disband(order)
                self.advance_unit_selection()
                self.refresh_city_displays()
                self.refresh_units(f'Unit disbanded for {result.shields} shields')
        except ValueError as error:
            self.refresh_units(str(error))

    def cancel_founding(self) -> None:
        self._founding = None

    def start_work(self) -> None:
        if self._failed:
            return
        job = cast(OptionButton, self.get_node('HUD/Units/Jobs')).get_selected_id()
        self.perform_work(job)

    def perform_work(self, job: int) -> None:
        if self._failed:
            return
        try:
            request = self._units.request_work(job)
            if request.replaced:
                self._worker_request = request
                name = self._controller.game.scenario.rules.worker_jobs[job].name
                removed = ', '.join(flag.name.replace('_', ' ').lower() for flag in Overlay
                                    if flag.name is not None and request.replaced & flag)
                dialog = cast(ConfirmationDialog, self.get_node('ReplaceImprovement'))
                dialog.dialog_text = f'{name} will replace the existing {removed} on this tile. Start work?'
                dialog.popup_centered()
                return
            self.start_worker_request(request)
        except ValueError as error:
            self.refresh_units(str(error))

    def confirm_worker_replacement(self) -> None:
        request, self._worker_request = self._worker_request, None
        if request is None or self._failed:
            return
        try:
            self.start_worker_request(request)
        except ValueError as error:
            self.refresh_units(str(error))

    def cancel_worker_replacement(self) -> None:
        self._worker_request = None

    def start_worker_request(self, request: WorkerRequest) -> None:
        completed = self._units.confirm_work(request)
        self.advance_unit_selection()
        self.refresh_city_displays()
        message = '' if completed is None else ' · '.join(self.show_forest_awards((completed,))) or 'Improvement completed'
        self.refresh_units(message)

    def automate_worker(self) -> None:
        if self._failed:
            return
        try:
            moves: list[MoveResult] = []
            jobs: list[JobCompletion] = []
            message = self._units.toggle_worker_automation(report_move=moves.append, report_job=jobs.append)
            unit = self._units.current()
            if unit is not None and unit.automating:
                self.advance_unit_selection()
            self.refresh_city_displays()
            notices = [notice for move in moves for notice in self.movement_notices(move)]
            notices.extend(self.show_forest_awards(jobs))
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
            self.refresh_city_displays()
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
            self._map.call('ensure_tile_in_view', unit.x, unit.y)

    def wait_unit(self) -> None:
        self.select_next_unit(True)

    def select_next_unit(self, wait: bool) -> None:
        if self._failed:
            return
        try:
            unit = self._units.wait() if wait else self._units.next_unit()
            if unit is not None:
                self._map.call('ensure_tile_in_view', unit.x, unit.y)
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

    def end_turn(self) -> None:
        if self._human is None or self._end.disabled or self._riot_warning_turn is not None or self.playing_unit_animation():
            return
        if self._military_notices or self._turn_start_dialog is not None:
            return
        if self.visible_report() is not None or self.game_dialog_visible():
            return
        if self._bombard_mode:
            self.refresh_units()
        if services().observer_mode:
            self.finish_turn()
        else:
            self.check_for_city_disorder()

    def check_for_city_disorder(self) -> None:
        if self._human is None or self._end.disabled or self._riot_warning_turn is not None:
            return
        try:
            city = None if self._human.defeated else first_unhappy_city(self._controller.game, self._human.owner)
        except ValueError as error:
            self.show_error(str(error))
            return
        if city is None:
            self.finish_turn()
            return
        dialog = cast(ConfirmationDialog, self.get_node('CityRiotWarning'))
        self._riot_warning_turn = self._human.turn
        self._map.call('ensure_tile_in_view', city.x, city.y)
        self.show_advisor_confirmation(dialog, f'{city.name} will riot! End the turn anyway?', 'Angry', 'Domestic')

    def confirm_city_riot(self) -> None:
        turn, self._riot_warning_turn = self._riot_warning_turn, None
        if turn is not None and self._human is not None and self._human.turn == turn:
            self.finish_turn()

    def cancel_city_riot(self) -> None:
        self._riot_warning_turn = None

    def finish_turn(self) -> None:
        if self._human is None or self._end.disabled:
            return
        try:
            if services().observer_mode:
                waiting = self._human
                if not waiting.defeated:
                    previous = self._controller.ai.strategy_updates.get(waiting.owner)
                    reports = self._controller.autoplay_human_turn(turn=waiting.turn)
                    self._observer_turns = max(0, self._observer_turns - 1)
                    update = self._controller.ai.strategy_updates.get(waiting.owner)
                    declaration = (update.declaration if update is not None
                                   and (previous is None or update.declaration != previous.declaration) else None)
                    jobs = tuple(self._controller.ai.last_completed_jobs)
                    self.handle_event(CivilizationMoved(waiting.owner, reports, declaration, jobs))
                    return
                self._observer_turns = max(0, self._observer_turns - 1)
            completed = self._controller.end_human_turn(turn=self._human.turn)
            self._pending_turn_news.extend(notice + '.' for notice in self.show_forest_awards(completed.jobs))
            self._pending_turn_news.extend(f'{name} was lost at sea.' for name in completed.shipwrecks)
            self._units.clear_selection()
            self._human = None
            self._status.text = 'Processing turns…'
            self.schedule_advance()
        except Exception as error:
            self.show_error(str(error))

    def show_forest_awards(self, jobs: Sequence[JobCompletion]) -> list[str]:
        awards: dict[int, int] = {}
        for job in jobs:
            if job.shield_city is not None and job.shields > 0:
                awards[job.shield_city] = awards.get(job.shield_city, 0) + job.shields
        if not awards:
            return []
        game = self._controller.game
        notices = []
        for city in game.cities:
            if city.id in awards and city.owner == game.human_player:
                message = f'Clearing forest added {awards[city.id]} shields to {city.name}'
                self.show_map_notice(message, city.x, city.y)
                notices.append(message)
        return notices

    def show_map_notice(self, message: str, x: int, y: int) -> None:
        position = self._map.call('tile_screen_position', x, y)
        self.get_node('HUD').call('show_map_notice', message, position)

    def contact_tile(self, x: int, y: int, preferred: int | None = None) -> None:
        if self._human is None or self._human.defeated or services().observer_mode:
            return
        game = self._controller.game
        owner = self._human.owner
        tile = game.world.tile_at(x, y)
        if tile is None or (tile.x, tile.y) not in game.visibility[owner].visible:
            return
        civilizations = [city.owner for city in game.cities if city.size > 0 and (city.x, city.y) == (tile.x, tile.y)]
        civilizations.extend(unit.owner for unit in game.units
                             if (unit.x, unit.y) == (tile.x, tile.y) and unit.transported_by is None
                             and not has_hidden_nationality(game, unit))
        target = next((candidate for candidate in civilizations
                       if candidate not in (0, owner) and game.players[candidate].included
                       and not game.players[candidate].defeated and (preferred is None or candidate == preferred)), None)
        if target is None:
            self.refresh_units('No foreign civilization on this tile.')
            return
        establish_contact(game, owner, target)
        if not accepts_contact(game, target, owner):
            self.show_refused_audience(target)
            return
        self.show_diplomacy(target)

    def show_refused_audience(self, target: int) -> None:
        civilization = self._controller.game.scenario.civilizations[target]
        name = f'The {civilization.noun}' if civilization.noun else civilization.name
        self.show_advisor_notice(f'{name} refused to acknowledge our envoy!', 'Angry', advisor='Foreign')

    def open_diplomacy(self) -> None:
        self.show_diplomacy()

    def diplomacy_owner(self) -> int | None:
        if self._ai_trade_partner is not None:
            return self._controller.game.human_player
        if self._human is not None and not self._human.defeated and not services().observer_mode:
            return self._human.owner
        return None

    def show_diplomacy(self, preferred: int | None = None) -> None:
        owner = self.diplomacy_owner()
        if owner is None:
            return
        contacts = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts'))
        previous = contacts.get_selected_id() if preferred is None else preferred
        contacts.clear()
        selected = 0
        for row in foreign_report(self._controller.game, owner):
            if self._ai_trade_partner is not None and row.civilization != self._ai_trade_partner:
                continue
            state = 'War' if row.at_war else 'Peace'
            contacts.add_item(f'{row.name} · {state}', row.civilization)
            if row.civilization == previous:
                selected = contacts.item_count - 1
        if contacts.item_count > 0:
            contacts.select(selected)
        self.update_diplomacy(contacts.selected)
        dialog = cast(AcceptDialog, self.get_node('Diplomacy'))
        if not dialog.visible:
            dialog.popup_centered()

    def close_diplomacy(self) -> None:
        if self._ai_trade_partner is not None:
            self._ai_trade_partner = None
            self.call_deferred('resume_ai_after_trade')

    def show_diplomacy_portrait(self, panel: str, target: int) -> None:
        frame = cast(Control, self.get_node(panel + '/LeaderFrame'))
        leader = cast(TextureRect, frame.get_node('Leader'))
        portrait = load_leader_portrait(target) if target >= 0 else None
        leader.visible = portrait is not None
        if portrait is not None:
            leader.texture = portrait
            leader.set_scale(Vector2.new3(1.7, 1.7))

    def update_diplomacy(self, _index: int) -> None:
        owner = self.diplomacy_owner()
        if owner is None:
            return
        game = self._controller.game
        target = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts')).get_selected_id()
        action = cast(Button, self.get_node('Diplomacy/Contents/Action'))
        status = cast(Label, self.get_node('Diplomacy/Contents/Status'))
        negotiate = cast(Button, self.get_node('Diplomacy/Contents/Negotiate'))
        dialog = cast(AcceptDialog, self.get_node('Diplomacy'))
        self.show_diplomacy_portrait('Diplomacy', target)
        dialog.title = f'Diplomacy with {game.scenario.civilizations[target].name}' if target >= 0 else 'Diplomacy'
        action.disabled = True
        negotiate.disabled = True
        negotiate.text = 'Negotiate'
        if target < 0:
            status.text = 'No known civilizations.'
            return
        at_war = game.diplomacy.at_war(owner, target)
        negotiate.text = 'Negotiate Peace' if at_war else 'Negotiate Trade'
        action.disabled = at_war or game.diplomacy.locked_peace(owner, target)
        refuses = not accepts_contact(game, target, owner)
        negotiate.disabled = False
        if refuses:
            negotiate.text = 'Request an Audience'
        status.text = ''
        if game.diplomacy.locked_war(owner, target):
            status.text = 'This scenario locks these civilizations at war.'
        elif game.diplomacy.locked_peace(owner, target):
            status.text = 'This scenario locks these civilizations at peace.'
        elif refuses:
            status.text = 'Their leader refuses to negotiate.'

    def request_diplomacy(self) -> None:
        if self.diplomacy_owner() is None:
            return
        contacts = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts'))
        self.update_diplomacy(contacts.selected)
        if cast(Button, self.get_node('Diplomacy/Contents/Action')).disabled:
            return
        game = self._controller.game
        target = contacts.get_selected_id()
        self._diplomacy_request = (game.turn, target)
        dialog = cast(ConfirmationDialog, self.get_node('Diplomacy/Confirm'))
        self.show_advisor_confirmation(dialog, f'Declare war on {game.scenario.civilizations[target].name}?',
                                       'Angry', 'Military')

    def cancel_diplomacy(self) -> None:
        self._diplomacy_request = None

    def confirm_diplomacy(self) -> None:
        request = self._diplomacy_request
        self.cancel_diplomacy()
        owner = self.diplomacy_owner()
        if request is None or owner is None:
            return
        turn, target = request
        game = self._controller.game
        if turn != game.turn or target not in game.players[owner].contacts:
            return
        try:
            declare_war(game, owner, target, rng=self._controller.rng)
            if self._ai_trade_partner is not None:
                cast(AcceptDialog, self.get_node('Diplomacy')).hide()
                self.close_diplomacy()
            else:
                self.open_diplomacy()
            self.refresh_units()
        except ValueError as error:
            cast(Label, self.get_node('Diplomacy/Contents/Status')).text = str(error)

    def open_negotiation(self) -> None:
        owner = self.diplomacy_owner()
        if owner is None:
            return
        contacts = cast(OptionButton, self.get_node('Diplomacy/Contents/Contacts'))
        game = self._controller.game
        target = contacts.get_selected_id()
        if target not in game.players[owner].contacts:
            return
        cast(AcceptDialog, self.get_node('Diplomacy')).hide()
        if not accepts_contact(game, target, owner):
            self.show_refused_audience(target)
            return
        self.show_trade(TradeDeal(owner, target, TradeOffer(), TradeOffer()))

    def show_trade(self, initial: TradeDeal, *, incoming: TradeDeal | None = None) -> None:
        game = self._controller.game
        owner, target = initial.proposer, initial.recipient
        at_war = game.diplomacy.at_war(owner, target)
        duration = game.scenario.rules.deal_duration
        locked_peace = game.diplomacy.locked_peace(owner, target)
        term = 'while allied' if locked_peace else f'{duration} turns'
        term_description = 'Continues while allied.' if locked_peace else f'Lasts {duration} turns.'
        network = TradeNetwork(game, owner=owner, trade_with=target) if not at_war and duration > 0 else None
        peace = cast(BaseButton, self.get_node('Trade/Contents/PeaceTreaty'))
        peace.visible = at_war
        peace.set_pressed_no_signal(initial.gives.peace)
        passage = cast(BaseButton, self.get_node('Trade/Contents/RightOfPassage'))
        passage.visible = not at_war
        passage.button_pressed = initial.right_of_passage
        passage.disabled = not can_offer_right_of_passage(game, owner, target)
        passage.tooltip_text = term_description
        embargo = cast(OptionButton, self.get_node('Trade/Contents/Embargo'))
        embargo.clear()
        embargo.add_item('No trade embargo', 0)
        eligible = embargo_targets(game, owner, target)
        selected_embargo = 0
        for civilization in sorted(eligible, key=lambda index: game.scenario.civilizations[index].name):
            embargo.add_item(f'Embargo {game.scenario.civilizations[civilization].name} · {term}',
                             civilization)
            if civilization == initial.embargo_target:
                selected_embargo = embargo.item_count - 1
        embargo.select(selected_embargo)
        embargo.visible = bool(eligible)
        for side, giver, recipient in (('Give', owner, target), ('Receive', target, owner)):
            path = f'Trade/Contents/Terms/{side}'
            gold = cast(SpinBox, self.get_node(f'{path}/Gold'))
            gold.max_value = max(0, game.players[giver].gold)
            recurring = cast(SpinBox, self.get_node(f'{path}/GoldPerTurn'))
            recurring.max_value = affordable_gold_per_turn(game, giver)
            recurring.editable = duration > 0
            recurring.tooltip_text = term_description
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
                    row = technologies.add_item(f'{resources[index].name} · {term}')
                    technologies.set_item_metadata(row, -index - 1)
        self.fill_negotiation(initial)
        self._negotiation = Negotiation(game.turn, self.read_proposal(initial), incoming)
        cast(Label, self.get_node('Trade/Contents/Status')).text = ''
        self.show_diplomacy_portrait('Trade', target)
        name = game.scenario.civilizations[target].name
        title = 'Peace Treaty' if at_war else 'Trade'
        self._trade.title = f'{name} proposes a trade' if incoming is not None else f'{title} with {name}'
        cancel = cast(Button, self.get_node('Trade/Contents/Cancel'))
        cancel.text = 'Reject Offer' if incoming is not None else 'Back to Diplomacy'
        self._trade.popup_centered()
        self.preview_trade()

    def fill_negotiation(self, deal: TradeDeal) -> None:
        for side, offer in (('Give', deal.gives), ('Receive', deal.receives)):
            path = f'Trade/Contents/Terms/{side}'
            cast(SpinBox, self.get_node(f'{path}/Gold')).set_value_no_signal(offer.gold)
            cast(SpinBox, self.get_node(f'{path}/GoldPerTurn')).set_value_no_signal(offer.gold_per_turn)
            selection = set(offer.technologies) | {-index - 1 for index in offer.resources}
            entries = cast(ItemList, self.get_node(f'{path}/Technologies'))
            entries.deselect_all()
            for row in range(entries.item_count):
                if int(entries.get_item_metadata(row)) in selection:
                    entries.select(row, False)

    def toggle_peace_treaty(self, included: bool) -> None:
        if self._negotiation is None:
            return
        if not included:
            offer = TradeOffer()
            self.fill_negotiation(replace(self._negotiation.initial, gives=offer, receives=offer))
        self.preview_trade()

    def negotiation_offer(self, side: str, peace: bool, *, commit: bool) -> TradeOffer:
        path = f'Trade/Contents/Terms/{side}'
        gold = cast(SpinBox, self.get_node(f'{path}/Gold'))
        recurring = cast(SpinBox, self.get_node(f'{path}/GoldPerTurn'))
        if commit:
            gold.apply()
            recurring.apply()
        technologies = cast(ItemList, self.get_node(f'{path}/Technologies'))
        selected = tuple(int(technologies.get_item_metadata(row)) for row in range(technologies.item_count)
                         if technologies.is_selected(row))
        return TradeOffer(int(gold.value), tuple(index for index in selected if index >= 0), peace,
                          tuple(-index - 1 for index in selected if index < 0), int(recurring.value))

    def read_proposal(self, base: TradeDeal, *, commit: bool = False) -> TradeDeal:
        peace = cast(BaseButton, self.get_node('Trade/Contents/PeaceTreaty')).button_pressed
        passage = cast(BaseButton, self.get_node('Trade/Contents/RightOfPassage'))
        embargo = cast(OptionButton, self.get_node('Trade/Contents/Embargo')).get_selected_id()
        return replace(base, gives=self.negotiation_offer('Give', peace, commit=commit),
                       receives=self.negotiation_offer('Receive', peace, commit=commit),
                       right_of_passage=passage.button_pressed, embargo_target=embargo if embargo > 0 else None)

    def check_negotiation(self, negotiation: Negotiation) -> None:
        if negotiation.turn != self._controller.game.turn:
            raise ValueError('The proposal has expired.')
        if negotiation.incoming is not None:
            pending = self._controller.ai.pending_trade
            if pending is None or pending.offer != negotiation.incoming:
                raise ValueError('The proposal has expired.')
        elif self.diplomacy_owner() != negotiation.initial.proposer:
            raise ValueError('Open negotiations during your turn.')

    def show_trade_terms(self, side: str, offer: TradeOffer) -> None:
        path = f'Trade/Contents/Terms/{side}'
        available = cast(ItemList, self.get_node(f'{path}/Technologies'))
        terms = cast(ItemList, self.get_node(f'{path}/SelectedTerms'))
        terms.clear()
        selected: list[tuple[int, str]] = []
        if offer.gold:
            selected.append((-1, f'{offer.gold} gold'))
        if offer.gold_per_turn:
            selected.append((-2, f'{offer.gold_per_turn} gold per turn'))
        selected.extend((row, available.get_item_text(row)) for row in range(available.item_count)
                        if available.is_selected(row))
        for source, label in selected:
            row = terms.add_item(label)
            terms.set_item_metadata(row, source)
            terms.set_item_tooltip(row, f'Remove {label}')

    def click_trade_term(self, index: int, _position: Vector2, button: int, side: str) -> None:
        if button == 1:
            self.remove_trade_term(index, side)

    def remove_trade_term(self, index: int, side: str) -> None:
        if self._negotiation is None or not self._trade.visible:
            return
        path = f'Trade/Contents/Terms/{side}'
        terms = cast(ItemList, self.get_node(f'{path}/SelectedTerms'))
        if not 0 <= index < terms.item_count:
            return
        source = int(terms.get_item_metadata(index))
        if source < 0:
            payment = 'Gold' if source == -1 else 'GoldPerTurn'
            cast(SpinBox, self.get_node(f'{path}/{payment}')).set_value_no_signal(0)
        else:
            cast(ItemList, self.get_node(f'{path}/Technologies')).deselect(source)
        self.preview_trade()

    def preview_trade(self) -> None:
        negotiation = self._negotiation
        if negotiation is None or not self._trade.visible:
            return
        deal = self.read_proposal(negotiation.initial)
        game = self._controller.game
        requires_peace = game.diplomacy.at_war(deal.proposer, deal.recipient) and not deal.gives.peace
        cast(Control, self.get_node('Trade/Contents/Terms')).visible = not requires_peace
        self.show_trade_terms('Give', deal.gives)
        self.show_trade_terms('Receive', deal.receives)
        cast(BaseButton, self.get_node('Trade/Contents/Suggest')).disabled = requires_peace
        submit = cast(Button, self.get_node('Trade/Contents/Submit'))
        submit.disabled = requires_peace
        label = cast(Label, self.get_node('Trade/Contents/Value'))
        cast(Label, self.get_node('Trade/Contents/Status')).text = ''
        if requires_peace:
            label.text = 'Add a Peace Treaty to negotiate terms.'
            return
        offered = deal.gives.value_for(game, deal.recipient)
        requested = deal.receives.value_for(game, deal.recipient)
        treaty = 'Both sides offer a peace treaty.\n' if deal.gives.peace else ''
        label.text = f'{treaty}Value to the other civilization\nYou offer {offered} gold · You request {requested} gold'
        if negotiation.incoming is None:
            submit.text = 'Propose Agreement'
        else:
            submit.text = 'Accept Offer' if deal == negotiation.initial else 'Make Counteroffer'

    def suggest_negotiation(self) -> None:
        negotiation = self._negotiation
        if negotiation is None:
            return
        status = cast(Label, self.get_node('Trade/Contents/Status'))
        try:
            self.check_negotiation(negotiation)
            deal = suggest_terms(self._controller.game, self.read_proposal(negotiation.initial, commit=True))
            self.fill_negotiation(deal)
            self.preview_trade()
            status.text = 'They would accept the terms shown.'
        except ValueError as error:
            status.text = str(error)

    def submit_negotiation(self) -> None:
        negotiation = self._negotiation
        if negotiation is None:
            return
        game = self._controller.game
        status = cast(Label, self.get_node('Trade/Contents/Status'))
        try:
            self.check_negotiation(negotiation)
            deal = self.read_proposal(negotiation.initial, commit=True)
            if negotiation.incoming is not None:
                counteroffer = deal if deal != negotiation.initial else None
                self._controller.agree_to_trade(counteroffer=counteroffer)
            else:
                offered, requested = proposal_values(game, deal)
                if offered < requested:
                    raise ValueError(f'They value your offer at {offered} gold and want {requested} gold in return.')
                execute_deal(game, deal)
        except ValueError as error:
            status.text = str(error)
            return
        self._negotiation = None
        self._trade.hide()
        if negotiation.incoming is not None:
            self._ai_trade_partner = deal.recipient
        self.show_diplomacy(deal.recipient)
        cast(Label, self.get_node('Diplomacy/Contents/Status')).text = 'Agreement accepted.'
        self.refresh_city_displays()
        if negotiation.incoming is not None:
            self.refresh_turn_status()
        self.refresh_units()

    def cancel_negotiation(self) -> None:
        negotiation = self._negotiation
        if negotiation is None:
            return
        self._negotiation = None
        self._trade.hide()
        if negotiation.incoming is not None:
            self.call_deferred('resume_ai_after_trade')
        else:
            self.show_diplomacy(negotiation.initial.recipient)

    def resume_ai_after_trade(self) -> None:
        try:
            self.handle_event(self._controller.respond_to_trade(accept=False))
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
        self.get_node('/root/GlobalAudioManager').call('play_sound', 'UI', 'popups.advisor')

    def pan_left(self) -> None:
        self._map.call('pan', -160.0, 0.0)

    def pan_right(self) -> None:
        self._map.call('pan', 160.0, 0.0)

    def pan_up(self) -> None:
        self._map.call('pan', 0.0, -100.0)

    def pan_down(self) -> None:
        self._map.call('pan', 0.0, 100.0)

    def open_game_menu(self) -> None:
        if self.game_dialog_visible():
            return
        self.cancel_map_drag()
        if self._bombard_mode:
            self.refresh_units()
        menu = cast(AcceptDialog, self.get_node('GameMenu'))
        cast(Button, self.get_node('GameMenu/Contents/Save')).disabled = not self.awaiting_human()
        cast(Button, self.get_node('GameMenu/Contents/TurnReport')).disabled = not self._turn_report
        observer = cast(Button, self.get_node('GameMenu/Contents/Observer'))
        observing = services().observer_mode
        observer.text = 'Resume Playing' if observing else 'Observer Mode…'
        observer.disabled = not (observing or self.awaiting_human())
        menu.popup_centered()

    def toggle_observer(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        if self.game_dialog_visible():
            return
        if services().observer_mode:
            self.set_observer(False)
            messages = self.prepare_units_for_turn() if self.awaiting_human() else []
            if self._units.active and self._units.current() is None:
                self.select_next_unit(wait=False)
            self.refresh_units(' · '.join(messages))
            self.prepare_turn_start_dialog()
            self.show_pending_dialogs()
        elif self.awaiting_human():
            dialog = cast(ConfirmationDialog, self.get_node('Observer'))
            turns = cast(SpinBox, dialog.get_node('Contents/Turns'))
            turns.value = 100
            dialog.popup_centered()
            self.get_node('/root/GlobalAudioManager').call('play_sound', 'UI', 'popups.advisor')

    def confirm_observer(self) -> None:
        if not self.awaiting_human():
            return
        turns = cast(SpinBox, self.get_node('Observer/Contents/Turns'))
        turns.apply()
        self._turn_start_dialog = None
        self._units.clear_selection()
        self.set_observer(True)
        self._observer_turns = int(turns.value)
        self.refresh_units()

    def set_observer(self, enabled: bool) -> None:
        self._observer_turns = 0
        services().set_observer_mode(enabled)
        self._end.text = 'Next Turn' if enabled else 'End Turn'
        cast(BaseButton, self.get_node('HUD/Bar/Diplomacy')).disabled = enabled
        self.refresh_city_displays()
        self.get_node('HUD/MiniMap').call('refresh')

    def open_load(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        dialog = cast(FileDialog, self.get_node('LoadDialog'))
        dialog.call('prefill_latest')
        dialog.popup_centered()

    def show_load_error(self, message: str) -> None:
        self.save_notice(message)

    def open_preferences(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        panel = cast(Control, self.get_node('HUD').call(
            'get_or_create_panel', 'Preferences', 'res://UIElements/preferences.tscn'))
        panel.show()

    def open_retire(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        game = self._controller.game
        civ = game.scenario.civilizations[game.human_player].name
        dialog = cast(ConfirmationDialog, self.get_node('Retire'))
        dialog.dialog_text = (f'Retire as leader of {civ} and return to the main menu? '
                              'All progress since your last save will be lost.')
        dialog.popup_centered()

    def open_quit(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        cast(ConfirmationDialog, self.get_node('QuitGame')).popup_centered()

    def quit_game(self) -> None:
        self.get_node('/root/GlobalAudioManager').call('request_quit')

    def back_to_menu(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        self.get_node('/root/GlobalSingleton').call('ResetLoadGameFields')
        self.get_tree().call_deferred('change_scene_to_file', 'res://UIElements/MainMenu/main_menu.tscn')

    def open_save(self) -> None:
        cast(AcceptDialog, self.get_node('GameMenu')).hide()
        if not self.awaiting_human() or self.playing_unit_animation():
            return
        try:
            folder = services().settings.save_dialog_folder
            folder.mkdir(parents=True, exist_ok=True)
            dialog = cast(FileDialog, self.get_node('SaveDialog'))
            dialog.current_dir = str(folder)
            dialog.current_file = suggested_filename(self._controller.game)
            dialog.popup_centered()
        except OSError as error:
            self.save_notice(f'Could not open the save folder: {error}')

    def save_game(self, path: str) -> None:
        if not self.awaiting_human() or self.playing_unit_animation():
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
