"""Saved Quick Start preferences and rule loading without Godot dependencies."""
from dataclasses import dataclass
from pathlib import Path

from .json_rules import decode_standalone_scenario
from .standalone import load_ruleset

from .binary import Record
from .game_state import GameState
from .media import case_insensitive_file
from .new_game import PlayerSelection, generate_new_game
from .scenario_model import ScenarioDefinition
from .settings import Settings
from .world_biomes import Temperature
from .world_elevation import WorldAge
from .world_generation import WorldSettings
from .world_shape import Landform
from .world_size import WorldSize
from .world_vegetation import Climate


@dataclass(frozen=True)
class QuickStartDraft:
    definition: ScenarioDefinition
    world: WorldSettings
    players: PlayerSelection
    sizes: tuple[WorldSize, ...]


def load_quick_start(settings: Settings, seed: int) -> QuickStartDraft:
    if settings.standalone:
        project = Path(__file__).resolve().parents[1]
        definition, sizes = decode_standalone_scenario(
            load_ruleset(project, standalone=True), project / 'GameModes/civ3/ruleset.json')
    else:
        root = settings.civ3_root
        if root is None:
            raise ValueError('Configure the Civilization III media directory before starting a game')
        path = case_insensitive_file(root, 'Conquests/conquests.biq')
        if path is None:
            raise FileNotFoundError('Could not find Conquests/conquests.biq for game rules')
        definition = ScenarioDefinition.load(path, path, encoding=settings.get('locations', 'scenarioEncoding', 'cp1252'))
        sizes = tuple(WorldSize.from_record(Record(row, 'WSIZ', definition.scenario.encoding))
                      for row in definition.scenario.sections.get('WSIZ', []))
    preferred = settings.get('LastGame', 'WorldSize').casefold()
    size = next((s for s in sizes if s.name.casefold() == preferred),
                WorldSize(20, 240, 'Default', 100, 12, 8, 100))
    landform = next((v for v in Landform if v.value.casefold() == settings.get('LastGame', 'Landform').casefold()), Landform.PANGAEA)
    climate = next((v for v in Climate if v.value.casefold() == settings.get('LastGame', 'Climate').casefold()), Climate.NORMAL)
    temperature = next((v for v in Temperature if v.value.casefold() == settings.get('LastGame', 'Temperature').casefold()), Temperature.TEMPERATE)
    ocean = {'Percent_60': 60, 'Percent_70': 70, 'Percent_80': 80}.get(settings.get('LastGame', 'OceanCoverage'), 70)
    age = {'Billion_3': WorldAge.THREE_BILLION, 'Billion_4': WorldAge.FOUR_BILLION,
           'Billion_5': WorldAge.FIVE_BILLION}.get(settings.get('LastGame', 'Age'), WorldAge.FOUR_BILLION)
    activity = {'None': -1, 'Sedentary': 0, 'Roaming': 1, 'Restless': 2, 'Raging': 3}.get(
        settings.get('LastGame', 'BarbarianActivity'), 1)
    world = WorldSettings(size, seed, landform, ocean, age, climate, temperature, activity)
    countries = [c.name for c in definition.playable]
    levels = [d.name for d in definition.difficulties]
    country = settings.get('LastGame', 'Civilization', 'Netherlands')
    level = settings.get('LastGame', 'Difficulty', 'Regent')
    opponents = [v.strip() for v in settings.get('LastGame', 'Opponents').split('|') if v.strip()]
    count = max(0, size.civilization_count - 1)
    opponents = (opponents + ['Random'] * count)[:count]
    flags = definition.options.victory_flags
    for bit, key in ((1, 'AllowDominationVictory'), (8, 'AllowConquestVictory')):
        flags = flags | bit if settings.boolean('Rules', key, True) else flags & ~bit
    players = PlayerSelection(country if country in countries else countries[0],
                              level if level in levels else levels[0], tuple(opponents), flags)
    return QuickStartDraft(definition, world, players, sizes)


def quick_start_game(settings: Settings, seed: int) -> GameState:
    draft = load_quick_start(settings, seed)
    return generate_new_game(draft.definition, draft.world, draft.players)
