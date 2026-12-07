"""Install the optional learned controller on a reference game session."""
from dataclasses import replace
from functools import cache
from itertools import cycle
from pathlib import Path
from random import Random

from openciv3.diplomacy_actions import experimental_war_age
from openciv3.scenario_model import Civilization
from openciv3.turn_controller import TurnController
from openciv3.war_history import remember_war

from .league_ai import LeagueCivilizationAI
from .campaign_planner import CampaignPlanner
from .league_policy import LeaguePolicy, load_policies
from .policy_audit import PolicyAudit
from .war_diplomacy import Aggressiveness, assign_leader_personalities
from .war_strategy import WarStrategy


@cache
def finalists() -> tuple[LeaguePolicy, ...]:
    catalogue = Path(__file__).with_name('experimental_policies.jsonl')
    policies = tuple(load_policies(catalogue).values())
    if not policies:
        raise ValueError('Experimental AI needs its policy catalogue')
    return policies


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


def enable_experimental_ai(controller: TurnController, *, aggressiveness: Aggressiveness | None = None) -> None:
    game = controller.game
    ai = controller.ai
    if aggressiveness is None:
        aggressiveness = ai.aggressiveness if isinstance(ai, LeagueCivilizationAI) else Aggressiveness.BALANCED
    ranked = finalists()
    # The shipped catalogue is in held-out league ranking order.
    viewer_policy = ranked[0] if game.autopilot_mode else None
    policies = list(ranked[1:] or ranked) if viewer_policy is not None else list(ranked)
    Random(game.seed ^ 0xC719).shuffle(policies)
    owners = [player.civilization for player in game.players_in_order()
              if player.included and not player.barbarian and not game.is_human_controlled(player)]
    assignments = {}
    opponents = cycle(policies)
    for owner in owners:
        policy = viewer_policy if viewer_policy is not None and owner == game.human_player else next(opponents)
        strategy = policy.war_strategy or civilization_strategy(game.scenario.civilizations[owner])
        assignments[owner] = replace(policy, war_strategy=strategy)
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
                                        policies=assignments, personalities=assign_leader_personalities(game, owners),
                                        aggressiveness=aggressiveness, campaign_planner=CampaignPlanner.discover(),
                                        policy_audit=ai.policy_audit if isinstance(ai, LeagueCivilizationAI)
                                        and ai.policy_audit is not None else PolicyAudit())
