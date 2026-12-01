"""Owned-session API for the native Godot host, without redundant deep copies."""
import json
from dataclasses import replace
from pathlib import Path
from random import Random

from civ3_ai.barbarian_ai import should_wake
from civ3_ai.civilization_ai import AITradePause
from civ3_ai.production_ai import choose_production, score_unit, worker_production_types
from civ3_ai.settler_locations import count_open_sites, settlement_scores
from openciv3.atlas import crop_region
from openciv3.barbarian_spawning import select_spawn_tile, spawn_barbarians
from openciv3.border_render import border_draws, player_colors
from openciv3.building_effects import culture_rates, effective_buildings
from openciv3.building_rules import BuildingEffect
from openciv3.city_economy import city_commerce, city_food, city_production
from openciv3.city_founding import can_found_city
from openciv3.city_labels import city_labels
from openciv3.city_render import city_draws
from openciv3.corruption import corruption_levels
from openciv3.deal_lifecycle import expire_deals_state, register_deal_state
from openciv3.diplomacy_actions import establish_contact_state
from openciv3.fog_render import fog_draws
from openciv3.game_state import GameState
from openciv3.government_rules import GovernmentRelation
from openciv3.human_cities import CityRequest
from openciv3.hydrology import Hydrology, river_edges
from openciv3.improvement_render import improvement_draws
from openciv3.json_io import Json, read_object
from openciv3.json_rules import decode_standalone_scenario
from openciv3.map_view import MapCamera, terrain_draws
from openciv3.pedia import PediaIcons, default_race
from openciv3.production_eligibility import can_build, can_train
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.resource_render import resource_draws
from openciv3.river_render import river_draws
from openciv3.rules import ResourceKind, TechnologyEffect
from openciv3.scenario_model import TRAITS, PlayerSlot
from openciv3.standalone import replacement_art, standalone_ruleset
from openciv3.terrain_features import feature_draws
from openciv3.trade_network import TradeNetwork
from openciv3.turn_controller import TurnController
from openciv3.unit_animation import facing
from openciv3.unit_indicators import indicators
from openciv3.unit_missions import plan_settler, reserved_settlements
from openciv3.unit_render import unit_draws
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitStrategy
from openciv3.unit_turns import max_hit_points
from openciv3.visibility import unit_sight, update_visibility
from openciv3.worker_rules import worker_job_cost, worker_speed
from openciv3.world import (
    Overlay,
    OwnerKind,
    PlacedCity,
    PlacedUnit,
    StartingLocation,
    Tile,
    WorldMap,
)
from openciv3.yields import Yield, tile_yield

from .session import ConsoleSession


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


def execute(session: ConsoleSession, command: str) -> tuple[ConsoleSession, str]:
    parts = command.split()
    result = ""
    if command == "auto" or command.startswith("auto "):
        result = session.autoplay(int(parts[1]) if len(parts) == 2 else 1, interactive_trade=True)
    else:
        result = session.execute(command)
    if parts and parts[0] in {
        "move", "attack", "bombard", "rebase", "found", "work", "explore", "automate",
        "upgrade", "pillage", "join", "disband", "transport", "fortify", "skip",
    }:
        controls, _ = session.units.after_order_state()
        session._units = controls
    return session, result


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


def selected_unit_id(session: ConsoleSession) -> int:
    unit = session.units.current()
    return unit.id if unit is not None else -1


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
            mission = plan_settler(session.game, unit)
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
            rows.append(f"research={player.civilization} target={player.researching} beakers={player.beakers} "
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
        session.controller.respond_to_trade(accept=False)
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
            unit.previous_x, unit.previous_y = unit.x, unit.y
            unit.x, unit.y = x, y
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


def map_data(session: ConsoleSession) -> tuple[int, int, list[int], list[int], list[int], list[int], int]:
    game = session.game
    terrain = [tile.overlay_terrain for tile in game.world.tiles]
    cities = [value for city in game.cities for value in (city.id, city.owner, city.x, city.y)]
    units = [value for unit in game.units for value in (unit.id, unit.owner, unit.x, unit.y, unit.prototype, 0)]
    known = [coordinate for point in game.visibility[game.human_player].known for coordinate in point]
    return game.world.width, game.world.height, terrain, cities, units, known, game.human_player


def civilization_pedia(session: ConsoleSession, civilization: str) -> str:
    for rule in session.game.scenario.civilizations:
        if rule.name == civilization:
            return rule.civilopedia_entry or default_race(rule.index)
    return ""


def minimap_data(session: ConsoleSession) -> tuple[list[int], list[int], list[int], list[int], list[int], bool, bool]:
    game = session.game
    city_owners = {city.id: city.owner for city in game.cities}
    terrain = [tile.overlay_terrain for tile in game.world.tiles]
    cities = [value for city in game.cities if city.size for value in (city.id, city.owner, city.x, city.y)]
    known = [coordinate for point in game.visibility[game.human_player].known for coordinate in point]
    ownership = [city_owners.get(game.ownership.get((tile.x, tile.y), -1), -1) for tile in game.world.tiles]
    colors = [value for owner, color in player_colors(game.players).items() for value in (owner, color)]
    return terrain, cities, known, ownership, colors, game.world.wrap_x, game.world.wrap_y


def _render_intern(strings: list[str], value: str) -> tuple[list[str], float]:
    if value not in strings:
        strings.append(value)
    return strings, float(strings.index(value))


def _render_path_image(commands: list[float], strings: list[str], path: str,
                       source: tuple[int, int, int, int], target: tuple[float, float, float, float],
                       shadows: bool = True, pure_alpha: bool = False, border_transparent: bool = False,
                       border_color: int = -1, recolor_border: bool = False) -> tuple[list[float], list[str]]:
    strings, path_index = _render_intern(strings, path)
    commands.extend([
        0.0, target[0], target[1], float(source[0]), float(source[1]), float(source[2]), float(source[3]),
        target[2], target[3], path_index,
        1.0 if shadows else 0.0, 1.0 if pure_alpha else 0.0,
        1.0 if border_transparent else 0.0, float(border_color), 1.0 if recolor_border else 0.0, 0.0,
    ])
    return commands, strings


def _render_texture(textures: Json, key: str, path_key: str = "path") -> tuple[str, tuple[int, int, int, int], bool, bool, bool]:
    entry = textures
    for part in key.split("."):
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


def _render_image(commands: list[float], strings: list[str], textures: Json, key: str,
                  source: tuple[int, int, int, int], target: tuple[float, float, float, float],
                  border_color: int = -1, path_key: str = "path") -> tuple[list[float], list[str]]:
    path, crop, shadows, pure_alpha, border_transparent = _render_texture(textures, key, path_key)
    combined = (crop[0] + source[0], crop[1] + source[1], source[2], source[3])
    return _render_path_image(commands, strings, path, combined, target, shadows, pure_alpha,
                              border_transparent or border_color >= 0, border_color, border_color >= 0)


def _render_rect(commands: list[float], rect: tuple[float, float, float, float], color: int,
                 filled: bool = True, line_width: float = 1.0) -> list[float]:
    commands.extend([3.0, rect[0], rect[1], 0.0, 0.0, 0.0, 0.0, rect[2], rect[3],
                     -1.0, float(color), 1.0 if filled else 0.0, line_width, 0.0, 0.0, 0.0])
    return commands


def unit_interface_data(session: ConsoleSession) -> str:
    """Expose the authoritative selection and available unit commands to the native HUD."""
    game = session.game
    controls = session.units
    unit = controls.current()
    data: dict[str, object] = {
        "active": controls.active,
        "selected": -1,
        "available": len(controls.available_units()),
    }
    if unit is None:
        return json.dumps(data)
    prototype = game.scenario.rules.units[unit.prototype]
    data = {
        "active": controls.active,
        "selected": unit.id,
        "available": len(controls.available_units()),
        "name": unit.name,
        "x": unit.x,
        "y": unit.y,
        "hp": unit.hit_points,
        "max_hp": max_hit_points(game, unit),
        "moves": unit.movement_remaining,
        "stack": sum(other.owner == unit.owner and (other.x, other.y) == (unit.x, unit.y)
                     and other.hit_points > 0 and other.transported_by is None for other in game.units),
        "fortified": unit.fortified,
        "automating": unit.automating,
        "exploring": unit.exploring,
        "worker_job": (game.scenario.rules.worker_jobs[unit.worker_job].name
                       if unit.worker_job is not None else ""),
        "can_found": can_found_city(game, unit),
        "can_wait": unit in controls.available_units(),
        "can_fortify": bool(prototype.orders & UnitOrder.FORTIFY),
        "can_disband": bool(prototype.orders & UnitOrder.DISBAND),
        "can_automate": bool(prototype.orders & UnitOrder.AUTOMATE),
        "can_explore": bool(prototype.orders & UnitOrder.EXPLORE),
    }
    return json.dumps(data)


def city_interface_data(session: ConsoleSession, city_id: int) -> str:
    """Serialize the native city screen without duplicating economy rules in GDScript."""
    game = session.game
    city = next((item for item in game.cities if item.id == city_id), None)
    if city is None:
        raise ValueError(f"Unknown city: {city_id}")
    rules = game.scenario.rules
    player = game.players[city.owner]
    hydro = Hydrology.from_world(game.world)
    corruption = corruption_levels(game)[city.id]
    food = city_food(game, city, hydro)
    production = city_production(game, city, corruption, hydro)
    commerce = city_commerce(game, city, corruption, hydro)
    culture = culture_rates(game.cities, game.players, game.world, rules, game.year)[city.id]
    buildings = effective_buildings(city, game.cities, game.players, game.world, rules)
    resources = TradeNetwork(game, owner=city.owner).resources_available(city)
    production_name = "Wealth" if city.producing_inflow is not None else "None"
    production_kind = "wealth" if city.producing_inflow is not None else "none"
    production_icon = -1
    production_index = -1
    production_art = ""
    if city.producing_unit is not None:
        prototype = rules.units[city.producing_unit]
        production_name = prototype.name
        production_kind = "unit"
        production_icon = prototype.icon
        production_index = city.producing_unit
        production_art = replacement_art(prototype.name)
    elif city.producing_building is not None:
        building = rules.buildings[city.producing_building]
        production_name = building.name
        production_kind = "building"
        production_icon = building.icon_row
        production_index = city.producing_building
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
            art = replacement_art(prototype.name)
        elif option.kind == "building":
            icon = rules.buildings[option.index].icon_row
        choices.append({"name": option.name, "kind": option.kind, "index": option.index,
                        "icon": icon, "art": art, "turns": "" if option.kind == "wealth" else label.split(" · ")[-1],
                        "details": label})
    data: dict[str, object] = {
        "id": city.id,
        "name": city.name,
        "x": city.x,
        "y": city.y,
        "owner": city.owner,
        "era": player.era,
        "date": game.scenario.options.calendar.display(game.turn),
        "gold": player.gold,
        "government": rules.governments[player.government].name,
        "population": city.size,
        "culture": city.culture.get(city.owner, 0),
        "culture_per_turn": culture,
        "culture_target": 10 ** max(1, city.border_level),
        "buildings": [
            {"name": rules.buildings[item.building].name, "icon": rules.buildings[item.building].icon_row}
            for item in buildings
        ],
        "resources": [
            {"name": rules.resources[index].name, "icon": rules.resources[index].icon,
             "kind": rules.resources[index].kind, "count": count}
            for index, count in resources.items() if rules.resources[index].kind != ResourceKind.BONUS
        ],
        "production": {
            "name": production_name, "kind": production_kind, "icon": production_icon,
            "index": production_index, "art": production_art,
            "gross": production.gross, "useful": production.useful, "lost": production.lost,
            "stored": city.shields_stored, "cost": production.cost, "turns": production.turns,
        },
        "production_choices": choices,
        "food": {
            "produced": food.produced, "consumed": food.consumed, "surplus": food.surplus,
            "stored": city.food_stored, "box": food.food_box, "turns": food.turns,
        },
        "commerce": {
            "taxes": commerce.taxes, "beakers": commerce.beakers, "happiness": commerce.happiness,
            "corrupted": commerce.corrupted, "wealth": commerce.wealth,
            "science_rate": player.science_rate, "luxury_rate": player.luxury_rate,
        },
        "residents": [
            {"name": rules.citizens[resident.citizen_type].singular_name,
             "default": rules.citizens[resident.citizen_type].default_citizen,
             "citizen_type": resident.citizen_type, "mood": resident.mood,
             "tile": resident.tile_worked}
            for resident in city.residents
        ],
        "garrison": [
            {"name": unit.name, "icon": rules.units[unit.prototype].icon,
             "hp": unit.hit_points, "max_hp": max_hit_points(game, unit),
             "movement": unit.movement_remaining, "fortified": unit.fortified}
            for unit in game.units
            if unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
            and unit.transported_by is None and unit.hit_points > 0
        ],
    }
    return json.dumps(data)


def render_data(session: ConsoleSession, camera_x: float, camera_y: float, zoom: float,
                viewport_width: float, viewport_height: float, selected: int,
                worked_city: int = -1) -> tuple[list[float], list[str]]:
    """Produce the same ordered map draw plan as the Python Godot renderer."""
    game = session.game
    world = game.world
    camera = MapCamera(world.width, world.height, world.wrap_x, world.wrap_y,
                       viewport_width, viewport_height, camera_x, camera_y, zoom)
    knowledge = game.visibility[game.human_player]
    textures = read_object(Path("GameModes/civ3/textures.json"))
    commands: list[float] = []
    strings: list[str] = []
    base_paths = ("Art/Terrain/xtgc.pcx", "Art/Terrain/xpgc.pcx", "Art/Terrain/xdgc.pcx",
                  "Art/Terrain/xdpc.pcx", "Art/Terrain/xdgp.pcx", "Art/Terrain/xggc.pcx",
                  "Art/Terrain/wCSO.pcx", "Art/Terrain/wSSS.pcx", "Art/Terrain/wOOO.pcx")
    for draw in terrain_draws(world, camera, knowledge.known):
        commands, strings = _render_path_image(commands, strings, base_paths[draw.sheet], crop_region("terrain", draw.sprite),
                           (draw.x, draw.y, 128 * zoom * 1.001, 64 * zoom * 1.001), shadows=False)
    for river in river_draws(world, camera, knowledge.known):
        commands, strings = _render_image(commands, strings, textures, river.texture,
                      (river.sprite % 4 * 128, river.sprite // 4 * 64, 128, 64),
                      (river.x, river.y, 128 * zoom, 64 * zoom))
    for feature in feature_draws(world, camera, game.seed, knowledge.known, known_terrain=knowledge.known_terrain):
        sprite = feature.sprite
        commands, strings = _render_image(commands, strings, textures, sprite.texture,
                      (sprite.column * 128, sprite.row * sprite.height, 128, sprite.height),
                      (feature.x, feature.y, 128 * zoom, sprite.height * zoom))
    for improvement in improvement_draws(world, camera, game.seed, knowledge.known_overlays,
                                         {(city.x, city.y) for city in game.cities},
                                         ruins=frozenset(knowledge.known_ruins), show_installations=True,
                                         draw_order=game.scenario.rules.global_rules[0].improvement_draw_order):
        source = improvement.source
        commands, strings = _render_image(commands, strings, textures, improvement.texture, source,
                      (improvement.x, improvement.y, source[2] * zoom, source[3] * zoom))
    for resource in resource_draws(world, camera, game.scenario.rules.resources,
                                   game.players[game.human_player].known_technologies, knowledge.known):
        commands, strings = _render_image(commands, strings, textures, "resources.large", crop_region("resource", resource.icon),
                      (resource.x, resource.y, 50 * zoom, 50 * zoom))
    colors = player_colors(game.players)
    for border in border_draws(world, camera, game.cities, game.ownership, game.seed, knowledge.known):
        commands, strings = _render_image(commands, strings, textures, "borders",
                      crop_region("border", int(border.hilly), kind=border.direction),
                      (border.x, border.y, 128 * zoom, 72 * zoom), border_color=colors[border.owner])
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
    cities = city_draws(game, camera)
    labels = city_labels(game)
    city_owners = {city.id: city.owner for city in game.cities}
    for city_draw in cities:
        details = city_draw.graphics
        commands, strings = _render_image(commands, strings, textures, "cities",
                      crop_region("city", 0 if details.walls else details.size_rank, details.era),
                      (city_draw.x, city_draw.y, 166 * zoom, 95 * zoom),
                      path_key="wallsPath" if details.walls else "path")
    for city_draw in cities:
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
    directions = ("SW", "S", "SE", "E", "NE", "N", "NW", "W")
    units = unit_draws(game, camera, PediaIcons(), selected=selected, standalone=True)
    units_by_id = {unit.id: unit for unit in game.units}
    for unit_draw in units:
        unit = units_by_id[unit_draw.unit]
        action = "FORTIFY" if unit.fortified else "DEFAULT"
        art_key = unit_draw.art + "|" + action
        if art_key not in strings:
            strings.append(art_key)
        art_index = float(strings.index(art_key))
        commands.extend([
            1.0, unit_draw.x, unit_draw.y, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
            art_index, float(directions.index(facing(unit, world))), float(colors[unit_draw.owner]),
            float(unit_draw.unit), float(selected), float(unit_draw.stack_size), 0.0,
        ])
    for unit_draw in units:
        status = indicators(game, units_by_id[unit_draw.unit], unit_draw.x, unit_draw.y, zoom, unit_draw.stack_size)
        if status.background is not None:
            commands = _render_rect(commands, status.background, 0)
        health_color = (status.health_color[0] << 16) | (status.health_color[1] << 8) | status.health_color[2]
        for rect in status.health:
            commands = _render_rect(commands, rect, health_color)
        if status.fortified is not None:
            commands = _render_rect(commands, status.fortified, 0xFFFFFF, filled=False, line_width=status.line_width)
        if status.movement is not None and status.movement_source is not None:
            movement_source = status.movement_source
            commands, strings = _render_image(commands, strings, textures, "ui.unit_control.movement_indicators",
                          (int(movement_source[0]), int(movement_source[1]),
                           int(movement_source[2]), int(movement_source[3])), status.movement)
        for rect in status.stack:
            shadow = (rect[0], rect[1] + rect[3], rect[2], rect[3])
            commands = _render_rect(commands, shadow, 0x4B4B4B)
            commands = _render_rect(commands, rect, 0xFFFFFF)
    fog_width = 128
    fog_height = 64
    for fog in fog_draws(world, camera, knowledge.known, knowledge.visible,
                         sprite_width=fog_width, sprite_height=fog_height):
        commands, strings = _render_image(commands, strings, textures, "terrain.fog_of_war",
                      (fog.column * fog_width, fog.row * fog_height, fog_width, fog_height),
                      (fog.x, fog.y, fog_width * zoom, fog_height * zoom))
    return commands, strings
