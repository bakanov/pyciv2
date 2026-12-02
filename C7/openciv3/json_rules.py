"""Decode packaged JSON rule records into the same typed values as BIQ imports."""
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

from .json_io import Json
from .rules import RuleCatalog, Technology, TechnologyEffect, Resource, ResourceKind, Terrain, Yield, ImprovementYields, CitizenType, WorkerJob, ExperienceLevel, FoliageAction
from .rules import WorkerEffect, WorkerScore, WorkerValidator
from .government_rules import Government
from .inflows import Inflow, WealthRule
from .global_rules import DEFAULT_BARBARIAN_CAMP_GOLD, GlobalRules, HealingRates
from .scenario_model import Civilization, DEFAULT_ERA_IDENTIFIERS as ERAS, Difficulty, ScenarioDefinition, ScenarioOptions
from .scenario import Scenario
from .world_size import WorldSize
from .world import OVERLAY_KEYS, Overlay
from .building_rules import Building, BuildingEffect
from .calendar import DEFAULT_SCALE, DEFAULT_TURN_LIMIT, TimeUnit
from .unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitPrototype, UnitStrategy

TECH_FLAGS = {
    'bonusTechToFirstCivThatResearches': TechnologyEffect.FIRST_DISCOVERY_BONUS,
    'enablesBridges': TechnologyEffect.BRIDGES,
    'doublesWealthProduction': TechnologyEffect.DOUBLE_WEALTH,
    'doublesWorkerRate': TechnologyEffect.DOUBLE_WORKER_RATE,
    'cannotBeTraded': TechnologyEffect.CANNOT_TRADE,
    'seaTrade': TechnologyEffect.SEA_TRADE,
    'oceanTrade': TechnologyEffect.OCEAN_TRADE,
    'rightOfPassage': TechnologyEffect.RIGHT_OF_PASSAGE,
}


def text(row: dict[str, Json], key: str, default: str = '') -> str:
    value = row.get(key, default)
    if not isinstance(value, str):
        raise ValueError(f'{key} must be text')
    return value


def integer(row: dict[str, Json], key: str, default: int = 0) -> int:
    value = row.get(key, default)
    if type(value) is not int:
        raise ValueError(f'{key} must be an integer')
    assert isinstance(value, int)
    return value


def boolean(row: dict[str, Json], key: str, default: bool = False) -> bool:
    value = row.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f'{key} must be a boolean')
    return value


def strings(row: dict[str, Json], key: str) -> tuple[str, ...]:
    value = row.get(key, [])
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f'{key} must be a text array')
    return tuple(item for item in value if isinstance(item, str))


def records(root: dict[str, Json], key: str) -> tuple[dict[str, Json], ...]:
    value = root.get(key)
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f'{key} must be an object array')
    return tuple(item for item in value if isinstance(item, dict))


def identifiers(rows: tuple[dict[str, Json], ...], key: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for index, row in enumerate(rows):
        name = text(row, key)
        if not name or name in result:
            raise ValueError(f'Missing or duplicate {key}: {name}')
        result[name] = index
    return result


def reference(row: dict[str, Json], key: str, indices: dict[str, int]) -> int:
    if row.get(key) is None:
        return -1
    name = text(row, key)
    if name not in indices:
        raise ValueError(f'Unknown {key}: {name}')
    return indices[name]


@dataclass(frozen=True)
class FoundationalRules:
    technologies: tuple[Technology, ...]
    resources: tuple[Resource, ...]
    terrains: tuple[Terrain, ...]
    units: tuple[UnitPrototype, ...]
    buildings: tuple[Building, ...]
    citizens: tuple[CitizenType, ...]
    workers: tuple[WorkerJob, ...]
    governments: tuple[Government, ...]
    difficulties: tuple[Difficulty, ...]
    world_sizes: tuple[WorldSize, ...]
    experience: tuple[ExperienceLevel, ...]


def decode_foundational_rules(root: dict[str, Json]) -> FoundationalRules:
    tech_rows = records(root, 'techs')
    tech_ids = identifiers(tech_rows, 'id')
    resource_rows = records(root, 'resources')
    resource_ids = identifiers(resource_rows, 'key')
    technologies: list[Technology] = []
    for row in tech_rows:
        effects = TechnologyEffect(0)
        for flag in strings(row, 'flags'):
            if flag not in TECH_FLAGS:
                raise ValueError(f'Unsupported technology flag: {flag}')
            effects |= TECH_FLAGS[flag]
        if not boolean(row, 'requiredForEraAdvancement'):
            effects |= TechnologyEffect.OPTIONAL_FOR_ERA
        era = text(row, 'eraCivilopediaName')
        if era != 'Hidden' and era not in ERAS:
            raise ValueError(f'Unknown era: {era}')
        prerequisites = tuple(reference({'prerequisite': key}, 'prerequisite', tech_ids)
                              for key in strings(row, 'prerequisites'))
        technologies.append(Technology(text(row, 'name'), text(row, 'civilopediaEntry'), integer(row, 'cost'),
                                       -1 if era == 'Hidden' else ERAS.index(era), -1, integer(row, 'x'), integer(row, 'y'),
                                       prerequisites, effects, 0, media_key=text(row, 'id'),
                                       small_icon_path=text(row, 'smallIconPath')))
    kinds = {'bonus': ResourceKind.BONUS, 'luxury': ResourceKind.LUXURY, 'strategic': ResourceKind.STRATEGIC}
    resources: list[Resource] = []
    for row in resource_rows:
        kind = text(row, 'category')
        if kind not in kinds:
            raise ValueError(f'Unknown resource category: {kind}')
        resources.append(Resource(text(row, 'name'), text(row, 'civilopediaEntry'), kinds[kind],
                                  integer(row, 'appearanceRatio'), integer(row, 'disappearanceRatio'),
                                  integer(row, 'icon'), reference(row, 'prerequisite', tech_ids),
                                  Yield(integer(row, 'foodBonus'), integer(row, 'shieldsBonus'), integer(row, 'commerceBonus'))))
    citizens = tuple(CitizenType(boolean(row, 'isDefaultCitizen'), text(row, 'singularName'),
                                text(row, 'civilopediaEntry'), text(row, 'pluralName'),
                                reference(row, 'prerequisiteTech', tech_ids), integer(row, 'luxuries'),
                                integer(row, 'research'), integer(row, 'taxes'), integer(row, 'corruption'),
                                integer(row, 'construction')) for row in records(root, 'citizenTypes'))
    workers: list[WorkerJob] = []
    from .worker_rules import IMPROVEMENTS, INSTALLATIONS, ORDERS
    supported_improvements = frozenset(IMPROVEMENTS.values())
    for row in records(root, 'terraForms'):
        action = text(row, 'uiAction')
        order = ''.join(part.capitalize() for part in action.removeprefix('unit_').split('_'))
        if not action.startswith('unit_') or not order:
            raise ValueError(f'Unknown worker action: {action}')
        required = tuple(reference({'resource': key}, 'resource', resource_ids) for key in strings(row, 'requiredResources'))
        score_path = text(row, 'aiScore')
        score = None
        if score_path:
            prefix = 'terraforms.ai_score.'
            if not score_path.startswith(prefix):
                raise ValueError(f'Unknown worker AI score: {score_path}')
            score = WorkerScore(score_path.removeprefix(prefix))
        validators = tuple(WorkerValidator(path.removeprefix('terraforms.validators.'))
                           for path in strings(row, 'validators'))
        worker_effects = tuple(WorkerEffect(path.removeprefix('terraforms.effects.'))
                               for path in strings(row, 'effects'))
        improvement_key = text(row, 'improvement')
        improvement = INSTALLATIONS.get(order, Overlay(0))
        if improvement_key:
            improvement = OVERLAY_KEYS.get(improvement_key, Overlay(0))
            if improvement not in supported_improvements:
                raise ValueError(f'Unknown worker improvement: {improvement_key}')
        if order not in ORDERS and not (improvement or worker_effects):
            raise ValueError(f'Worker action has no configured effect: {action}')
        workers.append(WorkerJob(text(row, 'name'), text(row, 'civilopediaEntry'), integer(row, 'turnsToComplete'),
                                 reference(row, 'requiredTech', tech_ids), required, order,
                                 text(row, 'animation').upper(), score, validators, worker_effects, improvement))
    governments = tuple(decode_government(row, tech_ids) for row in records(root, 'governments'))
    difficulties = tuple(Difficulty(text(row, 'name'), integer(row, 'numberOfCitizensBornContent'),
        integer(row, 'maxAiGovernmentTransitionTime'), integer(row, 'numberOfAIDefensiveStartingUnits'),
        integer(row, 'numberOfAIOffensiveStartingUnits'), integer(row, 'extraStartUnit1'), integer(row, 'extraStartUnit2'),
        integer(row, 'additionalFreeUnitSupport'), integer(row, 'unitSupportBonusForEachSettlement'),
        integer(row, 'attackBonusAgainstBarbarians'), integer(row, 'aiCostFactor'), integer(row, 'percentageOfOptimalCities'),
        integer(row, 'aiToAITradeRate'), integer(row, 'corruptionPercentage'), integer(row, 'militaryLaw'),
        integer(row, 'humanCostFactor', 10)) for row in records(root, 'difficulties'))
    sizes = tuple(WorldSize(integer(row, 'optimalNumberOfCities'), integer(row, 'techRate'), text(row, 'name'),
                            integer(row, 'height'), integer(row, 'distanceBetweenCivs'), integer(row, 'numberOfCivs'),
                            integer(row, 'width')) for row in records(root, 'worldSizes'))
    experience: list[ExperienceLevel] = []
    for row in records(root, 'experienceLevels'):
        chance = row.get('retreatChance', 0)
        if (not isinstance(chance, (int, float)) or isinstance(chance, bool)
                or not 0 <= chance <= 1):
            raise ValueError('retreatChance must be a probability between 0 and 1')
        promotion = row.get('promotionChance')
        if promotion is not None and (not isinstance(promotion, (int, float))
                                      or isinstance(promotion, bool) or not 0 <= promotion <= 1):
            raise ValueError('promotionChance must be a probability between 0 and 1')
        experience.append(ExperienceLevel(text(row, 'displayName'), integer(row, 'baseHitPoints'),
                                          float(chance) * 100, None if promotion is None else float(promotion)))
    return FoundationalRules(tuple(technologies), tuple(resources), decode_terrains(root, resource_ids),
                             decode_units(root, tech_ids, resource_ids, tuple(workers)),
                             decode_buildings(root, tech_ids, resource_ids), citizens, tuple(workers), governments,
                             difficulties, sizes, tuple(experience))


def decode_government(row: dict[str, Json], technologies: dict[str, int]) -> Government:
    corruption = ('minimal', 'nuisance', 'problematic', 'rampant', 'catastrophic', 'communal', 'off')
    hurrying = ('cannotHurry', 'forcedLabor', 'paidLabor')
    # The legacy JSON schema omits BIQ espionage/resistance and ruler-title data.
    return Government(name=text(row, 'name'), civilopedia_entry=text(row, 'civilopediaEntry'),
        default_type=boolean(row, 'defaultType'), transition_type=boolean(row, 'transitionType'),
        requires_maintenance=not boolean(row, 'transitionType'), toggle_1=0,
        tile_penalty=boolean(row, 'hasTilePenalty'), trade_bonus=boolean(row, 'hasTradeBonus'),
        ruler_titles=(), corruption=corruption.index(text(row, 'corruptionType')), immune_to=-1,
        diplomats_are=0, spies_are=0, relations=(), hurrying=hurrying.index(text(row, 'hurryingType')),
        assimilation_chance=0, draft_limit=integer(row, 'draftLimit'), military_police_limit=integer(row, 'militaryPoliceLimit'),
        ruler_title_pairs_used=0, prerequisite=reference(row, 'prerequisiteTech', technologies), science_rate_cap=10,
        worker_rate=integer(row, 'workerRate', 2), toggle_2=0, toggle_3=0,
        free_units=-1 if boolean(row, 'allUnitsFree') else 0, free_units_per_town=integer(row, 'freeUnitsPerTown'),
        free_units_per_city=integer(row, 'freeUnitsPerCity'), free_units_per_metropolis=integer(row, 'freeUnitsPerMetropolis'),
        unit_cost=integer(row, 'unitCost'), war_weariness=0, xenophobic=False, force_resettle=False)


# Generated worlds and the terrain atlas use fixed Civ III indices.
TERRAIN_KEYS = ('desert', 'plains', 'grassland', 'tundra', 'flood plain',
                'hills', 'mountains', 'forest', 'jungle', 'marsh', 'volcano',
                'coast', 'sea', 'ocean')


def object_field(row: dict[str, Json], key: str) -> dict[str, Json]:
    value = row.get(key, {})
    if not isinstance(value, dict):
        raise ValueError(f'{key} must be an object')
    return value


def decode_terrains(root: dict[str, Json], resources: dict[str, int]) -> tuple[Terrain, ...]:
    rows = records(root, 'terrainTypes')
    indices = identifiers(rows, 'key')
    if set(indices) != set(TERRAIN_KEYS):
        raise ValueError('Terrain catalog must contain the standard terrain keys')
    terrain_ids = {key: index for index, key in enumerate(TERRAIN_KEYS)}
    improvements = records(root, 'terrainImprovements')
    improvement_ids = identifiers(improvements, 'key')
    irrigation, mine, road = (
        object_field(improvements[improvement_ids[key]], 'bonusYields')
        for key in ('irrigation', 'mine', 'road')
    )
    railroad = object_field(improvements[improvement_ids['railroad']], 'bonusYields') if 'railroad' in improvement_ids else None
    extra_improvements = [
        (flag, object_field(improvements[improvement_ids[name]], 'bonusYields'))
        for name, flag in OVERLAY_KEYS.items()
        if name not in ('irrigation', 'mine', 'road', 'railroad') and name in improvement_ids
    ]

    def bonus_for(improvement: dict[str, Json], terrain: str) -> Yield:
        values = object_field(improvement, terrain)
        return Yield(integer(values, 'food'), integer(values, 'production'), integer(values, 'commerce'))

    foliage_actions = {
        'none': FoliageAction.NONE,
        'plantForest': FoliageAction.PLANT_FOREST,
        'clearForest': FoliageAction.CLEAR_FOREST,
        'clearWetlands': FoliageAction.CLEAR_WETLANDS,
    }
    terrains: list[Terrain] = []
    for index, key in enumerate(TERRAIN_KEYS):
        row = rows[indices[key]]
        amount = object_field(row, 'defenseBonus').get('amount', 0)
        if type(amount) not in (int, float):
            raise ValueError(f'Invalid defense bonus for {key}')
        assert isinstance(amount, (int, float))
        # The packaged schema omits landmark variants and BIQ placement flags.
        land = index < TERRAIN_KEYS.index('coast')
        bonuses = ImprovementYields(
            bonus_for(irrigation, key), bonus_for(mine, key), bonus_for(road, key),
            bonus_for(railroad if railroad is not None else road, key),
        )
        restrictions = object_field(row, 'impassableTo')
        impassable_to: list[tuple[UnitAbility, Overlay]] = []
        for key_flag in restrictions:
            ability = UNIT_ABILITIES.get(key_flag)
            if ability is None:
                raise ValueError(f'Unknown impassable terrain unit flag: {key_flag}')
            allowed = Overlay(0)
            for improvement in strings(restrictions, key_flag):
                if improvement not in OVERLAY_KEYS:
                    raise ValueError(f'Unknown terrain passage improvement: {improvement}')
                allowed |= OVERLAY_KEYS[improvement]
            impassable_to.append((ability, allowed))
        terrains.append(Terrain(
            name=text(row, 'displayName'), civilopedia_entry='',
            possible_resources=tuple(reference({'resource': name}, 'resource', resources)
                                     for name in strings(row, 'allowedResources')),
            irrigation_bonus=bonuses.irrigation.food,
            mining_bonus=bonuses.mine.shields,
            road_bonus=bonuses.road.commerce,
            improvement_yields=bonuses,
            extra_improvement_yields=tuple((flag, bonus_for(values, key))
                                           for flag, values in extra_improvements if key in values),
            defense_bonus=round(float(amount) * 100), movement_cost=integer(row, 'movementCost'),
            yields=Yield(integer(row, 'baseFoodProduction'), integer(row, 'baseShieldProduction'),
                         integer(row, 'baseCommerceProduction')),
            worker_job=foliage_actions.get(text(row, 'allowedFoliageAction'), FoliageAction.NONE),
            pollution_effect=0, allow_cities=boolean(row, 'allowCities'),
            allow_colonies=land, impassable=boolean(row, 'impassable'),
            impassable_by_wheeled='wheeled' in restrictions, impassable_to=tuple(impassable_to),
            allowed_base_terrains=frozenset(reference({'terrain': name}, 'terrain', terrain_ids)
                for name in strings(row, 'allowedInTerrain')) if 'allowedInTerrain' in row else None,
            allow_airfields=land, allow_forts=land, allow_outposts=land, allow_radar_towers=land,
            sight_height=integer(row, 'height') if 'height' in row else None,
            landmark_enabled=False, landmark_yields=Yield(0, 0, 0),
            landmark_irrigation_bonus=0, landmark_mining_bonus=0, landmark_road_bonus=0,
            landmark_movement_cost=0, landmark_defense_bonus=0, landmark_name='',
            landmark_civilopedia_entry='', flags=0, disease_strength=0,
        ))
    return tuple(terrains)


UNIT_ORDERS = {
    'hold': UnitOrder.SKIP_TURN, 'wait': UnitOrder.WAIT, 'fortify': UnitOrder.FORTIFY,
    'disband': UnitOrder.DISBAND, 'goto': UnitOrder.GO_TO, 'explore': UnitOrder.EXPLORE,
    'load': UnitOrder.LOAD, 'unload': UnitOrder.UNLOAD, 'buildCity': UnitOrder.BUILD_CITY,
    'automate': UnitOrder.AUTOMATE, 'bombard': UnitOrder.BOMBARD, 'pillage': UnitOrder.PILLAGE,
    'upgradeUnit': UnitOrder.UPGRADE_UNIT, 'joinCity': UnitOrder.JOIN_CITY,
    'bombing': UnitOrder.BOMBING, 'rebase': UnitOrder.REBASE,
}
UNIT_ABILITIES = {
    'wheeled': UnitAbility.WHEELED, 'radar': UnitAbility.RADAR,
    'allTerrainAsRoads': UnitAbility.ALL_TERRAIN_AS_ROADS,
    'sinkInSea': UnitAbility.SINK_IN_SEA, 'sinkInOcean': UnitAbility.SINK_IN_OCEAN,
    'footSoldier': UnitAbility.FOOT_SOLDIER, 'tacticalMissile': UnitAbility.TACTICAL_MISSILE,
    'canCarryFootUnitsOnly': UnitAbility.CAN_CARRY_FOOT_UNITS_ONLY,
    'canCarryAircraft': UnitAbility.CAN_CARRY_AIRCRAFT,
    'canCarryTacticalMissiles': UnitAbility.CAN_CARRY_TACTICAL_MISSILES,
    'rotateBeforeAttack': UnitAbility.TURN_TO_ATTACK,
    'lethalSeaBombardment': UnitAbility.LETHAL_SEA_BOMBARDMENT,
    'lethalLandBombardment': UnitAbility.LETHAL_LAND_BOMBARDMENT,
}


def decode_units(root: dict[str, Json], technologies: dict[str, int],
                 resources: dict[str, int], workers: tuple[WorkerJob, ...]) -> tuple[UnitPrototype, ...]:
    from .worker_rules import ORDERS, order_key

    rows = records(root, 'unitPrototypes')
    unit_ids = identifiers(rows, 'name')
    civ_ids = identifiers(records(root, 'civilizations'), 'name')
    worker_ids = identifiers(records(root, 'terraForms'), 'id')
    result: list[UnitPrototype] = []
    for row in rows:
        orders = UnitOrder(0)
        for action in strings(row, 'actions'):
            orders |= UNIT_ORDERS[action]
        jobs = frozenset(reference({'job': job}, 'job', worker_ids)
                         for job in strings(row, 'terraformActions'))
        if -1 in jobs:
            raise ValueError('Unit terraform action must name a worker job')
        for job in jobs:
            orders |= ORDERS.get(order_key(workers[job]), UnitOrder(0))
        abilities = UnitAbility(0)
        for flag in strings(row, 'flags'):
            abilities |= UNIT_ABILITIES[flag]
        domains = tuple(UnitDomain[category.upper()] for category in strings(row, 'categories'))
        if len(domains) != 1:
            raise ValueError(f'Expected one domain for {text(row, "name")}')
        domain = domains[0]
        attack, defense = integer(row, 'attack'), integer(row, 'defense')
        strategies = UnitStrategy(0)
        # This schema has no BIQ AI strategy mask. Infer roles from capabilities.
        if orders & UnitOrder.BUILD_CITY:
            strategies |= UnitStrategy.SETTLE
        if jobs:
            strategies |= UnitStrategy.TERRAFORM
        if attack and domain == UnitDomain.LAND:
            strategies |= UnitStrategy.OFFENSE
        if defense and domain == UnitDomain.LAND:
            strategies |= UnitStrategy.DEFENSE
        if domain == UnitDomain.SEA:
            if attack:
                strategies |= UnitStrategy.NAVAL_POWER
            if integer(row, 'capacity'):
                strategies |= UnitStrategy.NAVAL_TRANSPORT
        if orders & UnitOrder.BOMBARD and domain == UnitDomain.LAND:
            strategies |= UnitStrategy.ARTILLERY
        upgrades = tuple(reference({'unit': name}, 'unit', unit_ids)
                         for name in strings(row, 'upgradesTo'))
        # Legacy saves store upgrade targets without a corresponding UI action.
        if upgrades:
            orders |= UnitOrder.UPGRADE_UNIT
        successor = max(upgrades, key=lambda i: len(strings(rows[i], 'producibleBy')), default=-1)
        unit_art = object_field(row, 'art')
        art = object_field(unit_art, 'thumbnailArt')
        animation = object_field(unit_art, 'mainArt')
        variants = object_field(animation, 'variations')
        icons = object_field(art, 'variations')
        availability = tuple(reference({'civ': name}, 'civ', civ_ids)
                             for name in strings(row, 'producibleBy'))
        result.append(UnitPrototype(
            name=text(row, 'name'), civilopedia_entry=text(row, 'civilopediaEntry'), zone_of_control=False,
            bombard_strength=integer(row, 'bombard'), bombard_range=integer(row, 'bombardRange'),
            capacity=integer(row, 'capacity'), shield_cost=integer(row, 'shieldCost'),
            defense=defense, icon=integer(art, 'defaultIndex'), attack=attack,
            operational_range=integer(row, 'operationalRange'),
            population_cost=integer(row, 'populationCost'), rate_of_fire=integer(row, 'rateOfFire'),
            movement=integer(row, 'movement'), prerequisite=reference(row, 'requiredTech', technologies),
            upgrade_to=successor, required_resources=tuple(reference({'resource': name}, 'resource', resources)
                                                            for name in strings(row, 'requiredResources')),
            abilities=abilities, strategies=strategies,
            available_to=availability, domain=domain, unproducible=boolean(row, 'unproducible'),
            other_strategy=0, hp_bonus=integer(row, 'hpBonus'), orders=orders, bombard_effects=0,
            ignore_movement_cost=(), require_support=boolean(row, 'requireSupport', True),
            enslave_result=-1, stealth_targets=(),
            create_craters=False, worker_strength=1.0 if jobs else 0.0, air_defense=0,
            animation_name=text(animation, 'defaultName'),
            animation_variants=tuple((key, text(variants, key)) for key in variants),
            icon_variants=tuple((key, integer(icons, key)) for key in icons),
            upgrade_branches=upgrades, worker_jobs=jobs,
        ))
    return tuple(result)


def percentage(row: dict[str, Json], key: str) -> int:
    value = row.get(key, 0)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f'{key} must be numeric')
    return round(float(value) * 100)


def building_commerce_bonus(row: dict[str, Json], key: str) -> float | None:
    if key not in row:
        return None
    value = row[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f'{key} must be finite and numeric')
    return value


def decode_buildings(root: dict[str, Json], technologies: dict[str, int],
                     resources: dict[str, int]) -> tuple[Building, ...]:
    rows = records(root, 'buildings')
    building_ids = identifiers(rows, 'name')
    units = identifiers(records(root, 'unitPrototypes'), 'name')
    governments = identifiers(records(root, 'governments'), 'id')
    aliases = {
        'isCenterOfEmpire': BuildingEffect.CENTER_OF_EMPIRE,
        'mustBeCoastal': BuildingEffect.COASTAL_INSTALLATION,
        'resistantToPropaganda': BuildingEffect.RESISTANT_TO_BRIBERY,
        'allowsCitySize2': BuildingEffect.ALLOWS_CITY_SIZE2,
        'allowsCitySize3': BuildingEffect.ALLOWS_CITY_SIZE3,
        'cityGrowthPlusTwoCitizens': BuildingEffect.DOUBLE_CITY_GROWTH,
        'increasedTradeInTilesProducingCommerce': BuildingEffect.INCREASED_TRADE,
        'reducesWarWearinessAllCities': BuildingEffect.REDUCED_WAR_WEARINESS,
    }
    production_rules = {
        'must_be_coastal': BuildingEffect.COASTAL_INSTALLATION,
        'must_be_near_river': BuildingEffect.MUST_BE_NEAR_RIVER,
        'must_be_near_water': BuildingEffect.MUST_BE_NEAR_WATER,
        'can_only_be_built_in_towns': BuildingEffect.TOWNS_ONLY,
        'allows_city_size_2': BuildingEffect.ALLOWS_CITY_SIZE2,
        'allows_city_size_3': BuildingEffect.ALLOWS_CITY_SIZE3,
        'forbidden_palace': BuildingEffect.FORBIDDEN_PALACE,
        'secret_police_hq': BuildingEffect.FORBIDDEN_PALACE,
    }
    unit_effects = {
        'veteran_ground_units': BuildingEffect.VETERAN_GROUND_UNITS,
        'veteran_sea_units': BuildingEffect.VETERAN_SEA_UNITS,
        'veteran_air_units': BuildingEffect.VETERAN_AIR_UNITS,
    }
    tile_effects = {
        'increases_food_in_water': BuildingEffect.INCREASES_FOOD_IN_WATER,
        'increases_shields_in_water': BuildingEffect.INCREASES_SHIELDS_IN_WATER,
        'increases_trade_in_water': BuildingEffect.INCREASES_TRADE_IN_WATER,
    }

    def behaviors(row: dict[str, Json], field: str, group: str,
                  supported: dict[str, BuildingEffect]) -> BuildingEffect | None:
        if field not in row:
            return None
        result = BuildingEffect(0)
        prefix = f'buildings.{group}.'
        for path in strings(row, field):
            effect = supported.get(path[len(prefix):]) if path.startswith(prefix) else None
            if effect is None:
                raise ValueError(f'Unsupported building behavior: {path}')
            result |= effect
        return result

    result: list[Building] = []
    for row in rows:
        effects = BuildingEffect(0)
        extra_naval_movement = 0
        for group in ('flags', 'traits', 'wonderFlags'):
            for flag in strings(row, group):
                if group == 'wonderFlags' and flag == 'reducesCorruption':
                    effects |= BuildingEffect.FORBIDDEN_PALACE
                    continue
                if flag == 'plusTwoShipMovement':
                    extra_naval_movement = 2
                    continue
                if flag in {'providesWalls', 'increasedArmyValue', 'doubleCityDefenses'}:
                    continue
                if flag == 'canOnlyBeBuiltInTowns':
                    effects |= BuildingEffect.TOWNS_ONLY
                    continue
                key = ''.join(
                    ('_' + char if index > 0 and 'A' <= char <= 'Z' else char)
                    for index, char in enumerate(flag)
                ).upper()
                effect = aliases.get(flag)
                if effect is None and key not in BuildingEffect.__members__:
                    raise ValueError(f'Unsupported building flag: {flag}')
                effect = effect or BuildingEffect.__members__[key]
                if effect is None:
                    raise ValueError(f'Unsupported building flag: {flag}')
                effects |= effect
        wonder = object_field(row, 'greatWonderProperties')
        if boolean(row, 'isSmallWonder'):
            effects |= BuildingEffect.SMALL_WONDER
        elif 'greatWonderProperties' in row:
            effects |= BuildingEffect.WONDER
        commerce_bonus = building_commerce_bonus(row, 'commerceBonus')
        research_bonus = building_commerce_bonus(row, 'researchBonus')
        luxury_bonus = building_commerce_bonus(row, 'luxuryBonus')
        if commerce_bonus == 0.5:
            effects |= BuildingEffect.PLUS50_PERCENT_COMMERCE
        if research_bonus == 0.5:
            effects |= BuildingEffect.PLUS50_PERCENT_RESEARCH
        elif research_bonus == 1.0:
            effects |= BuildingEffect.DOUBLES_RESEARCH_OUTPUT
        requirements = behaviors(row, 'productionPrerequisites', 'production_rules', production_rules)
        required = tuple(reference({'resource': name}, 'resource', resources)
                         for name in strings(row, 'requiredResources'))
        if len(required) > 2:
            raise ValueError('Building has more than two required resources')
        resource1, resource2 = (required + (-1, -1))[:2]
        # Standalone rules may retain a wonder whose generated unit was filtered out.
        produced = units.get(text(row, 'unitProduced'), -1)
        local_content = integer(row, 'contentFacesInCity')
        empire_content = integer(row, 'contentFacesInAllCities')
        defense = percentage(row, 'combatDefenseBonus')
        cost = integer(row, 'shieldCost')
        if cost % 10:
            raise ValueError('Building shield cost must be a multiple of ten')
        result.append(Building(
            description='', name=text(row, 'name'), civilopedia_entry=text(row, 'civilopediaEntry'),
            icon_row=integer(row, 'iconRowIndex', -1),
            doubles_happiness=reference(wonder, 'buildingWithDoubledHappiness', building_ids),
            gain_in_every_city=reference(wonder, 'buildingGainedInEveryCity', building_ids),
            gain_in_every_city_on_continent=reference(wonder, 'buildingGainedInEveryCityOnContinent', building_ids),
            required_building=reference(row, 'requiredBuilding', building_ids),
            cost=cost // 10, culture=integer(row, 'culturePerTurn'),
            bombard_defense=integer(row, 'bombardDefense', 8 if 'providesWalls' in strings(row, 'flags') else 0),
            naval_bombard_defense=integer(row, 'navalBombardDefense'),
            defense_bonus=defense, naval_defense_bonus=percentage(row, 'navalDefenseBonus'),
            maintenance_cost=integer(row, 'maintenanceCost'),
            content_faces_all_cities=max(0, empire_content), content_faces=max(0, local_content),
            unhappy_faces_all_cities=max(0, -empire_content), unhappy_faces=max(0, -local_content),
            number_of_required_buildings=integer(row, 'numberOfRequiredBuildings'),
            air_power=integer(row, 'airPower'), naval_power=integer(row, 'navalPower'),
            pollution=integer(row, 'pollution'), production=percentage(row, 'productionBonus'),
            required_government=reference(row, 'requiredGovernment', governments),
            spaceship_part=integer(row, 'spaceshipPart', -1),
            required_advance=reference(row, 'requiredTech', technologies),
            rendered_obsolete_by=reference(row, 'renderedObsoleteBy', technologies),
            required_resource1=resource1, required_resource2=resource2, effects=effects,
            number_of_armies_required=integer(row, 'numberOfArmiesRequired'), flavors=0,
            unit_produced=produced, unit_frequency=integer(row, 'unitFrequency') if produced >= 0 else 0,
            commerce_bonus=commerce_bonus, research_bonus=research_bonus, luxury_bonus=luxury_bonus,
            population_cost=integer(row, 'populationCost'),
            extra_naval_movement=extra_naval_movement,
            production_requirements=requirements, provides_walls='providesWalls' in strings(row, 'flags'),
            unit_production_effects=behaviors(row, 'onFinishedUnitProduction', 'unit_production_effects', unit_effects),
            water_yield_effects=behaviors(row, 'tileModifiers', 'tile_modifiers', tile_effects),
        ))
    return tuple(result)


def decode_rule_catalog(root: dict[str, Json]) -> RuleCatalog:
    return _assemble_catalog(root, decode_foundational_rules(root))


def _assemble_catalog(root: dict[str, Json], decoded: FoundationalRules) -> RuleCatalog:
    return RuleCatalog(
        technologies=decoded.technologies, resources=decoded.resources,
        terrains=decoded.terrains, units=decoded.units, experience_levels=decoded.experience,
        citizens=decoded.citizens, worker_jobs=decoded.workers, governments=decoded.governments,
        buildings=decoded.buildings, global_rules=(decode_global_rules(root),),
    )


def decode_wealth(root: dict[str, Json]) -> WealthRule:
    if 'inflows' not in root:
        return WealthRule.COMMERCE
    inflows = records(root, 'inflows')
    if not inflows:
        return WealthRule.UNAVAILABLE
    if len(inflows) != 1:
        raise ValueError('Unsupported production inflow; expected Wealth')
    row = inflows[0]
    name = text(row, 'name')
    Inflow.from_legacy_name(name)
    yields = records(row, 'localYield') if 'localYield' in row else ()
    if not yields:
        return WealthRule.NO_YIELD
    if len(yields) != 1 or text(yields[0], 'yieldType') != 'commerce':
        raise ValueError('Unsupported Wealth inflow yield')
    calculation = yields[0].get('yieldCalculation')
    if calculation in (None, ''):
        return WealthRule.NO_YIELD
    if calculation not in (WealthRule.COMMERCE.value, f'inflows.result.{name.casefold()}.commerce'):
        raise ValueError(f'Unsupported Wealth yield calculation: {calculation}')
    return WealthRule.COMMERCE


def decode_global_rules(root: dict[str, Json]) -> GlobalRules:
    rules = object_field(root, 'rules')
    healing = object_field(root, 'healRates')
    defaults = HealingRates()
    healing_rates = HealingRates(
        friendly=integer(healing, 'friendly_field', defaults.friendly),
        neutral=integer(healing, 'neutral_field', defaults.neutral),
        hostile=integer(healing, 'hostile_field', defaults.hostile),
        city=integer(healing, 'city', defaults.city),
    )
    route_costs = {'road': 1 / 3, 'railroad': 0.0}
    defenses = {'fortress': 0.5, 'barricade': 1.0}
    extra_defenses: list[tuple[Overlay, str, float]] = []
    improvement_draw_order: list[tuple[str, int]] = []
    railroad_development_bonus = False
    for improvement in records(root, 'terrainImprovements'):
        key = text(improvement, 'key')
        if 'zIndex' in improvement:
            improvement_draw_order.append((key, integer(improvement, 'zIndex')))
        if key == 'railroad':
            modifier = improvement.get('tileModifier')
            if modifier not in (None, '', 'terrain_improvements.railroad.tile_modifier'):
                raise ValueError(f'Unsupported railroad tile modifier: {modifier}')
            railroad_development_bonus = bool(modifier)
        if key in defenses:
            amount = object_field(improvement, 'defenseBonus').get('amount', defenses[key])
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not isfinite(amount):
                raise ValueError(f'Invalid defense bonus for {key}')
            defenses[key] = amount
        elif key in OVERLAY_KEYS and improvement.get('defenseBonus') is not None:
            defense = object_field(improvement, 'defenseBonus')
            amount = defense.get('amount', 0)
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not isfinite(amount):
                raise ValueError(f'Invalid defense bonus for {key}')
            extra_defenses.append((OVERLAY_KEYS[key], text(defense, 'description', key), float(amount)))
        if key not in route_costs:
            continue
        cost = improvement.get('movementCost', route_costs[key])
        if (isinstance(cost, bool) or not isinstance(cost, (int, float)) or not isfinite(cost)
                or (cost < 0 and cost != -1)):
            raise ValueError(f'Invalid movement cost for {key}')
        route_costs[key] = cost
    barbarians = object_field(root, 'barbarianInfo')
    units = identifiers(records(root, 'unitPrototypes'), 'name')
    difficulty = identifiers(records(root, 'difficulties'), 'name')
    bonuses = {text(row, 'description'): percentage(row, 'amount')
               for row in records(root, 'strengthBonuses')}
    camp_gold = integer(rules, 'barbarianCampGold', DEFAULT_BARBARIAN_CAMP_GOLD)
    if camp_gold < 0:
        raise ValueError('Barbarian camp reward cannot be negative')
    radar_radius = integer(rules, 'radarTileVisibility', 2)
    if radar_radius < 0:
        raise ValueError('Radar radius cannot be negative')
    disband_rate = rules.get('shieldRateForDisbanding', 0.25)
    if (isinstance(disband_rate, bool) or not isinstance(disband_rate, (int, float))
            or not isfinite(disband_rate) or disband_rate < 0):
        raise ValueError('Disband shield rate must be finite and nonnegative')
    food_boxes = (
        integer(rules, 'foodNeededToGrowForLevel1Cities', 20),
        integer(rules, 'foodNeededToGrowForLevel2Cities', 40),
        integer(rules, 'foodNeededToGrowForLevel3Cities', 60),
    )
    if min(food_boxes) <= 0:
        raise ValueError('Food boxes must have positive capacity')
    interest_rate = rules.get('treasuryInterestRate', 0.05)
    if (isinstance(interest_rate, bool) or not isinstance(interest_rate, (int, float))
            or not isfinite(interest_rate) or interest_rate < 0):
        raise ValueError('Treasury interest rate must be finite and nonnegative')
    max_interest = integer(rules, 'maxInterest', 50)
    capital_distance = integer(rules, 'capitalNeighborDistance', 8)
    if max_interest < 0 or capital_distance < 0:
        raise ValueError('Interest cap and capital neighbor distance must be nonnegative')
    building_discount = rules.get('buildingDiscountForCivTraits', 0.5)
    if (isinstance(building_discount, bool) or not isinstance(building_discount, (int, float))
            or not isfinite(building_discount) or building_discount < 0):
        raise ValueError('Civilization trait building discount must be finite and nonnegative')
    workable_rank = integer(rules, 'maxRankOfWorkableTiles', 2)
    camp_rank = integer(rules, 'maxRankOfBarbarianCampTiles', 2)
    if workable_rank < 1 or camp_rank < 0:
        raise ValueError('Invalid workable tile or barbarian camp radius')
    deal_duration = integer(rules, 'defaultDealDuration', 20)
    if deal_duration < 0:
        raise ValueError('Default deal duration cannot be negative')
    barbarian_hit_points = integer(barbarians, 'maxHitpoints', 2)
    if barbarian_hit_points < 1:
        raise ValueError('Barbarian spawn hit points must be positive')
    default_experience = 1
    if root.get('defaultExperienceLevel') is not None:
        levels = identifiers(records(root, 'experienceLevels'), 'key')
        default_experience = reference(root, 'defaultExperienceLevel', levels)
    # The packaged JSON omits some BIQ fields. Use standard game values for
    # core mechanics and leave unavailable unit or resource references unset.
    return GlobalRules(
        city_size_names=('Town', 'City', 'Metropolis'), spaceship_parts=(),
        advanced_barbarian_unit_type=reference(barbarians, 'advancedBarbarianUnit', units),
        basic_barbarian_unit_type=reference(barbarians, 'basicBarbarianUnit', units),
        barbarian_sea_unit_type=reference(barbarians, 'barbarianSeaUnit', units),
        barbarian_spawn_hit_points=barbarian_hit_points,
        default_unit_experience=default_experience,
        cities_needed_to_support_an_army=4, chance_of_rioting=0,
        turn_penalty_for_each_drafted_citizen=20,
        shields_cost_per_gold=integer(rules, 'shieldCostPerGold', 4),
        fortress_defensive_bonus=50, citizens_affected_by_each_happy_face=1,
        forest_value_in_shields=integer(rules, 'forestValueInShields', 10),
        shield_value_in_gold=integer(rules, 'shieldValueInGold', 4),
        citizen_value_in_shields=integer(rules, 'citizenValueInShields', 20),
        default_difficulty_level=difficulty.get('Regent', 0),
        battle_created_unit=-1, build_army_unit=-1,
        building_defensive_bonus=integer(rules, 'buildingDefensiveBonus', 16),
        citizen_defensive_bonus=integer(rules, 'citizenDefensiveBonus', 12), default_money_resource=-1,
        chance_to_intercept_enemy_air_missions=50, chance_to_intercept_enemy_stealth_missions=5,
        starting_treasury=10, food_consumption_per_citizen=integer(rules, 'foodConsumptionPerCitizen', 2),
        river_defensive_bonus=bonuses.get('Behind river', 25),
        turn_penalty_for_each_hurry_sacrifice=integer(rules, 'turnPenaltyForEachHurrySacrifice', 20),
        scout=reference(rules, 'scoutUnitType', units), slave=-1, movement_along_roads=3,
        start_unit_type1=reference(rules, 'startUnitType1', units),
        start_unit_type2=reference(rules, 'startUnitType2', units),
        minimum_population_for_we_love_the_king=6,
        town_defense_bonus=bonuses.get('Town', 0), city_defense_bonus=bonuses.get('City', 50),
        metropolis_defense_bonus=bonuses.get('Metropolis', 100),
        maximum_level1_city_size=integer(rules, 'maximumLevel1CitySize', 6),
        maximum_level2_city_size=integer(rules, 'maximumLevel2CitySize', 12),
        fortifications_defensive_bonus=bonuses.get('Fortified', 25),
        culture_levels=('None', 'Small', 'Modest', 'Average', 'Impressive', 'Influential', 'Legendary'),
        border_expansion_multiplier=10, border_factor=10, future_tech_cost=10,
        golden_age_duration=20, maximum_research_time=integer(rules, 'maximumResearchTime', 50),
        minimum_research_time=integer(rules, 'minimumResearchTime', 4),
        flag_unit_type=-1, upgrade_cost=3,
        barbarian_camp_gold=camp_gold, wealth=decode_wealth(root),
        radar_tile_visibility=radar_radius, shield_rate_for_disbanding=disband_rate,
        allow_lesser_unit_production=boolean(rules, 'allowLesserUnitProduction'),
        food_boxes=food_boxes, treasury_interest_rate=interest_rate, max_interest=max_interest,
        capital_neighbor_distance=capital_distance,
        building_discount_for_civ_traits=building_discount,
        max_rank_of_workable_tiles=workable_rank, max_rank_of_barbarian_camp_tiles=camp_rank,
        default_deal_duration=deal_duration,
        healing_rates=healing_rates,
        road_movement_cost=route_costs['road'], railroad_movement_cost=route_costs['railroad'],
        railroad_development_bonus=railroad_development_bonus,
        fortress_defense=defenses['fortress'], barricade_defense=defenses['barricade'],
        extra_improvement_defenses=tuple(extra_defenses),
        improvement_draw_order=tuple(improvement_draw_order),
    )


def decode_standalone_scenario(root: dict[str, Json], source: Path) -> tuple[ScenarioDefinition, tuple[WorldSize, ...]]:
    decoded = decode_foundational_rules(root)
    tech_ids = identifiers(records(root, 'techs'), 'id')
    groups = {text(row, 'name'): integer(row, 'index') for row in records(root, 'cultureGroups')}
    civilizations: list[Civilization] = []
    portraits: dict[str, str] = {}
    for index, row in enumerate(records(root, 'civilizations')):
        if boolean(row, 'isBarbarian') != (index == 0):
            raise ValueError('The first civilization must be the barbarian civilization')
        name = text(row, 'name')
        if portrait := text(row, 'leaderArtFile'):
            portraits[name] = portrait
        civilizations.append(Civilization(
            index=index, name=name, noun=text(row, 'noun'), adjective=text(row, 'adjective'),
            leader=text(row, 'leader'), leader_title='', civilopedia_entry='',
            city_names=strings(row, 'cityNames'), great_leaders=(), scientific_leaders=(),
            era_animations=(), culture_group=groups[text(row, 'cultureGroupKey', 'None')],
            leader_gender=int(text(row, 'leaderGender') == 'female'), civilization_gender=0,
            aggression=2, shunned_government=-1, favorite_government=-1,
            primary_color=integer(row, 'primaryColorIndex'), secondary_color=integer(row, 'secondaryColorIndex'),
            starting_techs=tuple(reference({'tech': key}, 'tech', tech_ids)
                                 for key in strings(row, 'startingTechs')),
            traits=tuple(item.capitalize() for item in strings(row, 'traits')),
            governor_flags=bytes(12), plurality=0, king_unit=-1, flavors=0, diplomacy_text_index=0,
        ))
    if len(civilizations) < 2 or not decoded.difficulties or not decoded.world_sizes:
        raise ValueError('Standalone rules need civilizations, difficulties, and world sizes')
    playable = tuple(civilizations[1:])
    allowed = tuple(civ.index for civ in playable)
    time = object_field(root, 'timeOptions')
    time_scale = DEFAULT_SCALE
    if 'timeScale' in time:
        scale = time['timeScale']
        if (not isinstance(scale, list) or len(scale) != 2 or
                not isinstance(scale[0], list) or not isinstance(scale[1], list)):
            raise ValueError('Expected two time scale arrays')
        time_scale = tuple((integer({'duration': duration}, 'duration'), integer({'step': step}, 'step'))
                           for duration, step in zip(scale[0], scale[1], strict=True))
    base_unit = text(time, 'baseUnit', 'years').upper()
    if base_unit not in TimeUnit.__members__:
        raise ValueError(f'Unknown calendar unit: {base_unit}')
    options = ScenarioOptions(
        allowed, (), 0, integer(time, 'startYear', -4000), TimeUnit[base_unit],
        integer(time, 'turnLimit', DEFAULT_TURN_LIMIT), (), start_month=integer(time, 'startMonth', 1),
        start_week=integer(time, 'startWeek', 1), time_scale=time_scale,
        start_day=integer(time, 'startDay', 1), start_hour=integer(time, 'startHour', 12),
        negative_label=text(time, 'negativeLabel', 'BC'), positive_label=text(time, 'positiveLabel', 'AD'),
    )
    metadata = Scenario('Standalone', '', {})
    return ScenarioDefinition(
        source=source, scenario=metadata, defaults=metadata, civilizations=tuple(civilizations),
        difficulties=decoded.difficulties, slots=(), options=options, assigned_civilizations=allowed,
        playable=playable, seed=0, world=None, rules=_assemble_catalog(root, decoded),
        portrait_paths=portraits,
    ), decoded.world_sizes
