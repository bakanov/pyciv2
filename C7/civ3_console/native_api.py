"""Owned-session API for the native Godot host, without redundant deep copies."""
import json
from dataclasses import replace
from pathlib import Path
from random import Random

from civ3_ai.barbarian_ai import should_wake
from civ3_ai.civilization_ai import AITradePause
from civ3_ai.production_ai import choose_production, score_unit, worker_production_types
from civ3_ai.settler_locations import count_open_sites, settlement_scores
from openciv3.advisor_reports import (
    culture_report, demographics_report, foreign_deals_report, foreign_report, military_report, resource_report,
    world_report,
)
from openciv3.air_missions import can_rebase, rebase_options
from openciv3.atlas import crop_region
from openciv3.binary import Record
from openciv3.barbarian_spawning import select_spawn_tile, spawn_barbarians
from openciv3.border_render import border_draws, player_colors
from openciv3.borders import expansion_level
from openciv3.bombardment import BombardResult, bombard_target, can_bombard
from openciv3.building_effects import building_culture_rate, effective_buildings
from openciv3.building_rules import BuildingEffect
from openciv3.citizen_orders import assign_city_tile_state, workable_tiles
from openciv3.city_economy import city_commerce, city_food, city_maintenance, city_production, worked_tile_yields
from openciv3.cities import VILLAGE_POPULATION_LIMIT
from openciv3.city_founding import can_found_city
from openciv3.city_growth import forecast_growth
from openciv3.city_production import turns_until_building_unit
from openciv3.city_labels import city_labels
from openciv3.city_render import city_draws
from openciv3.city_governor import first_ungovernable_city
from openciv3.combat_strength import CombatRole, combat_strength
from openciv3.codex import Codex
from openciv3.corruption import corruption_levels
from openciv3.deal_lifecycle import expire_deals_state, register_deal_state
from openciv3.diplomacy import establish_alliance_contacts
from openciv3.diplomacy_actions import accepts_contact, establish_contact_state
from openciv3.fog_render import fog_draws
from openciv3.domestic_report import domestic_report
from openciv3.game_state import GameState, infer_city_foundings
from openciv3.government_rules import GovernmentRelation
from openciv3.government_transition import available_governments, select_government_state, start_revolution_state
from openciv3.human_cities import CityRequest
from openciv3.human_research import ResearchRequest
from openciv3.human_units import ContinuedOrder, WarBombardRequest, WarMoveRequest
from openciv3.human_economy import SpendingRequest
from openciv3.hydrology import Hydrology, is_water, river_edges
from openciv3.improvement_render import COBBLESTONE_TEXTURE, improvement_draws
from openciv3.json_io import Json, read_object
from openciv3.json_rules import decode_standalone_scenario
from openciv3.map_view import MapCamera, terrain_draws, tile_info_coverage
from openciv3.new_game import PlayerSelection, classic_pacing_rules, generate_new_game
from openciv3.palace import PalaceBuilding, PalaceCulture, available_palace_buildings, parse_palace
from openciv3.pathfinding import describe_route
from openciv3.pedia import PediaIcons, default_race
from openciv3.player_economy import player_commerce
from openciv3.production_eligibility import can_build, can_train
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.resource_render import resource_draws
from openciv3.research import estimate_research_turns
from openciv3.river_render import river_draws
from openciv3.rules import ResourceKind, TechnologyEffect
from openciv3.scenario import Scenario
from openciv3.scenario_model import (
    REVERSE_CAPTURE_THE_FLAG, TRAITS, VICTORY_POINT_SCORING, PlayerSlot, ScenarioDefinition,
)
from openciv3.science_report import science_report
from openciv3.standalone import replacement_art, standalone_ruleset
from openciv3.terrain_features import feature_draws
from openciv3.text_encoding import decode_civ3_text
from openciv3.trade_network import TradeNetwork
from openciv3.treasure import is_treasure
from openciv3.trading import (
    TradeDeal, TradeOffer, affordable_gold_per_turn, can_offer_right_of_passage, embargo_targets,
    exchange_values, execute_deal_state, proposal_values, suggest_terms, tradable_technologies,
)
from openciv3.tile_info import tile_information
from openciv3.turn_controller import TurnController
from openciv3.unit_animation import CombatReplay, facing, worker_animation
from openciv3.unit_entry import has_hidden_nationality, movement_denial_message
from openciv3.unit_indicators import describe_stack_unit, indicators, selected_unit_status
from openciv3.unit_missions import plan_settler, reserved_settlements
from openciv3.unit_movement import MoveResult, MoveStatus
from openciv3.unit_render import displayed_unit_owner, original_prototype_art, original_unit_art, unit_draws, unit_icon_index
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitStrategy
from openciv3.units import Unit
from openciv3.unit_turns import max_hit_points
from openciv3.visibility import revealed_knowledge, unit_sight, update_visibility
from openciv3.victory import VictoryResult, can_launch_spaceship, victory_alliance, victory_name
from openciv3.victory_report import spaceship_progress, victory_report
from openciv3.worker_automation import can_automate_worker
from openciv3.worker_jobs import JobCompletion
from openciv3.worker_rules import WORKER_BUTTONS, WORKER_ORDERS, order_key, worker_job_cost, worker_speed
from openciv3.world import (
    Overlay,
    OwnerKind,
    PlacedCity,
    PlacedUnit,
    StartingLocation,
    Tile,
    WorldMap,
)
from openciv3.world_biomes import Temperature
from openciv3.world_elevation import WorldAge
from openciv3.world_generation import WorldSettings
from openciv3.world_shape import Landform
from openciv3.world_size import WorldSize
from openciv3.world_vegetation import Climate
from openciv3.rules import Yield
from openciv3.yields import tile_yield
from strategy.grid_geometry import distance

from .session import ConsoleSession
from .harbor_advice import advice_summary
from .turn_notices import TurnNotice, movement_notices, report_line, worker_notices


def world_sizes(definition: ScenarioDefinition) -> list[WorldSize]:
    return [WorldSize.from_record(Record(row, "WSIZ", definition.scenario.encoding))
            for row in definition.scenario.sections.get("WSIZ", [])]


def scenario_choices(definition: ScenarioDefinition, pedia: PediaIcons) -> str:
    profiles: list[dict[str, Json]] = []
    for civilization in definition.playable:
        portrait = pedia.leader_portrait(civilization.civilopedia_entry) or ""
        profiles.append({
            "leader": civilization.leader, "noun": civilization.noun,
            "traits": list(civilization.traits), "portrait": portrait,
        })
    return json.dumps({
        "civilizations": [civilization.name for civilization in definition.playable],
        "difficulties": [difficulty.name for difficulty in definition.difficulties],
        "profiles": profiles,
    })


def new_world_options(definition: ScenarioDefinition) -> str:
    return json.dumps((
        [item.name for item in definition.playable],
        [item.name for item in definition.difficulties],
        [(size.name, size.width, size.height, size.civilization_count) for size in world_sizes(definition)],
        definition.options.victory_flags,
    ))


def create_world_game(definition: ScenarioDefinition, civilization: str, difficulty: str,
                      size_id: int, seed: int, landform: int, ocean: int, age: int,
                      climate: int, temperature: int, barbarians: int,
                      opponents: list[str], domination: bool, conquest: bool,
                      classic_pacing: bool = False) -> GameState:
    sizes = world_sizes(definition)
    if not 0 <= size_id < len(sizes) or not 0 <= seed <= 2147483647:
        raise ValueError("Select a world size and enter a seed from 0 to 2147483647")
    if not (0 <= landform <= 2 and 0 <= climate <= 2 and 0 <= temperature <= 2 and 3 <= age <= 5):
        raise ValueError("Invalid world characteristics")
    if classic_pacing:
        definition = classic_pacing_rules(definition)
    settings = WorldSettings(
        sizes[size_id], seed, (Landform.ARCHIPELAGO, Landform.CONTINENTS, Landform.PANGAEA)[landform], ocean,
        WorldAge(age), (Climate.ARID, Climate.NORMAL, Climate.WET)[climate],
        (Temperature.COOL, Temperature.TEMPERATE, Temperature.WARM)[temperature], barbarians,
    )
    flags = definition.options.victory_flags
    flags = flags | 1 if domination else flags & ~1
    flags = flags | 8 if conquest else flags & ~8
    selection = PlayerSelection(civilization, difficulty, tuple(opponents), flags)
    return generate_new_game(definition, settings, selection)


def session_from_world(game: GameState) -> ConsoleSession:
    if not game.city_foundings and game.cities:
        game = replace(game, city_foundings=infer_city_foundings(game))
    controller = TurnController(game, Random(game.seed))
    if game.diplomacy.membership:
        diplomacy, players = establish_alliance_contacts(game.diplomacy, game.players)
        controller.game = replace(game, diplomacy=diplomacy, players=players)
    return ConsoleSession(controller)


def create_session(civilization: str = "", difficulty: str = "") -> ConsoleSession:
    rules_path = Path("GameModes/civ3/ruleset.json")
    definition, sizes = decode_standalone_scenario(standalone_ruleset(read_object(rules_path)), rules_path)
    definition.world_size = sizes[0]
    definition.selected_civilization = definition.playable[0].name
    if civilization:
        if civilization not in {item.name for item in definition.playable}:
            raise ValueError("Civilization is not playable in this scenario")
        definition.selected_civilization = civilization
    definition.selected_difficulty = definition.difficulties[0].name
    if difficulty:
        if difficulty not in {item.name for item in definition.difficulties}:
            raise ValueError("Difficulty is not available in this scenario")
        definition.selected_difficulty = difficulty
    game = GameState.from_scenario(definition)
    return ConsoleSession(TurnController(game, Random(game.seed)))


def read_campaign_scenario(
    path: Path, default_path: Path, seed: int, encoding: str | None,
) -> ScenarioDefinition:
    data = path.read_bytes()
    default_data = None if path.resolve() == default_path.resolve() else default_path.read_bytes()
    return decode_campaign_scenario(path, data, default_data, seed, encoding)


def decode_campaign_scenario(
    path: Path, data: bytes, default_data: bytes | None, seed: int, encoding: str | None,
) -> ScenarioDefinition:
    scenario = Scenario.from_bytes(data, encoding)
    defaults = scenario if default_data is None else Scenario.from_bytes(default_data, encoding)
    return ScenarioDefinition.from_scenarios(path, scenario, defaults, seed=seed)


def decode_saved_biq_rules(path: Path, scenario: Scenario, defaults: Scenario, seed: int) -> ScenarioDefinition:
    return ScenarioDefinition.from_scenarios(path, scenario, defaults, seed=seed, include_map=False)


def read_scenario_pedia(paths: list[Path], encoding: str | None) -> PediaIcons:
    return PediaIcons.load_layers(paths, encoding)


def decode_unit_ini(data: bytes, encoding: str | None) -> str:
    return decode_civ3_text(data, encoding)


def civilopedia_article(paths: list[Path], key: str) -> str:
    for path in paths:
        entry = Codex.parse(decode_civ3_text(path.read_bytes())).entries.get(key)
        if entry is not None:
            return json.dumps({"title": entry.display_name, "article": entry.article})
    return "{}"


def create_scenario_session(definition: ScenarioDefinition, civilization: str, difficulty: str) -> ConsoleSession:
    definition = definition.select_state(civilization, difficulty)
    game = GameState.from_scenario(definition)
    return ConsoleSession(TurnController(game, Random(game.seed)))


def create_biq_session(civilization: str, difficulty: str, width: int, height: int,
                       wrap_x: bool, wrap_y: bool, polar_ice: bool, seed: int,
                       map_civilization_count: int, civilization_distance: int, world_resources: list[int],
                       tile_data: list[int], start_data: list[int], city_data: list[int],
                       unit_data: list[int], civilization_names: list[str], civilization_data: list[int],
                       civilization_city_data: list[str], difficulty_names: list[str], difficulty_data: list[int],
                       government_names: list[str],
                       government_data: list[int], government_relation_data: list[int],
                       government_title_data: list[str], experience_names: list[str], experience_data: list[int],
                       citizen_names: list[str], citizen_data: list[int], prototype_names: list[str],
                       prototype_data: list[int], prototype_advanced: list[float], building_names: list[str],
                       building_data: list[int],
                       terrain_names: list[str], terrain_data: list[int], resource_names: list[str],
                       resource_data: list[int], global_data: list[int], technology_names: list[str],
                       technology_data: list[int],
                       slot_data: list[int], option_data: list[int]) -> ConsoleSession:
    """Initialize normal gameplay from tile fields decoded by the native BIQ reader."""
    session = create_session(civilization, difficulty)
    if width <= 0 or width % 2 or height <= 0 or len(tile_data) != width // 2 * height * 16:
        raise ValueError("Invalid BIQ map data")
    if len(start_data) % 4:
        raise ValueError("Invalid BIQ starting-location data")
    terrains = {item.name: index for index, item in enumerate(session.game.scenario.rules.terrains)}
    resources = {item.name: index for index, item in enumerate(session.game.scenario.rules.resources)}

    def resource_index(resource: int) -> int:
        if resource < 0:
            return resource
        if resource_names:
            if not 0 <= resource < len(resource_names) or resource_names[resource] not in resources:
                raise ValueError(f"BIQ resource is absent from the standalone catalog: {resource}")
            return resources[resource_names[resource]]
        return resource

    def terrain_index(terrain: int) -> int:
        if terrain_names:
            if not 0 <= terrain < len(terrain_names) or terrain_names[terrain] not in terrains:
                raise ValueError(f"BIQ terrain is absent from the standalone catalog: {terrain}")
            return terrains[terrain_names[terrain]]
        return terrain

    tiles: list[Tile] = []
    for index in range(width // 2 * height):
        offset = index * 16
        values = tile_data[offset:offset + 16]
        y, column = divmod(index, width // 2)
        tiles.append(Tile(column * 2 + y % 2, y, resource_index(values[0]), values[1], values[2], terrain_index(values[3]),
                          terrain_index(values[4]), values[5], values[6], Overlay(values[7]), values[8], values[9], values[10],
                          values[11], values[12], bool(values[13]), values[14], values[15]))
    starts = [StartingLocation(OwnerKind(start_data[offset]), start_data[offset + 1],
                               start_data[offset + 2], start_data[offset + 3])
              for offset in range(0, len(start_data), 4)]
    civilizations = {item.name: item.index for item in session.game.scenario.civilizations}
    difficulties = {item.name: index for index, item in enumerate(session.game.scenario.difficulties)}
    governments = {item.name: index for index, item in enumerate(session.game.scenario.rules.governments)}
    experience_levels = {item.name: index for index, item in enumerate(session.game.scenario.rules.experience_levels)}
    prototypes = {item.name: index for index, item in enumerate(session.game.scenario.rules.units)}
    buildings = {item.name: index for index, item in enumerate(session.game.scenario.rules.buildings)}
    technologies = {item.name: index for index, item in enumerate(session.game.scenario.rules.technologies)}

    def civilization_owner(kind: int, owner: int) -> int:
        if kind == OwnerKind.CIVILIZATION and civilization_names:
            if not 0 <= owner < len(civilization_names) or civilization_names[owner] not in civilizations:
                raise ValueError(f"BIQ civilization is absent from the standalone catalog: {owner}")
            return civilizations[civilization_names[owner]]
        return owner

    def difficulty_index(difficulty: int) -> int:
        if difficulty_names:
            if not 0 <= difficulty < len(difficulty_names) or difficulty_names[difficulty] not in difficulties:
                raise ValueError(f"BIQ difficulty is absent from the standalone catalog: {difficulty}")
            return difficulties[difficulty_names[difficulty]]
        return difficulty

    def government_index(government: int) -> int:
        if government_names:
            if not 0 <= government < len(government_names) or government_names[government] not in governments:
                raise ValueError(f"BIQ government is absent from the standalone catalog: {government}")
            return governments[government_names[government]]
        return government

    def experience_index(experience: int) -> int:
        if experience_names:
            if not 0 <= experience < len(experience_names) or experience_names[experience] not in experience_levels:
                raise ValueError(f"BIQ experience level is absent from the standalone catalog: {experience}")
            return experience_levels[experience_names[experience]]
        return experience

    def prototype_index(prototype: int) -> int:
        if prototype_names:
            if not 0 <= prototype < len(prototype_names) or prototype_names[prototype] not in prototypes:
                raise ValueError(f"BIQ unit prototype is absent from the standalone catalog: {prototype}")
            return prototypes[prototype_names[prototype]]
        return prototype

    def building_index(building: int) -> int:
        if building_names:
            if not 0 <= building < len(building_names) or building_names[building] not in buildings:
                raise ValueError(f"BIQ building is absent from the standalone catalog: {building}")
            return buildings[building_names[building]]
        return building

    def technology_index(technology: int) -> int:
        if technology_names:
            if not 0 <= technology < len(technology_names) or technology_names[technology] not in technologies:
                raise ValueError(f"BIQ technology is absent from the standalone catalog: {technology}")
            return technologies[technology_names[technology]]
        return technology

    updated_difficulties = session.game.scenario.difficulties
    if difficulty_data:
        if len(difficulty_data) != len(difficulty_names) * 14:
            raise ValueError("Invalid BIQ difficulty rules")
        difficulties_with_rules = []
        for level in session.game.scenario.difficulties:
            if level.name not in difficulty_names:
                difficulties_with_rules.append(level)
                continue
            offset = difficulty_names.index(level.name) * 14
            values = difficulty_data[offset:offset + 14]
            difficulties_with_rules.append(replace(level, content_citizens=values[0], max_ai_anarchy_turns=values[1],
                ai_defensive_units=values[2], ai_offensive_units=values[3], extra_start_unit_1=values[4],
                extra_start_unit_2=values[5], additional_free_support=values[6], support_per_settlement=values[7],
                barbarian_attack_bonus=values[8], ai_cost_factor=values[9], optimal_cities_percent=values[10],
                ai_trade_rate=values[11], corruption_percent=values[12], military_law=values[13]))
        updated_difficulties = tuple(difficulties_with_rules)

    imported_relations: list[tuple[GovernmentRelation, ...]] = []
    relation_offset = 0
    for _ in government_names:
        if relation_offset >= len(government_relation_data):
            raise ValueError("Invalid BIQ government relations")
        count = government_relation_data[relation_offset]
        end = relation_offset + 1 + count * 3
        if count < 0 or end > len(government_relation_data):
            raise ValueError("Invalid BIQ government relation count")
        imported_relations.append(tuple(GovernmentRelation(bool(government_relation_data[index]),
            government_relation_data[index + 1], government_relation_data[index + 2])
            for index in range(relation_offset + 1, end, 3)))
        relation_offset = end
    if government_title_data and len(government_title_data) != len(government_names) * 8:
        raise ValueError("Invalid BIQ government ruler titles")

    advanced_units: list[tuple[float, ...]] = []
    advanced_offset = 0
    for _ in prototype_names:
        if advanced_offset + 6 > len(prototype_advanced):
            raise ValueError("Invalid advanced BIQ unit rules")
        count = int(prototype_advanced[advanced_offset + 5])
        end = advanced_offset + 6 + count
        if count < 0 or end > len(prototype_advanced):
            raise ValueError("Invalid BIQ stealth-target count")
        advanced_units.append(tuple(prototype_advanced[advanced_offset:end]))
        advanced_offset = end

    rules = session.game.scenario.rules
    if experience_data:
        if len(experience_data) != len(experience_names) * 2:
            raise ValueError("Invalid BIQ experience rules")
        updated_experience = []
        for experience in rules.experience_levels:
            if experience.name not in experience_names:
                updated_experience.append(experience)
                continue
            offset = experience_names.index(experience.name) * 2
            updated_experience.append(replace(experience, base_hit_points=experience_data[offset],
                                              retreat_bonus=float(experience_data[offset + 1])))
        rules = replace(rules, experience_levels=tuple(updated_experience))
    if citizen_data:
        if len(citizen_data) != len(citizen_names) * 7:
            raise ValueError("Invalid BIQ citizen rules")
        updated_citizens = []
        for citizen in rules.citizens:
            if citizen.singular_name not in citizen_names:
                updated_citizens.append(citizen)
                continue
            offset = citizen_names.index(citizen.singular_name) * 7
            values = citizen_data[offset:offset + 7]
            prerequisite = technology_index(values[1]) if values[1] >= 0 else -1
            updated_citizens.append(replace(citizen, default_citizen=bool(values[0]), prerequisite=prerequisite,
                luxuries=values[2], research=values[3], taxes=values[4], corruption=values[5], construction=values[6]))
        rules = replace(rules, citizens=tuple(updated_citizens))
    if government_data:
        if len(government_data) != len(government_names) * 28:
            raise ValueError("Invalid BIQ government rules")
        updated_governments = []
        for government in rules.governments:
            if government.name not in government_names:
                updated_governments.append(government)
                continue
            offset = government_names.index(government.name) * 28
            values = government_data[offset:offset + 28]
            prerequisite = technology_index(values[15]) if values[15] >= 0 else -1
            catalog_index = government_names.index(government.name)
            title_offset = catalog_index * 8
            ruler_titles = tuple((government_title_data[title_offset + index * 2],
                                  government_title_data[title_offset + index * 2 + 1]) for index in range(4))
            updated_governments.append(replace(government, default_type=bool(values[0]),
                transition_type=bool(values[1]), requires_maintenance=bool(values[2]), toggle_1=values[3],
                tile_penalty=bool(values[4]), trade_bonus=bool(values[5]), corruption=values[6], immune_to=values[7],
                diplomats_are=values[8], spies_are=values[9], hurrying=values[10], assimilation_chance=values[11],
                draft_limit=values[12], military_police_limit=values[13], ruler_title_pairs_used=values[14],
                prerequisite=prerequisite, science_rate_cap=values[16], worker_rate=values[17], toggle_2=values[18],
                toggle_3=values[19], free_units=values[20], free_units_per_town=values[21],
                free_units_per_city=values[22], free_units_per_metropolis=values[23], unit_cost=values[24],
                war_weariness=values[25], xenophobic=bool(values[26]), force_resettle=bool(values[27]),
                ruler_titles=ruler_titles, relations=imported_relations[catalog_index]))
        rules = replace(rules, governments=tuple(updated_governments))
    if prototype_data:
        if len(prototype_data) != len(prototype_names) * 22:
            raise ValueError("Invalid BIQ unit rules")
        updated_units = []
        for unit in rules.units:
            if unit.name not in prototype_names:
                updated_units.append(unit)
                continue
            offset = prototype_names.index(unit.name) * 22
            values = prototype_data[offset:offset + 22]
            prerequisite = technology_index(values[4]) if values[4] >= 0 else -1
            upgrade_to = prototype_index(values[5]) if values[5] >= 0 else -1
            required_resources = tuple(resource_index(value) for value in values[12:15] if value >= 0)
            advanced = advanced_units[prototype_names.index(unit.name)]
            enslave_result = prototype_index(int(advanced[1])) if advanced[1] >= 0 else -1
            stealth_targets = tuple(prototype_index(int(value)) for value in advanced[6:])
            updated_units.append(replace(unit, shield_cost=values[0], defense=values[1], attack=values[2],
                                         movement=values[3], prerequisite=prerequisite, upgrade_to=upgrade_to,
                                         hp_bonus=values[6], bombard_strength=values[7], bombard_range=values[8],
                                         abilities=UnitAbility(values[9]), strategies=UnitStrategy(values[10]),
                                         domain=UnitDomain(values[11]), required_resources=required_resources,
                                         zone_of_control=bool(values[15]), capacity=values[16], population_cost=values[17],
                                         operational_range=values[18], rate_of_fire=values[19], other_strategy=values[20],
                                         orders=UnitOrder(values[21]), require_support=bool(advanced[0]),
                                         enslave_result=enslave_result, create_craters=bool(advanced[2]),
                                         worker_strength=advanced[3], air_defense=int(advanced[4]),
                                         stealth_targets=stealth_targets))
        rules = replace(rules, units=tuple(updated_units))
    if building_data:
        if len(building_data) != len(building_names) * 31:
            raise ValueError("Invalid BIQ building rules")
        updated_buildings = []
        for building in rules.buildings:
            if building.name not in building_names:
                updated_buildings.append(building)
                continue
            offset = building_names.index(building.name) * 31
            values = building_data[offset:offset + 31]
            required_building = building_index(values[0]) if values[0] >= 0 else -1
            required_advance = technology_index(values[8]) if values[8] >= 0 else -1
            obsolete = technology_index(values[9]) if values[9] >= 0 else -1
            required_government = government_index(values[10]) if values[10] >= 0 else -1
            required_resource1 = resource_index(values[11]) if values[11] >= 0 else -1
            required_resource2 = resource_index(values[12]) if values[12] >= 0 else -1
            unit_produced = prototype_index(values[29]) if values[29] >= 0 else -1
            updated_buildings.append(replace(building, required_building=required_building, cost=values[1],
                                             culture=values[2], bombard_defense=values[3],
                                             naval_bombard_defense=values[4], defense_bonus=values[5],
                                             naval_defense_bonus=values[6], maintenance_cost=values[7],
                                             required_advance=required_advance, rendered_obsolete_by=obsolete,
                                             required_government=required_government, required_resource1=required_resource1,
                                             required_resource2=required_resource2, effects=BuildingEffect(values[13]),
                                             doubles_happiness=values[14], gain_in_every_city=values[15],
                                             gain_in_every_city_on_continent=values[16], content_faces_all_cities=values[17],
                                             content_faces=values[18], unhappy_faces_all_cities=values[19],
                                             unhappy_faces=values[20], number_of_required_buildings=values[21],
                                             air_power=values[22], naval_power=values[23], pollution=values[24],
                                             production=values[25], spaceship_part=values[26],
                                             number_of_armies_required=values[27], flavors=values[28],
                                             unit_produced=unit_produced, unit_frequency=values[30]))
        rules = replace(rules, buildings=tuple(updated_buildings))
    if terrain_data:
        if len(terrain_data) != len(terrain_names) * 27:
            raise ValueError("Invalid BIQ terrain rules")
        updated_terrains = []
        for terrain in rules.terrains:
            if terrain.name not in terrain_names:
                updated_terrains.append(terrain)
                continue
            offset = terrain_names.index(terrain.name) * 27
            values = terrain_data[offset:offset + 27]
            updated_terrains.append(replace(terrain, irrigation_bonus=values[0], mining_bonus=values[1],
                road_bonus=values[2], defense_bonus=values[3], movement_cost=values[4],
                yields=Yield(values[5], values[6], values[7]), allow_cities=bool(values[8]),
                allow_colonies=bool(values[9]), impassable=bool(values[10]), impassable_by_wheeled=bool(values[11]),
                allow_airfields=bool(values[12]), allow_forts=bool(values[13]), allow_outposts=bool(values[14]),
                allow_radar_towers=bool(values[15]), landmark_enabled=bool(values[16]),
                landmark_yields=Yield(values[17], values[18], values[19]), landmark_irrigation_bonus=values[20],
                landmark_mining_bonus=values[21], landmark_road_bonus=values[22], landmark_movement_cost=values[23],
                landmark_defense_bonus=values[24], flags=values[25], disease_strength=values[26]))
        rules = replace(rules, terrains=tuple(updated_terrains))
    if resource_data:
        if len(resource_data) != len(resource_names) * 5:
            raise ValueError("Invalid BIQ resource rules")
        updated_resources = []
        for resource in rules.resources:
            if resource.name not in resource_names:
                updated_resources.append(resource)
                continue
            offset = resource_names.index(resource.name) * 5
            values = resource_data[offset:offset + 5]
            prerequisite = technology_index(values[1]) if values[1] >= 0 else -1
            updated_resources.append(replace(resource, kind=ResourceKind(values[0]), prerequisite=prerequisite,
                                             bonus=Yield(values[2], values[3], values[4])))
        rules = replace(rules, resources=tuple(updated_resources))
    if global_data:
        if len(global_data) != 44 or len(rules.global_rules) != 1:
            raise ValueError("Invalid BIQ global rules")
        values = global_data
        unit_values = [prototype_index(values[index]) if values[index] >= 0 else -1
                       for index in [0, 1, 2, 13, 14, 24, 25, 27, 28, 42]]
        default_difficulty = difficulty_index(values[12]) if values[12] >= 0 else -1
        money_resource = resource_index(values[17]) if values[17] >= 0 else -1
        road_rate = values[26]
        rules = replace(rules, global_rules=(replace(rules.global_rules[0],
            advanced_barbarian_unit_type=unit_values[0], basic_barbarian_unit_type=unit_values[1],
            barbarian_sea_unit_type=unit_values[2], cities_needed_to_support_an_army=values[3],
            chance_of_rioting=values[4], turn_penalty_for_each_drafted_citizen=values[5],
            shields_cost_per_gold=values[6], fortress_defensive_bonus=values[7],
            citizens_affected_by_each_happy_face=values[8], forest_value_in_shields=values[9],
            shield_value_in_gold=values[10], citizen_value_in_shields=values[11],
            default_difficulty_level=default_difficulty, battle_created_unit=unit_values[3],
            build_army_unit=unit_values[4], building_defensive_bonus=values[15], citizen_defensive_bonus=values[16],
            default_money_resource=money_resource, chance_to_intercept_enemy_air_missions=values[18],
            chance_to_intercept_enemy_stealth_missions=values[19], starting_treasury=values[20],
            food_consumption_per_citizen=values[21], river_defensive_bonus=values[22],
            turn_penalty_for_each_hurry_sacrifice=values[23], scout=unit_values[5], slave=unit_values[6],
            movement_along_roads=road_rate, road_movement_cost=1 / (road_rate if road_rate > 0 else 3),
            start_unit_type1=unit_values[7], start_unit_type2=unit_values[8],
            minimum_population_for_we_love_the_king=values[29], town_defense_bonus=values[30],
            city_defense_bonus=values[31], metropolis_defense_bonus=values[32], maximum_level1_city_size=values[33],
            maximum_level2_city_size=values[34], fortifications_defensive_bonus=values[35],
            border_expansion_multiplier=values[36], border_factor=values[37], future_tech_cost=values[38],
            golden_age_duration=values[39], maximum_research_time=values[40], minimum_research_time=values[41],
            flag_unit_type=unit_values[9], upgrade_cost=values[43]),))
    if technology_data:
        if len(technology_data) != len(technology_names) * 11:
            raise ValueError("Invalid BIQ technology rules")
        updated_technologies = []
        for technology in rules.technologies:
            if technology.name not in technology_names:
                updated_technologies.append(technology)
                continue
            offset = technology_names.index(technology.name) * 11
            values = technology_data[offset:offset + 11]
            prerequisites = tuple(technology_index(value) for value in values[5:9] if value >= 0)
            updated_technologies.append(replace(technology, cost=values[0], era=values[1], icon=values[2],
                                                x=values[3], y=values[4], prerequisites=prerequisites,
                                                effects=TechnologyEffect(values[9]), flavors=values[10]))
        rules = replace(rules, technologies=tuple(updated_technologies))

    imported_city_names: list[tuple[str, ...]] = []
    city_name_offset = 0
    for _ in civilization_names:
        if city_name_offset >= len(civilization_city_data):
            raise ValueError("Invalid BIQ civilization city names")
        count = int(civilization_city_data[city_name_offset])
        end = city_name_offset + 1 + count
        if count < 0 or end > len(civilization_city_data):
            raise ValueError("Invalid BIQ civilization city-name count")
        imported_city_names.append(tuple(civilization_city_data[city_name_offset + 1:end]))
        city_name_offset = end

    updated_civilizations = session.game.scenario.civilizations
    if civilization_data:
        if len(civilization_data) != len(civilization_names) * 7:
            raise ValueError("Invalid BIQ civilization rules")
        civilizations_with_rules = []
        for civilization_rule in session.game.scenario.civilizations:
            if civilization_rule.name not in civilization_names:
                civilizations_with_rules.append(civilization_rule)
                continue
            offset = civilization_names.index(civilization_rule.name) * 7
            values = civilization_data[offset:offset + 7]
            traits = tuple(name for bit, name in enumerate(TRAITS) if values[1] & (1 << bit))
            starting_technologies = tuple(technology_index(value) for value in values[2:6] if value >= 0)
            king_unit = prototype_index(values[6]) if values[6] >= 0 else -1
            civilizations_with_rules.append(replace(civilization_rule, aggression=values[0], traits=traits,
                starting_techs=starting_technologies, king_unit=king_unit,
                city_names=imported_city_names[civilization_names.index(civilization_rule.name)]))
        updated_civilizations = tuple(civilizations_with_rules)

    cities: list[PlacedCity] = []
    offset = 0
    while offset < len(city_data):
        if offset + 36 > len(city_data):
            raise ValueError("Invalid BIQ city data")
        count = city_data[offset + 35]
        end = offset + 36 + count
        if count < 0 or end > len(city_data):
            raise ValueError("Invalid BIQ city building data")
        name = bytes(city_data[offset + 11:offset + 35]).split(b"\0", 1)[0].decode("cp1252", errors="replace")
        mapped_buildings = tuple(building_index(building) for building in city_data[offset + 36:end])
        owner = civilization_owner(city_data[offset + 2], city_data[offset + 3])
        cities.append(PlacedCity(bool(city_data[offset]), bool(city_data[offset + 1]), name,
                                 OwnerKind(city_data[offset + 2]), mapped_buildings,
                                 city_data[offset + 4], owner, city_data[offset + 5],
                                 city_data[offset + 6], city_data[offset + 7], city_data[offset + 8],
                                 city_data[offset + 9], bool(city_data[offset + 10])))
        offset = end
    if len(unit_data) % 65:
        raise ValueError("Invalid BIQ unit data")
    units: list[PlacedUnit] = []
    for offset in range(0, len(unit_data), 65):
        name = bytes(unit_data[offset + 8:offset + 65]).split(b"\0", 1)[0].decode("cp1252", errors="replace")
        owner = civilization_owner(unit_data[offset], unit_data[offset + 2])
        prototype = prototype_index(unit_data[offset + 3])
        units.append(PlacedUnit(OwnerKind(unit_data[offset]), experience_index(unit_data[offset + 1]), owner,
                                prototype, unit_data[offset + 4], unit_data[offset + 5],
                                unit_data[offset + 6], name, bool(unit_data[offset + 7])))
    slots: list[PlayerSlot] = []
    offset = 0
    while offset < len(slot_data):
        if offset + 45 > len(slot_data):
            raise ValueError("Invalid BIQ player-slot data")
        name = bytes(slot_data[offset + 11:offset + 43]).split(b"\0", 1)[0].decode("cp1252", errors="replace")
        unit_count = slot_data[offset + 43]
        units_end = offset + 44 + unit_count * 2
        if unit_count < 0 or units_end >= len(slot_data):
            raise ValueError("Invalid BIQ player starting units")
        technology_count = slot_data[units_end]
        end = units_end + 1 + technology_count
        if technology_count < 0 or end > len(slot_data):
            raise ValueError("Invalid BIQ player starting technologies")
        starting_units = tuple((slot_data[index], prototype_index(slot_data[index + 1]))
                               for index in range(offset + 44, units_end, 2))
        starting_technologies = tuple(technology_index(slot_data[index]) for index in range(units_end + 1, end))
        slots.append(PlayerSlot(bool(slot_data[offset]), bool(slot_data[offset + 1]), name, starting_units,
                                slot_data[offset + 2], starting_technologies, difficulty_index(slot_data[offset + 3]),
                                slot_data[offset + 4], slot_data[offset + 5], government_index(slot_data[offset + 6]),
                                slot_data[offset + 7], slot_data[offset + 8], bool(slot_data[offset + 9]),
                                bool(slot_data[offset + 10])))
        offset = end
    assigned: tuple[int, ...] = ()
    game_civilization_count = 0
    playable = session.game.scenario.playable
    options = session.game.scenario.options
    if option_data:
        if len(option_data) < 38 or (len(option_data) - 38) % 2:
            raise ValueError("Invalid BIQ game options")
        time_scale = tuple((option_data[index], option_data[index + 1]) for index in range(7, 21, 2))
        alliance_wars = frozenset((min(a, b), max(a, b)) for a in range(1, 5) for b in range(1, 5)
                                  if a != b and option_data[22 + (a - 1) * 4 + b - 1])
        game_civilization_count = (len(option_data) - 38) // 2
        alliance_ids = tuple(option_data[38:38 + game_civilization_count])
        if any(not 0 <= alliance <= 4 for alliance in alliance_ids):
            raise ValueError("Invalid BIQ alliance ID")
        options = replace(options, victory_flags=option_data[0], start_year=option_data[1],
                          time_unit=option_data[2], turn_limit=option_data[3], map_visible=bool(option_data[4]),
                          start_month=option_data[5], start_week=option_data[6], time_scale=time_scale,
                          alliance_victory_type=option_data[21], alliance_wars=alliance_wars, alliance_ids=alliance_ids)
    if slots:
        fixed = {slot.civilization for slot in slots if slot.civilization >= 0}
        civilization_count = len(civilization_names) if civilization_names else len(civilizations)
        available = [index for index in range(1, civilization_count) if index not in fixed]
        Random(seed).shuffle(available)
        pool = iter(available)
        raw_assigned = tuple(slot.civilization if slot.civilization >= 0 else next(pool, -1) for slot in slots)
        assigned = tuple(civilization_owner(OwnerKind.CIVILIZATION, owner) if owner >= 0 else -1
                         for owner in raw_assigned)
        slots = [replace(slot, civilization=owner) for slot, owner in zip(slots, assigned, strict=True)]
        human_ids = {owner for owner, slot in zip(assigned, slots, strict=True) if owner > 0 and slot.human_allowed}
        playable = tuple(item for item in session.game.scenario.civilizations if item.index in human_ids)
        options = replace(options, allowed_civilizations=tuple(owner for owner in assigned if owner >= 0))
        if session.game.scenario.selected_civilization not in {item.name for item in playable}:
            raise ValueError("Selected civilization is not human-playable in this BIQ")
    elif option_data:
        civilization_count = len(civilization_names) if civilization_names else len(civilizations)
        raw_allowed = option_data[38 + game_civilization_count:] or list(range(1, civilization_count))
        assigned = tuple(civilization_owner(OwnerKind.CIVILIZATION, owner) for owner in raw_allowed)
        playable = tuple(item for item in session.game.scenario.civilizations if item.index in assigned)
        options = replace(options, allowed_civilizations=assigned)
        if session.game.scenario.selected_civilization not in {item.name for item in playable}:
            raise ValueError("Selected civilization is not allowed in this BIQ")
    world = WorldMap(width, height, wrap_x, wrap_y, polar_ice, seed,
                     map_civilization_count, civilization_distance, tuple(resource_index(resource) for resource in world_resources),
                     tuple(tiles), tuple(cities), tuple(units), tuple(starts))
    source = session.game.scenario.scenario
    sections = dict(source.sections)
    sections["SLOC"] = []
    definition = replace(session.game.scenario, scenario=replace(source, sections=sections), world=world, seed=seed,
                         slots=tuple(slots), assigned_civilizations=assigned or session.game.scenario.assigned_civilizations,
                         playable=playable, options=options, rules=rules, civilizations=updated_civilizations,
                         difficulties=updated_difficulties)
    game = GameState.from_scenario(definition)
    return ConsoleSession(TurnController(game, Random(game.seed)))


def advance(session: ConsoleSession) -> tuple[ConsoleSession, str]:
    result = session.advance_to_human(interactive_trade=True)
    return session, result


def resume_routes_after_turn(
    session: ConsoleSession, previous_turn: int, had_human_turn: bool,
) -> list[ContinuedOrder]:
    controls = session.units
    if controls.active and (session.game.turn != previous_turn or not had_human_turn):
        controls, progress = controls.continue_routes_state()
        session.controller = controls.controller
        session._units = controls
        return progress
    return []


def trade_partner(session: ConsoleSession, recipient: int, incoming: bool) -> None:
    game = session.game
    owner = game.human_player
    if not 0 < recipient < len(game.players) or recipient == owner:
        raise ValueError("Choose a known civilization")
    if incoming:
        pending = session.controller.ai.pending_trade
        if pending is None or pending.offer.proposer != recipient or pending.offer.recipient != owner:
            raise ValueError("This offer has expired")
    elif not session.units.active:
        raise ValueError("Open negotiations during your turn")
    if recipient not in game.players[owner].contacts:
        raise ValueError("Trade requires diplomatic contact")
    if not accepts_contact(game, recipient, owner):
        raise ValueError("Their leader refuses to negotiate.")


def trade_side(game: GameState, giver: int, receiver: int, at_war: bool) -> dict[str, Json]:
    technology_rows = [(index, game.scenario.rules.technologies[index].name)
                       for index in sorted(tradable_technologies(game, giver, receiver))]
    resources: list[tuple[int, str]] = []
    if game.harbor_trade is None and not at_war and game.scenario.rules.deal_duration > 0:
        network = TradeNetwork(game, owner=giver, trade_with=receiver)
        resources = [(index, game.scenario.rules.resources[index].name)
                     for index in sorted(network.exportable_resources(giver, receiver))]
    return {"gold": max(0, game.players[giver].gold), "gold_per_turn": affordable_gold_per_turn(game, giver),
            "technologies": technology_rows, "resources": resources}


def offer_fields(offer: TradeOffer) -> dict[str, Json]:
    return {"gold": offer.gold, "gold_per_turn": offer.gold_per_turn,
            "technologies": sorted(offer.technologies), "resources": sorted(offer.resources)}


def deal_fields(deal: TradeDeal) -> dict[str, Json]:
    return {"give": offer_fields(deal.gives), "receive": offer_fields(deal.receives), "peace": deal.gives.peace,
            "passage": deal.right_of_passage, "embargo": deal.embargo_target if deal.embargo_target is not None else -1}


def initial_trade_draft(session: ConsoleSession, civilization: str) -> TradeDeal:
    game = session.game
    if civilization == "":
        pending = session.controller.ai.pending_trade
        if pending is None:
            raise ValueError("No trade offer is pending")
        return pending.offer.reversed()
    choices = [player.civilization for player in game.players if player.included and not player.defeated
               and game.scenario.civilizations[player.civilization].name == civilization]
    if len(choices) != 1:
        raise ValueError("Choose a known civilization")
    return TradeDeal(game.human_player, choices[0], TradeOffer(), TradeOffer())


def trade_options(session: ConsoleSession, civilization: str) -> str:
    game = session.game
    owner = game.human_player
    incoming = civilization == ""
    deal = initial_trade_draft(session, civilization)
    recipient = deal.recipient
    trade_partner(session, recipient, incoming)
    at_war = game.diplomacy.at_war(owner, recipient)
    embargoes = [(index, game.scenario.civilizations[index].name)
                 for index in sorted(embargo_targets(game, owner, recipient))]
    return json.dumps({
        "turn": game.turn, "recipient": recipient, "name": game.scenario.civilizations[recipient].name,
        "era": game.players[recipient].era, "incoming": incoming, "at_war": at_war,
        "passage_allowed": can_offer_right_of_passage(game, owner, recipient), "embargoes": embargoes,
        "duration": game.scenario.rules.deal_duration,
        "give": trade_side(game, owner, recipient, at_war),
        "receive": trade_side(game, recipient, owner, at_war),
        "draft": deal_fields(deal),
    })


def trade_ids(text: str) -> tuple[int, ...]:
    return () if text == "-" else tuple(int(item) for item in text.split(","))


def read_trade_draft(session: ConsoleSession, text: str) -> TradeDeal:
    fields = text.split()
    if len(fields) != 14 or fields[0] not in ("trade-propose", "trade-counter"):
        raise ValueError("Invalid trade terms")
    if int(fields[1]) != session.game.turn:
        raise ValueError("This offer has expired")
    recipient = int(fields[2])
    trade_partner(session, recipient, fields[0] == "trade-counter")
    peace = fields[3] == "1"
    passage = fields[4] == "1"
    embargo = int(fields[5])
    gives = TradeOffer(int(fields[6]), trade_ids(fields[8]), peace, trade_ids(fields[9]), int(fields[7]))
    receives = TradeOffer(int(fields[10]), trade_ids(fields[12]), peace, trade_ids(fields[13]), int(fields[11]))
    return TradeDeal(session.game.human_player, recipient, gives, receives, passage, None if embargo < 0 else embargo)


def quote_trade(session: ConsoleSession, text: str, suggest: bool) -> str:
    deal = read_trade_draft(session, text)
    if suggest:
        deal = suggest_terms(session.game, deal)
    offered, requested = exchange_values(session.game, deal)
    return json.dumps({"draft": deal_fields(deal), "offered": offered, "requested": requested})


def submit_trade(session: ConsoleSession, command: str) -> str:
    deal = read_trade_draft(session, command)
    if command.startswith("trade-counter "):
        pending = session.controller.ai.pending_trade
        if pending is None:
            raise ValueError("This offer has expired")
        counteroffer = None if deal_fields(deal) == deal_fields(pending.offer.reversed()) else deal
        session.controller = session.controller.agree_to_trade(counteroffer=counteroffer)
    else:
        controller = session.controller
        game = controller.game
        offered, requested = proposal_values(game, deal)
        if offered < requested:
            raise ValueError(f"They value your offer at {offered} gold and want {requested} gold in return.")
        if deal.gives.peace and not controller.ai.accepts_trade_peace(game, deal):
            raise ValueError("Their leader would rather continue the war.")
        controller.game = execute_deal_state(game, deal)
        session.controller = controller
    return "Agreement accepted."


def set_observer_mode(session: ConsoleSession, enabled: bool, *, autopilot: bool = False) -> str:
    controller = session.controller
    game = controller.game
    waiting = controller.human_turn
    if enabled and (waiting is None or waiting.turn != game.turn or game.game_over):
        raise ValueError("Observer Mode requires a game waiting for the next turn")
    game.observer_mode = enabled and not autopilot
    game.autopilot_mode = enabled and autopilot
    controller.game = game
    session.controller = controller
    controls = session.units.clear_selection_state()
    if not enabled:
        controls, _ = controls.after_order_state()
    session._units = controls
    return "Observer Mode" if enabled else "Resumed playing"


def advance_observer(session: ConsoleSession) -> str:
    controller = session.controller
    game = controller.game
    human = controller.human_turn
    if not game.observer_mode or human is None or game.game_over:
        raise ValueError("No observer turn is waiting")
    if human.defeated:
        controller.end_human_turn(turn=game.turn)
    else:
        controller.autoplay_human_turn(turn=game.turn)
    session.controller = controller
    return session.advance_to_human()


def execute(session: ConsoleSession, command: str) -> tuple[ConsoleSession, str]:
    previous_turn = session.game.turn
    had_human_turn = session.units.active
    parts = command.split()
    result = ""
    if parts == ["observer", "on"] or parts == ["observer", "off"]:
        result = set_observer_mode(session, parts[1] == "on")
    elif parts == ["observer-step"]:
        result = advance_observer(session)
    elif len(parts) == 4 and parts[0] == "workplot":
        result = work_city_plot(session, int(parts[1]), int(parts[2]), int(parts[3]))
    elif parts and parts[0] in ("abandonquote", "abandoncity"):
        raise ValueError("Cities cannot be abandoned.")
    elif len(parts) == 3 and parts[0] == "map-select":
        selected_session, result = select_tile(session, int(parts[1]), int(parts[2]))
        session._units = selected_session._units
    elif len(parts) == 2 and parts[0] == "cycle-selection":
        cycled_session, result = cycle_unit(session, parts[1] == "wait")
        session._units = cycled_session._units
    elif len(parts) == 5 and parts[0] == "mapactivate":
        verify_map_order(session, int(parts[1]), int(parts[2]), int(parts[4]))
        controls, unit = session.units.activate_stack_unit_state(int(parts[1]), int(parts[2]), int(parts[3]))
        session.controller = controls.controller
        session._units = controls
        result = f"Selected {unit.name}"
    elif len(parts) == 6 and parts[0] == "mapseize":
        result = seize_map_treasure(session, int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4]), int(parts[5]))
    elif len(parts) == 5 and parts[0] == "mapcontact":
        result = contact_map_tile(session, int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4]))
    elif len(parts) == 5 and parts[0] == "mapstack":
        verify_map_order(session, int(parts[1]), int(parts[2]), int(parts[4]))
        fortify = parts[3] == "fortify"
        if not fortify and parts[3] != "wake":
            raise ValueError("Choose fortify or wake")
        controls, count = session.units.set_stack_fortification_state(int(parts[1]), int(parts[2]), fortify=fortify)
        session.controller = controls.controller
        session._units = controls
        result = f'{"Fortified" if fortify else "Woke"} {count} units'
    elif parts == ["end", "interactive"]:
        result = session.finish_turn("end interactive")
    elif parts and parts[0] in ("trade-propose", "trade-counter"):
        result = submit_trade(session, command)
    elif len(parts) >= 4 and parts[0] == "unit-order":
        result, _ = _execute_unit_order(session, command, parts)
    elif len(parts) == 4 and parts[0] == "transport-select":
        verify_unit_order(session, int(parts[1]), int(parts[2]))
        transport_controls = session.units.select_transport_unit_state(int(parts[3]))
        session._units = transport_controls
        session.controller = transport_controls.controller
        result = "Selected transport member"
    elif len(parts) == 5 and parts[0] == "transport-order":
        verify_unit_order(session, int(parts[1]), int(parts[2]))
        identifier = int(parts[4])
        cargo_controls, result = session.units.apply_transport_order_state(
            None if identifier < 0 else identifier, expected=parts[3])
        session._units = cargo_controls
        session.controller = cargo_controls.controller
    elif len(parts) == 3 and parts[0] == "step":
        moved_unit = apply_move_step(session, int(parts[1]), int(parts[2]))
        result = session.format_move(moved_unit)
    elif len(parts) == 4 and parts[0] == "war-move":
        movement_result = confirm_war_move(session, int(parts[1]), int(parts[2]), parts[3])
        result = session.format_move(movement_result)
    elif len(parts) == 4 and parts[0] == "war-bombard":
        bombing_result = confirm_war_bombardment(session, int(parts[1]), int(parts[2]), parts[3])
        result = bombing_result.description
    elif len(parts) == 5 and parts[0] == "rebase-order":
        verify_unit_order(session, int(parts[1]), int(parts[2]))
        controller, base = session.units.rebase_state(int(parts[3]), int(parts[4]))
        session.controller = controller
        result = f"Rebased to {base.name}"
    elif len(parts) == 6 and parts[0] == "domestic-spending":
        spending = SpendingRequest(int(parts[1]), int(parts[2]), int(parts[3]))
        target = int(parts[5])
        science = target if parts[4] == "science" else min(spending.science, 10 - target)
        luxury = min(spending.luxury, 10 - target) if parts[4] == "science" else target
        economy = session.economy
        session.controller = economy.apply_state(spending, science, luxury)
        result = "Spending updated."
    elif len(parts) == 2 and parts[0] == "domestic-revolution":
        session.economy.player(int(parts[1]))
        revolution_game, duration = start_revolution_state(
            session.game, session.game.human_player, rng=session.controller.rng)
        session.controller.game = revolution_game
        result = f"Revolution started. Anarchy lasts {duration} turns."
    elif len(parts) == 3 and parts[0] == "domestic-government":
        session.economy.player(int(parts[1]))
        session.controller.game = select_government_state(session.game, session.game.human_player, int(parts[2]))
        result = session.governments()
    elif len(parts) == 5 and parts[0] == "research-choice":
        request = ResearchRequest(int(parts[1]), parts[2] == "free")
        technology = int(parts[3])
        action = parts[4]
        if action not in ("select", "append", "plan"):
            raise ValueError("Unknown research action")
        append = action == "append"
        research_controls = session.research
        session.controller = research_controls.choose_state(
            request, technology, append=append, plan_only=action != "select")
        name = session.game.scenario.rules.technologies[technology].name
        if append:
            result = f"Added {name} to research queue"
        elif action == "plan":
            result = f"Research plan updated: {name}"
        elif request.free:
            result = f"Discovered {name}"
        else:
            result = f"Research updated: {name}"
    elif parts == ["research", "prompt"] or parts == ["research", "automatic"]:
        human = session.controller.human_turn
        if human is not None and not human.defeated and not session.game.automating_player:
            research = session.research
            if research.prepare_prompt(enabled=parts[1] == "prompt"):
                result = "Choose research"
            session.controller = research.controller
    elif command == "auto" or command.startswith("auto "):
        result = session.autoplay(int(parts[1]) if len(parts) == 2 else 1, interactive_trade=True)
    else:
        result = session.execute(command)
    if parts and parts[0] in {
        "move", "attack", "bombard", "rebase", "rebase-order", "found", "work", "explore", "automate",
        "upgrade", "pillage", "join", "disband", "transport", "fortify", "skip",
        "step", "war-move", "war-bombard",
    }:
        controls, _ = session.units.after_order_state()
        session._units = controls
    resume_routes_after_turn(session, previous_turn, had_human_turn)
    return session, result


def unit_order_motion(
    session: ConsoleSession, action: str, pedia: PediaIcons, standalone: bool,
) -> tuple[int, tuple[int, int], int, int, str] | None:
    game = session.game
    unit = session.units.current()
    if unit is None:
        return None
    clip = "BUILD" if action == "found" else "DEATH"
    name = game.scenario.rules.units[unit.prototype].name
    art = replacement_art(name) if standalone else original_unit_art(game, unit, pedia)
    if not art:
        return None
    colors = player_colors(game.players)
    direction = ("SW", "S", "SE", "E", "NE", "N", "NW", "W").index(facing(unit, game.world))
    tint = colors.get(displayed_unit_owner(game, unit), 0)
    return unit.id, (unit.x, unit.y), tint, direction, f"{art}|{clip}"


def standalone_unit_order_motion(session: ConsoleSession, action: str) -> tuple[int, tuple[int, int], int, int, str] | None:
    return unit_order_motion(session, action, PediaIcons(), True)


SPECIAL_UNIT_ORDERS: tuple[str, ...] = ("upgrade", "pillage", "join", "seize")


def special_unit_order(session: ConsoleSession, action: str) -> tuple[str, dict[str, Json]] | None:
    game = session.game
    controls = session.units
    unit = controls.current()
    if unit is None or not controls.active:
        return None
    position = f"{game.turn}:{unit.id}:{unit.x}:{unit.y}"
    if action == "upgrade":
        upgrade = controls.available_upgrade()
        if upgrade is not None:
            prototype = game.scenario.rules.units[upgrade.prototype]
            treasury = game.players[unit.owner].gold
            return f"{position}:{upgrade.prototype}:{upgrade.gold}", {
                "label": f"Upgrade to {prototype.name}", "detail": f"{upgrade.gold} gold · Treasury {treasury}",
                "enabled": treasury >= upgrade.gold, "icon": prototype.icon,
            }
    elif action == "pillage":
        pillage = controls.pillage_target()
        if pillage is not None:
            _, improvement = pillage
            name = (improvement.name or "improvement").lower().replace("_", " ")
            return f"{position}:{int(improvement)}", {"label": f"Pillage {name}", "detail": "Uses remaining movement", "enabled": True}
    elif action == "join":
        city = controls.joinable_city()
        if city is not None:
            population = max(1, game.scenario.rules.units[unit.prototype].population_cost)
            return f"{position}:{city.id}:{city.size}:{population}", {
                "label": f"Join {city.name}", "detail": f"Population {city.size} → {city.size + population}", "enabled": True,
            }
    elif action == "seize":
        prize = controls.treasure_target()
        if prize is not None:
            return f"{position}:{prize.id}:{prize.owner}", {"label": f"Seize {prize.name}", "detail": "", "enabled": True}
    return None


def special_unit_orders(session: ConsoleSession) -> str:
    rows: list[dict[str, Json]] = []
    for action in SPECIAL_UNIT_ORDERS:
        order = special_unit_order(session, action)
        if order is not None:
            token, detail = order
            detail["token"] = token
            detail["action"] = action
            rows.append(detail)
    return json.dumps({"orders": rows})


def unit_order_quote(session: ConsoleSession, action: str, job: int) -> tuple[str, dict[str, Json]]:
    controls = session.units
    game = session.game
    unit = controls.current()
    if unit is None or not controls.active:
        raise ValueError("Select one of your units during your turn")
    position = f"{game.turn}:{unit.id}:{unit.x}:{unit.y}"
    if action == "found":
        founding = controls.request_founding()
        token = f"{position}:village" if founding.is_village else position
        return token, {"suggested_name": founding.suggested_name, "is_village": founding.is_village,
                       "population_limit": VILLAGE_POPULATION_LIMIT}
    if action == "disband":
        disband = controls.request_disband()
        cargo = ",".join(str(identifier) for identifier in disband.cargo)
        return f"{position}:{disband.shields}:{cargo}:{int(disband.eliminates)}", {
            "unit": unit.name, "shields": disband.shields, "cargo": len(disband.cargo), "eliminates": disband.eliminates,
        }
    if action == "stop":
        stopping = controls.request_stop_work()
        return f"{position}:{stopping.job}:{stopping.progress:.12g}:{stopping.turns}", {
            "name": game.scenario.rules.worker_jobs[stopping.job].name, "turns": stopping.turns,
        }
    if action == "work":
        work = controls.request_work(job)
        improvements = [(Overlay.MINE, "mine"), (Overlay.IRRIGATION, "irrigation"),
                        (Overlay.AIRFIELD, "airfield"), (Overlay.RADAR_TOWER, "radar tower"),
                        (Overlay.OUTPOST, "outpost"), (Overlay.ROAD, "road"),
                        (Overlay.COBBLESTONE_ROAD, "cobblestone road"),
                        (Overlay.RAILROAD, "railroad"), (Overlay.FORTRESS, "fortress"), (Overlay.BARRICADE, "barricade")]
        replaced = [name for improvement, name in improvements if work.replaced & improvement]
        return f"{position}:{job}:{int(work.replaced)}", {
            "name": game.scenario.rules.worker_jobs[job].name, "replaced": replaced,
        }
    if action in SPECIAL_UNIT_ORDERS:
        order = special_unit_order(session, action)
        if order is None:
            raise ValueError("This order is unavailable for the selected unit")
        return order
    raise ValueError("Unknown unit order")


def execute_unit_order(session: ConsoleSession, command: str) -> tuple[ConsoleSession, str, list[TurnNotice]]:
    message, notices = _execute_unit_order(session, command, command.split())
    return session, message, notices


type UnitAudioCue = tuple[str, str]


def unit_audio(game: GameState, pending: list[tuple[Unit, str]]) -> list[UnitAudioCue]:
    return unit_audio_with_art(game, pending, PediaIcons(), True)


def unit_audio_with_art(
    game: GameState, pending: list[tuple[Unit, str]], pedia: PediaIcons, standalone: bool,
) -> list[UnitAudioCue]:
    cues: list[UnitAudioCue] = []
    for unit, action in pending:
        try:
            name = game.scenario.rules.units[unit.prototype].name
            art = replacement_art(name) if standalone else original_unit_art(game, unit, pedia)
            if art:
                cues.append((f"{art}|{action}", action))
        except ValueError:
            pass
    return cues


def _execute_unit_order(session: ConsoleSession, command: str, parts: list[str]) -> tuple[str, list[TurnNotice]]:
    if len(parts) < 4 or parts[0] != "unit-order":
        raise ValueError("Expected a confirmed unit order")
    action, job, token = parts[1], int(parts[2]), parts[3]
    prefix = f"unit-order {action} {job} {token}"
    return confirm_unit_order(session, action, job, token, command.removeprefix(prefix).strip())


def confirm_unit_order(
    session: ConsoleSession, action: str, job: int, token: str, value: str,
) -> tuple[str, list[TurnNotice]]:
    quoted, _ = unit_order_quote(session, action, job)
    if quoted != token:
        raise ValueError("The unit or order has changed; choose it again")
    controls = session.units
    if action == "found":
        if not value or "\n" in value or "\r" in value:
            raise ValueError("Enter a settlement name on one line")
        founded_controls, city = controls.confirm_founding_state(controls.request_founding(), value)
        session.controller = founded_controls.controller
        session._units = founded_controls
        selection, _ = session.units.after_order_state()
        session._units = selection
        name = f"village {city.name}" if city.is_village else city.name
        return f"Founded {name} at ({city.x},{city.y})", []
    if action == "disband":
        disband_controls, removed = controls.confirm_disband_state(controls.request_disband())
        session.controller = disband_controls.controller
        session._units = disband_controls
        selection, _ = session.units.after_order_state()
        session._units = selection
        return f"Unit disbanded for {removed.shields} shields", []
    if action == "stop":
        session.controller = controls.confirm_stop_work_state(controls.request_stop_work())
        return "Work stopped", []
    if action == "seize":
        treasure_controls, message = controls.seize_treasure_order()
        session.controller = treasure_controls.controller
        session._units = treasure_controls
        return message, []
    if action in ("upgrade", "pillage", "join"):
        order_controller = controls.controller
        message = ""
        if action == "upgrade":
            order_controller, message = controls.upgrade_state()
        elif action == "pillage":
            order_controller, message = controls.pillage_state()
        else:
            order_controller, joined = controls.join_city_order()
            message = f"Joined {joined.name}"
        session.controller = order_controller
        selection, _ = session.units.after_order_state()
        session._units = selection
        return message, []
    work_controller, completion = controls.confirm_work_state(controls.request_work(job))
    session.controller = work_controller
    selection, _ = session.units.after_order_state()
    session._units = selection
    name = session.game.scenario.rules.worker_jobs[job].name
    if completion is None:
        return f"{name} started", []
    notices = worker_notices(session.game, (completion,))
    if completion.shield_city is not None and completion.shields > 0:
        city_name = next((city.name for city in session.game.cities if city.id == completion.shield_city), "")
        return f"{name} completed. {city_name} received {completion.shields} shields.", notices
    return f"{name} completed", notices


def verify_unit_order(session: ConsoleSession, turn: int, unit_id: int) -> None:
    if turn != session.game.turn or not session.units.active or selected_unit_id(session) != unit_id:
        raise ValueError("The selected unit or turn has changed")


def verify_map_order(session: ConsoleSession, x: int, y: int, turn: int) -> None:
    game = session.game
    tile = game.world.tile_at(x, y)
    if (tile is None or turn != game.turn or not session.units.active
            or (tile.x, tile.y) not in game.visibility[game.human_player].visible):
        raise ValueError("Map orders require a visible tile during your current turn")


def seize_map_treasure(session: ConsoleSession, x: int, y: int, escort_id: int, prize_id: int, turn: int) -> str:
    verify_map_order(session, x, y, turn)
    controls = session.units
    escort = next((unit for unit in controls.owned_stack(x, y) if unit.id == escort_id), None)
    if escort is None:
        raise ValueError("This escort is no longer available on the selected tile")
    prize = controls.treasure_target(escort)
    if prize is None or prize.id != prize_id:
        raise ValueError("This treasure is no longer available for the selected escort")
    updated, message = controls.seize_treasure_order(escort)
    session.controller = updated.controller
    session._units = updated
    return message


def map_treasure_offer(session: ConsoleSession, stack: tuple[Unit, ...]) -> dict[str, Json] | None:
    controls = session.units
    selected = controls.current()
    offer: dict[str, Json] | None = None
    for escort in stack:
        preferred = selected is not None and escort.id == selected.id
        if offer is not None and not preferred:
            continue
        prize = controls.treasure_target(escort)
        if prize is not None:
            offer = {"escort": escort.id, "prize": prize.id, "label": f"Seize {prize.name} with {escort.name}"}
            if preferred:
                break
    return offer


def map_foreign_units(game: GameState, point: tuple[int, int], in_city: bool) -> list[Unit]:
    units = [unit for unit in game.units if unit.owner != game.human_player and unit.hit_points > 0
             and unit.transported_by is None and (unit.x, unit.y) == point]
    if in_city and units:
        return [max(units, key=lambda unit: combat_strength(game, unit, CombatRole.DEFENSE) * unit.hit_points)]
    return units


def map_contact_targets(game: GameState, city_owner: int, units: list[Unit]) -> list[int]:
    owners = [city_owner] if city_owner >= 0 else []
    owners.extend(unit.owner for unit in units if not has_hidden_nationality(game, unit))
    return list(dict.fromkeys(owner for owner in owners if owner != game.human_player and owner != 0
                             and game.players[owner].included and not game.players[owner].defeated))


def contact_map_tile(session: ConsoleSession, x: int, y: int, target: int, turn: int) -> str:
    verify_map_order(session, x, y, turn)
    game = session.game
    tile = game.world.tile_at(x, y)
    if tile is None:
        raise ValueError("Tile is outside the map")
    point = tile.x, tile.y
    city = next((city for city in game.cities if city.size and (city.x, city.y) == point), None)
    if target not in map_contact_targets(game, city.owner if city is not None else -1,
                                         map_foreign_units(game, point, city is not None)):
        raise ValueError("The civilization is no longer available on this tile")
    game = establish_contact_state(game, game.human_player, target)
    session.controller.game = game
    if not accepts_contact(game, target, game.human_player):
        name = game.scenario.civilizations[target].name
        return f"Audience refused: {name} refused to acknowledge our envoy."
    return "Audience granted"


def map_context_data(session: ConsoleSession, x: int, y: int) -> str:
    game = session.game
    tile = game.world.tile_at(x, y)
    knowledge = game.visibility[game.human_player]
    observing = game.observer_mode
    if tile is None or (not observing and (tile.x, tile.y) not in knowledge.known):
        return "{}"
    info = tile_information(game, tile.x, tile.y, observer=observing)
    visible = observing or (tile.x, tile.y) in knowledge.visible
    controls = session.units
    active = controls.active
    stack = controls.owned_stack(tile.x, tile.y) if active and visible else ()
    point = tile.x, tile.y
    visible_city = next((item for item in game.cities if visible and item.size
                         and (item.x, item.y) == point), None)
    city = visible_city if active and visible_city is not None and visible_city.owner == game.human_player else None
    foreigners = map_foreign_units(game, point, visible_city is not None) if visible else []
    if observing:
        foreigners = [unit for unit in game.units if unit.hit_points > 0 and (unit.x, unit.y) == point]
    targets = map_contact_targets(game, visible_city.owner if visible_city is not None else -1, foreigners) if active else []
    civilizations = game.scenario.civilizations
    foreign_city: dict[str, str] | None = None
    if visible_city is not None and (observing or visible_city.owner != game.human_player):
        city_details: dict[str, str] = {
            "name": visible_city.name,
            "civilization": civilizations[visible_city.owner].name,
        }
        foreign_city = city_details
    foreign_units: list[dict[str, Json]] = [
        {"name": unit.name,
         "description": describe_stack_unit(game, unit),
         "civilization": "" if not observing and has_hidden_nationality(game, unit) else civilizations[unit.owner].name,
         "hp": unit.hit_points, "max_hp": max_hit_points(game, unit),
         "icon": game.scenario.rules.units[unit.prototype].icon} for unit in foreigners
    ]
    yields = [] if info.yields is None else [info.yields.food, info.yields.shields, info.yields.commerce]
    return json.dumps({
        "x": tile.x, "y": tile.y, "turn": game.turn, "active": active,
        "terrain": info.terrain, "overlay": info.overlay, "resource": info.resource, "yields": yields, "notes": info.notes,
        "city": None if city is None else {"id": city.id, "name": city.name},
        "foreign_city": foreign_city, "foreign_units": foreign_units,
        "contacts": [{"id": target, "name": civilizations[target].name} for target in targets],
        "units": [{"id": unit.id, "name": unit.name, "description": describe_stack_unit(game, unit), "hp": unit.hit_points,
                   "max_hp": max_hit_points(game, unit), "moves": unit.movement_remaining,
                   "fortified": unit.fortified, "carrier": unit.transported_by,
                   "icon": game.scenario.rules.units[unit.prototype].icon,
                   "treasure": is_treasure(game, unit),
                   "can_activate": controls._can_activate_map_unit(unit)} for unit in stack],
        "seizure": map_treasure_offer(session, stack) if stack else None,
        "fortify": len(controls.stack_fortification_targets(tile.x, tile.y, fortify=True)) if stack else 0,
        "wake": len(controls.stack_fortification_targets(tile.x, tile.y, fortify=False)) if stack else 0,
    })


def work_city_plot(session: ConsoleSession, city_id: int, x: int, y: int) -> str:
    game = session.game
    city = session.cities.city(CityRequest(city_id, game.turn))
    session.controller.game = assign_city_tile_state(game, city, (x, y))
    return "City assignments updated"


type TilePoint = tuple[int, int]
type TerrainInspection = tuple[TilePoint, tuple[float, float]]
type MovementPlayback = tuple[int, int, str, list[tuple[TilePoint, TilePoint]]]
type MeleeFigure = tuple[int, TilePoint, int, int, int, list[str], bool]
type DefensiveBombard = tuple[MeleeFigure, bool]
type MeleePlayback = tuple[
    int, MeleeFigure, MeleeFigure, list[tuple[int, int]], int, DefensiveBombard | None, TilePoint | None, bool,
]


type BombardPlayback = tuple[MeleeFigure, MeleeFigure | None, TilePoint, int, int, bool, bool]
type TurnBattle = tuple[MeleePlayback | None, BombardPlayback | None]
type TurnRoute = tuple[MovementPlayback, MeleePlayback | None]


def war_move_token(request: WarMoveRequest) -> str:
    sx, sy = request.source
    x, y = request.destination
    return f"move:{request.turn}:{request.unit}:{sx}:{sy}:{x}:{y}:{request.opponent}"


def war_bombard_token(request: WarBombardRequest) -> str:
    sx, sy = request.source
    target = request.target
    x, y = target.point
    target_unit = -1 if target.unit_id is None else target.unit_id
    return f"bombard:{request.turn}:{request.unit}:{sx}:{sy}:{x}:{y}:{target.opponent}:{target.kind.value}:{target_unit}"


def war_quote_json(game: GameState, opponent: int, token: str) -> str:
    return json.dumps({"opponent": game.scenario.civilizations[opponent].name, "token": token,
                       "era": game.players[game.human_player].era})


def war_order_quote(session: ConsoleSession, action: str, x: int, y: int) -> str:
    controls = session.units
    if not controls.active or controls.current() is None:
        return "{}"
    if action == "move":
        movement_request = controls.request_war_move(x, y)
        if movement_request is None:
            return "{}"
        return war_quote_json(session.game, movement_request.opponent, war_move_token(movement_request))
    if action == "bombard":
        bombard = controls.request_war_bombardment(x, y)
        if bombard is None:
            return "{}"
        return war_quote_json(session.game, bombard.opponent, war_bombard_token(bombard))
    raise ValueError("Unknown war order")


def confirm_war_move(session: ConsoleSession, x: int, y: int, token: str) -> MoveResult:
    request = session.units.request_war_move(x, y)
    if request is None or war_move_token(request) != token:
        raise ValueError("This movement order has changed")
    controller, result = session.units.confirm_war_move_state(request)
    session.controller = controller
    return result


def confirm_war_bombardment(session: ConsoleSession, x: int, y: int, token: str) -> BombardResult:
    request = session.units.request_war_bombardment(x, y)
    if request is None or war_bombard_token(request) != token:
        raise ValueError("This bombardment order has changed")
    controller, result = session.units.confirm_war_bombardment_state(request)
    session.controller = controller
    return result


def bombard_replay(
    session: ConsoleSession, x: int, y: int, war_token: str = "",
) -> tuple[ConsoleSession, str, BombardPlayback | None]:
    return bombard_replay_with_art(session, x, y, PediaIcons(), True, war_token)


def bombard_order(session: ConsoleSession, x: int, y: int, war_token: str) -> BombardResult:
    if war_token:
        return confirm_war_bombardment(session, x, y, war_token)
    controller, result = session.units.bombard_state(x, y)
    session.controller = controller
    return result


def bombard_replay_with_art(
    session: ConsoleSession, x: int, y: int, pedia: PediaIcons, standalone: bool, war_token: str = "",
) -> tuple[ConsoleSession, str, BombardPlayback | None]:
    result = bombard_order(session, x, y, war_token)
    battle = bombard_playback(session.game, result, pedia, standalone)
    controls, _ = session.units.after_order_state()
    session._units = controls
    return session, result.description, battle


def bombard_playback(
    game: GameState, result: BombardResult, pedia: PediaIcons, standalone: bool,
) -> BombardPlayback | None:
    replay = result.replay
    if replay is None:
        return None
    tile = game.world.tile_at(*replay.target)
    colors = player_colors(game.players)
    target_visible = replay.target in replay.visible
    defender = (melee_figure(game, replay.defender, colors, pedia, standalone)
                if replay.defender is not None and target_visible else None)
    health = replay.health_after_rounds[-1][1] if replay.health_after_rounds else 0
    attacker = replay_figure(game, replay.attacker, replay, colors, pedia, standalone)
    return (attacker, defender, replay.target,
            result.hits if target_visible else -1, health, tile is not None and is_water(tile),
            result.promotion is not None)


def turn_playback(session: ConsoleSession, command: str) -> tuple[
    ConsoleSession, str, list[TurnBattle], list[TurnRoute], list[TurnNotice],
]:
    return turn_playback_with_art(session, command, PediaIcons(), True)


def turn_playback_with_art(
    session: ConsoleSession, command: str, pedia: PediaIcons, standalone: bool,
) -> tuple[ConsoleSession, str, list[TurnBattle], list[TurnRoute], list[TurnNotice]]:
    previous_turn = session.game.turn
    had_human_turn = session.units.active
    message, replays, notices = session.finish_turn_with_replays(command)
    if session.game.autopilot_mode:
        replays = replays[-1:]
    battles: list[TurnBattle] = []
    for replay, bombing in replays:
        if replay is not None:
            fight = replay.combat
            if fight is not None and fight.replay is not None:
                combat_replay: CombatReplay = fight.replay
                melee = melee_playback(session.game, combat_replay, pedia, standalone, 0,
                                       advances=replay.move_replay is not None)
                if melee is not None:
                    battles.append((melee, None))
        elif bombing is not None:
            cue = bombing.replay
            if cue is not None and cue.visible:
                bombard = bombard_playback(session.game, bombing, pedia, standalone)
                if bombard is not None:
                    battles.append((None, bombard))
    game = session.game
    departing = {unit.id: unit for unit in game.units if unit.owner == game.human_player
                 and (unit.goto_destination is not None or unit.exploring or unit.automating)}
    colors = player_colors(game.players)
    routes: list[TurnRoute] = []
    jobs: list[JobCompletion] = []
    for order in resume_routes_after_turn(session, previous_turn, had_human_turn):
        if order.job is not None:
            jobs.append(order.job)
        for step in order.moves:
            notices.extend(movement_notices(session.game, step))
        unit = departing.get(order.unit)
        if unit is None:
            continue
        figure = melee_figure(session.game, unit, colors, pedia, standalone)
        progress = order.route
        stopped = progress.stopped if progress is not None else None
        movement, battle = path_playback(session.game, order.moves, stopped, figure, pedia, standalone)
        if movement[3] or battle is not None:
            routes.append((movement, battle))
        if (progress is not None and not progress.cancelled and stopped is not None
                and stopped.status != MoveStatus.EXHAUSTED):
            notices.append(report_line(f"{unit.name}'s movement order stopped."))
    notices.extend(worker_notices(session.game, tuple(jobs)))
    return session, message, battles, routes, notices


def melee_figure(
    game: GameState, unit: Unit, colors: dict[int, int], pedia: PediaIcons, standalone: bool,
) -> MeleeFigure:
    art = ""
    try:
        art = (replacement_art(game.scenario.rules.units[unit.prototype].name) if standalone
               else original_unit_art(game, unit, pedia))
    except (OSError, ValueError):
        pass
    actions = ("ATTACK1", "DEATH", "VICTORY", "FORTIFY" if unit.fortified else "DEFAULT", "RUN")
    clips = [f"{art}|{action}" if art else "" for action in actions]
    tint = colors.get(displayed_unit_owner(game, unit), 0)
    rotates = bool(game.scenario.rules.units[unit.prototype].abilities & UnitAbility.TURN_TO_ATTACK)
    return unit.id, (unit.x, unit.y), tint, unit.hit_points, max_hit_points(game, unit), clips, rotates


def replay_figure(
    game: GameState, unit: Unit, replay: CombatReplay, colors: dict[int, int], pedia: PediaIcons, standalone: bool,
) -> MeleeFigure:
    if (unit.x, unit.y) not in replay.visible:
        # Keep the location for facing, with no identity, art, or sound to draw.
        return -1, (unit.x, unit.y), 0, 0, 0, [], False
    return melee_figure(game, unit, colors, pedia, standalone)


def melee_playback(
    game: GameState, replay: CombatReplay, pedia: PediaIcons, standalone: bool, prefix_steps: int,
    advances: bool = False,
) -> MeleePlayback | None:
    defender = replay.defender
    if defender is None or replay.ranged or not replay.health_after_rounds:
        return None
    if not replay.visible:
        return None
    colors = player_colors(game.players)
    attacker = replay_figure(game, replay.attacker, replay, colors, pedia, standalone)
    defender_figure = replay_figure(game, defender, replay, colors, pedia, standalone)
    rounds = [(first if attacker[0] >= 0 else 0, second if defender_figure[0] >= 0 else 0)
              for first, second in replay.health_after_rounds]
    promoted = -1
    if replay.promoted_unit is not None and replay.promoted_unit.id in (attacker[0], defender_figure[0]):
        promoted = replay.promoted_unit.id
    defensive_bombard = None
    if replay.bombarder is not None:
        firing = replay_figure(game, replay.bombarder, replay, colors, pedia, standalone)
        defensive_bombard = (firing, replay.defensive_hit and attacker[0] >= 0)
    retreat = replay.retreat if defender_figure[0] >= 0 else None
    visible_advance = advances and attacker[0] >= 0 and defender_figure[0] >= 0
    return prefix_steps, attacker, defender_figure, rounds, promoted, defensive_bombard, retreat, visible_advance


def move_replay(
    session: ConsoleSession, x: int, y: int, war_token: str = "", direct: bool = False,
) -> tuple[
    ConsoleSession, str, MovementPlayback, MeleePlayback | None, str,
]:
    return move_replay_with_art(session, x, y, PediaIcons(), True, war_token, direct)


def apply_move_step(session: ConsoleSession, x: int, y: int) -> MoveResult:
    controller, step = session.units.move_step_state(x, y)
    session.controller = controller
    return step


def move_order_progress(
    session: ConsoleSession, x: int, y: int, war_token: str, direct: bool,
) -> tuple[str, tuple[MoveResult, ...], MoveResult | None]:
    if war_token:
        step = confirm_war_move(session, x, y, war_token)
        return session.format_move(step), (step,), None
    if direct:
        adjacent = apply_move_step(session, x, y)
        return session.format_move(adjacent), (adjacent,), None
    result, progress = session.move_with_progress(x, y)
    return result, progress.moves, progress.stopped


def move_replay_with_art(
    session: ConsoleSession, x: int, y: int, pedia: PediaIcons, standalone: bool,
    war_token: str = "", direct: bool = False,
) -> tuple[ConsoleSession, str, MovementPlayback, MeleePlayback | None, str]:
    unit = session.units.current()
    if unit is None:
        raise ValueError("Select a unit first")
    figure = melee_figure(session.game, unit, player_colors(session.game.players), pedia, standalone)
    result, moves, stopped = move_order_progress(session, x, y, war_token, direct)
    movement, battle = path_playback(session.game, moves, stopped, figure, pedia, standalone)
    controls, _ = session.units.after_order_state()
    session._units = controls
    return session, result, movement, battle, move_order_notice(session.game, moves, stopped, (x, y))


def move_order_notice(
    game: GameState, moves: tuple[MoveResult, ...], stopped: MoveResult | None, destination: TilePoint,
) -> str:
    if stopped is not None and (stopped.status != MoveStatus.EXHAUSTED or not moves):
        notice = movement_result_notice(game, stopped, destination)
        if notice:
            return notice
    for move_result in reversed(moves):
        notice = movement_result_notice(game, move_result, destination)
        if notice:
            return notice
    return ""


def movement_result_notice(game: GameState, result: MoveResult, destination: TilePoint) -> str:
    if result.status == MoveStatus.EXHAUSTED:
        return "This unit has already moved."
    if result.status == MoveStatus.BLOCKED or result.status == MoveStatus.INTERACTION:
        tile = game.world.tile_at(*destination)
        if tile is not None and (tile.x, tile.y) in game.visibility[game.human_player].visible:
            denial = movement_denial_message(result.intent)
            if denial:
                return denial
        return "This unit cannot move to that tile."
    if result.city_captured is not None:
        return f"Captured {result.city_captured.city_name}."
    if result.camp_cleared:
        return f"Barbarian camp cleared. Earned {result.camp_gold} gold." if result.camp_gold else "Barbarian camp cleared."
    if result.treasure_delivery is not None:
        return result.treasure_delivery.notice()
    if result.treasure_seized is not None:
        return f"Seized {result.treasure_seized}."
    if result.combat is not None:
        promotion = result.combat.promotion
        if promotion is not None and promotion.owner == game.human_player:
            return f"{promotion.unit_name} was promoted to {promotion.rank}."
        if result.combat.golden_age_started == game.human_player:
            return "Your civilization has entered a Golden Age."
    if result.status == MoveStatus.KILLED:
        return "Your unit was defeated."
    return ""


def automation_replay(
    session: ConsoleSession, action: str,
) -> tuple[ConsoleSession, str, TurnRoute, list[TurnNotice]]:
    return automation_replay_with_art(session, action, PediaIcons(), True)


def automation_replay_with_art(
    session: ConsoleSession, action: str, pedia: PediaIcons, standalone: bool,
) -> tuple[ConsoleSession, str, TurnRoute, list[TurnNotice]]:
    current = session.units.current()
    if current is None:
        raise ValueError("Select a unit first")
    figure = melee_figure(session.game, current, player_colors(session.game.players), pedia, standalone)
    controls, message, order = session.units.toggle_automation_state(action)
    session.controller = controls.controller
    selection, _ = controls.after_order_state()
    session._units = selection
    replay = path_playback(session.game, order.moves, None, figure, pedia, standalone)
    notices: list[TurnNotice] = []
    for movement in order.moves:
        notices.extend(movement_notices(session.game, movement))
    if order.job is not None:
        notices.extend(worker_notices(session.game, (order.job,)))
    return session, message, replay, notices


def path_playback(
    game: GameState, moves: tuple[MoveResult, ...], stopped: MoveResult | None, figure: MeleeFigure,
    pedia: PediaIcons, standalone: bool,
) -> TurnRoute:
    unit_id, _, tint, _, _, clips, _ = figure
    art = clips[4]
    steps: list[tuple[TilePoint, TilePoint]] = []
    battle: MeleePlayback | None = None
    for movement in moves:
        if movement.combat is not None and movement.combat.replay is not None:
            battle = melee_playback(game, movement.combat.replay, pedia, standalone, len(steps))
        replay = movement.move_replay
        if replay is not None:
            steps.append((replay.origin, replay.point))
    if battle is None and stopped is not None and stopped.combat is not None and stopped.combat.replay is not None:
        battle = melee_playback(game, stopped.combat.replay, pedia, standalone, len(steps))
    return (unit_id, tint, art, steps), battle


def unit_motion_data(
    session: ConsoleSession,
) -> list[tuple[int, tuple[int, int], tuple[int, int] | None, str]]:
    return unit_motion_data_with_art(session, PediaIcons(), True)


def unit_motion_data_with_art(
    session: ConsoleSession, pedia: PediaIcons, standalone: bool,
) -> list[tuple[int, tuple[int, int], tuple[int, int] | None, str]]:
    """Project visible foreign units that can still be shown running."""
    game = session.game
    visible = game.visibility[game.human_player].visible
    rows: list[tuple[int, tuple[int, int], tuple[int, int] | None, str]] = []
    for unit in game.units:
        point = unit.x, unit.y
        if unit.owner == game.human_player or unit.hit_points <= 0 or point not in visible:
            continue
        if unit.transported_by is not None:
            continue
        previous = unit.previous_x, unit.previous_y
        if unit.fortified or unit.worker_job is not None:
            rows.append((unit.id, point, None, ""))
            continue
        kind = game.scenario.rules.units[unit.prototype]
        art = ""
        try:
            name = replacement_art(kind.name) if standalone else original_unit_art(game, unit, pedia)
            art = f"{name}|RUN" if name else ""
        except (OSError, ValueError):
            pass
        rows.append((unit.id, point, previous if previous in visible else None, art))
    return rows


def select_tile(session: ConsoleSession, x: int, y: int) -> tuple[ConsoleSession, str]:
    controls, unit = session.units.select_tile_state(x, y)
    session._units = controls
    if unit is None:
        return session, "No unit selected"
    return session, f"Selected {unit.name} at ({unit.x},{unit.y})"


def cycle_unit(session: ConsoleSession, wait: bool = False) -> tuple[ConsoleSession, str]:
    controls, unit = session.units.next_unit_state(wait)
    session._units = controls
    if unit is None:
        return session, "No units need orders"
    return session, f"Selected {unit.name} at ({unit.x},{unit.y})"


def capital_focus(game: GameState) -> tuple[int, int] | None:
    """Return the human player's current, surviving capital."""
    for city in game.cities:
        if city.owner == game.human_player and city.size > 0 and city.capital:
            return city.x, city.y
    return None


def campaign_focus(game: GameState) -> tuple[int, int] | None:
    """Choose the opening map position independently of unit selection."""
    capital = capital_focus(game)
    if capital is not None:
        return capital
    owner = game.human_player
    city = next((city for city in game.cities if city.owner == owner and city.size > 0), None)
    if city is not None:
        return city.x, city.y
    units = [unit for unit in game.units
             if unit.owner == owner and unit.hit_points > 0 and unit.transported_by is None]
    settler = next((unit for unit in units if game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY), None)
    if settler is not None:
        return settler.x, settler.y
    if units:
        return units[0].x, units[0].y
    return None


def selected_unit_id(session: ConsoleSession) -> int:
    unit = session.units.current()
    return unit.id if unit is not None else -1


def route_preview(
    session: ConsoleSession, x: int, y: int,
) -> tuple[tuple[int, int], list[tuple[int, int]], int, list[tuple[int, int]], bool] | None:
    controls = session.units
    unit = controls.current()
    tile = session.game.world.tile_at(x, y)
    if unit is None or tile is None or not controls.can_go_to():
        return None
    return describe_route(session.game, unit, tile)


def status(session: ConsoleSession) -> str:
    return session.status()


def debug_spawn(session: ConsoleSession) -> str:
    game = session.game
    random = Random()
    random.setstate(session.controller.rng.getstate())
    created = spawn_barbarians(game, rng=random)
    return (f"index={random.getstate()[1][-1]} created=" + ",".join(
        f"{unit.name}:{unit.x}:{unit.y}" for unit in created))


def debug_units(session: ConsoleSession) -> str:
    rows = []
    for city in session.game.cities:
        rows.append(f"import_city={city.id} name={city.name} owner={city.owner} at={city.x},{city.y} pop={city.size}")
        for constructed in city.buildings:
            building = session.game.scenario.rules.buildings[constructed.building]
            rows.append(f"import_building={building.name} cost={building.cost} culture={building.culture} "
                        f"maintenance={building.maintenance_cost} defense={building.defense_bonus} "
                        f"prerequisite={building.required_advance} effects={building.effects} "
                        f"government={building.required_government} resources={building.required_resource1}:{building.required_resource2} "
                        f"production={building.production} pollution={building.pollution} unit={building.unit_produced}:{building.unit_frequency}")
    rows.append(f"human={session.game.human_player}")
    for (owner, rival), relationship in session.game.diplomacy.relationships.items():
        if owner < rival and relationship.at_war:
            rows.append(f"war={owner}:{rival}")
    difficulty = session.game.scenario.difficulties[session.game.difficulty]
    rows.append(f"difficulty={difficulty.name} corruption={difficulty.corruption_percent} ai_cost={difficulty.ai_cost_factor}")
    government = session.game.scenario.rules.governments[session.game.players[session.game.human_player].government]
    title = government.ruler_titles[0][0] if government.ruler_titles else ""
    bribery = (f"{government.relations[0].can_bribe}:{government.relations[0].bribery_modifier}:"
               f"{government.relations[0].resistance_modifier}" if government.relations else "")
    rows.append(f"government={government.name} hurry={government.hurrying} science_cap={government.science_rate_cap} "
                f"worker_rate={government.worker_rate} title={title} bribe={bribery}")
    global_rule = session.game.scenario.rules.global_rules[0]
    options = session.game.scenario.options
    rows.append(f"game_options=alliance_victory:{options.alliance_victory_type} alliances={len(options.alliance_ids)} "
                f"wars={len(options.alliance_wars)} flags={options.victory_flags}")
    first_tile = session.game.world.tiles[0]
    rows.append(f"tile00=city:{first_tile.city} colony:{first_tile.colony}")
    rows.append(f"global=treasury:{global_rule.starting_treasury} food:{global_rule.food_consumption_per_citizen} "
                f"road:{global_rule.movement_along_roads} research:{global_rule.minimum_research_time}:"
                f"{global_rule.maximum_research_time}")
    for citizen in session.game.scenario.rules.citizens:
        if citizen.default_citizen:
            rows.append(f"citizen={citizen.singular_name} luxury={citizen.luxuries} research={citizen.research} "
                        f"tax={citizen.taxes} corruption={citizen.corruption} construction={citizen.construction}")
    for unit in session.game.units:
        mission = unit.settler_mission
        destination = "None"
        goal = "None"
        escort = "None"
        escorting = "None"
        if mission is not None:
            goal = mission.goal
        if mission is not None and mission.destination is not None:
            destination = f"{mission.destination[0]},{mission.destination[1]}"
        if mission is not None and mission.escort is not None:
            escort = str(mission.escort)
        if unit.escorting is not None:
            escorting = str(unit.escorting)
        job = "None" if unit.worker_job is None else str(unit.worker_job)
        if unit.worker_job is not None:
            job_tile = session.game.world.tile_at(unit.x, unit.y)
            if job_tile is not None:
                job_definition = session.game.scenario.rules.worker_jobs[unit.worker_job]
                rows.append(f"jobcost={unit.id} cost={worker_job_cost(session.game, job_tile, job_definition)} "
                            f"speed={worker_speed(session.game, unit)} terrain_cost={job_definition.turns_to_complete}")
        rows.append(f"{unit.id} {unit.name} owner={unit.owner} at={unit.x},{unit.y} hp={unit.hit_points} moves={unit.movement_remaining} "
                    f"fortified={unit.fortified} rest={unit.skipped_with_full_movement} "
                    f"job={job} progress={unit.worker_progress} "
                    f"goal={goal} destination={destination} escort={escort} escorting={escorting} "
                    f"can_found={can_found_city(session.game, unit)}")
        prototype = session.game.scenario.rules.units[unit.prototype]
        if unit.owner == 0:
            rows.append(f"wake={unit.id}:{should_wake(session.game, unit)} ownership={len(session.game.ownership)}")
        rows.append(f"unit_rule={unit.id} abilities={prototype.abilities} strategies={prototype.strategies} "
                    f"domain={prototype.domain} resource_count={len(prototype.required_resources)} "
                    f"orders={prototype.orders} zoc={prototype.zone_of_control} support={prototype.require_support} "
                    f"worker={prototype.worker_strength} air={prototype.air_defense} stealth={len(prototype.stealth_targets)}")
    for unit in session.game.units:
        if unit.owner == 24:
            center = session.game.world.tile_at(unit.x, unit.y)
            if center is not None:
                sight = unit_sight(session.game.world, center, terrains=session.game.scenario.rules.terrains)
                rows.append("los24=" + ",".join(f"{point[0]}:{point[1]}" for point in sorted(sight)))
    for city in session.game.cities:
        target = "None"
        if city.producing_unit is not None:
            target = str(city.producing_unit)
        rows.append(f"city={city.id} owner={city.owner} shields={city.shields_stored} target={target}")
    for unit in session.game.units:
        if session.game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY:
            mission = plan_settler(session.game, replace(unit))
            destination = "None"
            if mission.destination is not None:
                destination = f"{mission.destination[0]},{mission.destination[1]}"
            rows.append(f"plan {unit.id}: {mission.goal} {destination}")
    rows.append(f"last_step={session.controller.ai.last_step}")
    rows.append(f"rng_index={session.controller.rng.getstate()[1][-1]}")
    rows.append(f"rng_state_signature={sum((index + 1) * word for index, word in enumerate(session.controller.rng.getstate()[1]))}")
    rng_index = session.controller.rng.getstate()[1][-1]
    if 0 <= rng_index and rng_index + 3 < len(session.controller.rng.getstate()[1]):
        rows.append(f"rng_words={session.controller.rng.getstate()[1][rng_index]}:"
                    f"{session.controller.rng.getstate()[1][rng_index + 1]}:"
                    f"{session.controller.rng.getstate()[1][rng_index + 2]}:"
                    f"{session.controller.rng.getstate()[1][rng_index + 3]}")
    for player in session.game.players:
        if player.included and not player.barbarian:
            civilization_rule = session.game.scenario.civilizations[player.civilization]
            rows.append(f"civilization={civilization_rule.name} cities={','.join(civilization_rule.city_names)}")
            researching = str(player.researching) if player.researching is not None else "None"
            rows.append(f"research={player.civilization} target={researching} beakers={player.beakers} "
                        f"turns={player.turns_researched} science={player.science_rate}")
            for technology in sorted(player.known_technologies):
                item = session.game.scenario.rules.technologies[technology]
                rows.append(f"technology={item.name} cost={item.cost} era={item.era} icon={item.icon} at={item.x},{item.y}")
            knowledge = session.game.visibility[player.civilization]
            rows.append(f"visibility={player.civilization} known={len(knowledge.known)} visible={len(knowledge.visible)} "
                        f"frontier={len(knowledge.frontier)}")
            if player.civilization == 24:
                rows.append("known24=" + ",".join(f"{point[0]}:{point[1]}" for point in sorted(knowledge.known)))
                refreshed = update_visibility(session.game.world, session.game.cities, session.game.units,
                    session.game.scenario.rules, session.game.ownership, session.game.visibility)
                aggregate = refreshed[24].visible
                rows.append("aggregate24=" + ",".join(f"{point[0]}:{point[1]}" for point in sorted(aggregate)))
    camps = [tile for tile in session.game.world.tiles if tile.overlays & Overlay.BARBARIAN_CAMP]
    rows.append("camps=" + ",".join(f"{tile.x}:{tile.y}" for tile in camps))
    camp = session.game.world.tile_at(55, 13)
    if camp is not None:
        sea_prototype = session.game.scenario.rules.global_rules[0].barbarian_sea_unit_type
        spawn = select_spawn_tile(session.game, camp, sea_prototype, Hydrology.from_world(session.game.world))
        rows.append(f"spawn55={spawn.x if spawn is not None else -1}:{spawn.y if spawn is not None else -1}")
    random = Random()
    random.setstate(session.controller.rng.getstate())
    rows.append(f"clone_draw={random.randrange(100)}")
    if camps:
        rows.append(f"clone_camp_count={random.randrange(len(camps))}")
    shuffled = list(camps)
    if camps:
        random.randrange(len(camps))
        random.shuffle(shuffled)
    rows.append("shuffled=" + ",".join(f"{tile.x}:{tile.y}" for tile in shuffled))
    rows.append(f"clone_final_index={random.getstate()[1][-1]}")
    rows.append("cleared=" + ",".join(f"{point[0]}:{point[1]}" for point in sorted(session.game.cleared_forests)))
    for city in session.game.cities:
        for resident in city.residents:
            if resident.tile_worked is not None:
                tile = session.game.world.tile_at(*resident.tile_worked)
                if tile is not None:
                    value = tile_yield(tile, session.game.players[city.owner],
                        session.game.scenario.civilizations[city.owner], session.game.scenario.rules,
                        river=bool(river_edges(session.game.world, tile)))
                    terrain = session.game.scenario.rules.terrains[tile.overlay_terrain]
                    if tile.resource >= 0:
                        resource = session.game.scenario.rules.resources[tile.resource]
                        rows.append(f"workresource={resource.name} bonus={resource.bonus.food}:"
                                    f"{resource.bonus.shields}:{resource.bonus.commerce}")
                    rows.append(f"worktile={tile.x}:{tile.y} base={tile.base_terrain} overlay={tile.overlay_terrain} "
                                f"rule={terrain.yields.food}:{terrain.yields.shields}:{terrain.yields.commerce} "
                                f"landmark={terrain.landmark_enabled}:{terrain.landmark_yields.food}:{terrain.landmark_yields.shields}:"
                                f"{terrain.landmark_yields.commerce}:{terrain.landmark_defense_bonus} cities={terrain.allow_cities} "
                                f"yield={value.food}:{value.shields}:{value.commerce} "
                                f"road={bool(tile.overlays & Overlay.ROAD)} mine={bool(tile.overlays & Overlay.MINE)} "
                                f"irrigation={bool(tile.overlays & Overlay.IRRIGATION)}")
    signature = sum((index + 1) * (tile.overlay_terrain * 1000 + tile.texture_index + 1)
                    for index, tile in enumerate(session.game.world.tiles))
    rows.append(f"world={session.game.world.width}x{session.game.world.height} seed={session.game.seed} signature={signature} "
                f"civilizations={session.game.world.civilization_count} distance={session.game.world.civilization_distance} "
                f"resource_count={len(session.game.world.resources)}")
    resources = sum((index + 1) * (tile.resource + 2) for index, tile in enumerate(session.game.world.tiles))
    starts = ",".join(f"{start.x}:{start.y}" for start in session.game.world.starts)
    rows.append(f"resources={resources} starts={starts}")
    return "\n".join(rows)


def debug_expire_passage(session: ConsoleSession) -> str:
    game = session.game
    human = game.human_player
    civilization = next(player.civilization for player in game.players
                        if player.included and not player.barbarian and player.civilization != human)
    deal = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.RIGHT_OF_PASSAGE,
                         DealDirection.EXCHANGE, duration=1, start=game.turn)
    game = register_deal_state(game, human, civilization, deal)
    game.turn += 1
    game, _ = expire_deals_state(game, human)
    session.controller.game = game
    forward = civilization in game.diplomacy.passage_grants(human)
    reverse = human in game.diplomacy.passage_grants(civilization)
    return f"{forward}:{reverse}"


def debug_recurring_deal(session: ConsoleSession) -> str:
    game = session.game
    human = game.human_player
    civilization = next(player.civilization for player in game.players
                        if player.included and not player.barbarian and player.civilization != human)
    deal = RecurringDeal(DealType.GOLD, DealKind.GOLD_PER_TURN, DealDirection.OUTBOUND,
                         gold=1, duration=20, start=game.turn)
    game = register_deal_state(game, human, civilization, deal)
    session.controller.game = game
    return str(len(game.diplomacy.relationships[human, civilization].deals))


def debug_autoplay_human(session: ConsoleSession) -> str:
    turn = session.game.turn
    session.controller.autoplay_human_turn(turn=turn)
    return str(session.controller.rng.getstate()[1][-1])


def debug_advance_phase(session: ConsoleSession) -> str:
    event = session.controller.advance()
    if isinstance(event, AITradePause):
        session.controller.respond_to_trade(accept=False, remember_decline=False)
    return str(session.controller.rng.getstate()[1][-1])


def debug_unlock_passage(session: ConsoleSession) -> str:
    game = session.game
    human = game.human_player
    technology = next(index for index, item in enumerate(game.scenario.rules.technologies)
                      if item.effects & TechnologyEffect.RIGHT_OF_PASSAGE)
    player = game.players[human]
    known = player.known_technologies
    known.add(technology)
    player.known_technologies = known
    players = game.players
    players[human] = player
    game.players = players
    session.controller.game = game
    return game.scenario.rules.technologies[technology].name


def debug_unlock_government(session: ConsoleSession) -> str:
    game = session.game
    human = game.human_player
    player = game.players[human]
    government = next(item for item in game.scenario.rules.governments
                      if not item.transition_type and item.prerequisite >= 0
                      and item.prerequisite not in player.known_technologies)
    known = player.known_technologies
    known.add(government.prerequisite)
    player.known_technologies = known
    players = game.players
    players[human] = player
    game.players = players
    session.controller.game = game
    return government.name


def debug_finish_anarchy(session: ConsoleSession) -> str:
    game = session.game
    game.turn = game.players[game.human_player].anarchy_until
    session.controller.game = game
    return str(game.turn)


def debug_war_refusal(session: ConsoleSession) -> str:
    game = session.game
    human = game.human_player
    civilization = next(player.civilization for player in game.players
                        if player.included and not player.barbarian and player.civilization != human)
    relationship = game.diplomacy.relationships[civilization, human]
    return f"{game.turn}:{relationship.refuse_contact_until_turn}"


def debug_establish_contact(session: ConsoleSession) -> str:
    human = session.game.human_player
    game = session.game
    civilization = next(player.civilization for player in game.players
                        if player.included and not player.barbarian and player.civilization != human)
    game = establish_contact_state(game, human, civilization)
    session.controller.game = game
    return session.contacts_report()


def debug_move_barbarian(session: ConsoleSession, x: int, y: int) -> str:
    for index, unit in enumerate(session.game.units):
        if unit.owner == 0:
            unit.previous_x = unit.x
            unit.previous_y = unit.y
            unit.x = x
            unit.y = y
            game = session.game
            game.units[index] = unit
            session.controller.game = game
            return str(unit.id)
    raise ValueError("No barbarian unit available")


def debug_open_sites(session: ConsoleSession) -> str:
    rows = []
    for player in session.game.players:
        if player.included and not player.barbarian:
            city = next((city for city in session.game.cities if city.owner == player.civilization), None)
            if city is not None:
                food = city_food(session.game, city)
                production = city_production(session.game, city, 0.0)
                worked = ",".join(f"{resident.tile_worked[0]}:{resident.tile_worked[1]}"
                                  for resident in city.residents if resident.tile_worked is not None)
                rows.append(f"{player.civilization} growth_turns={food.turns} food_surplus={food.surplus} "
                            f"production={production.useful} shields_stored={city.shields_stored} worked={worked}")
                network = TradeNetwork(session.game, owner=player.civilization)
                hydro = Hydrology.from_world(session.game.world)
                legal_units = sum(can_train(session.game, city, index, network=network)
                                  for index in range(len(session.game.scenario.rules.units)))
                legal_buildings = sum(can_build(session.game, city, index, network=network, hydro=hydro)
                                      for index in range(len(session.game.scenario.rules.buildings)))
                rows.append(f"{player.civilization} legal={legal_units}:{legal_buildings}")
                legal_names = [item.name for index, item in enumerate(session.game.scenario.rules.buildings)
                               if can_build(session.game, city, index, network=network, hydro=hydro)]
                rows.append(f"{player.civilization} buildings={','.join(legal_names)}")
                center = session.game.world.tile_at(city.x, city.y)
                if center is not None:
                    fresh_neighbors = [f"{tile.x}:{tile.y}" for tile in session.game.world.neighbors(center)
                                       if (tile.x, tile.y) in hydro.freshwater]
                    rows.append(f"{player.civilization} fresh={hydro.fresh_access(session.game.world, center)} "
                                f"neighbors={','.join(fresh_neighbors)}")
                scores = settlement_scores(session.game, player, (city.x, city.y), reserved=frozenset())
                open_sites = count_open_sites(session.game, scores)
                rows.append(f"{player.civilization}: {open_sites}")
                reserved = reserved_settlements(session.game, player.civilization)
                reserved_scores = settlement_scores(session.game, player, (city.x, city.y), reserved=reserved)
                rows.append(f"{player.civilization} reserved_open={count_open_sites(session.game, reserved_scores)}")
                choice = choose_production(session.game, city, 0.0, rng=session.controller.rng,
                    worker_types=worker_production_types(session.game))
                rows.append(f"{player.civilization} choice={choice.kind}:{choice.index}")
                unescorted = any(unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
                    and unit.settler_mission is not None and unit.settler_mission.escort is None for unit in session.game.units)
                rows.append(f"{player.civilization} unescorted={unescorted}")
                units = session.game.scenario.rules.units
                best_attack = max((unit.attack for unit in units), default=0)
                best_defense = max((unit.defense for unit in units), default=0)
                for index, unit in enumerate(units):
                    score = score_unit(session.game, city, index, 0.0, best_attack=best_attack,
                        best_defense=best_defense, open_city_spots=open_sites, expanding=True,
                        unescorted_settler=False, worker_types=worker_production_types(session.game))
                    rows.append(f"{player.civilization} {unit.name}: {score}")
    return "\n".join(rows)


def known_map_coordinates(game: GameState) -> list[int]:
    if game.observer_mode:
        return [coordinate for tile in game.world.tiles for coordinate in (tile.x, tile.y)]
    return [coordinate for point in game.visibility[game.human_player].known for coordinate in point]


def map_data(session: ConsoleSession) -> tuple[int, int, list[int], list[int], list[int], list[int], int]:
    game = session.game
    terrain = [tile.overlay_terrain for tile in game.world.tiles]
    cities = [value for city in game.cities for value in (city.id, city.owner, city.x, city.y)]
    units = [value for unit in game.units for value in (unit.id, unit.owner, unit.x, unit.y, unit.prototype, 0)]
    known = known_map_coordinates(game)
    return game.world.width, game.world.height, terrain, cities, units, known, game.human_player


def civilization_pedia(session: ConsoleSession, civilization: str) -> str:
    for rule in session.game.scenario.civilizations:
        if rule.name == civilization:
            return rule.civilopedia_entry or default_race(rule.index)
    return ""


def diplomacy_leader(game: GameState, target: int, pedia: PediaIcons) -> dict[str, Json]:
    civilization = game.scenario.civilizations[target]
    race = civilization.civilopedia_entry or default_race(target)
    portrait = game.scenario.portrait_paths.get(civilization.name) or pedia.leader_portrait(race) or ""
    return {
        "name": civilization.name, "leader": civilization.leader, "race": race,
        "era": game.players[target].era, "portrait": portrait,
    }


def diplomacy_contacts(session: ConsoleSession, pedia: PediaIcons) -> str:
    game = session.game
    owner = game.human_player
    contacts: list[dict[str, Json]] = []
    for row in foreign_report(game, owner):
        rival = row.civilization
        contact = diplomacy_leader(game, rival, pedia)
        contact["at_war"] = row.at_war
        contact["locked_war"] = game.diplomacy.locked_war(owner, rival)
        contact["locked_peace"] = game.diplomacy.locked_peace(owner, rival)
        contact["accepts_contact"] = accepts_contact(game, rival, owner)
        contact["can_offer_passage"] = can_offer_right_of_passage(game, owner, rival)
        contacts.append(contact)
    return json.dumps({
        "contacts": contacts,
        "active": session.units.active,
        "turn": game.turn,
        "era": game.players[owner].era,
    })


def minimap_data(session: ConsoleSession) -> tuple[list[int], list[int], list[int], list[int], list[int], bool, bool]:
    game = session.game
    knowledge = game.visibility[game.human_player]
    city_owners = {city.id: city.owner for city in game.cities}
    terrain: list[int] = []
    visibility: list[int] = []
    for tile in game.world.tiles:
        point = (tile.x, tile.y)
        if game.observer_mode:
            terrain.append(12 if is_water(tile) else tile.overlay_terrain)
            visibility.append(2)
        else:
            terrain.append(12 if is_water(tile) else knowledge.known_terrain.get(point, tile.overlay_terrain))
            visibility.append(2 if point in knowledge.known else 1 if point in knowledge.frontier else 0)
    cities = [value for city in game.cities if city.size for value in (city.id, city.owner, city.x, city.y)]
    ownership = [city_owners.get(game.ownership.get((tile.x, tile.y), -1), -1) for tile in game.world.tiles]
    colors = [value for owner, color in player_colors(game.players).items() for value in (owner, color)]
    return terrain, cities, visibility, ownership, colors, game.world.wrap_x, game.world.wrap_y


def _render_intern(strings: list[str], value: str) -> tuple[list[str], float]:
    if value not in strings:
        strings.append(value)
    return strings, float(strings.index(value))


def _render_path_image(strings: list[str], path: str,
                       source: tuple[int, int, int, int], target: tuple[float, float, float, float],
                       shadows: bool = True, pure_alpha: bool = False, border_transparent: bool = False,
                       border_color: int = -1, recolor_border: bool = False) -> tuple[list[str], list[float]]:
    strings, path_index = _render_intern(strings, path)
    command = [
        0.0, target[0], target[1], float(source[0]), float(source[1]), float(source[2]), float(source[3]),
        target[2], target[3], path_index,
        1.0 if shadows else 0.0, 1.0 if pure_alpha else 0.0,
        1.0 if border_transparent else 0.0, float(border_color), 1.0 if recolor_border else 0.0, 0.0,
    ]
    return strings, command


def _render_texture(textures: dict[str, Json], key: str,
                    path_key: str = "path") -> tuple[str, tuple[int, int, int, int], bool, bool, bool]:
    parts = key.split(".")
    root = parts[0]
    if root not in textures:
        raise ValueError(f"Texture config not found: {key}")
    entry = textures[root]
    for part in parts[1:]:
        if not isinstance(entry, dict) or part not in entry:
            raise ValueError(f"Texture config not found: {key}")
        entry = entry[part]
    crop = (0, 0, 0, 0)
    shadows = True
    pure_alpha = False
    border_transparent = False
    if isinstance(entry, str):
        return entry, crop, shadows, pure_alpha, border_transparent
    if not isinstance(entry, dict):
        raise ValueError(f"Invalid texture descriptor: {key}")  # noqa: TRY004
    path = entry.get(path_key)
    if not isinstance(path, str):
        extra = entry.get("extra_data")
        if isinstance(extra, dict):
            path = extra.get(path_key)
    if not isinstance(path, str):
        raise ValueError(f"Missing texture path: {key}")  # noqa: TRY004
    region = entry.get("crop_region")
    if isinstance(region, list) and len(region) == 4 and all(isinstance(value, int) for value in region):
        crop = (region[0], region[1], region[2], region[3])
    shadows_value = entry.get("shadows", True)
    pure_alpha_value = entry.get("pure_alpha", False)
    if not isinstance(shadows_value, bool) or not isinstance(pure_alpha_value, bool):
        raise ValueError(f"Invalid texture flags: {key}")  # noqa: TRY004
    shadows = shadows_value
    pure_alpha = pure_alpha_value
    return path, crop, shadows, pure_alpha, border_transparent


def _render_image(strings: list[str], textures: dict[str, Json], key: str,
                  source: tuple[int, int, int, int], target: tuple[float, float, float, float],
                  border_color: int = -1, path_key: str = "path") -> tuple[list[str], list[float]]:
    path, crop, shadows, pure_alpha, border_transparent = _render_texture(textures, key, path_key)
    combined = (crop[0] + source[0], crop[1] + source[1], source[2], source[3])
    return _render_path_image(strings, path, combined, target, shadows, pure_alpha,
                              border_transparent or border_color >= 0, border_color, border_color >= 0)


def _render_rect(rect: tuple[float, float, float, float], color: int,
                 filled: bool = True, line_width: float = 1.0) -> list[float]:
    return [3.0, rect[0], rect[1], 0.0, 0.0, 0.0, 0.0, rect[2], rect[3],
            -1.0, float(color), 1.0 if filled else 0.0, line_width, 0.0, 0.0, 0.0]


def palace_catalog(raw: bytes) -> tuple[PalaceCulture, ...]:
    return parse_palace(decode_civ3_text(raw, errors="strict"))


def palace_choices(culture: PalaceCulture, occupied: list[int]) -> list[PalaceBuilding]:
    return available_palace_buildings(culture, set(occupied))


def victory_details(game: GameState, winner: VictoryResult) -> dict[str, Json]:
    alliance = victory_alliance(game, winner.owner)
    human_won = winner.owner == game.human_player or (
        alliance is not None and alliance == victory_alliance(game, game.human_player))
    kind = winner.kind.value.replace("_", " ") if winner.kind is not None else "score"
    return {"name": victory_name(game, winner.owner), "kind": kind, "turn": winner.turn,
            "human_won": human_won}


def victory_interface(session: ConsoleSession) -> str:
    game = session.game
    owner = game.human_player
    report = victory_report(game, owner)
    return json.dumps({
        "civilization": report.civilization,
        "sections": [(section.title, section.rows) for section in report.sections],
        "space_race": spaceship_progress(game, owner),
        "can_launch": session.units.active and can_launch_spaceship(game, owner),
    })


type AdvisorRow = tuple[str, str, int]
type AdvisorSection = tuple[str, list[AdvisorRow]]


def advisor_interface(session: ConsoleSession, page: str, tab: str) -> str:
    return advisor_interface_with_art(session, page, tab, PediaIcons())


def advisor_interface_with_art(session: ConsoleSession, page: str, tab: str, pedia: PediaIcons) -> str:
    game = session.game
    owner = game.human_player
    era = game.players[owner].era
    rows: list[AdvisorRow] = []
    sections: list[AdvisorSection] = []
    if page == "dawn":
        player = game.players[owner]
        home_civilization = game.scenario.civilizations[owner]
        technologies = [game.scenario.rules.technologies[index].name for index in sorted(player.known_technologies)]
        return json.dumps({
            "leader": home_civilization.leader, "civilization": home_civilization.name,
            "date": game.scenario.options.calendar.display(game.turn),
            "traits": list(home_civilization.traits), "technologies": technologies,
        })
    if page == "war-order":
        war_arguments = tab.split()
        return war_order_quote(session, war_arguments[0], int(war_arguments[1]), int(war_arguments[2]))
    if page == "science":
        return science_advisor_data(session, int(tab), pedia)
    if page == "diplomacy":
        return diplomacy_contacts(session, pedia)
    if page == "diplomacy-leader":
        for target_civilization in game.scenario.civilizations:
            if target_civilization.name == tab:
                return json.dumps(diplomacy_leader(game, target_civilization.index, pedia))
        return "{}"
    if page == "research-prompt":
        return research_prompt_data(session)
    if page == "domestic":
        return domestic_advisor_data(session)
    if page == "special-orders":
        return special_unit_orders(session)
    if page == "worker-orders":
        return worker_orders_interface(session)
    if page == "unit-order":
        arguments = tab.split()
        action, order_job = arguments[0], int(arguments[1])
        token, detail = unit_order_quote(session, action, order_job)
        detail["token"] = token
        return json.dumps(detail)
    if page == "rebase":
        return rebase_interface(session)
    if page == "wonders":
        rows = [(line, "", -1) for line in world_report(game, owner, "WondersView")]
    elif page == "demographics":
        cities, civilization = demographics_report(game, owner)
        sections = [(cities[0], [(line, "", -1) for line in cities[1:]]),
                    (civilization[0], [(line, "", -1) for line in civilization[1:]])]
    elif page == "military":
        military = military_report(game, owner)
        era_id = game.scenario.era_identifier(era)
        rows = [(unit.name, f"× {unit.count}",
                 unit_icon_index(game.scenario.rules.units[unit.prototype], pedia, era=era_id))
                for unit in military.units]
        support = military.support
        sections.append(("Unit Support", [
            ("Total units", str(support.total), -1), ("Free support", str(support.allowed), -1),
            ("Cost", f"{support.cost} gold per turn", -1),
        ]))
    elif page == "trade":
        for resource in resource_report(game, owner):
            category = "Luxury" if resource.luxury else "Strategic"
            value = f"{category} · {resource.controlled} in borders · {resource.connected} at capital"
            rows.append((resource.name, value, game.scenario.rules.resources[resource.resource].icon))
    elif page == "culture":
        rows = [(city.name, f"{city.culture} culture · +{city.per_turn} per turn", -1)
                for city in culture_report(game, owner)]
    elif page == "foreign":
        if tab == "trades":
            for deal in foreign_deals_report(game, owner):
                item = f"{deal.item} · {deal.status}" if deal.status else deal.item
                rows.append((deal.nation, f"{deal.direction.capitalize()} · {item}", -1))
        else:
            for rival in foreign_report(game, owner):
                details = rival.leader
                if tab == "treaties":
                    terms = ["At war" if rival.at_war else "At peace"]
                    if rival.right_of_passage:
                        terms.append("Right of passage")
                    if rival.mutual_protection:
                        terms.append("Mutual protection pact")
                    details = " · ".join(terms)
                rows.append((rival.name, details, -1))
    else:
        raise ValueError(f"Unknown advisor report: {page}")
    return json.dumps({"era": era, "sections": sections, "rows": rows})


def domestic_advisor_data(session: ConsoleSession) -> str:
    game = session.game
    owner = game.human_player
    player = game.players[owner]
    rules = game.scenario.rules
    report = domestic_report(game, owner)
    commerce = report.commerce
    research = "No research selected"
    if player.researching is not None:
        turns = estimate_research_turns(game, player, player.researching, beakers_per_turn=commerce.beakers)
        status = "Stalled" if turns is None else f"{turns} turns"
        research = f"{rules.technologies[player.researching].name} · {status}"
    cities: list[dict[str, Json]] = []
    for city in report.cities:
        residents = [(citizen, int(mood), rules.citizens[citizen].default_citizen,
                      rules.citizens[citizen].singular_name) for citizen, mood in city.residents]
        cities.append({
            "id": city.id, "name": city.name, "production": city.production_caption, "residents": residents,
            "food": [city.food.consumed, city.food.surplus], "shields": [city.production.lost, city.production.useful],
            "commerce": [city.corrupted, city.useful_commerce], "maintenance": city.maintenance,
            "mood": [city.happy, city.content], "science": city.beakers, "tax": city.taxes,
        })
    governments = [(index, rules.governments[index].name) for index in available_governments(game, owner)]
    return json.dumps({
        "turn": game.turn, "era": player.era, "editable": not game.observer_mode and session.units.active,
        "treasury": report.treasury, "net": commerce.net_gold, "income": report.income, "expenses": report.expenses,
        "income_rows": [report.city_income, commerce.specialist_taxes, commerce.from_other_civilizations, commerce.interest],
        "expense_rows": [commerce.beakers, commerce.happiness, commerce.corrupted, commerce.maintenance,
                         commerce.unit_support, commerce.to_other_civilizations],
        "science": report.science_rate, "luxury": report.luxury_rate, "tax": player.tax_rate, "research": research,
        "government": report.government, "governments": governments,
        "transition": bool(rules.governments[player.government].transition_type),
        "anarchy_left": max(0, player.anarchy_until - game.turn), "cities": cities,
    })


def research_prompt_data(session: ConsoleSession) -> str:
    game = session.game
    research = session.research
    request = research.open()
    player = research.player(request)
    beakers = 0 if request.free else player_commerce(game, player).beakers
    choices: list[dict[str, Json]] = []
    for technology in research.immediate_options(request):
        turns = None if request.free else estimate_research_turns(game, player, technology, beakers_per_turn=beakers)
        choices.append({"id": technology, "name": game.scenario.rules.technologies[technology].name, "turns": turns})
    return json.dumps({"turn": request.turn, "free": player.free_technologies, "era": player.era, "choices": choices})


def science_advisor_data(session: ConsoleSession, era: int, pedia: PediaIcons) -> str:
    game = session.game
    player = game.players[game.human_player]
    rules = game.scenario.rules
    era_count = game.scenario.era_count
    era = max(0, min(era_count - 1, player.era if era < 0 else era))
    can_choose = not game.observer_mode and session.units.active
    choices = [(index, tech.name) for index, tech in enumerate(rules.technologies)
               if can_choose and tech.era <= player.era and index not in player.known_technologies]
    cards: list[dict[str, Json]] = []
    era_id = game.scenario.era_identifier(player.era)
    for card in science_report(game, game.human_player, era):
        technology = rules.technologies[card.index]
        effects: list[tuple[str, str, int, str]] = []
        for effect in card.effects:
            icon = -1
            action = ""
            if effect.kind == "unit":
                icon = unit_icon_index(rules.units[effect.index], pedia, era=era_id)
            elif effect.kind == "building" or effect.kind == "obsolete":
                building = rules.buildings[effect.index]
                icon = building.icon_row
                if icon < 0:
                    icon = pedia.building_row(building.civilopedia_entry, effect.index)
            elif effect.kind == "resource":
                icon = rules.resources[effect.index].icon
            elif effect.kind == "worker":
                action = WORKER_BUTTONS.get(order_key(rules.worker_jobs[effect.index]), "")
            effects.append((effect.kind, effect.name, icon, action))
        cards.append({
            "id": card.index, "name": card.name, "caption": card.caption, "key": card.civilopedia,
            "x": card.x, "y": card.y, "state": card.state.value, "size": card.size_key,
            "optional": card.optional, "tooltip": card.tooltip,
            "icon": pedia.technology_icons.get(card.civilopedia, technology.small_icon_path),
            "effects": effects, "selectable": can_choose and era <= player.era and card.index not in player.known_technologies,
        })
    current = "None" if player.researching is None else rules.technologies[player.researching].name
    return json.dumps({
        "era": era, "era_count": era_count, "player_era": player.era, "turn": game.turn,
        "current": current, "current_id": player.researching, "free": player.free_technologies,
        "choices": choices, "queue": player.research_queue, "cards": cards,
    })


def worker_orders_interface(session: ConsoleSession) -> str:
    controls = session.units
    jobs = session.game.scenario.rules.worker_jobs
    rows = [(choice.job, choice.name, -1 if choice.turns is None else choice.turns, order_key(jobs[choice.job]),
             WORKER_BUTTONS.get(order_key(jobs[choice.job]), "")) for choice in controls.worker_choices()]
    unit = controls.current()
    return json.dumps({"orders": rows, "working": unit is not None and unit.worker_job is not None})


def rebase_interface(session: ConsoleSession) -> str:
    controls = session.units
    unit = controls.current()
    if not controls.active or unit is None:
        raise ValueError("Select an aircraft during your turn")
    game = session.game
    targets = [(tile.x, tile.y, base.name) for tile, base in rebase_options(game, unit)]
    return json.dumps({"turn": game.turn, "unit": unit.id, "targets": targets})


def transport_interface(session: ConsoleSession) -> dict[str, Json]:
    controls = session.units
    roster = controls.transport_roster()
    choices = controls.boarding_options()
    action = controls.transport_order()
    if not roster and not choices:
        return {}
    capacity = session.game.scenario.rules.units[roster[0].prototype].capacity if roster else 0
    return {
        "capacity": capacity, "action": action,
        "members": [(unit.id, unit.name, unit.x, unit.y) for unit in roster],
        "choices": [(unit.id, f"{unit.name} · #{unit.id}") for unit in choices],
    }


def unit_interface_data(session: ConsoleSession) -> str:
    """Expose the authoritative selection and available unit commands to the native HUD."""
    game = session.game
    controls = session.units
    unit = controls.current()
    player = game.players[game.human_player]
    research_needed = player.researching is None or player.free_technologies > 0
    government_needed = bool(game.scenario.rules.governments[player.government].transition_type) and game.turn >= player.anarchy_until
    observer_ready = game.automating_player and not game.game_over and session.controller.human_turn is not None
    winner = game.winner
    result: dict[str, Json] = victory_details(game, winner) if winner is not None else {}
    data: dict[str, object] = {
        "active": controls.active,
        "observer": game.automating_player,
        "autopilot": game.autopilot_mode,
        "harbor_trade": game.harbor_trade is not None,
        "observer_ready": observer_ready,
        "turn": game.turn,
        "research_needed": research_needed,
        "government_needed": government_needed,
        "victory": result,
        "selected": -1,
        "available": len(controls.available_units()),
    }
    if game.harbor_trade is not None:
        data["harbor_advice"] = advice_summary(game)
    if unit is None:
        return json.dumps(data)
    prototype = game.scenario.rules.units[unit.prototype]
    data = {
        **data,
        "selected": unit.id,
        "available": len(controls.available_units()),
        "name": unit.name,
        "status_text": selected_unit_status(game, unit),
        "prototype": unit.prototype,
        "x": unit.x,
        "y": unit.y,
        "hp": unit.hit_points,
        "max_hp": max_hit_points(game, unit),
        "moves": unit.movement_remaining,
        "can_go_to": controls.can_go_to(),
        "stack": sum(other.owner == unit.owner and (other.x, other.y) == (unit.x, unit.y)
                     and other.hit_points > 0 and other.transported_by is None for other in game.units),
        "fortified": unit.fortified,
        "automating": unit.automating,
        "exploring": unit.exploring,
        "worker_job": (game.scenario.rules.worker_jobs[unit.worker_job].name
                       if unit.worker_job is not None else ""),
        "can_found": controls.can_found(),
        "will_found_village": game.will_found_village(unit.owner),
        "has_special_orders": controls.active and (bool(prototype.orders & (UnitOrder.UPGRADE_UNIT | UnitOrder.PILLAGE | UnitOrder.JOIN_CITY))
                                                   or bool(prototype.upgrade_branches) or game.scenario.flag_capture_rules is not None),
        "can_work": controls.active and (prototype.worker_jobs is not None or bool(prototype.orders & WORKER_ORDERS)),
        "can_bombard": can_bombard(game, unit),
        "can_rebase": can_rebase(game, unit),
        "transport": transport_interface(session),
        "can_wait": unit in controls.available_units(),
        "can_fortify": bool(prototype.orders & UnitOrder.FORTIFY),
        "can_disband": bool(prototype.orders & UnitOrder.DISBAND),
        "can_automate": can_automate_worker(prototype),
        "can_explore": bool(prototype.orders & UnitOrder.EXPLORE),
    }
    return json.dumps(data)


def city_interface_data(session: ConsoleSession, city_id: int) -> str:
    """Serialize the native city screen without duplicating economy rules in GDScript."""
    return city_interface_with_art(session, city_id, PediaIcons(), True)


def city_interface_with_art(session: ConsoleSession, city_id: int, pedia: PediaIcons, standalone: bool) -> str:
    game = session.game
    city = next((item for item in game.cities if item.id == city_id), None)
    if city is None:
        raise ValueError(f"Unknown city: {city_id}")
    rules = game.scenario.rules
    player = game.players[city.owner]
    village = game.uses_village_economy(city)
    hydro = Hydrology.from_world(game.world)
    corruption = corruption_levels(game)[city.id]
    food = city_food(game, city, hydro)
    production = city_production(game, city, corruption, hydro)
    commerce = city_commerce(game, city, corruption, hydro)
    buildings = effective_buildings(city, game.cities, game.players, game.world, rules)
    granary = any(rules.buildings[item.building].effects & BuildingEffect.DOUBLES_CITY_GROWTH_RATE for item in buildings)
    retained = food.food_box // 2 if granary and city.food_stored >= food.food_box // 2 else 0
    growth = forecast_growth(game, city, food, hydro)
    culture = building_culture_rate(buildings, rules, game.year)
    resources = TradeNetwork(game, owner=city.owner).resources_available(city)
    production_name = "Wealth" if city.producing_inflow is not None else "None"
    production_kind = "wealth" if city.producing_inflow is not None else "none"
    production_icon = -1
    production_index = -1
    production_art = ""
    era = game.scenario.era_identifier(player.era)
    if city.producing_unit is not None:
        prototype = rules.units[city.producing_unit]
        production_name = prototype.name
        production_kind = "unit"
        production_icon = prototype.icon
        production_index = city.producing_unit
        production_art = (replacement_art(prototype.name) if standalone
                          else original_prototype_art(prototype, pedia, era))
    elif city.producing_building is not None:
        building = rules.buildings[city.producing_building]
        production_name = building.name
        production_kind = "building"
        production_icon = building.icon_row if building.icon_row >= 0 else pedia.building_row(
            building.civilopedia_entry, city.producing_building)
        production_index = city.producing_building
    missing: list[str] = []
    if game.harbor_trade is not None:
        from openciv3.city_production import queued_resource_requirements
        missing = [rules.resources[index].name for index in queued_resource_requirements(game, city)
                   if not resources.get(index)]
    request = CityRequest(city.id, game.turn)
    options = session.cities.options(request)
    labels = session.cities.production_labels(request, options)
    choices: list[dict[str, object]] = []
    for option, label in zip(options, labels):
        icon = -1
        art = ""
        if option.kind == "unit":
            prototype = rules.units[option.index]
            icon = prototype.icon
            art = replacement_art(prototype.name) if standalone else original_prototype_art(prototype, pedia, era)
        elif option.kind == "building":
            building = rules.buildings[option.index]
            icon = building.icon_row if building.icon_row >= 0 else pedia.building_row(
                building.civilopedia_entry, option.index)
        choices.append({"name": option.name, "kind": option.kind, "index": option.index,
                        "icon": icon, "art": art, "turns": "" if option.kind == "wealth" else label.split(" · ")[-1],
                        "details": label})
    inventory: list[dict[str, object]] = []
    for item in buildings:
        building = rules.buildings[item.building]
        icon = building.icon_row if building.icon_row >= 0 else pedia.building_row(
            building.civilopedia_entry, item.building)
        turns = turns_until_building_unit(game, city, item) if item in city.buildings else None
        unit_name = rules.units[building.unit_produced].name if turns is not None else ""
        inventory.append({"name": building.name, "icon": icon, "unit": unit_name, "unit_turns": turns})
    garrison = [unit for unit in game.units if unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
                and unit.hit_points > 0]
    garrison_names = {unit.id: unit.name for unit in garrison}
    data: dict[str, object] = {
        "id": city.id,
        "turn": game.turn,
        "name": city.name,
        "x": city.x,
        "y": city.y,
        "owner": city.owner,
        "era": player.era,
        "date": game.scenario.options.calendar.display(game.turn),
        "gold": player.gold,
        "government": rules.governments[player.government].name,
        "population": city.size,
        "disorder": city.disorder,
        "is_village": city.is_village,
        "culture": city.culture.get(city.owner, 0),
        "culture_per_turn": culture,
        "culture_target": 10 ** expansion_level(city),
        "buildings": inventory,
        "resources": [
            {"name": rules.resources[index].name, "icon": rules.resources[index].icon,
             "kind": rules.resources[index].kind, "count": count}
            for index, count in resources.items() if rules.resources[index].kind != ResourceKind.BONUS
        ],
        "production": {
            "name": production_name, "kind": production_kind, "icon": production_icon,
            "index": production_index, "art": production_art,
            "gross": production.gross, "useful": production.useful, "lost": production.lost,
            "stored": city.shields_stored, "cost": production.cost, "turns": None if missing else production.turns,
            "missing_resources": missing,
            "population_needed": production.population_needed,
        },
        "production_choices": choices,
        "food": {
            "produced": food.produced, "consumed": food.consumed, "surplus": food.surplus,
            "stored": city.food_stored, "box": food.food_box, "turns": growth.turns,
            "retained": retained, "blocked_by_size": growth.blocked_by_size, "population_gain": growth.population_gain,
            "village_limit": VILLAGE_POPULATION_LIMIT if city.is_village else None,
        },
        "commerce": {
            "taxes": commerce.taxes, "beakers": commerce.beakers, "happiness": commerce.happiness,
            "corrupted": commerce.corrupted, "wealth": commerce.wealth,
            "maintenance": city_maintenance(game, city), "tourism": commerce.tourism,
            "science_rate": 0 if village else player.science_rate, "luxury_rate": 0 if village else player.luxury_rate,
        },
        "residents": [
            {"name": rules.citizens[resident.citizen_type].singular_name,
             "default": rules.citizens[resident.citizen_type].default_citizen,
             "citizen_type": resident.citizen_type, "mood": resident.mood, "tile": resident.tile_worked,
             "effects": [
                 rules.citizens[resident.citizen_type].luxuries,
                 rules.citizens[resident.citizen_type].taxes,
                 0 if village else rules.citizens[resident.citizen_type].research,
                 rules.citizens[resident.citizen_type].corruption,
                 0 if village else rules.citizens[resident.citizen_type].construction,
             ]}
            for resident in city.residents
        ],
        "garrison": [
            {"name": unit.name, "icon": unit_icon_index(rules.units[unit.prototype], pedia, era=era),
             "hp": unit.hit_points, "max_hp": max_hit_points(game, unit),
             "movement": unit.movement_remaining, "fortified": unit.fortified,
             "description": describe_stack_unit(game, unit),
             "aboard": garrison_names.get(unit.transported_by, "") if unit.transported_by is not None else ""}
            for unit in garrison
        ],
    }
    return json.dumps(data)


def city_plot_data(session: ConsoleSession, city_id: int) -> str:
    """City terrain and yields for the shared renderer."""
    game = session.game
    city = session.cities.city(CityRequest(city_id, game.turn))
    world = game.world
    hydro = Hydrology.from_world(world)
    center = world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError("City is outside the map")
    occupied: set[tuple[int, int]] = set()
    for neighbor in game.cities:
        if neighbor.id != city.id:
            for resident in neighbor.residents:
                if resident.tile_worked is not None:
                    occupied.add(resident.tile_worked)
    actual = {(tile.x, tile.y): value for tile, value in worked_tile_yields(game, city, hydro)}
    government = game.scenario.rules.governments[game.players[city.owner].government]
    full = {(tile.x, tile.y): value for tile, value in
            worked_tile_yields(game, city, hydro, apply_tile_penalty=False)} if government.tile_penalty else actual
    plots: list[tuple[int, int, bool, bool, list[int]]] = []
    tiles: list[Tile] = [center]
    for workable in workable_tiles(game, city):
        tiles.append(workable)
    for tile in tiles:
        point = tile.x, tile.y
        amounts: list[int] = []
        if point in actual:
            value, maximum = actual[point], full[point]
            amounts = [value.food, value.shields, value.commerce, maximum.food - value.food,
                       maximum.shields - value.shields, maximum.commerce - value.commerce]
        plots.append((tile.x, tile.y, point in occupied, bool(tile.overlays & Overlay.POLLUTION), amounts))
    return json.dumps((world.width, world.height, world.wrap_x, world.wrap_y, plots))


def riot_warning(session: ConsoleSession) -> str:
    game = session.game
    human = session.controller.human_turn
    if human is None or human.defeated or game.automating_player:
        return "{}"
    city = first_ungovernable_city(game, human.owner)
    if city is None:
        return "{}"
    return json.dumps({"name": city.name, "x": city.x, "y": city.y,
                       "era": game.players[human.owner].era, "turn": human.turn})


def map_options_report(session: ConsoleSession) -> str:
    game = session.game
    world = game.world
    size = game.scenario.world_size
    wrapping = "both axes" if world.wrap_x and world.wrap_y else (
        "horizontal" if world.wrap_x else "vertical" if world.wrap_y else "none")
    return (f"Map: {world.width} × {world.height}\nWorld size: {size.name if size is not None else 'Custom'}\n"
            f"Wrapping: {wrapping}\nWorld seed: {game.seed}\nDifficulty: {game.scenario.selected_difficulty}")


def render_data(session: ConsoleSession, camera_x: float, camera_y: float, zoom: float,
                viewport_width: float, viewport_height: float, selected: int,
                worked_city: int = -1, show_grid: bool = False,
                reveal_resources: bool = False, bombard_mode: bool = False,
                inspection: TerrainInspection | None = None) -> tuple[list[float], list[str]]:
    """Produce the ordered map draw plan for the standalone campaign."""
    return render_data_with_art(session, camera_x, camera_y, zoom, viewport_width, viewport_height,
                                selected, worked_city, PediaIcons(), True, show_grid, reveal_resources, bombard_mode, inspection)


def render_data_with_art(session: ConsoleSession, camera_x: float, camera_y: float, zoom: float,
                         viewport_width: float, viewport_height: float, selected: int,
                         worked_city: int, pedia: PediaIcons, standalone: bool,
                         show_grid: bool = False, reveal_resources: bool = False, bombard_mode: bool = False,
                         inspection: TerrainInspection | None = None) -> tuple[list[float], list[str]]:
    game = session.game
    world = game.world
    camera = MapCamera(world.width, world.height, world.wrap_x, world.wrap_y,
                       viewport_width, viewport_height, camera_x, camera_y, zoom)
    covered: frozenset[TilePoint] = frozenset()
    labels_covered: frozenset[TilePoint] = frozenset()
    fog_focus: TilePoint | None = None
    if inspection is not None:
        fog_focus = inspection[0]
        anchor = inspection[1]
        covered, labels_covered = tile_info_coverage(camera, anchor[0], anchor[1])
    knowledge = revealed_knowledge(world) if game.observer_mode else game.visibility[game.human_player]
    textures = read_object(Path("GameModes/civ3/textures.json"))
    commands: list[float] = []
    strings: list[str] = []
    base_paths = ("Art/Terrain/xtgc.pcx", "Art/Terrain/xpgc.pcx", "Art/Terrain/xdgc.pcx",
                  "Art/Terrain/xdpc.pcx", "Art/Terrain/xdgp.pcx", "Art/Terrain/xggc.pcx",
                  "Art/Terrain/wCSO.pcx", "Art/Terrain/wSSS.pcx", "Art/Terrain/wOOO.pcx")
    for draw in terrain_draws(world, camera, knowledge.known):
        strings, command = _render_path_image(
            strings, base_paths[draw.sheet], crop_region("terrain", draw.sprite),
            (draw.x, draw.y, 128 * zoom * 1.001, 64 * zoom * 1.001), shadows=False)
        commands.extend(command)
    for river in river_draws(world, camera, knowledge.known):
        strings, command = _render_image(
            strings, textures, river.texture, (river.sprite % 4 * 128, river.sprite // 4 * 64, 128, 64),
            (river.x, river.y, 128 * zoom, 64 * zoom))
        commands.extend(command)
    for feature in feature_draws(world, camera, knowledge.known, known_terrain=knowledge.known_terrain):
        sprite = feature.sprite
        strings, command = _render_image(
            strings, textures, sprite.texture, (sprite.column * 128, sprite.row * sprite.height, 128, sprite.height),
            (feature.x, feature.y, 128 * zoom, sprite.height * zoom))
        commands.extend(command)
    for improvement in improvement_draws(world, camera, game.seed, knowledge.known_overlays,
                                         {(city.x, city.y) for city in game.cities},
                                         ruins=frozenset(knowledge.known_ruins), show_installations=True,
                                         draw_order=game.scenario.rules.global_rules[0].improvement_draw_order):
        source = improvement.source
        target = (improvement.x, improvement.y, source[2] * zoom, source[3] * zoom)
        if improvement.texture == COBBLESTONE_TEXTURE:
            strings, command = _render_path_image(strings, COBBLESTONE_TEXTURE, source, target, shadows=False)
        else:
            strings, command = _render_image(strings, textures, improvement.texture, source, target)
        commands.extend(command)
    for resource in resource_draws(world, camera, game.scenario.rules.resources,
                                   game.players[game.human_player].known_technologies, knowledge.known,
                                   show_undiscovered=reveal_resources or game.observer_mode):
        source = crop_region("resource", resource.icon)
        strings, command = _render_image(
            strings, textures, "resources.large", source, (resource.x, resource.y, 50 * zoom, 50 * zoom))
        commands.extend(command)
    if game.scenario.options.victory_flags & (VICTORY_POINT_SCORING | REVERSE_CAPTURE_THE_FLAG):
        for marker_tile, marker_x, marker_y in camera.visible_tiles(world):
            if marker_tile.victory_point and (marker_tile.x, marker_tile.y) in knowledge.known:
                marker_sx, marker_sy = camera.screen_position(marker_x, marker_y)
                commands.extend([7.0, marker_sx, marker_sy - 16 * zoom, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                                 -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, zoom])
    colors = player_colors(game.players)
    for border in border_draws(world, camera, game.cities, game.ownership, knowledge.known):
        source = crop_region("border", int(border.hilly), kind=border.direction)
        color = colors[border.owner]
        strings, command = _render_image(
            strings, textures, "borders", source,
            (border.x, border.y, 128 * zoom, 72 * zoom), border_color=color)
        commands.extend(command)
    if worked_city >= 0:
        city = next((item for item in game.cities if item.id == worked_city), None)
        if city is None:
            raise ValueError(f"Unknown city: {worked_city}")
        for resident in city.residents:
            tile = resident.tile_worked
            if tile is None:
                continue
            x, y = camera.screen_position(tile[0], tile[1])
            commands.extend([4.0, x, y, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                             -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, zoom])
    cities = city_draws(game, camera, observer=game.observer_mode, covered=covered)
    labels = city_labels(game, city_ids=frozenset(draw.city for draw in cities))
    city_owners = {city.id: city.owner for city in game.cities}
    disordered = {city.id for city in game.cities if city.disorder}
    for city_draw in cities:
        details = city_draw.graphics
        source = crop_region("city", 0 if details.walls else details.size_rank, details.era)
        strings, command = _render_image(
            strings, textures, "cities", source,
            (city_draw.x, city_draw.y, 166 * zoom, 95 * zoom),
            path_key="wallsPath" if details.walls else "path")
        commands.extend(command)
    for city_draw in cities:
        if not labels_covered or camera.pick(city_draw.x + 83 * zoom, city_draw.y + 47.5 * zoom) not in labels_covered:
            label = labels[city_draw.city]
            for value in (label.name, label.production, label.population):
                if value not in strings:
                    strings.append(value)
            name_index = float(strings.index(label.name))
            production_index = float(strings.index(label.production))
            population_index = float(strings.index(label.population))
            commands.extend([
                2.0, city_draw.x + 83 * zoom, city_draw.y + (47.5 + 24) * zoom,
                0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                name_index, production_index, population_index, float(colors[city_owners[city_draw.city]]),
                1.0 if label.starving else 0.0, 1.0 if label.capital else 0.0, zoom,
            ])
        if city_draw.city in disordered:
            path, _, _, _, _ = _render_texture(textures, "animations.disorder")
            strings, clip = _render_intern(strings, path)
            commands.extend([
                6.0, city_draw.x + 83 * zoom, city_draw.y + (47.5 - 32) * zoom,
                0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                clip, 0.0, 0.0, 0.0, 0.0, 0.0, zoom,
            ])
    directions = ("SW", "S", "SE", "E", "NE", "N", "NW", "W")
    units = unit_draws(game, camera, pedia, selected=selected, standalone=standalone,
                      observer=game.observer_mode, covered=covered)
    units_by_id = {unit.id: unit for unit in game.units}
    for unit_draw in units:
        unit = units_by_id[unit_draw.unit]
        work_action = (worker_animation(game.scenario.rules.worker_jobs[unit.worker_job])
                       if unit.worker_job is not None else "")
        action = work_action or ("FORTIFY" if unit.fortified else "DEFAULT")
        art_key = unit_draw.art + "|" + action
        if art_key not in strings:
            strings.append(art_key)
        art_index = float(strings.index(art_key))
        commands.extend([
            1.0, unit_draw.x, unit_draw.y, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
            art_index, float(directions.index(facing(unit, world))), float(colors[unit_draw.owner]),
            float(unit_draw.unit), float(selected), float(unit_draw.stack_size), 1.0 if work_action else 0.0,
        ])
    for unit_draw in units:
        first_indicator = len(commands)
        status = indicators(game, units_by_id[unit_draw.unit], unit_draw.x, unit_draw.y, zoom, unit_draw.stack_size)
        if status.background is not None:
            commands.extend(_render_rect(status.background, 0))
        health_color = (status.health_color[0] << 16) | (status.health_color[1] << 8) | status.health_color[2]
        for rect in status.health:
            commands.extend(_render_rect(rect, health_color))
        if status.fortified is not None:
            commands.extend(_render_rect(status.fortified, 0xFFFFFF, filled=False, line_width=status.line_width))
        if status.movement is not None and status.movement_source is not None:
            movement_source = status.movement_source
            source = (int(movement_source[0]), int(movement_source[1]),
                      int(movement_source[2]), int(movement_source[3]))
            strings, command = _render_image(
                strings, textures, "ui.unit_control.movement_indicators", source, status.movement)
            commands.extend(command)
        for rect in status.stack:
            shadow = (rect[0], rect[1] + rect[3], rect[2], rect[3])
            commands.extend(_render_rect(shadow, 0x4B4B4B))
            commands.extend(_render_rect(rect, 0xFFFFFF))
        for offset in range(first_indicator + 15, len(commands), 16):
            commands[offset] = float(unit_draw.unit + 1)
    fog_width = 128
    fog_height = 64
    for fog in fog_draws(world, camera, knowledge.known, knowledge.visible,
                         target=fog_focus, sprite_width=fog_width, sprite_height=fog_height):
        strings, command = _render_image(
            strings, textures, "terrain.fog_of_war", (fog.column * fog_width, fog.row * fog_height, fog_width, fog_height),
            (fog.x, fog.y, fog_width * zoom, fog_height * zoom))
        commands.extend(command)
    if bombard_mode and not game.automating_player:
        firing_unit = units_by_id.get(selected)
        if firing_unit is not None and firing_unit.owner == game.human_player and can_bombard(game, firing_unit):
            attack_range = game.scenario.rules.units[firing_unit.prototype].bombardment_range
            for target_tile, target_x, target_y in camera.visible_tiles(world):
                if distance(world, firing_unit, target_tile) <= attack_range:
                    target_sx, target_sy = camera.screen_position(target_x, target_y)
                    targetable = bombard_target(game, firing_unit, target_tile, check_range=False) is not None
                    commands.extend([8.0, target_sx, target_sy, float(target_tile.x), float(target_tile.y), 0.0, 0.0, 0.0, 0.0,
                                     -1.0, 1.0 if targetable else 0.0, 0.0, 0.0, 0.0, 0.0, zoom])
    if show_grid:
        for visible_tile, x, y in camera.visible_tiles(world):
            if (visible_tile.x, visible_tile.y) in knowledge.known:
                sx, sy = camera.screen_position(x, y)
                commands.extend([5.0, sx, sy, float(visible_tile.x), float(visible_tile.y), 0.0, 0.0, 0.0, 0.0,
                                 -1.0, 0.0, 0.0, 0.0, 0.0, 0.0, zoom])
    return commands, strings
