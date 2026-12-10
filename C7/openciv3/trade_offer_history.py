"""Remember the terms a player turned down across civilizations and save reloads."""
from dataclasses import dataclass, field

from .game_state import GameState
from .trading import TradeDeal, TradeOffer


OFFER_COOLDOWN = 15


@dataclass(frozen=True)
class OfferTerms:
    kind: str
    context: tuple[int, ...]
    offered: tuple[tuple[str, int], ...]
    requested: tuple[tuple[str, int], ...]
    cost: int
    proceeds: int

    def similar_to(self, previous: "OfferTerms") -> bool:
        if self.kind != previous.kind or self.context != previous.context:
            return False
        comparisons: list[tuple[int, int]] = []
        if self.offered and self.offered == previous.offered:
            comparisons.append((self.cost, previous.cost))
        if self.requested and self.requested == previous.requested:
            comparisons.append((self.proceeds, previous.proceeds))
        if not (self.offered or self.requested or previous.offered or previous.requested):
            comparisons = [(self.cost, previous.cost), (self.proceeds, previous.proceeds)]
        return bool(comparisons) and all(
            price == old or 4 * abs(price - old) < abs(old) for price, old in comparisons)

    def description(self, game: GameState) -> str:
        rules = game.scenario.rules
        terms = [label + ' ' + ', '.join(
            rules.technologies[index].name if kind == 'technology' else rules.resources[index].name
            for kind, index in goods)
            for label, goods in (('buy', self.offered), ('sell', self.requested)) if goods]
        return ' and '.join(terms)


def _goods(offer: TradeOffer) -> tuple[tuple[str, int], ...]:
    return tuple(('technology', index) for index in sorted(offer.technologies)) + tuple(
        ('resource', index) for index in sorted(offer.resources))


def trade_terms(game: GameState, deal: TradeDeal) -> OfferTerms:
    duration = game.scenario.rules.deal_duration
    offered, requested = _goods(deal.gives), _goods(deal.receives)
    their_gold, our_gold = deal.gives.gold_value(duration), deal.receives.gold_value(duration)
    kind = 'trade'
    context: tuple[int, ...] = ()
    if deal.includes_treaty:
        kind = 'embargo' if deal.embargo_target is not None else 'right of passage' if deal.right_of_passage else 'peace'
        # A treaty with a different partner is a new commitment.
        context = (deal.proposer, int(deal.gives.peace), int(deal.right_of_passage),
                   deal.embargo_target if deal.embargo_target is not None else -1)
    elif not offered and not requested:
        context = (int(their_gold > 0), int(our_gold > 0))
    cost = deal.receives.value_for(game, deal.proposer) - their_gold if offered else our_gold
    proceeds = deal.gives.value_for(game, deal.recipient) - our_gold if requested else their_gold
    return OfferTerms(kind, context, offered, requested, cost, proceeds)


@dataclass(frozen=True)
class DeclinedOffer:
    turn: int
    terms: OfferTerms


@dataclass(frozen=True)
class AutomaticDecline:
    turn: int
    message: str


@dataclass
class TradeOfferHistory:
    declined: list[DeclinedOffer] = field(default_factory=list)
    notes: list[AutomaticDecline] = field(default_factory=list)

    def decline(self, turn: int, terms: OfferTerms) -> None:
        self.declined[:] = [row for row in self.declined if turn - row.turn < OFFER_COOLDOWN]
        self.declined.append(DeclinedOffer(turn, terms))

    def suppresses(self, turn: int, terms: OfferTerms) -> bool:
        return any(0 <= turn - row.turn < OFFER_COOLDOWN and terms.similar_to(row.terms) for row in self.declined)

    def note(self, game: GameState, proposer: int, terms: OfferTerms) -> None:
        name = game.scenario.civilizations[proposer].name
        message = f'Automatically declined {name}’s {terms.kind.replace("_", " ")} offer.'
        if details := terms.description(game):
            message += f' You would {details}.'
        entry = AutomaticDecline(game.turn, message)
        if entry not in self.notes:
            self.notes.append(entry)
            del self.notes[:-100]

    def validate(self, game: GameState) -> None:
        if (len(self.notes) > 100 or any(not 0 <= row.turn <= game.turn for row in self.notes)
                or any(not 0 <= row.turn <= game.turn for row in self.declined)):
            raise ValueError('Invalid trade offer history')
        for row in self.declined:
            for kind, index in row.terms.offered + row.terms.requested:
                rules = game.scenario.rules
                if not ((kind == 'technology' and 0 <= index < len(rules.technologies))
                        or (kind == 'resource' and 0 <= index < len(rules.resources))):
                    raise ValueError('Invalid good in trade offer history')
