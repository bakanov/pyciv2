"""Install the optional learned controller on a reference game session."""
from dataclasses import replace
from functools import cache
from pathlib import Path
from random import Random

from openciv3.scenario_model import Civilization
from openciv3.turn_controller import TurnController

from .league_ai import LeagueCivilizationAI
from .league_policy import LeaguePolicy, load_policies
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


def enable_experimental_ai(controller: TurnController) -> None:
    game = controller.game
    policies = list(finalists())
    Random(game.seed ^ 0xC719).shuffle(policies)
    owners = [player.civilization for player in game.players_in_order()
              if player.included and not player.barbarian and not game.is_human_controlled(player)]
    assignments = {}
    for index, owner in enumerate(owners):
        policy = policies[index % len(policies)]
        strategy = policy.war_strategy or civilization_strategy(game.scenario.civilizations[owner])
        assignments[owner] = replace(policy, war_strategy=strategy)
    game.diplomacy.experimental = True
    controller.ai = LeagueCivilizationAI(plans=controller.ai.plans, strategy_updates=controller.ai.strategy_updates,
                                         policies=assignments)
