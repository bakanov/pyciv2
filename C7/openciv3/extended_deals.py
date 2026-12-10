"""Engine transactions for the diplomacy league's additional agreements."""
from dataclasses import dataclass
from random import Random

from strategy.grid_geometry import distance

from .cities import City
from .city_lifecycle import transfer_city_state
from .deal_lifecycle import register_deal_state
from .diplomacy import Loan
from .diplomacy_actions import WarDeclaration, _validate_pair, accepts_contact, active_peace, declare_war_state
from .game_state import GameState
from .hydrology import is_water
from .recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from .trading import TradeDeal, TradeOffer, execute_deal_state, validate_deal
from .unit_missions import clear_unit_missions_state
from .unit_movement import store_moved_unit
from .unit_rules import UnitDomain
from .units import Unit
from .war_history import remember_losses
from .worker_jobs import cancel_worker_job


@dataclass(frozen=True)
class ExtendedDeal:
    kind: str
    requester: int
    recipient: int
    gold: int = 0     # Signed payment by the requester, or loan principal received.
    opponent: int | None = None
    city: int = 0     # Signed city ID plus one. Positive terms give it to the recipient.
    repayment: int = 0
    duration: int = 18


@dataclass(frozen=True)
class CityCession:
    city: City
    garrison: tuple[Unit, ...] = ()
    destination: City | None = None


def plan_city_cession(game: GameState, city: City, buyer: int) -> CityCession | None:
    """Find a friendly withdrawal site before peace terms are committed."""
    seller = city.owner
    if city.is_village or city.capital or city.size <= 0 or any(c.owner == buyer and c.name == city.name for c in game.cities):
        return None
    retained = [c for c in game.cities if c.owner == seller and c.id != city.id and c.size > 0]
    if not retained:
        return None

    occupants = [unit for unit in game.units if (unit.x, unit.y) == (city.x, city.y)]
    if any(unit.owner not in (seller, buyer) for unit in occupants):
        return None
    garrison = tuple(unit for unit in occupants if unit.owner == seller)
    if not garrison:
        return CityCession(city)
    own_units = {unit.id for unit in garrison}
    if any(unit.transported_by is not None and unit.transported_by not in own_units for unit in garrison):
        return None

    world = game.world
    origin = world.tile_at(city.x, city.y)
    if origin is None:
        return None
    prototypes = game.scenario.rules.units
    domains = {prototypes[unit.prototype].domain for unit in garrison if unit.transported_by is None}
    foreign_positions = {(unit.x, unit.y) for unit in game.units if unit.owner != seller}
    destinations = []
    for candidate in retained:
        point = candidate.x, candidate.y
        tile = world.tile_at(*point)
        if tile is None or point in foreign_positions:
            continue
        if UnitDomain.LAND in domains and is_water(tile):
            continue
        if UnitDomain.SEA in domains and not (is_water(tile) or any(is_water(t) for t in world.neighbors(tile))):
            continue
        destinations.append(((tile.continent != origin.continent, distance(world, origin, tile), candidate.id), candidate))
    best = min(destinations, default=None, key=lambda option: option[0])
    return CityCession(city, garrison, best[1]) if best is not None else None


def current_pact(game: GameState, first: int, second: int, kind: DealKind) -> bool:
    relation = game.diplomacy.relationships.get((first, second))
    return relation is not None and any(deal.kind == kind and deal.is_active(game.turn)
                                        for deal in relation.deals)


def to_trade(deal: ExtendedDeal) -> TradeDeal:
    a, b = deal.requester, deal.recipient
    if deal.kind == "loan":
        return TradeDeal(a, b, TradeOffer(), TradeOffer(gold=deal.gold))
    peace = deal.kind == "peace"
    return TradeDeal(a, b, TradeOffer(gold=max(0, deal.gold), peace=peace),
                     TradeOffer(gold=max(0, -deal.gold), peace=peace))


def can_grant_access(game: GameState, traveler: int, host: int) -> bool:
    return (not game.diplomacy.at_war(traveler, host)
            and not game.diplomacy.has_passage(traveler, host, game.turn))


def loan_venue(game: GameState, borrower: int, lender: int) -> int | None:
    if game.harbor_trade is None or lender not in game.harbor_trade.merchants:
        return None
    from .harbor_credit import loan_markets
    from .harbor_trade import HarborMarket
    venues = loan_markets(HarborMarket(game), borrower, lender)
    if not venues:
        raise ValueError('This loan needs a reachable market run by the lender.')
    return venues[0]


def validate_extended_deal(game: GameState, deal: ExtendedDeal) -> CityCession | None:
    if not game.diplomacy.experimental:
        raise ValueError('Experimental agreements require Experimental AI mode')
    a, b = deal.requester, deal.recipient
    _validate_pair(game, a, b)
    if deal.kind not in ("peace", "passage", "joint_war", "sponsor_war", "loan", "defense", "non_aggression"):
        raise ValueError("Unknown extended treaty")
    pa, pb = game.players[a], game.players[b]
    if deal.duration <= 0 or a not in pb.contacts or b not in pa.contacts:
        raise ValueError("An agreement requires mutual contact and a positive term")
    if not accepts_contact(game, a, b) or not accepts_contact(game, b, a):
        raise ValueError("Both sides must be willing to meet")
    validate_deal(game, TradeDeal(a, b, TradeOffer(), TradeOffer()) if deal.kind == "loan" else to_trade(deal))
    if (deal.city and deal.kind != "peace") or (deal.opponent is not None and deal.kind not in ("joint_war", "sponsor_war")):
        raise ValueError("Terms do not match the treaty")
    if deal.kind == "loan":
        if (not 0 < deal.gold <= pb.gold or not deal.gold <= deal.repayment <= 2 * deal.gold
                or any(loan.borrower == a for loan in game.diplomacy.loans)):
            raise ValueError("The loan cannot be funded or the borrower already has credit outstanding")
        loan_venue(game, a, b)
    elif deal.repayment:
        raise ValueError("Only loans have installments")
    if deal.kind == "passage" and not can_grant_access(game, a, b):
        raise ValueError("Right of Passage requires peace and no current grant in this direction")
    if deal.kind in ("defense", "non_aggression"):
        kind = DealKind.DEFENSIVE_PACT if deal.kind == "defense" else DealKind.NON_AGGRESSION
        relationship = game.diplomacy.relationships.get((a, b))
        if (game.diplomacy.locked_peace(a, b) or current_pact(game, a, b, kind)
                or (deal.kind == "defense" and relationship is not None and relationship.mutual_protection)):
            raise ValueError("A corresponding pact is already active")
    if deal.kind == "joint_war":
        rival = deal.opponent
        if rival is None or rival in (a, b) or rival not in pa.contacts or rival not in pb.contacts:
            raise ValueError("Both signatories must know the common enemy")
        _validate_pair(game, a, rival)
        relation = game.diplomacy.relationships.get((a, b))
        if (all(game.diplomacy.at_war(owner, rival) for owner in (a, b))
                or any(game.diplomacy.locked_peace(owner, rival) for owner in (a, b))
                or any(active_peace(game, owner, rival) for owner in (a, b))
                or (relation is not None and any(item.kind == DealKind.MILITARY_ALLIANCE
                                                 and item.against == rival and item.is_active(game.turn)
                                                 for item in relation.deals))):
            raise ValueError("Joint war conflicts with an existing war commitment")
    if deal.kind == "sponsor_war":
        rival = deal.opponent
        if rival is None or rival in (a, b) or rival not in pa.contacts or rival not in pb.contacts:
            raise ValueError("Both participants must know the target of a sponsored war")
        _validate_pair(game, b, rival)
        relation = game.diplomacy.relationships.get((b, rival))
        if (deal.gold < 0 or game.diplomacy.at_war(a, rival) or game.diplomacy.at_war(b, rival)
                or game.diplomacy.locked_peace(a, rival) or game.diplomacy.locked_peace(b, rival)
                or active_peace(game, b, rival) or (relation is not None and relation.mutual_protection)):
            raise ValueError("Sponsored war conflicts with an existing commitment")
    if deal.city:
        seller, buyer = (a, b) if deal.city > 0 else (b, a)
        city = next((city for city in game.cities if city.id == abs(deal.city) - 1), None)
        if city is None or city.owner != seller or (cession := plan_city_cession(game, city, buyer)) is None:
            raise ValueError("Ceding a city requires a noncapital, a retained city, and a safe garrison withdrawal")
        return cession
    return None


def sponsor_war_state(game: GameState, deal: ExtendedDeal, *, rng: Random) -> tuple[GameState, WarDeclaration]:
    if deal.kind != "sponsor_war" or deal.opponent is None:
        raise ValueError("A sponsored war requires a target")
    validate_extended_deal(game, deal)
    game = execute_deal_state(game, to_trade(deal))
    return declare_war_state(game, deal.recipient, deal.opponent, rng=rng)


def execute_extended_deal(game: GameState, deal: ExtendedDeal, *, rng: Random) -> GameState:
    if deal.kind == "sponsor_war":
        return sponsor_war_state(game, deal, rng=rng)[0]
    cession = validate_extended_deal(game, deal)
    a, b = deal.requester, deal.recipient
    if deal.kind == "loan":
        venue = loan_venue(game, a, b)
        if venue is not None:
            from .harbor_trade import HarborMarket
            HarborMarket(game).begin_trading(venue)
        game.players[b].gold -= deal.gold
        if venue is None:
            game.players[a].gold += deal.gold
        else:
            assert game.harbor_trade is not None
            game.harbor_trade.lend(a, venue, deal.gold)
        game.diplomacy.loans.append(Loan(a, b, deal.repayment, deal.duration, game.turn + 1, venue))
        return game

    game = execute_deal_state(game, to_trade(deal))
    if deal.kind == "passage":
        return register_deal_state(game, a, b, RecurringDeal(
            DealType.DIPLOMATIC_AGREEMENT, DealKind.ACCESS_GRANT, DealDirection.INBOUND,
            duration=deal.duration, start=game.turn))
    if deal.kind == "joint_war":
        assert deal.opponent is not None
        for owner in (a, b):
            if not game.diplomacy.at_war(owner, deal.opponent):
                game, _ = declare_war_state(game, owner, deal.opponent, rng=rng)
        return register_deal_state(game, a, b, RecurringDeal(
            DealType.ALLIANCE, DealKind.MILITARY_ALLIANCE, DealDirection.EXCHANGE,
            duration=deal.duration, start=game.turn, against=deal.opponent))
    if deal.kind in ("non_aggression", "defense"):
        kind = DealKind.NON_AGGRESSION if deal.kind == "non_aggression" else DealKind.DEFENSIVE_PACT
        return register_deal_state(game, a, b, RecurringDeal(
            DealType.DIPLOMATIC_AGREEMENT, kind, DealDirection.EXCHANGE,
            duration=deal.duration, start=game.turn))
    if cession is not None:
        buyer = b if deal.city > 0 else a
        index = next(index for index, city in enumerate(game.cities) if city.id == cession.city.id)
        city = game.cities[index]
        if cession.destination is not None:
            x, y = cession.destination.x, cession.destination.y
            for guard in cession.garrison:
                unit = next(unit for unit in game.units if unit.id == guard.id)
                game, unit = clear_unit_missions_state(game, unit)
                cancel_worker_job(unit)
                unit.x, unit.y = x, y
                unit.previous_x, unit.previous_y = x, y
                unit.movement_remaining = 0.0
                unit.fortified = unit.transported_by is not None
                unit.facing_override = None
                game = store_moved_unit(game, unit)
        game = remember_losses(game, city.owner, buyer, cities=1)
        game = transfer_city_state(game, city, buyer)
    return game


