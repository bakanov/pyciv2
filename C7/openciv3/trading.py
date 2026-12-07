"""Immutable trade offers and validated agreed-deal execution."""
from dataclasses import dataclass, replace

from .citizen_moods import recalculate_all_moods_state
from .deal_lifecycle import register_deal_state
from .diplomacy_actions import accepts_contact, establish_contact_state, sign_peace_state
from .war_history import remember_tribute
from .game_state import GameState
from .player_economy import player_commerce
from .research import acquire_technologies_state, remaining_research_cost
from .recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from .rules import ResourceKind, TechnologyEffect
from .trade_network import TradeNetwork


@dataclass(frozen=True)
class TradeOffer:
    gold: int = 0
    technologies: tuple[int, ...] = ()
    peace: bool = False
    resources: tuple[int, ...] = ()
    gold_per_turn: int = 0

    def value_for(self, game: GameState, owner: int) -> int:
        self.validate_shape(game)
        technologies = sum(remaining_research_cost(game, game.players[owner], tech) for tech in self.technologies)
        resources = sum(40 if game.scenario.rules.resources[index].kind == ResourceKind.LUXURY else 20
                        for index in self.resources)
        return self.gold + self.gold_per_turn * game.scenario.rules.deal_duration + technologies + resources

    def validate_shape(self, game: GameState) -> None:
        if self.gold < 0 or self.gold_per_turn < 0:
            raise ValueError('Trade gold cannot be negative')
        if len(set(self.technologies)) != len(self.technologies):
            raise ValueError('Trade cannot contain duplicate technologies')
        if len(self.technologies) > 1:
            raise ValueError('Each side can include at most one technology per deal.')
        if any(not 0 <= technology < len(game.scenario.rules.technologies) for technology in self.technologies):
            raise ValueError('Invalid trade technology')
        if len(set(self.resources)) != len(self.resources):
            raise ValueError('Trade cannot contain duplicate resources')
        if any(not 0 <= index < len(game.scenario.rules.resources) for index in self.resources):
            raise ValueError('Invalid trade resource')


@dataclass(frozen=True)
class TradeDeal:
    proposer: int
    recipient: int
    gives: TradeOffer
    receives: TradeOffer
    right_of_passage: bool = False
    embargo_target: int | None = None

    def reversed(self) -> "TradeDeal":
        return replace(self, proposer=self.recipient, recipient=self.proposer,
                       gives=self.receives, receives=self.gives)


def tradable_technologies(game: GameState, giver: int, recipient: int) -> set[int]:
    difference = game.players[giver].known_technologies - game.players[recipient].known_technologies
    technologies = game.scenario.rules.technologies
    return {index for index in difference if not technologies[index].effects & TechnologyEffect.CANNOT_TRADE}


def affordable_gold_per_turn(game: GameState, owner: int) -> int:
    if game.scenario.rules.deal_duration <= 0:
        return 0
    commerce = player_commerce(game, game.players[owner])
    return max(0, commerce.net_gold - commerce.from_other_civilizations)


def can_offer_right_of_passage(game: GameState, left: int, right: int) -> bool:
    if (game.scenario.rules.deal_duration <= 0 or game.diplomacy.at_war(left, right)
            or right in game.diplomacy.passage_grants(left)
            or left in game.diplomacy.passage_grants(right)):
        return False
    known = game.players[left].known_technologies | game.players[right].known_technologies
    return any(game.scenario.rules.technologies[index].effects & TechnologyEffect.RIGHT_OF_PASSAGE
               for index in known)


def embargo_targets(game: GameState, left: int, right: int) -> set[int]:
    if game.scenario.rules.deal_duration <= 0 or game.diplomacy.at_war(left, right):
        return set()
    first, second = game.players[left], game.players[right]
    known = first.known_technologies | second.known_technologies
    if not any(game.scenario.rules.technologies[index].effects & TechnologyEffect.TRADE_EMBARGOES
               for index in known):
        return set()
    locked_peace = game.diplomacy.locked_peace(left, right)
    existing: set[int] = set()
    for pair in ((left, right), (right, left)):
        relationship = game.diplomacy.relationships.get(pair)
        if relationship is not None:
            existing.update(deal.against for deal in relationship.deals
                            if deal.kind == DealKind.TRADE_EMBARGO and deal.against is not None
                            and deal.is_active(game.turn, locked_peace=locked_peace))
    return {target for target in first.contacts & second.contacts
            if 0 < target < len(game.players) and target not in (left, right)
            and game.players[target].included and not game.players[target].defeated} - existing


def validate_deal(game: GameState, deal: TradeDeal) -> None:
    left, right = deal.proposer, deal.recipient
    if left == right or not 0 < left < len(game.players) or not 0 < right < len(game.players):
        raise ValueError('Trade requires distinct nonbarbarian civilizations')
    if any(not game.players[owner].included or game.players[owner].defeated for owner in (left, right)):
        raise ValueError('Trade requires active civilizations')
    if deal.gives.peace != deal.receives.peace:
        raise ValueError('Both sides must agree to peace')
    at_war = game.diplomacy.at_war(left, right)
    if at_war != deal.gives.peace:
        raise ValueError('Warring civilizations must include peace; peaceful ones cannot sign it again')
    if deal.gives.peace and game.diplomacy.locked_war(left, right):
        raise ValueError('Locked enemies cannot sign peace')
    if game.scenario.rules.deal_duration <= 0 and (deal.right_of_passage or deal.embargo_target is not None
            or any(offer.gold_per_turn or offer.resources for offer in (deal.gives, deal.receives))):
        raise ValueError('Recurring trade agreements are disabled by the scenario rules')
    if deal.right_of_passage and not can_offer_right_of_passage(game, left, right):
        raise ValueError('Right of passage requires peace, enabling technology, and no existing grant')
    if deal.embargo_target is not None and deal.embargo_target not in embargo_targets(game, left, right):
        raise ValueError('An embargo requires peace, enabling technology, and a known eligible third civilization')
    network = TradeNetwork(game, owner=left, trade_with=right) if deal.gives.resources or deal.receives.resources else None
    if network is not None and network.embargoed(left, right):
        raise ValueError('Trade embargo prevents resource agreements')
    for owner, recipient, offer in ((left, right, deal.gives), (right, left, deal.receives)):
        offer.validate_shape(game)
        if offer.gold > max(0, game.players[owner].gold):
            raise ValueError('Insufficient treasury for trade')
        if offer.gold_per_turn and offer.gold_per_turn > affordable_gold_per_turn(game, owner):
            raise ValueError('Insufficient income for the recurring gold payment')
        if any(technology not in game.players[owner].known_technologies for technology in offer.technologies):
            raise ValueError('Cannot trade an unknown technology')
        if any(technology in game.players[recipient].known_technologies for technology in offer.technologies):
            raise ValueError('Recipient already knows offered technology')
        if not set(offer.technologies) <= tradable_technologies(game, owner, recipient):
            raise ValueError('Offered technology cannot be traded')
        if offer.resources and (network is None or not set(offer.resources) <= network.exportable_resources(owner, recipient)):
            raise ValueError('Offered resources require a trade route and a surplus at the supplier')


def proposal_values(game: GameState, deal: TradeDeal) -> tuple[int, int]:
    """Check that both sides can negotiate, then quote the exchange."""
    validate_deal(game, deal)
    if deal.recipient not in game.players[deal.proposer].contacts:
        raise ValueError('Trade requires diplomatic contact')
    if not accepts_contact(game, deal.recipient, deal.proposer):
        raise ValueError('Their leader refuses to negotiate.')
    if (deal.gives == deal.receives == TradeOffer() and not deal.right_of_passage
            and deal.embargo_target is None):
        raise ValueError('Add a trade term or treaty to the proposal.')
    return exchange_values(game, deal)


def exchange_values(game: GameState, deal: TradeDeal) -> tuple[int, int]:
    """Value research and goods to the civilization receiving each side."""
    return deal.gives.value_for(game, deal.recipient), deal.receives.value_for(game, deal.proposer)


def validate_trade_balance(game: GameState, deal: TradeDeal) -> None:
    # Gifts and diplomatic concessions have no reciprocal commercial price.
    if deal.gives.peace or deal.right_of_passage or deal.embargo_target is not None:
        return
    if deal.gives == TradeOffer() or deal.receives == TradeOffer():
        return
    offered, requested = exchange_values(game, deal)
    if 2 * max(offered, requested) > 3 * min(offered, requested):
        raise ValueError('This exchange is too one-sided. Balance the terms with gold or other goods.')


def suggest_terms(game: GameState, deal: TradeDeal) -> TradeDeal:
    """Price the current proposal using gold and at most one technology per side."""
    offered, requested = proposal_values(game, deal)
    buyer = game.players[deal.proposer]
    seller = game.players[deal.recipient]
    if requested == 0 and (deal.gives.technologies or deal.gives.resources) and not deal.gives.gold:
        payment = min(seller.gold, offered)
        if payment <= 0:
            raise ValueError('They have no gold to offer.')
        quote = replace(deal, receives=replace(deal.receives, gold=payment))
        validate_trade_balance(game, quote)
        return quote
    shortfall = requested - offered
    if shortfall <= 0:
        validate_trade_balance(game, deal)
        return deal
    available_gold = 0 if deal.receives.gold else max(0, buyer.gold - deal.gives.gold)
    technologies = deal.gives.technologies
    if shortfall > available_gold and not technologies:
        candidates = [(remaining_research_cost(game, seller, tech), tech)
                      for tech in tradable_technologies(game, deal.proposer, deal.recipient)]
        option = min((entry for entry in candidates if entry[0] >= shortfall - available_gold), default=None)
        if option is not None:
            shortfall -= option[0]
            technologies = (option[1],)
    if shortfall > available_gold:
        raise ValueError('Your available gold and one technology would not cover their price.')
    quote = replace(deal, gives=replace(deal.gives, gold=deal.gives.gold + max(0, shortfall), technologies=technologies))
    validate_trade_balance(game, quote)
    return quote


def execute_deal_state(game: GameState, deal: TradeDeal) -> GameState:
    """Apply an agreed offer; revalidate stale offers before changing either side."""
    validate_deal(game, deal)
    validate_trade_balance(game, deal)
    duration = game.scenario.rules.deal_duration
    if deal.gives.peace:
        game = sign_peace_state(game, deal.proposer, deal.recipient)
        if game.diplomacy.experimental:
            game = remember_tribute(game, deal.proposer, deal.recipient, deal.gives.gold - deal.receives.gold)
    else:
        game = establish_contact_state(game, deal.proposer, deal.recipient)
    if deal.right_of_passage:
        game = register_deal_state(game, deal.proposer, deal.recipient, RecurringDeal(
            DealType.DIPLOMATIC_AGREEMENT, DealKind.RIGHT_OF_PASSAGE, DealDirection.EXCHANGE,
            duration=duration, start=game.turn))
    if deal.embargo_target is not None:
        game = register_deal_state(game, deal.proposer, deal.recipient, RecurringDeal(
            DealType.EMBARGO, DealKind.TRADE_EMBARGO, DealDirection.EXCHANGE,
            duration=duration, start=game.turn, against=deal.embargo_target))
    left, right = game.players[deal.proposer], game.players[deal.recipient]
    left.gold += deal.receives.gold - deal.gives.gold
    right.gold += deal.gives.gold - deal.receives.gold
    game, right = acquire_technologies_state(game, right, deal.gives.technologies)
    game, left = acquire_technologies_state(game, left, deal.receives.technologies)
    game.players[deal.proposer] = left
    game.players[deal.recipient] = right
    for seller, buyer, offer in ((left, right, deal.gives), (right, left, deal.receives)):
        if offer.gold_per_turn:
            game = register_deal_state(game, seller.civilization, buyer.civilization, RecurringDeal(
                DealType.GOLD, DealKind.GOLD_PER_TURN, DealDirection.OUTBOUND,
                gold=offer.gold_per_turn, duration=duration, start=game.turn))
        for index in offer.resources:
            resource = game.scenario.rules.resources[index]
            luxury = resource.kind == ResourceKind.LUXURY
            game = register_deal_state(game, seller.civilization, buyer.civilization, RecurringDeal(
                DealType.LUXURY if luxury else DealType.RESOURCE,
                DealKind.LUXURY_PER_TURN if luxury else DealKind.RESOURCE_PER_TURN,
                DealDirection.OUTBOUND, resource=resource.name, duration=duration, start=game.turn))
    if deal.gives.resources or deal.receives.resources or deal.embargo_target is not None:
        game = recalculate_all_moods_state(game)
    return game


def execute_deal(game: GameState, deal: TradeDeal) -> None:
    execute_deal_state(game, deal)


def propose_technology_trade(game: GameState, owner: int, other: int) -> TradeDeal | None:
    """Find a technology exchange both treasuries can fund at the recipients' prices."""
    if owner == other or owner <= 0 or other <= 0 or max(owner, other) >= len(game.players):
        return None
    us, them = game.players[owner], game.players[other]
    if any(player.defeated or not player.included for player in (us, them)) or game.diplomacy.at_war(owner, other):
        return None
    if (owner, other) not in game.diplomacy.relationships:
        return None
    if not game.is_human_controlled(them) and game.scenario.difficulties[game.difficulty].ai_trade_rate < 100:
        return None
    ours_available = tradable_technologies(game, owner, other)
    theirs_available = tradable_technologies(game, other, owner)
    if not ours_available and not theirs_available:
        return None

    ours = [(tech, remaining_research_cost(game, them, tech)) for tech in sorted(ours_available)]
    theirs = [(tech, remaining_research_cost(game, us, tech)) for tech in sorted(theirs_available)]
    our_treasury, their_treasury = max(0, us.gold), max(0, them.gold)
    choices_to_give = [(-1, 0), *(item for item in ours if item[1] > 0)]
    choices_to_get = [(-1, 0), *(item for item in theirs if item[1] > 0)]
    best_rank = (-1, 0, 0)
    offered_tech = wanted_tech = -1
    gold = 0
    for ours_tech, ours_price in choices_to_give:
        for theirs_tech, theirs_price in choices_to_get:
            if ours_price == 0 and theirs_price == 0:
                continue
            payment = theirs_price - ours_price
            if not -their_treasury <= payment <= our_treasury:
                continue
            rank = (int(ours_tech >= 0 and theirs_tech >= 0), ours_price + theirs_price, -abs(payment))
            if rank > best_rank:
                best_rank = rank
                offered_tech, wanted_tech, gold = ours_tech, theirs_tech, payment
    if offered_tech < 0 and wanted_tech < 0:
        return None
    gives = TradeOffer(max(0, gold), (offered_tech,) if offered_tech >= 0 else ())
    receives = TradeOffer(max(0, -gold), (wanted_tech,) if wanted_tech >= 0 else ())
    result = TradeDeal(owner, other, gives, receives)
    validate_deal(game, result)
    return result


def propose_resource_trade(game: GameState, owner: int, other: int) -> TradeDeal | None:
    """Offer one affordable resource agreement at the negotiation price."""
    if game.scenario.rules.deal_duration <= 0:
        return None
    if owner == other or owner <= 0 or other <= 0 or max(owner, other) >= len(game.players):
        return None
    if (owner, other) not in game.diplomacy.relationships or game.diplomacy.at_war(owner, other):
        return None
    if any(not game.players[party].included or game.players[party].defeated for party in (owner, other)):
        return None
    network = TradeNetwork(game, owner=owner, trade_with=other)
    for buyer, seller in ((owner, other), (other, owner)):
        affordable = [
            (price, index)
            for index in network.exportable_resources(seller, buyer)
            if (price := TradeOffer(resources=(index,)).value_for(game, buyer)) <= game.players[buyer].gold
        ]
        if affordable:
            price, index = max(affordable, key=lambda item: (item[0], -item[1]))
            payment = TradeOffer(gold=price)
            goods = TradeOffer(resources=(index,))
            gives, receives = (payment, goods) if buyer == owner else (goods, payment)
            return TradeDeal(owner, other, gives, receives)
    return None
