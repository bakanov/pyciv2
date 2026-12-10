"""Small driver for the same JSON advisor requests that Godot sends on a player's turn."""

from pathlib import Path
import json

from civ3_console.reference_host import ReferenceHost
from civ3_console.session import ConsoleSession
from openciv3.harbor_trade import HarborMarket
from openciv3.savegame import load

BOARD = Path(__file__).resolve().parents[1] / 'scenarios/Merchant-Coast.c7py'


def charter_market(game, city):
    game.harbor_trade.merchants |= {city.owner}
    HarborMarket(game).designate(city.owner, city.id)


def port_session(*, foreign=()):
    session = ConsoleSession(load(BOARD))
    for name in ('Ostia', *foreign):
        charter_market(session.game, next(city for city in session.game.cities if city.name == name))
    return session


def advisor(session, *, page='shop', city=-1, venue=-1, accept='', **fields):
    host = ReferenceHost()
    host.session = session
    return json.loads(
        host.request(
            'advisor_interface',
            ['harbor-exchange', json.dumps(dict(page=page, city=city, venue=venue, accept=accept, **fields))],
        )
    )


def select(view, side, *, enabled=True, **criteria):
    matches = [
        row
        for row in view[side]
        if (enabled is None or row['enabled'] == enabled)
        and all(row.get(k) == v for k, v in criteria.items())
    ]
    if not matches:
        rows = [
            (r.get('kind'), r.get('good'), r.get('quantity'), r.get('price'), r.get('enabled'))
            for r in view[side]
        ]
        raise AssertionError(f'No {side} row matched {criteria}, enabled={enabled}; offered {rows}')
    return min(matches, key=lambda row: row['price'])


def accept_row(session, view, row):
    out = advisor(session, city=view['city'], venue=view['venue'], accept=row['action'])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


def sell_surplus(session, view, amount=1):
    """Raise actual local proceeds, keeping the foreign iron and horse lease opportunities open."""
    while view['available'] < amount:
        exportable = [
            r
            for r in view['sell_rows']
            if r['enabled'] and r['kind'] in ('vendor_sale', 'sale') and r['good'] != 'Food'
        ]
        if not exportable:
            raise AssertionError(
                f'Could raise only {view["available"]} of {amount} gold at {view["venue_name"]}'
            )
        old = view['available']
        view = accept_row(session, view, max(exportable, key=lambda row: row['price']))
        if view['available'] <= old:
            raise AssertionError('Selling surplus did not credit the selected market')
    return view
