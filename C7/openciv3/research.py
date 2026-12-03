"""Research eligibility, selection, remaining cost, and turn estimates."""
import math
from collections import Counter
from collections.abc import Iterable

from .binary import single_precision
from .building_rules import BuildingEffect
from .game_state import GameState
from .hydrology import Hydrology
from .player_economy import player_commerce
from .players import Player
from .rules import TechnologyEffect
from .city_roads import connect_city_roads
from .worker_rules import improvement_for
from .world import Overlay


def acquire_technology(game: GameState, player: Player, technology: int, *, start_queued: bool = True) -> bool:
    _, _, acquired = acquire_technology_result(game, player, technology, start_queued=start_queued)
    return acquired


def acquire_technology_result(game: GameState, player: Player, technology: int, *,
                              start_queued: bool = True) -> tuple[GameState, Player, bool]:
    """Grant an advance and return any map and visibility changes with the player."""
    technologies = game.scenario.rules.technologies
    if not 0 <= technology < len(technologies):
        raise ValueError('Invalid technology index')
    if technology in player.known_technologies:
        return game, player, False
    tech = technologies[technology]
    if tech.effects & TechnologyEffect.FIRST_DISCOVERY_BONUS and not any(
            other.civilization != player.civilization and technology in other.known_technologies for other in game.players):
        player.free_technologies += 1
    player.known_technologies.add(technology)
    if any(improvement_for(job) in (Overlay.ROAD, Overlay.RAILROAD) and job.prerequisite == technology
           for job in game.scenario.rules.worker_jobs):
        game.players[player.civilization] = player
        cities = [city for city in game.cities if city.owner == player.civilization]
        previous = game.world
        game.world = connect_city_roads(previous, cities, game.players, game.scenario.rules)
        game.scenario.world = game.world
        changed = {(city.x, city.y) for city in cities
                   if previous.tile_at(city.x, city.y) != game.world.tile_at(city.x, city.y)}
        if changed:
            for owner in list(game.visibility):
                knowledge = game.visibility[owner]
                seen = changed & knowledge.visible
                if seen:
                    knowledge = knowledge.reveal(game.world, seen)
                    game.visibility[owner] = knowledge
    if player.era + 1 < game.scenario.era_count and all(index in player.known_technologies
            or item.effects & TechnologyEffect.OPTIONAL_FOR_ERA
            for index, item in enumerate(technologies) if item.era == player.era):
        player.era += 1
    if player.researching == technology:
        player = select_research(game, player, None)
    player.research_queue = [item for item in player.research_queue if item not in player.known_technologies]
    if start_queued:
        player, _ = start_queued_research_state(game, player)
    return game, player, True


def claim_free_technology_state(game: GameState, player: Player, technology: int) -> tuple[GameState, Player, bool]:
    if not 0 <= technology < len(game.scenario.rules.technologies):
        raise ValueError('Invalid technology index')
    tech = game.scenario.rules.technologies[technology]
    # Legacy free advances may bypass prerequisites, but not era restrictions.
    if player.free_technologies <= 0 or technology in player.known_technologies or tech.era > player.era:
        return game, player, False
    player.free_technologies -= 1
    game, player, _ = acquire_technology_result(game, player, technology)
    return game, player, True


def claim_free_technology(game: GameState, player: Player, technology: int) -> bool:
    _, _, claimed = claim_free_technology_state(game, player, technology)
    return claimed


def pick_ai_research_state(game: GameState, player: Player, *, automated_human: bool = False) -> tuple[GameState, Player]:
    """Spend automated free advances, then choose the cheapest available technology."""
    if (game.is_human_controlled(player) and not automated_human) or player.barbarian or player.defeated or not player.included:
        return game, player
    while player.free_technologies > 0:
        available = available_technologies(game, player)
        if not available:
            break
        game, player, claimed = claim_free_technology_state(game, player, available[0])
        if not claimed:
            break
    if player.researching is not None and player.researching not in player.known_technologies:
        return game, player
    player.research_queue = [item for item in player.research_queue if item not in player.known_technologies]
    player = select_research(game, player, None)
    if player.research_queue:
        head = player.research_queue[0]
        if head in available_technologies(game, player):
            return game, select_research(game, player, head)
    available = available_technologies(game, player)
    if available:
        # A stale/era-locked queue must not trap the AI in a retry loop.
        target = available[0]
        player.research_queue = [target] + [item for item in player.research_queue if item != target]
        player = select_research(game, player, target)
    return game, player


def pick_ai_research(game: GameState, player: Player, *, automated_human: bool = False) -> None:
    pick_ai_research_state(game, player, automated_human=automated_human)


def acquire_technologies_state(game: GameState, player: Player,
                               technologies: Iterable[int]) -> tuple[GameState, Player]:
    """Grant a batch of advances before spending AI bonuses or choosing research."""
    targets = list(technologies)
    if any(not 0 <= item < len(game.scenario.rules.technologies) for item in targets):
        raise ValueError('Invalid technology index')
    for target in targets:
        game, player, _ = acquire_technology_result(game, player, target, start_queued=False)
    player, _ = start_queued_research_state(game, player)
    return pick_ai_research_state(game, player)


def acquire_technologies(game: GameState, player: Player, technologies: Iterable[int]) -> None:
    acquire_technologies_state(game, player, technologies)


def great_library_advances(game: GameState) -> dict[int, tuple[int, ...]]:
    """Find advances shared by two known rivals while a Great Library is active."""
    rules = game.scenario.rules
    libraries = {index for index in game.great_wonders_built
                 if rules.buildings[index].effects & BuildingEffect.GAIN_ANY_TECH_KNOWN_BY_TWO_CIVS}
    if not libraries:
        return {}
    owners = {city.owner for city in game.cities if any(
        item.building in libraries
        and rules.buildings[item.building].rendered_obsolete_by not in game.players[city.owner].known_technologies
        for item in city.buildings)}
    awards: dict[int, tuple[int, ...]] = {}
    for owner in sorted(owners):
        player = game.players[owner]
        if not player.included or player.defeated or player.barbarian:
            continue
        discoveries: Counter[int] = Counter()
        for rival in game.players:
            if (rival.civilization != owner and rival.civilization in player.contacts
                    and rival.included and not rival.defeated and not rival.barbarian):
                for technology in rival.known_technologies - player.known_technologies:
                    discoveries[technology] += 1
        shared = [tech for tech, count in discoveries.items() if count >= 2]
        if shared:
            awards[owner] = tuple(sorted(shared, key=lambda tech: (rules.technologies[tech].era, tech)))
    return awards


def advance_research(game: GameState, player: Player, *, income: int | None = None) -> int | None:
    _, _, technology = advance_research_result(game, player, income=income)
    return technology


def advance_research_result(game: GameState, player: Player, *, income: int | None = None,
                            hydro: Hydrology | None = None) -> tuple[GameState, Player, int | None]:
    """Apply one science-income/update phase; return a completed technology ID.

    The future turn coordinator must call this once, before city growth.
    Completed human research waits for the selection popup; AI picks immediately.
    """
    if player.barbarian:
        return game, player, None
    current_income = player_commerce(game, player, hydro=hydro).beakers
    if income is None:
        income = current_income
    if income < 0:
        raise ValueError("Research income cannot be negative")
    player.beakers += income
    technology = player.researching
    if technology is None:
        return game, player, None
    player.turns_researched += 1
    # Preserve the legacy zero-income rule and elapsed-turn counter behavior.
    if current_income == 0:
        return game, player, None
    rules = game.scenario.rules.global_rules[0]
    if player.turns_researched < rules.minimum_research_time:
        return game, player, None
    if remaining_research_cost(game, player, technology) > 0 and player.turns_researched < rules.maximum_research_time:
        return game, player, None
    game, player, _ = acquire_technology_result(game, player, technology, start_queued=False)
    player.researching = None
    scoring = game.scenario.victory_point_rules
    if scoring is not None and not game.game_over:
        player.victory_points += scoring.research * max(0, game.scenario.rules.technologies[technology].cost) // 10
    game, player = pick_ai_research_state(game, player)
    return game, player, technology


def research_path(game: GameState, player: Player, technology: int) -> list[int]:
    """Build a prerequisite-first path, rejecting cycles and bad references."""
    technologies = game.scenario.rules.technologies
    result: list[int] = []
    visiting: set[int] = set()
    visited: set[int] = set()
    pending = [(technology, False)]
    while pending:
        index, expanded = pending.pop()
        if not 0 <= index < len(technologies):
            raise ValueError('Invalid technology index in research path')
        if index in player.known_technologies or index in visited:
            continue
        if expanded:
            visiting.remove(index)
            visited.add(index)
            result.append(index)
            continue
        if index in visiting:
            raise ValueError('Cyclic research prerequisites')
        visiting.add(index)
        pending.append((index, True))
        prerequisites = technologies[index].prerequisites
        if any(not 0 <= item < len(technologies) for item in prerequisites):
            raise ValueError('Invalid technology index in research path')
        # Preserve the legacy reversed cost ordering among independent siblings,
        # while ensuring shared dependencies always precede their dependents.
        for prerequisite in sorted(prerequisites, key=lambda item: technologies[item].cost):
            pending.append((prerequisite, False))
    return result


def start_queued_research_state(game: GameState, player: Player) -> tuple[Player, bool]:
    if player.researching is not None or not player.research_queue:
        return player, False
    head = player.research_queue[0]
    if head not in available_technologies(game, player):
        return player, False
    return select_research(game, player, head), True


def start_queued_research(game: GameState, player: Player) -> bool:
    _, started = start_queued_research_state(game, player)
    return started


def queue_research_state(game: GameState, player: Player, technology: int, *, append: bool = False) -> Player:
    path = research_path(game, player, technology)
    if append:
        queue = list(player.research_queue)
        if player.researching is not None and player.researching not in queue:
            queue.insert(0, player.researching)
        queue.extend(item for item in path if item not in queue)
        player.research_queue = queue
    else:
        player.research_queue = path
        player = select_research(game, player, None)
    player, _ = start_queued_research_state(game, player)
    return player


def queue_research(game: GameState, player: Player, technology: int, *, append: bool = False) -> None:
    queue_research_state(game, player, technology, append=append)


def available_technologies(game: GameState, player: Player) -> list[int]:
    technologies = game.scenario.rules.technologies
    return sorted((index for index, tech in enumerate(technologies)
                   if index not in player.known_technologies and tech.era <= player.era
                   and all(prerequisite in player.known_technologies for prerequisite in tech.prerequisites)),
                  key=lambda index: technologies[index].cost)


def select_research(game: GameState, player: Player, technology: int | None) -> Player:
    if technology is not None and technology not in available_technologies(game, player):
        raise ValueError('Technology is not available to research')
    player.researching = technology
    player.beakers = 0
    player.turns_researched = 0
    return player


def remaining_research_cost(game: GameState, player: Player, technology: int) -> int:
    if not 0 <= technology < len(game.scenario.rules.technologies):
        raise ValueError('Invalid technology index')
    size = game.scenario.world_size
    if size is None:
        raise ValueError('Research requires selected world-size rules')
    living = sum(other.included and not other.barbarian and not other.defeated for other in game.players)
    if not living:
        raise ValueError('Research requires a living civilization')
    known = sum((player.civilization, other.civilization) in game.diplomacy.relationships
                and technology in other.known_technologies for other in game.players)
    difficulty = game.scenario.difficulties[game.difficulty]
    factor = difficulty.human_cost_factor if game.is_human_controlled(player) else difficulty.ai_cost_factor
    if factor <= 0:
        raise ValueError('Research difficulty cost factor must be positive')
    knowledge = single_precision(1 - single_precision(known / single_precision(living * 1.75)))
    base = size.tech_rate * 10 * game.scenario.rules.technologies[technology].cost
    cost = single_precision(single_precision(single_precision(base) * knowledge) / (factor * 10))
    if player.researching == technology:
        cost = single_precision(cost - player.beakers)
    return max(0, math.floor(cost))


def estimate_research_turns(game: GameState, player: Player, technology: int, *,
                            beakers_per_turn: int | None = None) -> int | None:
    if beakers_per_turn is None:
        beakers_per_turn = player_commerce(game, player).beakers
    if beakers_per_turn == 0:
        return None
    rules = game.scenario.rules.global_rules[0]
    remaining = remaining_research_cost(game, player, technology)
    turns = (remaining + beakers_per_turn - 1) // beakers_per_turn
    # The original estimator applies elapsed turns even when previewing another
    # technology; preserve that behavior until research UI parity is reviewed.
    return max(min(turns, rules.maximum_research_time - player.turns_researched),
               rules.minimum_research_time - player.turns_researched)
