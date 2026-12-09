"""Present the player's own trade advisor dispatches without consuming them during HUD refreshes."""
from openciv3.game_state import GameState
from openciv3.harbor_trade_state import MarketNotice


def _push(event: MarketNotice, human: int) -> bool:
    if human not in event.recipients or event.kind == 'hosting_fee':
        return False
    if event.kind in ('posted', 'cancelled'):
        # The desk has already confirmed the human's own action. A foreign
        # trader joining or leaving a human-operated market is fresh news.
        return event.market_owner == human and any(owner != human for owner in event.recipients)
    return True


def advice_summary(game: GameState) -> dict[str, object]:
    book = game.harbor_trade
    if book is None:
        return {'unread': 0, 'latest_id': 0, 'summary': ''}
    unread = [event for event in book.market_events if event.id > book.notice_read_id
              and _push(event, game.human_player)]
    if not unread:
        return {'unread': 0, 'latest_id': 0, 'summary': ''}
    return {'unread': len(unread), 'latest_id': unread[-1].id, 'summary': unread[-1].message,
            'venue': unread[-1].market, 'recent': [
                {'id': event.id, 'summary': event.message, 'kind': event.kind, 'venue': event.market}
                for event in unread[-3:]]}


def advice_history(game: GameState, *, mark_read: bool = False) -> dict[str, object]:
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
    rows: list[dict[str, object]] = []
    for event in sorted(events, key=lambda e: (-e.turn, e.kind == 'hosting_fee', -e.id)):
        city = cities.get(event.market)
        location = city.name if city is not None else 'Former market'
        rows.append(dict(id=event.id, kind=event.kind, label=event.message, message=event.message,
                         detail=f'Turn {event.turn} · {location}\n{event.message}', turn=event.turn,
                         venue=event.market if event.market in reachable else -1, market_id=event.market,
                         city=-1, page='orders', amount=event.amount, unread=event.id > book.notice_read_id
                         and _push(event, human)))
    if mark_read and events:
        book.notice_read_id = max(book.notice_read_id, events[-1].id)
    return dict(enabled=True, rows=rows, notice='', status='Arrivals, matches and fee receipts at your markets.',
                **advice_summary(game))
