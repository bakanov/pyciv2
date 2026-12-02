"""Immutable science advisor cards, effects and layout decisions."""
from dataclasses import dataclass
from enum import Enum

from .game_state import GameState
from .player_economy import player_commerce
from .research import available_technologies, estimate_research_turns
from .rules import TechnologyEffect


class TechState(str, Enum):
    KNOWN = 'known'
    IN_PROGRESS = 'in_progress'
    POSSIBLE = 'possible'
    BLOCKED = 'blocked'
    QUEUED = 'queued'


@dataclass(frozen=True)
class TechEffect:
    kind: str
    index: int
    name: str


@dataclass(frozen=True)
class TechCard:
    index: int
    name: str
    civilopedia: str
    era: int
    x: int
    y: int
    state: TechState
    queue_number: int
    turns: int | None
    optional: bool
    effects: tuple[TechEffect, ...]

    @property
    def size_key(self) -> str:
        count = len(self.effects)
        return 'large' if 4 < count <= 6 else 'long' if count > 3 else 'medium' if count > 1 else 'small'

    @property
    def caption(self) -> str:
        prefix = f'{self.queue_number}. ' if self.state in (TechState.IN_PROGRESS, TechState.QUEUED) else ''
        estimate = ''
        if self.state in (TechState.IN_PROGRESS, TechState.POSSIBLE):
            estimate = ' (-- turns)' if self.turns is None or self.turns > 50 else f' ({self.turns} turns)'
        return prefix + self.name + estimate

    @property
    def tooltip(self) -> str:
        return '\n'.join((self.name, *(effect.name for effect in self.effects)))


def science_report(game: GameState, owner: int, era: int) -> tuple[TechCard, ...]:
    player = game.players[owner]
    rules = game.scenario.rules
    available = set(available_technologies(game, player))
    cards: list[TechCard] = []
    beakers_per_turn: int | None = None
    for index, tech in enumerate(rules.technologies):
        if tech.era != era:
            continue
        state = (TechState.KNOWN if index in player.known_technologies else
                 TechState.IN_PROGRESS if index == player.researching else
                 TechState.QUEUED if index in player.research_queue else
                 TechState.POSSIBLE if index in available else TechState.BLOCKED)
        effects = [TechEffect('unit', i, unit.name) for i, unit in enumerate(rules.units)
                   if not unit.unproducible and unit.prerequisite == index and player.civilization in unit.available_to]
        effects.extend(TechEffect('building', i, building.name) for i, building in enumerate(rules.buildings)
                       if building.required_advance == index)
        effects.extend(TechEffect('worker', i, job.name) for i, job in enumerate(rules.worker_jobs)
                       if job.prerequisite == index)
        effects.extend(TechEffect('resource', i, resource.name) for i, resource in enumerate(rules.resources)
                       if resource.prerequisite == index)
        effects.extend(TechEffect('obsolete', i, 'Obsoletes ' + building.name)
                       for i, building in enumerate(rules.buildings) if building.rendered_obsolete_by == index)
        queue_number = player.research_queue.index(index) + 1 if index in player.research_queue else 0
        turns = None
        if state in (TechState.IN_PROGRESS, TechState.POSSIBLE):
            if beakers_per_turn is None:
                beakers_per_turn = player_commerce(game, player).beakers
            turns = estimate_research_turns(game, player, index, beakers_per_turn=beakers_per_turn)
        cards.append(TechCard(index, tech.name, tech.civilopedia_entry, era, tech.x, tech.y, state,
                             queue_number, turns, bool(tech.effects & TechnologyEffect.OPTIONAL_FOR_ERA), tuple(effects)))
    return tuple(cards)


def crowded_tree(rectangles: tuple[tuple[float, float, float, float], ...]) -> bool:
    """Use a grid when scenario cards overlap or extend beyond the tree area."""
    for index, (x, y, width, height) in enumerate(rectangles):
        if x < 0 or y < 0 or x + width > 1024 or y + height > 710:
            return True
        if any(x < ox + ow and ox < x + width and y < oy + oh and oy < y + height
               for ox, oy, ow, oh in rectangles[:index]):
            return True
    return False
