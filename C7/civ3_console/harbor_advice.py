"""Present the player's own trade advisor dispatches without consuming them during HUD refreshes."""
from typing import cast

from openciv3.game_state import GameState
from openciv3.harbor_trade_state import MarketNotice
from openciv3.trade_offer_history import AutomaticDecline


def _push(event: MarketNotice, human: int) -> bool:
    if human not in event.recipients or event.kind == 'hosting_fee':
        return False
    if event.kind in ('posted', 'cancelled'):
        # The desk has already confirmed the human's own action. A foreign
        # trader joining or leaving a human-operated market is fresh news.
        return event.market_owner == human and any(owner != human for owner in event.recipients)
    return True


def _purchase_kind(page: str) -> str:
    return 'food_advice' if page == 'food' else 'production_advice'


def advice_summary(game: GameState) -> dict[str, object]:
    book = game.harbor_trade
    if book is None:
        return {'unread': 0, 'latest_id': 0, 'summary': ''}
    unread = [(row.id, row.message, _purchase_kind(row.page), row.market) for row in book.purchase_advice
              if row.id > book.notice_read_id]
    unread.extend((event.id, event.message, event.kind, event.market) for event in book.market_events
                  if event.id > book.notice_read_id and _push(event, game.human_player))
    if not unread:
        return {'unread': 0, 'latest_id': 0, 'summary': ''}
    unread.sort()
    latest, summary, _, venue = unread[-1]
    return {'unread': len(unread), 'latest_id': latest, 'summary': summary, 'venue': venue, 'recent': [
        {'id': row_id, 'summary': message, 'kind': kind, 'venue': market}
        for row_id, message, kind, market in unread[-5:]]}


def advice_history(game: GameState, *, mark_read: bool = False,
                   automatic_declines: list[AutomaticDecline] | None = None) -> dict[str, object]:
    book = game.harbor_trade
    assert book is not None
    human = game.human_player
    events = [event for event in book.market_events if human in event.recipients]
    cities = {c.id: c for c in game.cities}
    reachable: set[int] = set()
    if events:
        from openciv3.harbor_trade import HarborMarket
        from .harbor_shop import _venues
        reachable = {v.id for v in _venues(HarborMarket(game), human)}
    rows: list[dict[str, object]] = [
        dict(id=row.id, kind=_purchase_kind(row.page), label=row.message, message=row.message,
             detail=row.detail, turn=row.turn, venue=row.market, market_id=row.market,
             city=row.destination, page=row.page, quote=row.quote, amount=row.cost,
             unread=row.id > book.notice_read_id)
        for row in sorted(book.purchase_advice, key=lambda row: -row.id)
    ]
    for event in sorted(events, key=lambda e: (-e.turn, e.kind == 'hosting_fee', -e.id)):
        city = cities.get(event.market)
        location = city.name if city is not None else 'Former market'
        rows.append(dict(id=event.id, kind=event.kind, label=event.message, message=event.message,
                         detail=f'Turn {event.turn} · {location}\n{event.message}', turn=event.turn,
                         venue=event.market if event.market in reachable else -1, market_id=event.market,
                         city=-1, page='orders', amount=event.amount, unread=event.id > book.notice_read_id
                         and _push(event, human)))
    for index, note in enumerate(automatic_declines or [], 1):
        rows.append(dict(id=-index, kind='automatic_decline', label=note.message, message=note.message,
                         detail=f'Turn {note.turn}\n{note.message}', turn=note.turn, venue=-1,
                         market_id=-1, city=-1, page='advice', amount=0, unread=False))
    if automatic_declines:
        rows.sort(key=lambda row: -cast(int, row['turn']))
    if mark_read:
        book.notice_read_id = max(book.notice_read_id, max((row.id for row in book.purchase_advice), default=0),
                                  events[-1].id if events else 0)
    return dict(enabled=True, rows=rows, notice='', status='Purchase recommendations, market matches and fee receipts.',
                **advice_summary(game))
