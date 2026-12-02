"""Difficulty-based AI reinforcements after the first movement round."""
from .city_production import create_city_unit
from .game_state import GameState
from .production_eligibility import can_train
from .trade_network import TradeNetwork
from .units import Unit


def spawn_starting_bonus(game: GameState, owner: int) -> tuple[Unit, ...]:
    """Called once by the round controller, after incrementing to turn one."""
    player = game.players[owner]
    cities = [city for city in game.cities if city.owner == owner]
    if game.turn != 1 or game.is_human_controlled(player) or player.barbarian or len(cities) != 1:
        return ()
    city = cities[0]
    rules = game.scenario.rules
    difficulty = game.scenario.difficulties[game.difficulty]
    global_rules = rules.global_rules[0]
    prototypes: list[int] = []
    for count, prototype in ((difficulty.extra_start_unit_1, global_rules.start_unit_type1),
                             (difficulty.extra_start_unit_2, global_rules.start_unit_type2)):
        if count > 0:
            if not 0 <= prototype < len(rules.units):
                raise ValueError('Invalid bonus starting unit prototype')
            prototypes.extend([prototype] * count)
    if difficulty.ai_defensive_units > 0 or difficulty.ai_offensive_units > 0:
        network = TradeNetwork(game, owner=city.owner)
        candidates = [index for index in range(len(rules.units)) if can_train(game, city, index, network=network)]
        if not candidates:
            raise ValueError('No eligible military starting unit')
        defender = max(candidates, key=lambda index: rules.units[index].defense)
        attacker = max(candidates, key=lambda index: rules.units[index].attack)
        prototypes.extend([defender] * difficulty.ai_defensive_units)
        prototypes.extend([attacker] * difficulty.ai_offensive_units)
    return tuple(create_city_unit(game, city, prototype) for prototype in prototypes)
