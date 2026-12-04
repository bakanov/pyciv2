"""Civilization selection and initial units for Python-generated games."""
from dataclasses import dataclass, replace

from .binary import Record
from .calendar import DEFAULT_SCALE, DEFAULT_TURN_LIMIT, TimeUnit
from .game_state import GameState
from strategy.random import MapRandom, seed32
from .scenario_model import VICTORY_POINT_SCORING, PlayerSlot, ScenarioDefinition
from .units import starting_unit_prototypes
from .world import OwnerKind, StartingLocation, WorldMap
from .world_generation import GeneratedWorld, WorldSettings, generate_world
from .world_size import WorldSize


@dataclass(frozen=True)
class PlayerSelection:
    civilization: str
    difficulty: str
    opponents: tuple[str, ...]
    victory_flags: int | None = None


def classic_pacing_rules(definition: ScenarioDefinition) -> ScenarioDefinition:
    """Apply the standard Conquests calendar and research limits to a new world."""
    calendar = replace(definition.options, start_year=-4000, time_unit=int(TimeUnit.YEARS),
                       time_scale=DEFAULT_SCALE, turn_limit=DEFAULT_TURN_LIMIT)
    rules = replace(definition.rules, global_rules=tuple(
        replace(rule, minimum_research_time=4, maximum_research_time=50)
        for rule in definition.rules.global_rules
    ))
    return replace(definition, options=calendar, rules=rules)


def select_civilizations(definition: ScenarioDefinition, selection: PlayerSelection, seed: int) -> tuple[int, ...]:
    by_name = {c.name: c.index for c in definition.civilizations if not c.is_barbarian
               and c.index in definition.options.allowed_civilizations}
    if selection.civilization not in {c.name for c in definition.playable} or selection.civilization not in by_name:
        raise ValueError('Select a playable human civilization')
    if selection.difficulty not in {d.name for d in definition.difficulties}:
        raise ValueError('Unknown difficulty')
    active = [name for name in selection.opponents if name != 'NONE']
    if len(active) + 1 > len(by_name):
        raise ValueError('Not enough distinct civilizations for the selected opponents')
    random = MapRandom(seed32(seed + 0x531))
    selected = [by_name[selection.civilization]]
    available = set(by_name.values())
    for name in active:
        civilization = by_name.get(name)
        if civilization is None or civilization in selected:
            # Preserve legacy rejection sampling over civilization indices while
            # excluding disallowed choices. Capacity was checked before looping.
            while True:
                civilization = random.next_range(1, len(definition.civilizations))
                if civilization in available and civilization not in selected:
                    break
        selected.append(civilization)
    return tuple(selected)


def initialize_generated_game(definition: ScenarioDefinition, settings: WorldSettings,
                              generated: GeneratedWorld, selection: PlayerSelection) -> GameState:
    settings.validate()
    selected = select_civilizations(definition, selection, generated.world.seed)
    if len(selection.opponents) + 1 > settings.size.civilization_count:
        raise ValueError('More opponent slots than this world supports')
    world = generated.world
    if not generated.complete or len(world.starts) < len(selected):
        raise ValueError('Map generation could not place all starting locations')
    if world.units or world.cities:
        raise ValueError('Generated-game setup requires an unpopulated world')
    rules = definition.rules
    if len(rules.global_rules) != 1 or not rules.governments or len(rules.experience_levels) < 2:
        raise ValueError('Generated-game setup needs global, government and experience rules')
    government = next((i for i, g in enumerate(rules.governments) if g.default_type), 0)
    difficulty = next(i for i, d in enumerate(definition.difficulties) if d.name == selection.difficulty)
    slots = []
    for civilization in selected:
        prototypes = starting_unit_prototypes(definition, civilization, expansionist_scout=True)
        if not prototypes or any(p >= len(rules.units) for p in prototypes):
            raise ValueError('Missing or invalid starting-unit prototype')
        slots.append(PlayerSlot(custom_civ_data=False, human_allowed=True, name='',
                                starting_units=tuple((1, p) for p in prototypes), leader_gender=0,
                                starting_techs=(), difficulty=difficulty, era=0, cash=10,
                                government=government, civilization=civilization, color=0,
                                skip_first_turn=False, start_embassies=False))
    starts = tuple(StartingLocation(OwnerKind.CIVILIZATION, civilization, start.x, start.y)
                   for civilization, start in zip(selected, world.starts))
    world = replace(world, starts=starts)
    # The SLOC marker selects explicit world.starts in the shared importer.
    # Copy the sections mapping so the reusable rules/setup draft is untouched.
    scenario = replace(definition.scenario, sections={**definition.scenario.sections, 'SLOC': []})
    options = replace(definition.options, allowed_civilizations=selected,
                      victory_flags=definition.options.victory_flags if selection.victory_flags is None else selection.victory_flags,
                      alliance_ids=(), alliance_wars=frozenset())
    draft = replace(definition, scenario=scenario, options=options, slots=tuple(slots),
                    assigned_civilizations=selected, seed=world.seed, world=mark_victory_starts(world, options.victory_flags),
                    world_size=replace(settings.size, width=world.width, height=world.height),
                    selected_civilization=selection.civilization, selected_difficulty=selection.difficulty,
                    portrait_paths=dict(definition.portrait_paths))
    game = GameState.from_scenario(draft)
    game.barbarian_activity = settings.barbarian_activity
    for unit in game.units:
        unit.previous_x = unit.previous_y = -1
    game.validate()
    return game


def mark_victory_starts(world: WorldMap, flags: int) -> WorldMap:
    if not flags & VICTORY_POINT_SCORING:
        return world
    starts = {(start.x, start.y) for start in world.starts}
    return replace(world, tiles=tuple(replace(tile, victory_point=True) if (tile.x, tile.y) in starts else tile
                                      for tile in world.tiles))


def generate_new_game(definition: ScenarioDefinition, settings: WorldSettings,
                      selection: PlayerSelection) -> GameState:
    settings.validate()
    select_civilizations(definition, selection, settings.seed)
    if len(selection.opponents) + 1 > settings.size.civilization_count:
        raise ValueError('More opponent slots than this world supports')
    generated = generate_world(settings, definition.rules)
    return initialize_generated_game(definition, settings, generated, selection)


def generate_scenario_map(definition: ScenarioDefinition) -> tuple[ScenarioDefinition, int]:
    """Supply a starting map and its barbarian activity for a rules-only BIQ."""
    size = definition.world_size
    if size is None:
        source = definition.scenario if 'WSIZ' in definition.scenario.sections else definition.defaults
        rows = source.sections.get('WSIZ', [])
        if len(rows) == 0:
            raise ValueError('The scenario needs a world size to generate a map')
        size = WorldSize.from_record(Record(rows[len(rows) // 2], 'WSIZ', source.encoding))
    allowed = definition.options.allowed_civilizations
    participants: tuple[int, ...] = ()
    if len(definition.slots) > 0:
        participants = tuple(dict.fromkeys(civ for civ in definition.assigned_civilizations if civ in allowed and civ > 0))
    else:
        opponents = tuple('Random' for _ in range(max(0, min(size.civilization_count, sum(civ > 0 for civ in allowed)) - 1)))
        # The selection routine handles the scenario's restricted civilization pool.
        selection = PlayerSelection(definition.selected_civilization, definition.selected_difficulty, opponents)
        participants = select_civilizations(definition, selection, definition.seed)
    size = replace(size, civilization_count=len(participants))
    characteristics: list[bytes] = definition.scenario.sections.get('WCHR', [])
    settings = (WorldSettings.from_biq(size, definition.seed, Record(characteristics[0], 'WCHR'))
                if len(characteristics) > 0 else WorldSettings(size, definition.seed))
    generated = generate_world(settings, definition.rules)
    if not generated.complete:
        raise ValueError('Map generation could not place all scenario starting locations')
    starts = tuple(StartingLocation(OwnerKind.CIVILIZATION, civ, start.x, start.y)
                   for civ, start in zip(participants, generated.world.starts))
    world = replace(generated.world, starts=starts)
    selected = tuple(civ for civ in allowed if civ in participants)
    alliances = dict(zip(allowed, definition.options.alliance_ids))
    options = replace(definition.options, allowed_civilizations=selected,
                      alliance_ids=tuple(alliances[civ] for civ in selected) if alliances else ())
    scenario = replace(definition.scenario, sections={**definition.scenario.sections, 'SLOC': []})
    draft = replace(definition, scenario=scenario, options=options,
                    assigned_civilizations=definition.assigned_civilizations if definition.slots else participants,
                    world=mark_victory_starts(world, options.victory_flags),
                    world_size=replace(settings.size, width=world.width, height=world.height))
    return draft, settings.barbarian_activity
