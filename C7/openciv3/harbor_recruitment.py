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
    technologies = game.scenario.rules.technologies
    next_era = player.era + 1
    eligible = {target for target in targets if technologies[target].era <= next_era}
    era_requirements: set[int] = set()
    if any(technologies[target].era == next_era for target in eligible):
        for index, technology in enumerate(technologies):
            if technology.era == player.era and not technology.effects & TechnologyEffect.OPTIONAL_FOR_ERA:
                era_requirements.update(research_path(game, player, index))
    gaps = {}
    for target in eligible - player.known_technologies:
        missing = set(research_path(game, player, target))
        if technologies[target].era == next_era:
            missing.update(era_requirements)
        if MIN_ADVANCES_AHEAD <= len(missing) <= MAX_ADVANCES_AHEAD:
            gaps[target] = len(missing)
    return gaps


def recruitment_quotes(market: HarborMarket, owner: int, site: RecruitmentSite) -> list[RecruitmentQuote]:
    if site not in recruitment_sites(market, owner):
        return []
    game = market.game
    rules = game.scenario.rules
    player = game.players[owner]
    ranks = [(index, rank.name.casefold() == 'elite') for index, rank in enumerate(rules.experience_levels)
             if rank.name.casefold() in ('veteran', 'elite')]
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
        for experience, elite in ranks:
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
