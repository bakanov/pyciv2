"""Registration and paired expiry for agreed recurring deals."""
from .diplomacy_actions import _validate_pair, establish_contact_state
from .game_state import GameState
from .recurring_deals import RecurringDeal, DealKind, DealDirection


def register_deal_state(game: GameState, left: int, right: int, deal: RecurringDeal) -> GameState:
    """Register an already agreed deal; negotiation is the caller's responsibility."""
    _validate_pair(game, left, right)
    at_war = game.diplomacy.at_war(left, right)
    treaty = deal.kind in (DealKind.PEACE, DealKind.RIGHT_OF_PASSAGE, DealKind.MUTUAL_PROTECTION)
    if treaty and deal.direction != DealDirection.EXCHANGE:
        raise ValueError('Bilateral treaties require exchange direction')
    if at_war and deal.kind != DealKind.PEACE:
        raise ValueError('Recurring deals require peace')
    if deal.kind == DealKind.PEACE and game.diplomacy.locked_war(left, right):
        raise ValueError('Locked enemies cannot sign peace')
    if deal.start > game.turn or deal.expires(game.turn):
        raise ValueError('Deal must be current')
    if deal.against is not None:
        if deal.against in (left, right) or deal.against >= len(game.players):
            raise ValueError('Invalid third-party deal target')
    counterpart = deal.counterpart()
    game = establish_contact_state(game, left, right)
    diplomacy = game.diplomacy
    for pair in ((left, right), (right, left)):
        relationship = diplomacy.relationships[pair]
        deals = relationship.deals
        deals.append(deal if pair == (left, right) else counterpart)
        relationship.deals = deals
        if at_war:
            relationship.at_war = False
            relationship.refuse_contact_until_turn = -1
        elif deal.kind == DealKind.RIGHT_OF_PASSAGE:
            relationship.right_of_passage = True
        elif deal.kind == DealKind.MUTUAL_PROTECTION:
            relationship.mutual_protection = True
        diplomacy.relationships[pair] = relationship
    game.diplomacy = diplomacy
    return game


def register_deal(game: GameState, left: int, right: int, deal: RecurringDeal) -> None:
    register_deal_state(game, left, right, deal)


def expire_deals_state(game: GameState, owner: int) -> tuple[GameState, tuple[RecurringDeal, ...]]:
    """Expire both directions before movement, without consuming turn randomness."""
    expired: list[RecurringDeal] = []
    diplomacy = game.diplomacy
    for (left, right), relationship in list(diplomacy.relationships.items()):
        if left != owner:
            continue
        for deal in tuple(relationship.deals):
            if not deal.expires(game.turn, at_war=game.diplomacy.at_war(left, right),
                                locked_peace=game.diplomacy.locked_peace(left, right)):
                continue
            deals = relationship.deals
            deals.remove(deal)
            relationship.deals = deals
            reverse = diplomacy.relationships.get((right, left))
            counterpart = deal.counterpart()
            if reverse is not None and counterpart in reverse.deals:
                reverse_deals = reverse.deals
                reverse_deals.remove(counterpart)
                reverse.deals = reverse_deals
            if deal.kind == DealKind.RIGHT_OF_PASSAGE:
                relationship.right_of_passage = any(
                    remaining.kind == DealKind.RIGHT_OF_PASSAGE for remaining in relationship.deals)
                if reverse is not None:
                    reverse.right_of_passage = any(
                        remaining.kind == DealKind.RIGHT_OF_PASSAGE for remaining in reverse.deals)
            diplomacy.relationships[left, right] = relationship
            if reverse is not None:
                diplomacy.relationships[right, left] = reverse
            expired.append(deal)
    game.diplomacy = diplomacy
    return game, tuple(expired)


def expire_deals(game: GameState, owner: int) -> tuple[RecurringDeal, ...]:
    _, expired = expire_deals_state(game, owner)
    return expired
