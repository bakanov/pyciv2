"""Reusable labels and forecasts for priced market orders."""
from dataclasses import asdict
from hashlib import sha256
import json

from openciv3.cities import City
from openciv3.harbor_credit import CreditDeal, MarketCredit
from openciv3.harbor_recruitment import RecruitmentQuote
from openciv3.harbor_trade import HarborMarket, Shipment
from openciv3.harbor_trade_state import FoodOrder
from openciv3.harbor_warehouse import Procurement
from openciv3.production_eligibility import can_build, can_train
from openciv3.rules import ResourceKind

from .session import ConsoleSession


def _editable(session: ConsoleSession) -> bool:
    game, controller = session.game, session.controller
    return (not game.automating_player and not game.game_over and controller.human_turn is not None
            and controller.human_turn.owner == game.human_player
            and not controller.human_turn.defeated and controller.ai.pending_trade is None)


def _token(row: CreditDeal | MarketCredit | FoodOrder | Procurement | RecruitmentQuote) -> str:
    payload = json.dumps(asdict(row), sort_keys=True, separators=(',', ':'))
    return sha256(payload.encode()).hexdigest()[:24]


def _name(market: HarborMarket, owner: int | None) -> str:
    return 'Harbor merchants' if owner is None else market.game.scenario.civilizations[owner].name


def _good(market: HarborMarket, shipment: Shipment) -> str:
    cargo = shipment.cargo
    return (f'{cargo.quantity} food' if cargo.resource is None
            else market.game.scenario.rules.resources[cargo.resource].name)


def _resource_outcome(market: HarborMarket, city: City, resource: int) -> str:
    rules = market.game.scenario.rules
    network, extra = market.network(city.owner), frozenset({resource})
    projects = [unit.name for i, unit in enumerate(rules.units)
                if resource in unit.required_resources and can_train(market.game, city, i, network=network, extra_resources=extra)]
    projects.extend(b.name for i, b in enumerate(rules.buildings)
                    if resource in (b.required_resource1, b.required_resource2) and
                    can_build(market.game, city, i, network=network, hydro=market.hydro, extra_resources=extra))
    if projects:
        more = f' and {len(projects) - 3} more' if len(projects) > 3 else ''
        return f'{city.name} can produce {", ".join(projects[:3])}{more} with this lease.'
    if rules.resources[resource].kind == ResourceKind.LUXURY:
        return f'Supplies a luxury to {city.name} and its connected cities.'
    return f'No new production choice in {city.name} yet. Connected cities also share this lease.'


def _harvest_outcome(market: HarborMarket, city: City, quantity: int) -> str:
    food = market.food(city)
    balance = city.food_stored + food.surplus
    after = balance + quantity
    _, _, target = market.food_wanted(city)
    if balance < 0 <= after:
        result = 'Prevents starvation this harvest.'
    elif target > 0 and balance < target <= after:
        result = 'Reaches the growth threshold this harvest.'
    elif target > 0 and food.surplus > 0:
        before_turns = max(1, (target - city.food_stored + food.surplus - 1) // food.surplus)
        after_turns = max(1, (target - city.food_stored - quantity + food.surplus - 1) // food.surplus)
        result = (f'Growth in {after_turns} {"turn" if after_turns == 1 else "turns"} instead of {before_turns} at current yields.'
                  if after_turns < before_turns else 'No earlier growth at current yields.')
    elif after < 0:
        result = 'This order alone will not prevent starvation.'
    else:
        result = 'Adds to the food store.'
    return (f'{city.name} next harvest · {max(0, min(balance, food.food_box))} → '
            f'{max(0, min(after, food.food_box))} / {food.food_box} food with this order. {result}')
