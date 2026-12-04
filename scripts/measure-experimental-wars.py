"""Measure pacing of experimental wars in the playable engine."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from functools import cache
import json
from pathlib import Path
from random import Random
import statistics
import sys
import time
import traceback
from types import MethodType
from typing import Any

from civ3_ai import league_ai, strategic_ai
from civ3_ai.civilization_ai import AITradePause
from civ3_ai.experimental_ai import enable_experimental_ai
from civ3_ai.leader_personality import remembered_defeat
from civ3_ai.league_ai import LeagueCivilizationAI, TreatyOffer
from civ3_ai.strategic_ai import StrategyUpdate
from civ3_ai.war_diplomacy import Aggressiveness
from civ3_console.native_api import read_campaign_scenario, world_sizes
from openciv3 import diplomacy_actions, extended_deals, new_game, unit_movement
from openciv3.diplomacy_actions import WarDeclaration
from openciv3.extended_deals import ExtendedDeal, current_pact
from openciv3.game_state import GameState
from openciv3.players import Player
from openciv3.recurring_deals import DealKind
from openciv3.scenario_model import ScenarioDefinition
from openciv3.turn_controller import HumanTurn, RoundAdvanced, TurnController
from openciv3.unit_movement import MoveResult
from openciv3.unit_rules import UnitOrder
from openciv3.units import Unit, starting_unit_prototypes
from openciv3.world import Tile
from openciv3.world_generation import WorldSettings
from strategy.grid_geometry import distance


original_declare = diplomacy_actions.declare_war_state
original_melee = unit_movement._combat_move

type MatchTask = tuple[Path, int, int, int, bool, int, Aggressiveness]


@dataclass
class War:
    start: int
    aggressor: int
    defender: int
    end: int | None = None
    ending: str | None = None


@cache
def game_definition(rules: Path) -> ScenarioDefinition:
    return read_campaign_scenario(rules, rules, 0, None)


def settler_only(definition: ScenarioDefinition, civilization: int, *,
                 expansionist_scout: bool = False) -> tuple[int, ...]:
    return tuple(index for index in starting_unit_prototypes(definition, civilization)
                 if definition.rules.units[index].orders & UnitOrder.BUILD_CITY)


def measure(task: MatchTask) -> dict[str, Any]:
    rules, population, seed, horizon, cooperative, progress_every, aggressiveness = task
    started = time.monotonic()
    definition = game_definition(rules)
    levels = list(definition.difficulties)
    levels[2] = replace(levels[2], ai_defensive_units=0)
    definition = replace(definition, difficulties=tuple(levels))
    size = replace(world_sizes(definition)[0], civilization_count=population)
    settings = WorldSettings(size, seed, ocean_percent=60, barbarian_activity=-1)
    selection = new_game.PlayerSelection(definition.civilizations[2].name, levels[2].name,
                                         ('Random',) * (population - 1))
    setattr(new_game, 'starting_unit_prototypes', settler_only)
    game = new_game.generate_new_game(definition, settings, selection)
    assert not game.cities and len(game.units) == population
    assert {unit.owner for unit in game.units} == {p.civilization for p in game.players if p.included and not p.barbarian}
    assert all(game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY for unit in game.units)
    assert not any(relationship.at_war for pair, relationship in game.diplomacy.relationships.items() if 0 not in pair)
    human = game.human_player
    human_start = next(unit for unit in game.units if unit.owner == human)
    nearest = min(distance(game.world, human_start, unit) for unit in game.units if unit.owner != human)
    result: dict[str, Any] = {
        'civs': population, 'seed': seed, 'cooperative': cooperative, 'nearest': nearest,
        'aggressiveness': aggressiveness.value,
        'first_human_war': None, 'first_human_attack': None, 'first_warning': None, 'first_human_involvement': None,
    }
    wars: list[War] = []
    ongoing: dict[tuple[int, int], War] = {}
    rematches: list[tuple[int, int, int, bool, int | None]] = []
    attacks: Counter[str] = Counter()
    busy: list[int] = []
    cooperated: Counter[str] = Counter()
    eliminated: dict[int, int] = {}

    def report_declaration(state: GameState, aggressor: int, defender: int, *,
                           rng: Random) -> tuple[GameState, WarDeclaration]:
        defeat = remembered_defeat(state, aggressor, defender)
        if defeat is not None:
            rematches.append((state.turn, aggressor, defender, defeat.crushing, defeat.memory.ended))
        updated, declaration = original_declare(state, aggressor, defender, rng=rng)
        if human in (aggressor, defender) and result['first_human_involvement'] is None:
            result['first_human_involvement'] = state.turn
            result['defensive_entry'] = aggressor == human
        pairing = min(aggressor, defender), max(aggressor, defender)
        previous = ongoing.pop(pairing, None)
        if previous is not None:
            previous.end, previous.ending = state.turn, 'peace'
        war = War(state.turn, aggressor, defender)
        wars.append(war)
        ongoing[pairing] = war
        if defender == human and result['first_human_war'] is None:
            result['first_human_war'] = state.turn
            result['first_human_declarer'] = state.scenario.civilizations[aggressor].name
        return updated, declaration

    for module in (diplomacy_actions, extended_deals, league_ai, strategic_ai):
        setattr(module, 'declare_war_state', report_declaration)

    def record_melee(state: GameState, unit: Unit, source: Tile, destination: Tile,
                     rng: Random, passage: frozenset[int], camp_gold: int) -> tuple[GameState, Unit, MoveResult]:
        watch = unit.owner != 0
        defenders = {other.id: other.owner for other in state.units
                     if other.owner not in (0, unit.owner) and (other.x, other.y) == (destination.x,destination.y)} if watch else {}
        updated, moved, outcome = original_melee(state, unit, source, destination, rng, passage, camp_gold)
        if watch:
            victim = (defenders.get(outcome.attack_cue.defender) if outcome.attack_cue is not None
                      else outcome.city_destroyed.city_owner if outcome.city_destroyed is not None else None)
            if victim is not None and victim != 0:
                attacks['total'] += 1
                if outcome.city_destroyed is not None:
                    attacks['cities_destroyed'] += 1
                if victim == human and result['first_human_attack'] is None:
                    result['first_human_attack'] = state.turn
        return updated, moved, outcome

    setattr(unit_movement, '_combat_move', record_melee)
    controller = TurnController(game, Random(game.seed))
    enable_experimental_ai(controller, aggressiveness=aggressiveness)
    ai = controller.ai
    assert isinstance(ai, LeagueCivilizationAI)
    original_evaluate = ai.evaluate_strategy

    def passive_human_strategy(self: LeagueCivilizationAI, state: GameState, player: Player, *,
                               rng: Random, automated_human: bool) -> tuple[GameState, Player, StrategyUpdate | None]:
        if player.civilization == human:
            return strategic_ai.reevaluate_priorities_state(state, player, rng=rng,
                                                            automated_human=automated_human, opportunistic_wars=False)
        return original_evaluate(state, player, rng=rng, automated_human=automated_human)

    setattr(ai, 'evaluate_strategy', MethodType(passive_human_strategy, ai))
    profiles = Counter('aggressive' if p.aggressive else 'manipulative' if p.manipulative else 'other'
                       for p in ai.personalities.values())

    def observe() -> None:
        state = controller.game
        finished = []
        for pair, war in ongoing.items():
            defeated = any(state.players[owner].defeated for owner in pair)
            if defeated or not state.diplomacy.at_war(*pair):
                war.end = state.turn
                war.ending = 'elimination' if defeated else 'peace'
                finished.append(pair)
        for pair in finished:
            del ongoing[pair]
        for player in state.players:
            if player.included and not player.barbarian and player.defeated:
                eliminated.setdefault(player.civilization, state.turn)

    def make_friends() -> None:
        state = controller.game
        owner = state.players[human]
        active = sorted(owner.contacts & ai.personalities.keys(),
                        key=lambda partner: (-ai.personalities[partner].aggression, partner))
        for partner in active:
            if state.players[partner].defeated or state.diplomacy.at_war(human, partner):
                continue
            if current_pact(state, human, partner, DealKind.NON_AGGRESSION):
                continue
            for gold in sorted({0, min(owner.gold, 6), min(owner.gold, 15)}):
                try:
                    agreed = ai.negotiate_treaty(state, ExtendedDeal('non_aggression', human, partner, gold),
                                                 rng=controller.rng)
                except ValueError:
                    break
                if agreed is not None:
                    controller.game = agreed
                    cooperated['non_aggression'] += 1
                    break

    while controller.game.turn <= horizon and not controller.game.game_over:
        event = controller.advance()
        if isinstance(event, HumanTurn):
            if ai.take_hostility_warning(controller.game) is not None and result['first_warning'] is None:
                result['first_warning'] = event.turn
            if event.defeated:
                controller.end_human_turn(turn=event.turn)
            else:
                if cooperative:
                    make_friends()
                controller.autoplay_human_turn(turn=event.turn)
        while isinstance(event, AITradePause):
            kind = event.treaty.kind if isinstance(event, TreatyOffer) else 'trade'
            accept = kind == 'peace' or (cooperative and kind == 'non_aggression')
            if accept:
                cooperated[kind] += 1
            event = controller.respond_to_trade(accept=accept)
        observe()
        if isinstance(event, RoundAdvanced):
            busy.append(len(ongoing))
            if progress_every and event.turn % progress_every == 0:
                print(json.dumps({'progress': event.turn, **result, 'wars': len(wars), 'ongoing': len(ongoing),
                                  'attacks': attacks, 'eliminations': len(eliminated),
                                  'secs': round(time.monotonic() - started, 2)}), file=sys.stderr, flush=True)
    state = controller.game
    active_wars = {pair for pair, relation in state.diplomacy.relationships.items()
                   if 0 < pair[0] < pair[1] and relation.at_war
                   and not any(state.players[owner].defeated for owner in pair)}
    if active_wars != ongoing.keys():
        raise ValueError(f'War events disagree with diplomacy for seed {seed}')
    durations = [war.end - war.start for war in wars if war.end is not None]
    result.update(turns=state.turn, profiles=profiles, wars=[asdict(war) for war in wars], count_by_turn=busy,
                  eliminations=sorted([turn, owner] for owner, turn in eliminated.items()),
                  mean_concurrent=round(statistics.mean(busy), 3) if busy else 0,
                  mean_duration=round(statistics.mean(durations), 3) if durations else None,
                  short_wars=sum(age < 4 for age in durations), attacks=attacks,
                  deals=cooperated, ai_events=ai.events, rematches=rematches,
                  seconds=round(time.monotonic() - started, 2))
    return result


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('rules', type=Path, help='Path to the installed Conquests/conquests.biq')
    parser.add_argument('--seeds', type=int, nargs='+', required=True)
    parser.add_argument('--civilizations', type=int, default=30)
    parser.add_argument('--last-turn', type=int, default=219)
    parser.add_argument('--human', choices=('passive', 'cooperative', 'both'), default='both')
    parser.add_argument('--aggressiveness', choices=[level.value for level in Aggressiveness],
                        default=Aggressiveness.BALANCED.value)
    parser.add_argument('--full-first', action='store_true', help='Run the first seed to the ruleset turn limit')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--progress-every', type=int, default=0, help='Report progress to stderr every N turns')
    args = parser.parse_args()
    if args.last_turn < 0 or args.progress_every < 0 or args.workers < 1 or args.civilizations < 2:
        parser.error('Choose valid positive worker and civilization counts and nonnegative turn counts')
    rules = args.rules.resolve()
    options = game_definition(rules).options
    postures = (False, True) if args.human == 'both' else (args.human == 'cooperative',)
    aggressiveness = Aggressiveness(args.aggressiveness)
    tasks = [
        (rules, args.civilizations, seed, options.turn_limit - 1 if args.full_first and index == 0 else args.last_turn,
         cooperative, args.progress_every, aggressiveness)
        for cooperative in postures for index, seed in enumerate(args.seeds)
    ]
    failed = False
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(measure, task): task for task in tasks}
        for future in as_completed(futures):
            try:
                result = future.result()
            except Exception:
                _, _, seed, _, cooperative, _, _ = futures[future]
                print(f'Seed {seed} (cooperative={cooperative}) failed', file=sys.stderr)
                traceback.print_exc()
                failed = True
                continue
            print(json.dumps(result, ensure_ascii=False), flush=True)
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
