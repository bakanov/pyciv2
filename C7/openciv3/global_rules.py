"""Conquests global rules, including spaceship quantities and culture names."""
from dataclasses import dataclass

from .binary import Record
from .inflows import WealthRule
from .world import Overlay

DEFAULT_BARBARIAN_CAMP_GOLD = 25


@dataclass(frozen=True)
class HealingRates:
    friendly: int = 1
    neutral: int = 1
    hostile: int = 0
    city: int = 2

    def __post_init__(self) -> None:
        if min(self.friendly, self.neutral, self.hostile, self.city) < 0:
            raise ValueError("Healing rates cannot be negative")


@dataclass(frozen=True)
class GlobalRules:
    city_size_names: tuple[str, str, str]
    spaceship_parts: tuple[int, ...]
    advanced_barbarian_unit_type: int
    basic_barbarian_unit_type: int
    barbarian_sea_unit_type: int
    cities_needed_to_support_an_army: int
    chance_of_rioting: int
    turn_penalty_for_each_drafted_citizen: int
    shields_cost_per_gold: int
    fortress_defensive_bonus: int
    citizens_affected_by_each_happy_face: int
    forest_value_in_shields: int
    shield_value_in_gold: int
    citizen_value_in_shields: int
    default_difficulty_level: int
    battle_created_unit: int
    build_army_unit: int
    building_defensive_bonus: int
    citizen_defensive_bonus: int
    default_money_resource: int
    chance_to_intercept_enemy_air_missions: int
    chance_to_intercept_enemy_stealth_missions: int
    starting_treasury: int
    food_consumption_per_citizen: int
    river_defensive_bonus: int
    turn_penalty_for_each_hurry_sacrifice: int
    scout: int
    slave: int
    movement_along_roads: int
    start_unit_type1: int
    start_unit_type2: int
    minimum_population_for_we_love_the_king: int
    town_defense_bonus: int
    city_defense_bonus: int
    metropolis_defense_bonus: int
    maximum_level1_city_size: int
    maximum_level2_city_size: int
    fortifications_defensive_bonus: int
    culture_levels: tuple[str, ...]
    border_expansion_multiplier: int
    border_factor: int
    future_tech_cost: int
    golden_age_duration: int
    maximum_research_time: int
    minimum_research_time: int
    flag_unit_type: int
    upgrade_cost: int
    barbarian_camp_gold: int = DEFAULT_BARBARIAN_CAMP_GOLD
    radar_tile_visibility: int = 2
    shield_rate_for_disbanding: float = 0.25
    allow_lesser_unit_production: bool = False
    food_boxes: tuple[int, int, int] = (20, 40, 60)
    treasury_interest_rate: float = 0.05
    max_interest: int = 50
    capital_neighbor_distance: int = 8
    building_discount_for_civ_traits: float = 0.5
    max_rank_of_workable_tiles: int = 2
    max_rank_of_barbarian_camp_tiles: int = 2
    default_deal_duration: int = 20
    barbarian_spawn_hit_points: int = 2
    default_unit_experience: int = 1
    healing_rates: HealingRates = HealingRates()
    road_movement_cost: float = 1 / 3
    railroad_movement_cost: float = 0.0
    railroad_development_bonus: bool = True
    fortress_defense: float = 0.5
    barricade_defense: float = 1.0
    extra_improvement_defenses: tuple[tuple[Overlay, str, float], ...] = ()
    wealth: WealthRule = WealthRule.COMMERCE
    improvement_draw_order: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        if self.food_consumption_per_citizen < 0:
            raise ValueError('Food consumption per citizen cannot be negative')

    @classmethod
    def from_record(cls, record: Record) -> "GlobalRules":
        parts = record.count(100, 4)
        middle = 104 + parts * 4
        levels = record.count(middle + 160, 64)
        tail = middle + 164 + levels * 64
        road_rate = record.integer(middle + 116)
        return cls(
            city_size_names=(record.text(4, 32), record.text(36, 32), record.text(68, 32)),
            spaceship_parts=tuple(record.integer(104 + i * 4) for i in range(parts)),
            advanced_barbarian_unit_type=record.integer(middle + 0),
            basic_barbarian_unit_type=record.integer(middle + 4),
            barbarian_sea_unit_type=record.integer(middle + 8),
            cities_needed_to_support_an_army=record.integer(middle + 12),
            chance_of_rioting=record.integer(middle + 16),
            turn_penalty_for_each_drafted_citizen=record.integer(middle + 20),
            shields_cost_per_gold=record.integer(middle + 24),
            fortress_defensive_bonus=record.integer(middle + 28),
            citizens_affected_by_each_happy_face=record.integer(middle + 32),
            forest_value_in_shields=record.integer(middle + 44),
            shield_value_in_gold=record.integer(middle + 48),
            citizen_value_in_shields=record.integer(middle + 52),
            default_difficulty_level=record.integer(middle + 56),
            battle_created_unit=record.integer(middle + 60),
            build_army_unit=record.integer(middle + 64),
            building_defensive_bonus=record.integer(middle + 68),
            citizen_defensive_bonus=record.integer(middle + 72),
            default_money_resource=record.integer(middle + 76),
            chance_to_intercept_enemy_air_missions=record.integer(middle + 80),
            chance_to_intercept_enemy_stealth_missions=record.integer(middle + 84),
            starting_treasury=record.integer(middle + 88),
            food_consumption_per_citizen=record.integer(middle + 96),
            river_defensive_bonus=record.integer(middle + 100),
            turn_penalty_for_each_hurry_sacrifice=record.integer(middle + 104),
            scout=record.integer(middle + 108),
            slave=record.integer(middle + 112),
            movement_along_roads=road_rate,
            road_movement_cost=1 / (road_rate if road_rate > 0 else 3),
            start_unit_type1=record.integer(middle + 120),
            start_unit_type2=record.integer(middle + 124),
            minimum_population_for_we_love_the_king=record.integer(middle + 128),
            town_defense_bonus=record.integer(middle + 132),
            city_defense_bonus=record.integer(middle + 136),
            metropolis_defense_bonus=record.integer(middle + 140),
            maximum_level1_city_size=record.integer(middle + 144),
            maximum_level2_city_size=record.integer(middle + 148),
            fortifications_defensive_bonus=record.integer(middle + 156),
            culture_levels=tuple(record.text(middle + 164 + i * 64, 64) for i in range(levels)),
            border_expansion_multiplier=record.integer(tail + 0),
            border_factor=record.integer(tail + 4),
            future_tech_cost=record.integer(tail + 8),
            golden_age_duration=record.integer(tail + 12),
            maximum_research_time=record.integer(tail + 16),
            minimum_research_time=record.integer(tail + 20),
            flag_unit_type=record.integer(tail + 24),
            upgrade_cost=record.integer(tail + 28),
        )
