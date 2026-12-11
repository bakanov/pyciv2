"""Recruit foreign-trained units from independent merchants at an open port."""

from dataclasses import dataclass

from civ3_ai.war_strategy import at_civilization_war, military_prototype

from .city_production import create_ranked_city_unit_state
from .game_state import GameState
from .harbor_trade import HarborMarket, point
from .players import Player
from .research import research_path
from .rules import TechnologyEffect
from .trade_calculator import UnitImportPrice, quote_unit_import
from .unit_entry import can_defend_on_land
from .unit_rules import UnitAbility, UnitDomain, UnitStrategy
from .units import Unit


MIN_ADVANCES_AHEAD = 3
MAX_ADVANCES_AHEAD = 7


@dataclass(frozen=True)
class RecruitmentSite:
    port: int
    venue: int


@dataclass(frozen=True)
class RecruitmentQuote:
    buyer: int
    site: RecruitmentSite
    prototype: int
    experience: int
    advances: int
    price: UnitImportPrice
    turn: int
    next_unit_id: int


def recruitment_sites(market: HarborMarket, owner: int) -> list[RecruitmentSite]:
    if owner not in market.book.merchants:
        return []
    player = market.game.players[owner]
    if not player.included or player.defeated:
        return []
    venues = [city for city in market.markets.values() if city.owner == owner]
    if not venues:
        return []
    sites: list[RecruitmentSite] = []
    for port in sorted(market.ports.get(owner, ()), key=lambda city: (city.name, city.id)):
        if not market.routes.open_port(port):
            continue
        closest = min(((route.weight, venue.id) for venue in venues
                       if (route := market.routes.delivery(owner, point(port), point(venue))) is not None),
                      default=None)
        if closest is not None:
            sites.append(RecruitmentSite(port.id, closest[1]))
    return sites


def _advance_gaps(game: GameState, player: Player, targets: set[int]) -> dict[int, int]:
    """Find the shortest qualifying research path for each unknown unlock."""
    technologies = game.scenario.rules.technologies
    next_era = player.era + 1
    eligible = {target for target in targets - player.known_technologies if technologies[target].era <= next_era}

    def branch_lengths(order: list[int], era_entry: set[int]) -> dict[int, set[int]]:
        lengths: dict[int, set[int]] = {}
        for index in order:
            technology = technologies[index]
            if technology.prerequisites:
                # research_path orders every unknown prerequisite before its dependents.
                previous = {length for prerequisite in technology.prerequisites
                            for length in lengths.get(prerequisite, {0})}
            else:
                previous = era_entry if technology.era == next_era else {0}
            lengths[index] = {length + 1 for length in previous if length < MAX_ADVANCES_AHEAD}
        return lengths

    era_requirements: set[int] = set()
    era_entry = {0}
    if any(technologies[target].era == next_era for target in eligible):
        required = {index: research_path(game, player, index) for index, technology in enumerate(technologies)
                    if technology.era == player.era and index not in player.known_technologies
                    and not technology.effects & TechnologyEffect.OPTIONAL_FOR_ERA}
        if required:
            dependencies = {index for path in required.values() for index in path[:-1]}
            order = list(dict.fromkeys(index for path in required.values() for index in path))
            era_requirements.update(order)
            lengths = branch_lengths(order, {0})
            # The next era's root advances can follow any branch that could finish the current era.
            era_entry = {length for index in required.keys() - dependencies for length in lengths[index]}

    gaps = {}
    for target in eligible:
        path = research_path(game, player, target)
        distances = branch_lengths(path, era_entry)[target]
        # A complete research plan can also qualify when several short branches converge.
        plan = len(era_requirements.union(path)) if technologies[target].era == next_era else len(path)
        distances.add(plan)
        gap = min((length for length in distances if MIN_ADVANCES_AHEAD <= length <= MAX_ADVANCES_AHEAD), default=None)
        if gap is not None:
            gaps[target] = gap
    return gaps


def recruitment_quotes(market: HarborMarket, owner: int, site: RecruitmentSite) -> list[RecruitmentQuote]:
    if site not in recruitment_sites(market, owner):
        return []
    game = market.game
    rules = game.scenario.rules
    player = game.players[owner]
    ranks = {index: rank.name.casefold() == 'elite' for index, rank in enumerate(rules.experience_levels)
             if rank.name.casefold() in ('veteran', 'elite')}
    first_promotion = rules.global_rules[0].default_unit_experience + 1
    # Localized ranks use the same promotion order as city training.
    for index, elite in enumerate((False, True), start=first_promotion):
        if index < len(rules.experience_levels) and index not in ranks and elite not in ranks.values():
            ranks[index] = elite
    if not ranks:
        return []
    candidates = [(index, kind) for index, kind in enumerate(rules.units)
                  if (0 <= kind.prerequisite < len(rules.technologies) and kind.shield_cost > 0
                      and not kind.unproducible and military_prototype(kind)
                      and not kind.abilities & (UnitAbility.KING | UnitAbility.LEADER | UnitAbility.ARMY)
                      and not kind.strategies & UnitStrategy.FLAG)]
    gaps = _advance_gaps(game, player, {kind.prerequisite for _, kind in candidates})
    discounted = point(market.cities[site.port]) in market.routes.trade_ports
    quotes: list[RecruitmentQuote] = []
    shown: set[tuple[str, int]] = set()
    for index, kind in candidates:
        advances = gaps.get(kind.prerequisite)
        key = (kind.name, kind.prerequisite)
        if advances is None or key in shown:
            continue
        shown.add(key)
        for experience, elite in ranks.items():
            if rules.experience_levels[experience].base_hit_points + kind.hp_bonus <= 0:
                continue
            price = quote_unit_import(kind.shield_cost, rules.global_rules[0].shield_value_in_gold,
                                      elite=elite, trade_harbor=discounted)
            quotes.append(RecruitmentQuote(owner, site, index, experience, advances, price, game.turn,
                                           game.next_unit_id))
    return sorted(quotes, key=lambda row: (row.advances, rules.units[row.prototype].name, row.price.total))


def hire_recruit(market: HarborMarket, quote: RecruitmentQuote) -> Unit:
    game = market.game
    if game.game_over or quote not in recruitment_quotes(market, quote.buyer, quote.site):
        raise ValueError('This recruitment quote is no longer available.')
    player = game.players[quote.buyer]
    if player.gold < quote.price.total:
        raise ValueError(f'This unit costs {quote.price.total} treasury gold.')
    port = market.cities[quote.site.port]
    market.begin_trading(quote.site.venue)
    _, unit = create_ranked_city_unit_state(game, port, quote.prototype, quote.experience)
    # A recruit arrives now and receives its first movement allowance next turn.
    unit.movement_remaining = 0.0
    player.gold -= quote.price.total
    market.invalidate_finance()
    rank = game.scenario.rules.experience_levels[unit.experience].name
    market.book.record(game.turn, {quote.buyer}, f'{rank} {unit.name} recruited at {port.name} · {quote.price.total} gold')
    return unit


def recruit_for_ai(market: HarborMarket, owner: int) -> None:
    game = market.game
    player = game.players[owner]
    if player.human or not at_civilization_war(game, owner):
        return
    # Keep funds available for trade and debt service, even at an exposed port.
    budget = min(player.gold // 3, market.cash(owner))
    rules = game.scenario.rules
    best: tuple[float, int, RecruitmentQuote] | None = None
    for site in recruitment_sites(market, owner):
        location = point(market.cities[site.port])
        garrison = sum(rules.units[unit.prototype].defense for unit in game.units
                       if unit.owner == owner and (unit.x, unit.y) == location and can_defend_on_land(game, unit))
        for quote in recruitment_quotes(market, owner, site):
            kind = rules.units[quote.prototype]
            improvement = kind.defense - garrison
            if quote.price.total > budget or kind.domain != UnitDomain.LAND or improvement <= 0:
                continue
            health = rules.experience_levels[quote.experience].base_hit_points + kind.hp_bonus
            rating = (improvement * health / quote.price.total, -quote.price.total)
            if best is None or rating > best[:2]:
                best = (*rating, quote)
    if best is not None:
        hire_recruit(market, best[2])
