"""Peace proposals, fiscal reserves, and signed terms for league policies."""
from collections.abc import Iterator

from openciv3.diplomacy_actions import experimental_war_age
from openciv3.extended_deals import ExtendedDeal, plan_city_cession

from .decision_noise import decision_jitter
from .diplomacy_planner import Briefing

RESERVE = 20
REFERENCE_GOLD = 24
MINIMUM_PEACE_PAYMENT = 30


def war_weariness(brief: Briefing, other: int) -> float:
    """Short campaigns have little incentive to settle. Costs grow each turn."""
    game = brief.game
    first, second = sorted((brief.owner, other))
    age = experimental_war_age(game, first, second)
    resolve = decision_jitter(game, first, 'war resolve', (second,), 2.5, turn=game.turn - age)
    return max(-6.0, min(9.0, (age - 13.5 - resolve) / 2.1))


def treaty_price_unit(brief: Briefing) -> int:
    """Value a payment in turns of economic output, including research commerce."""
    commerce = brief.commerce
    return max(REFERENCE_GOLD, 4 * commerce.gross_gold, 2 * commerce.taxable_commerce)


def peace_price_unit(brief: Briefing) -> int:
    return max(2 * MINIMUM_PEACE_PAYMENT, treaty_price_unit(brief))


def cash_above_reserve(cash: int, unit: int) -> int:
    return max(0, cash - max(RESERVE, min(unit // 2, cash // 3)))


def peace_budget(brief: Briefing) -> int:
    cash = brief.game.players[brief.owner].gold
    return min(brief.spendable_treasury, cash_above_reserve(cash, peace_price_unit(brief)))


def peace_financial_pressure(brief: Briefing) -> float:
    cash = max(0, brief.game.players[brief.owner].gold - RESERVE)
    shortfall = max(0, -6 * brief.net_gold - cash)
    return 20 * min(1.0, shortfall / peace_price_unit(brief)) if shortfall else 0.0


def _payments(unit: int, budget: int) -> tuple[int, ...]:
    # A payment represents at least half the reference economy unit.
    half = (unit + 1) // 2
    if budget < half:
        return ()
    return tuple(sorted({min(budget, amount) for amount in (half, unit, 2 * unit)}))


def peace_offers(brief: Briefing, other: int) -> Iterator[tuple[ExtendedDeal, float]]:
    """Generate gold settlements, boundary-city cessions, and compensated cessions."""
    game, owner = brief.game, brief.owner
    unit = peace_price_unit(brief)
    own_prices = _payments(unit, peace_budget(brief))
    their_prices = _payments(unit, cash_above_reserve(game.players[other].gold, unit))
    prior = 48 - 13 * (brief.ratio(owner, other) - 1) + 8 * len(brief.wars) + peace_financial_pressure(brief)
    for payment in reversed(their_prices):
        yield ExtendedDeal("peace", owner, other, -payment), prior
    yield ExtendedDeal("peace", owner, other), prior
    for payment in own_prices:
        yield ExtendedDeal("peace", owner, other, payment), prior

    visible = game.visibility[owner].visible
    for seller, buyer, direction, compensation in (
        (owner, other, 1, their_prices), (other, owner, -1, own_prices),
    ):
        centers = brief.centers.get(buyer, [])
        candidates = sorted(
            (city for city in game.cities if city.owner == seller and not city.capital
             and (seller == owner or (city.x, city.y) in visible)
             and (tile := game.world.tile_at(city.x, city.y)) is not None
             and brief.nearby(tile, centers)),
            key=lambda city: (city.size, len(city.buildings), city.id),
        )
        for city in candidates:
            if plan_city_cession(game, city, buyer) is not None:
                term = direction * (city.id + 1)
                yield ExtendedDeal("peace", owner, other, city=term), prior
                if compensation:
                    yield ExtendedDeal("peace", owner, other, -direction * compensation[0], city=term), prior
                break


def peace_features(brief: Briefing, deal: ExtendedDeal, proposing: bool) -> tuple[float, float, float]:
    """Preserve the learned roles for war exhaustion, cities, and net gold."""
    unrest = sum(city.disorder for city in brief.game.cities if city.owner == brief.owner)
    exhaustion = (unrest * 14 + len(brief.wars) * 6) / 65.0
    city_value = 0.0
    if deal.city:
        city = next(city for city in brief.game.cities if city.id == abs(deal.city) - 1)
        value = (10 * city.size + 5 * len(city.buildings)) / 100.0
        city_value = value if (deal.city > 0) != proposing else -value
    gold = (-deal.gold if proposing else deal.gold) / peace_price_unit(brief) if deal.gold else 0.0
    return exhaustion, city_value, gold


def peace_response_prior(brief: Briefing, proposer: int) -> float:
    return 50 - 14 * (brief.ratio(brief.owner, proposer) - 1) + peace_financial_pressure(brief)


def peace_terms_value(brief: Briefing, other: int, features: tuple[float, float, float]) -> float:
    """Add the net value of terms to a policy's baseline willingness to end the war."""
    _, city_value, gold = features
    if city_value < 0:
        # A vulnerable frontier city is less costly to give up peacefully.
        city_value *= (1 + min(1.0, brief.ratio(brief.owner, other))) / 2
    return REFERENCE_GOLD * gold + 75 * city_value
