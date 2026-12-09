"""Install the ranked AI roster on a reference game session."""
from bisect import bisect_right
from dataclasses import dataclass, replace
from functools import cache
from itertools import accumulate
import json
from pathlib import Path
from random import Random

from openciv3.diplomacy_actions import experimental_war_age
from openciv3.game_state import GameState
from openciv3.scenario_model import Civilization
from openciv3.turn_controller import TurnController
from openciv3.war_history import remember_war

from .league_ai import HANDWRITTEN, LeagueCivilizationAI
from .campaign_planner import CampaignPlanner
from .league_policy import LeaguePolicy, load_policies
from .policy_audit import PolicyAudit
from .war_diplomacy import Aggressiveness, assign_leader_personalities
from .war_forecasting import WarForecaster
from .war_strategy import WarStrategy


@dataclass(frozen=True)
class RosterEntry:
    policy: LeaguePolicy | str
    weight: int


@cache
def finalists() -> tuple[LeaguePolicy, ...]:
    catalogue = Path(__file__).with_name('experimental_policies.jsonl')
    policies = tuple(load_policies(catalogue).values())
    if not policies:
        raise ValueError('Experimental AI needs its policy catalogue')
    return policies


@cache
def ranked_roster() -> tuple[RosterEntry, ...]:
    directory = Path(__file__).parent
    portable = load_policies(directory / 'experimental_trained_policies.jsonl')
    catalogue = {policy.id: policy for policy in finalists()}
    if portable.keys() & catalogue.keys():
        raise ValueError('Experimental AI catalogues contain a duplicate policy')
    catalogue.update(portable)
    entries = json.loads((directory / 'experimental_roster.json').read_text(encoding='utf-8'))
    roster = []
    seen = set()
    for entry in entries:
        policy, weight = entry['policy'], entry['weight']
        known = policy in catalogue if type(policy) is int else policy in HANDWRITTEN
        if not known or policy in seen or type(weight) is not int or weight < 1:
            raise ValueError(f'Invalid experimental roster entry {entry!r}')
        seen.add(policy)
        roster.append(RosterEntry(catalogue[policy] if type(policy) is int else policy, weight))
    if (not roster or not isinstance(roster[0].policy, LeaguePolicy)
            or any(entry.weight >= roster[0].weight for entry in roster[1:])):
        raise ValueError('The highest weighted experimental policy must be the first learned entry')
    return tuple(roster)


def civilization_strategy(civilization: Civilization) -> WarStrategy:
    traits = {trait.casefold() for trait in civilization.traits}
    aggression = max(0, min(4, civilization.aggression))
    # Aggression affects deployment. The militaristic trait sets the budget.
    if 'militaristic' in traits:
        military_share = 0.70
    elif 'expansionist' in traits or aggression <= 1:
        military_share = 0.30
    else:
        military_share = 0.45
    return WarStrategy(military_share, 0.15 + 0.17 * aggression)


def assign_experimental_policies(
    game: GameState, *, followed_policy: LeaguePolicy | None = None,
) -> dict[int, LeaguePolicy | str]:
    """Reserve a seat for the leader and sample the rest in proportion to rank."""
    owners = [player.civilization for player in game.players_in_order()
              if player.included and not player.barbarian and not game.is_human_controlled(player)]
    if not owners:
        return {}
    roster = ranked_roster()
    rng = Random(game.seed ^ 0xC719)
    champion_owner = game.human_player if game.autopilot_mode else rng.choice(owners)
    others = [owner for owner in owners if owner != champion_owner]
    limits = list(accumulate(entry.weight for entry in roster))
    total = limits[-1]
    phase = rng.randrange(total)
    # Spread the remaining seats over the weighted roster. One draw per equal
    # interval limits duplicate picks, including on maps with few opponents.
    choices = [roster[bisect_right(limits, (index * total + phase) // len(others))].policy
               for index in range(len(others))]
    rng.shuffle(choices)
    assigned = dict(zip(others, choices, strict=True))
    assigned[champion_owner] = (followed_policy if game.autopilot_mode and followed_policy is not None
                                else roster[0].policy)
    return {
        owner: replace(policy, war_strategy=policy.war_strategy
                       or civilization_strategy(game.scenario.civilizations[owner]))
        if isinstance(policy, LeaguePolicy) else policy
        for owner in owners for policy in (assigned[owner],)
    }


def enable_experimental_ai(
    controller: TurnController, *, aggressiveness: Aggressiveness | None = None,
    followed_policy: LeaguePolicy | None = None,
) -> None:
    game = controller.game
    ai = controller.ai
    if aggressiveness is None:
        aggressiveness = ai.aggressiveness if isinstance(ai, LeagueCivilizationAI) else Aggressiveness.BALANCED
    assignments = assign_experimental_policies(game, followed_policy=followed_policy)
    audit = ai.policy_audit if isinstance(ai, LeagueCivilizationAI) and ai.policy_audit is not None else PolicyAudit()
    audit.autopilot_policy_pinned = game.autopilot_mode and followed_policy is not None
    game.diplomacy.experimental = True
    # Older saves and authored wars can lack a declaration recorded by this AI.
    wars = {(min(left, right), max(left, right)) for (left, right), relation in game.diplomacy.relationships.items()
            if left > 0 and right > 0 and relation.at_war
            and not game.players[left].defeated and not game.players[right].defeated}
    for left, right in sorted(wars):
        if (left, right) not in game.diplomacy.war_memories:
            started = game.turn - experimental_war_age(game, left, right)
            game = remember_war(game, left, right, started=started)
    controller.game = game
    controller.ai = LeagueCivilizationAI(plans=ai.plans, strategy_updates=ai.strategy_updates,
                                        policies={owner: policy for owner, policy in assignments.items()
                                                  if isinstance(policy, LeaguePolicy)},
                                        handwritten={owner: (policy, False) for owner, policy in assignments.items()
                                                     if isinstance(policy, str)},
                                        personalities=assign_leader_personalities(game, list(assignments)),
                                        aggressiveness=aggressiveness, campaign_planner=CampaignPlanner.discover(),
                                        war_forecaster=WarForecaster.discover(game),
                                        policy_audit=audit)
    controller.ai.bind_harbor_policies(game)
