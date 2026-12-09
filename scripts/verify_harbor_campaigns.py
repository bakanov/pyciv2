#!/usr/bin/env python3
"""Play complete Python campaigns with the main game's Harbor Exchange."""

import argparse
from dataclasses import fields, replace
import json
from pathlib import Path
from random import Random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'C7'))

from civ3_console.native_api import session_from_world
from civ3_console.reference_host import ReferenceHost
from civ3_console.session import ConsoleSession
from openciv3.harbor_policy import HANDWRITTEN, learned_model, policy_for
from openciv3.harbor_trade import HarborMarket
from openciv3.json_rules import decode_standalone_scenario
from openciv3.new_game import PlayerSelection, generate_new_game
from openciv3.savegame import dumps, loads
from openciv3.standalone import load_ruleset
from openciv3.turn_controller import AITradePause, HumanTurn, RoundAdvanced
from openciv3.world_generation import Landform, WorldSettings


def buy_opening_iron(host: ReferenceHost) -> int:
    def shop(action: str = '') -> dict:
        return json.loads(host.request('advisor_interface', ['harbor-exchange', json.dumps({
            'page': 'shop', 'city': 0, 'venue': 0, 'accept': action,
        })]))

    opening = shop()
    assert opening['balance'] == 0
    sale = next(row for row in opening['sell_rows'] if row['good'] == 'Wines' and row['kind'] == 'vendor_sale')
    funded = shop(sale['action'])
    iron = min((row for row in funded['buy_rows'] if row['good'] == 'Iron' and not row['abstract'] and row['enabled']),
               key=lambda row: row['price'])
    assert host.session is not None and host.session.game.harbor_trade is not None
    book = host.session.game.harbor_trade
    account = (host.session.game.human_player, 0)
    before = book.wallets[account].purchase_gold
    settled = shop(iron['action'])
    assert 'error' not in settled
    assert book.wallets[account].purchase_gold - before == iron['price']
    assert book.leases
    return int(iron['price'])


def start_game(label: str, seed: int, experimental: bool) -> tuple[ConsoleSession, int | None]:
    host = ReferenceHost()
    host.harbor_trade = True
    host.experimental_ai = experimental
    if label == 'new-world':
        rules = ROOT / 'C7' / 'GameModes' / 'civ3' / 'ruleset.json'
        definition, sizes = decode_standalone_scenario(load_ruleset(ROOT / 'C7'), rules)
        settings = WorldSettings(sizes[0], seed, landform=Landform.CONTINENTS, barbarian_activity=0)
        selection = PlayerSelection('Rome', 'Chieftain', ('China', 'Carthage', 'Korea'), 8)
        game = generate_new_game(definition, settings, selection)
        return host.configure_session(session_from_world(game), new_game=True), None
    host.request('load', [str(ROOT / 'scenarios' / 'Merchant-Coast.c7py')])
    session = host.session
    assert session is not None
    session.controller.rng = Random(seed)
    return session, buy_opening_iron(host)


def play(label: str, seed: int, turns: int, experimental: bool) -> dict:
    session, iron_price = start_game(label, seed, experimental)
    controller = session.controller
    game = controller.game
    game.scenario.options = replace(game.scenario.options, turn_limit=turns)
    book = game.harbor_trade
    assert book is not None
    assert 0 < len(book.merchants) < sum(p.included and not p.barbarian for p in game.players)
    model_id, learned = learned_model()
    profiles = set()
    checkpoint = None
    while not controller.game.game_over:
        event = controller.advance()
        game = controller.game
        if isinstance(event, HumanTurn):
            if checkpoint is None and game.turn >= turns // 2:
                original_book = game.harbor_trade
                assert original_book is not None
                controller = loads(dumps(controller), allow_experimental=experimental)
                restored = controller.game.harbor_trade
                changed = [f.name for f in fields(original_book) if f.init
                           and getattr(original_book, f.name) != getattr(restored, f.name)]
                assert not changed, f'Trade records changed on reload: {changed}'
                assert controller.game.harbor_learned_owners == game.harbor_learned_owners
                checkpoint = game.turn
            if event.defeated:
                controller.end_human_turn(turn=event.turn)
            else:
                controller.autoplay_human_turn(turn=event.turn)
        elif isinstance(event, AITradePause):
            controller.respond_to_trade(accept=False)
        elif isinstance(event, RoundAdvanced):
            game.validate()
            for player in game.players:
                if player.included and not player.barbarian and not player.defeated and not player.human:
                    profile = policy_for(game, player.civilization)
                    assert profile in (HANDWRITTEN, learned)
                    profiles.add(model_id if profile == learned else 'handwritten')
    game = controller.game
    book = game.harbor_trade
    assert book is not None and game.winner is not None
    assert checkpoint is not None
    assert profiles == ({'handwritten', model_id} if experimental else {'handwritten'})
    shipments = sum(account.shipments for account in book.accounts.values())
    assert shipments > 0
    market = HarborMarket(game)
    if label == 'merchant-coast':
        assert shipments > 1 and iron_price is not None
    return {
        'position': label, 'movement_seed': seed, 'turns': game.turn, 'policy_profiles': sorted(profiles),
        'winner': game.scenario.civilizations[game.winner.owner].name, 'victory': game.winner.kind.value,
        'save_reload_turn': checkpoint, 'opening_iron_price': iron_price, 'cities': len(game.cities),
        'active_markets': len(market.markets), 'active_harbors': len(market.routes.ports),
        'recorded_shipments': shipments, 'food_delivered': sum(a.food for a in book.accounts.values()),
        'standing_listings_posted': book.next_listing_id - 1,
        'host_income_gold': sum(book.receipts.values()),
        'treasury_commission_quarters': sum(book.treasury_commissions.values()),
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    results = []
    for settings in (('merchant-coast', 418001, 72, False),
                     ('merchant-coast', 418002, 72, True),
                     ('new-world', 418003, 170, True)):
        result = play(*settings)
        results.append(result)
        print(json.dumps(result), flush=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(results, indent=2) + '\n')
