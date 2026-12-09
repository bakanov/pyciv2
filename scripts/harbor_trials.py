"""Paired economic-round experiments on the bundled Civ3 rules, without a renderer."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from functools import cache
from pathlib import Path
from random import Random
import os
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'C7'))
if os.environ.get('HARBOR_BASELINE_C7'):
    sys.path.insert(0, os.environ['HARBOR_BASELINE_C7'])
elif os.environ.get('HARBOR_PRE_AUDIT') == '1':
    # Pick the frozen pre-audit implementation of changed modules only.
    import civ3_ai
    import openciv3
    archive = ROOT / 'research' / 'harbor-policy' / 'pre-audit-engine.zip'
    for package in (civ3_ai, openciv3):
        package.__path__.insert(0, str(archive / package.__name__))

from openciv3.city_economy import city_food
from openciv3.game_state import GameState
from openciv3.harbor_trade import HarborMarket
from openciv3.harbor_trade_state import HarborTrade
from openciv3.json_rules import decode_standalone_scenario
from openciv3.standalone import load_ruleset
from openciv3.turn_phases import advance_economic_round_state
from openciv3.world import Overlay, OwnerKind, PlacedCity, Tile, WorldMap


@cache
def catalog():
    path = ROOT / 'C7' / 'GameModes' / 'civ3' / 'ruleset.json'
    return decode_standalone_scenario(load_ruleset(ROOT / 'C7'), path)


def build_trial(seed: int):
    """Three established states on a small road/sea corridor, with variable endowments.

    Everyone has a harbor at one end or a road to it. In some cases only the merchant
    knows both parties. Some routes are broken and some ports have no spare deposits.
    """
    base, sizes = catalog()
    rng = Random(seed)
    roles = [1, 2, 3]
    rng.shuffle(roles)
    merchant, exporter, customer = roles
    focus = [merchant, customer, merchant, exporter][seed % 4]
    width, height = 20, 12
    has_bridge = rng.random() < .72
    has_supply = rng.random() < .81
    poor_customer = rng.random() < .65
    competition = rng.random() < .55
    farm_y = rng.choice((6, 8))
    # A thin sea inlet provides a navigable crossing even if the land road is cut.
    water = {(x, y) for y in range(0, 5) for x in range(y % 2, width, 2) if 5 <= x <= 15}
    water.update({(9, 5), (11, 5), (13, 5), (15, 5)})
    roads = {(x, 6) for x in range(2, 20, 2)} | {(4, farm_y)}
    if not has_bridge:
        roads.remove((12, 6))
    towns = [
        ('Exchange', merchant, 8, 6, rng.randint(2, 5), (4, 25), True),
        ('Farms', exporter, 4, farm_y, rng.randint(3, 5), (4,) if competition else (), True),
        ('Foundry', customer, 16, 6, rng.randint(2, 5), (4, 25) if competition else (25,), True),
    ]
    if rng.random() < .55:
        towns.append(('New Quay', merchant, 8, 2, rng.randint(1, 3), rng.choice(((), (25,), (4,))), False))
    city_points = {(x, y) for _, _, x, y, *rest in towns}
    water -= city_points
    iron = {(4, farm_y), (2, farm_y)} if has_supply else {(4, farm_y)}
    roads |= iron
    horse = rng.random() < .55
    field = rng.random() < .55
    productive = rng.random() < .65
    cash_shock = rng.random() < .25
    luxuries = rng.random() < .55
    tiles = []
    for y in range(height):
        for x in range(y % 2, width, 2):
            pos = x, y
            sea = pos in water
            terrain = 11 if sea else rng.choices((0, 1, 2, 5), (1, 2, 5, 1))[0]
            deposit = -1
            flags = Overlay.ROAD if pos in roads else Overlay(0)
            if pos in iron:
                deposit = 1
            elif horse and pos in {(3, farm_y + 1), (5, farm_y + 1)}:
                deposit = 0
                flags |= Overlay.ROAD
            elif x <= 5 and not sea:
                terrain = 2
                flags |= Overlay.IRRIGATION
                if field and rng.randrange(3) == 0:
                    deposit = 20
            if luxuries and pos in {(4, farm_y - 2), (3, farm_y - 1)}:
                deposit = 8
                flags |= Overlay.ROAD
            if productive and x >= 7 and not sea and rng.random() < .55:
                terrain = 2
                flags |= Overlay.MINE
            if pos in city_points:
                terrain = 2
            tiles.append(Tile(x, y, deposit, 0, 0, terrain, terrain, int(not sea),
                              0, flags, int(rng.random() < (.6 if productive else .16) and terrain == 2), 0,
                              -1, -1, -1, False, -1, 0))
    placed = tuple(PlacedCity(False, capital, name, OwnerKind.CIVILIZATION, buildings,
                               30, owner, size, x, y, 1, 0, False)
                   for name, owner, x, y, size, buildings, capital in towns)
    world = WorldMap(width, height, False, False, False, seed, 3, 4, (), tuple(tiles), placed, (), ())
    definition = replace(base, world=world, world_size=sizes[0], seed=seed,
                         civilizations=base.civilizations[:4], playable=base.playable[:3],
                         selected_civilization=base.civilizations[merchant].name,
                         selected_difficulty='Chieftain', assigned_civilizations=(1, 2, 3),
                         options=replace(base.options, allowed_civilizations=(1, 2, 3)))
    game = GameState.from_scenario(definition)
    game.harbor_trade = HarborTrade(frozenset({merchant}))
    # The economic round treats all three traders symmetrically. No movement policy runs.
    game.observer_mode = True
    game.diplomacy.experimental = True  # Real improvement forfeiture when revenue cannot cover upkeep.
    game.barbarian_activity = 0
    game.players[0].included = False
    for p in game.players[1:]:
        p.contacts = {1, 2, 3} - {p.civilization}
        p.government = rng.choice((2, 4))
        p.science_rate, p.luxury_rate = rng.choice(((0, 1), (1, 2), (3, 1)))
        p.tax_rate = 10 - p.science_rate - p.luxury_rate
        p.known_technologies.update(range(21))
    if rng.random() < .45:
        game.players[exporter].contacts.remove(customer)
        game.players[customer].contacts.remove(exporter)
    game.players[merchant].gold = rng.randint(22, 120)
    game.players[exporter].gold = rng.randint(65, 160)
    game.players[customer].gold = rng.randint(1, 30) if poor_customer else rng.randint(48, 110)
    game.diplomacy.change_standing(customer, -rng.randrange(0, 36))
    for city in game.cities:
        city.food_stored = rng.randrange(0, city_food(game, city).food_box)
        if city.owner != exporter and rng.random() < .55:
            # Commit a genuinely buildable local iron unit (Rome has the Legionary).
            city.producing_unit = next(i for i, unit in enumerate(game.scenario.rules.units)
                                       if 1 in unit.required_resources and city.owner in unit.available_to
                                       and unit.prerequisite in game.players[city.owner].known_technologies)
            city.shields_stored = rng.randint(2, 19)
        elif rng.random() < .45:
            city.producing_unit = None
            city.producing_building = 2  # Granary
            city.shields_stored = rng.randrange(4, 20)
        else:
            city.producing_unit = 8  # Spearman
    return game, focus, merchant, (customer if cash_shock else None)


def holdings(game, owner):
    towns = [c for c in game.cities if c.owner == owner]
    rules = game.scenario.rules
    units = [rules.units[u.prototype] for u in game.units if u.owner == owner]
    # Mark funded debt as a liability even when it matures beyond the evaluation window.
    receivables = sum(loan.remaining * game.diplomacy.standing(loan.borrower) / 100
                      for loan in game.diplomacy.loans if loan.lender == owner)
    liabilities = sum(loan.remaining for loan in game.diplomacy.loans if loan.borrower == owner)
    return dict(cash=game.players[owner].gold, debt_net=round(receivables - liabilities, 2),
                population=sum(c.size for c in towns), stored_food=sum(c.food_stored for c in towns),
                finished_unit_shields=sum(unit.shield_cost for unit in units),
                finished_building_shields=sum(10 * rules.buildings[b.building].cost for c in towns for b in c.buildings),
                shields_in_progress=sum(c.shields_stored for c in towns))


def rollout(seed: int, turns: int, weights: dict | None, *, position=None):
    """With an optional prebuilt position, use the same scoring for a transfer check."""
    import openciv3.harbor_credit as credit
    import openciv3.turn_phases as phases
    game, owner, merchant, shock = build_trial(seed) if position is None else position
    before = holdings(game, owner)
    start_standing = game.diplomacy.standing(owner)
    events = Counter()
    clear = HarborMarket.settle
    fund = credit.fund_credit
    payments = phases.settle_loans

    def counted_payments(state):
        start = state.players[owner].gold
        result = payments(state)
        events['debt_service_net_cash'] += result.players[owner].gold - start
        return result

    def counted_clear(self, offer, **kw):
        ans = clear(self, offer, **kw)
        cargo = offer.cargo
        if cargo.buyer == owner:
            events['purchases_gold'] += offer.price.buyer_cost
            if cargo.resource is None:
                events['food_imported'] += cargo.quantity
            else:
                events['abstract_leases' if cargo.seller is None else 'peer_leases'] += 1
        if cargo.seller == owner and cargo.buyer != owner:
            events['exports'] += 1
            events['seller_gold'] += offer.price.seller_gold
        if cargo.market_owner == owner and cargo.buyer != owner:
            events['foreign_clearings'] += 1
            events['fee_gold'] += offer.price.market_fee
            if cargo.brokered:
                events['resales'] += 1
                events['resale_gold'] += offer.price.broker_gold
        return ans
    def counted_fund(self, deal):
        ans = fund(self, deal)
        if deal.merchant == owner:
            events['financings'] += 1
        return ans
    rng = Random(seed ^ 0xD6E8)
    with ExitStack() as stack:
        stack.enter_context(patch.object(HarborMarket, 'settle', counted_clear))
        stack.enter_context(patch.object(credit, 'fund_credit', counted_fund))
        stack.enter_context(patch.object(phases, 'settle_loans', counted_payments))
        if weights is not None:
            from openciv3.harbor_policy import HarborPolicy, override_policy
            stack.enter_context(override_policy(game, {owner: HarborPolicy(**weights)}))
        for _ in range(turns):
            if shock is not None and game.turn == 3:
                # A one-time diplomatic expense stress-tests payment and liquidity decisions.
                game.players[shock].gold = max(0, game.players[shock].gold - 24)
            for player in game.players:
                player.has_played_current_turn = True
            game, reports = advance_economic_round_state(game, rng=rng)
            report = next(report for report in reports if report.owner == owner)
            events['austerity_turns'] += report.treasury.emergency_cuts
            events['market_builds'] += sum(game.scenario.rules.buildings[ix].name in ('Harbor', 'Marketplace')
                                          for _, ix in report.buildings_created)
            events['resource_units_built'] += sum(bool(game.scenario.rules.units[u.prototype].required_resources)
                                                  for u in game.units if u.id in report.units_created)
            events['citizen_turns'] += sum(c.size for c in game.cities if c.owner == owner) - before['population']
    after = holdings(game, owner)
    delta = {key: round(after[key] - value, 2) for key, value in before.items()}
    delta['standing'] = game.diplomacy.standing(owner) - start_standing
    # Value actual assets and development, without rewarding a transaction just for happening.
    score = (delta['cash'] + delta['debt_net'] + 36 * delta['population'] + 1.4 * delta['stored_food']
             + 1.3 * (delta['finished_unit_shields'] + delta['finished_building_shields'])
             + .65 * delta['shields_in_progress'] + .65 * events['citizen_turns']
             - 7 * events['austerity_turns'] + .7 * delta['standing'])
    return dict(seed=seed, focus=owner, merchant=owner == merchant, score=round(score, 2),
                **delta, **events)
