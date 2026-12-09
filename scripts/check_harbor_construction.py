"""Check whether an established chartered port reinvests after losing its market."""
from dataclasses import asdict
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'C7'))

from civ3_ai.economic_ai import adjust_sliders
from openciv3.harbor_policy import HANDWRITTEN, HarborPolicy, learned_model, override_policy
from openciv3.savegame import load
from openciv3.turn_phases import advance_economic_round_state


def watch(profile: HarborPolicy, turns: int) -> dict:
    controller = load(ROOT / 'scenarios/Merchant-Coast.c7py')
    game = controller.game
    city = next(c for c in game.cities if c.name == 'Carthage')
    site, owner = city.id, city.owner
    index = next(i for i, b in enumerate(game.scenario.rules.buildings) if b.name == 'Marketplace')
    city.buildings[:] = [b for b in city.buildings if b.building != index]
    city.select_inflow(None)
    city.shields_stored = 0
    game.harbor_trade.merchants = frozenset({owner})
    game.diplomacy.experimental = True
    chosen, finished = None, None
    with override_policy(game, {owner: profile}):
        for _ in range(turns):
            for player in game.players_in_order():
                if player.included and not player.barbarian and not game.is_human_controlled(player):
                    # Normal turn management allots a luxury budget and assigns
                    # workers. This particularly matters after the city grows.
                    adjust_sliders(game, player)
                player.has_played_current_turn = True
            game, reports = advance_economic_round_state(game, rng=controller.rng)
            city = next(c for c in game.cities if c.id == site)
            if chosen is None and city.producing_building == index:
                chosen = game.turn
            if finished is None and any((site, index) in r.buildings_created for r in reports):
                finished = game.turn
    account = game.harbor_trade.accounts.get((site, owner))
    return {'selected': chosen, 'completed': finished, 'final_size': city.size,
            'account': asdict(account) if account is not None else None}


if __name__ == '__main__':
    print(json.dumps({name: watch(policy, 80) for name, policy in
                      [('handwritten', HANDWRITTEN), ('learned', learned_model()[1])]}, indent=2))
