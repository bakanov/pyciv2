"""Move earned trade commissions out of escrow and into the operator's treasury."""

from dataclasses import replace

from .game_state import GameState
from .harbor_trade_state import Cargo, ResourceCommission
from .trade_calculator import AGREEMENT_TURNS, COMMISSION_UNIT, CargoPrice, commission_gold


def credit_treasury(game: GameState, market: int, owner: int, quarters: int) -> None:
    if not quarters:
        return
    book = game.harbor_trade
    assert book is not None
    prior = book.treasury_commissions.get(owner, 0)
    total = prior + quarters
    game.players[owner].gold += total // COMMISSION_UNIT - prior // COMMISSION_UNIT
    book.treasury_commissions[owner] = total
    key = market, owner, game.turn
    book.commission_turns[key] = book.commission_turns.get(key, 0) + quarters


def schedule(cargo: Cargo, price: CargoPrice, first_turn: int) -> ResourceCommission | None:
    if not (price.seller_rate or price.buyer_rate):
        return None
    return ResourceCommission(cargo.market, cargo.market_owner, cargo.buyer, cargo.seller,
                              price.seller_rate, price.buyer_rate, first_turn)


def accrue(game: GameState, fee: ResourceCommission | None) -> ResourceCommission | None:
    if fee is None or game.turn != fee.start + fee.paid_turns or fee.paid_turns >= AGREEMENT_TURNS:
        return fee
    credit_treasury(game, fee.market, fee.operator, fee.rate)
    return replace(fee, paid_turns=fee.paid_turns + 1)


def release(game: GameState, fee: ResourceCommission | None) -> None:
    if fee is None:
        return
    book = game.harbor_trade
    assert book is not None
    for owner, rate in ((fee.seller, fee.sold_rate), (fee.buyer, fee.bought_rate)):
        if owner is not None and rate:
            unearned = commission_gold(rate, AGREEMENT_TURNS) * COMMISSION_UNIT - fee.paid_turns * rate
            book.refund(owner, fee.market, unearned)


def spot_commission(game: GameState, cargo: Cargo, price: CargoPrice) -> None:
    """Round up a one-food-lot quote, then return the change to the traders."""
    book = game.harbor_trade
    assert book is not None
    credit_treasury(game, cargo.market, cargo.market_owner, price.seller_rate + price.buyer_rate)
    for owner, rate, paid in ((cargo.seller, price.seller_rate, price.seller_commission),
                              (cargo.buyer, price.buyer_rate, price.buyer_commission)):
        if owner is not None and rate:
            book.refund(owner, cargo.market, paid * COMMISSION_UNIT - rate)
