"""Explicit diplomacy transitions used by movement commands and strategic AI."""
from dataclasses import dataclass
from random import Random

from .diplomacy import INITIAL_PEACE, Relationship
from .game_state import GameState
from .recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from .war_history import remember_war


def _validate_pair(game: GameState, left: int, right: int) -> None:
    if left == right or not 0 < left < len(game.players) or not 0 < right < len(game.players):
        raise ValueError('Diplomacy requires two distinct nonbarbarian civilizations')
    if any(game.players[index].defeated or not game.players[index].included for index in (left, right)):
        raise ValueError('Diplomacy requires active civilizations')


def establish_contact_state(game: GameState, left: int, right: int) -> GameState:
    _validate_pair(game, left, right)
    diplomacy = game.diplomacy
    at_war = diplomacy.at_war(left, right) or diplomacy.at_war(right, left) or diplomacy.locked_war(left, right)
    for first, second in ((left, right), (right, left)):
        player = game.players[first]
        contacts = player.contacts
        contacts.add(second)
        player.contacts = contacts
        players = game.players
        players[first] = player
        game.players = players
        if (first, second) not in diplomacy.relationships:
            diplomacy.relationships[first, second] = Relationship(
                at_war=at_war, deals=[] if at_war else [INITIAL_PEACE])
    game.diplomacy = diplomacy
    return game


def establish_contact(game: GameState, left: int, right: int) -> None:
    establish_contact_state(game, left, right)


def set_right_of_passage_state(game: GameState, left: int, right: int, enabled: bool) -> GameState:
    """Apply an agreed two-way passage grant; negotiation/expiry is separate."""
    _validate_pair(game, left, right)
    if enabled and game.diplomacy.at_war(left, right):
        raise ValueError('Cannot grant passage while at war')
    game = establish_contact_state(game, left, right)
    diplomacy = game.diplomacy
    for pair in ((left, right), (right, left)):
        relationship = diplomacy.relationships[pair]
        relationship.right_of_passage = enabled
        diplomacy.relationships[pair] = relationship
    game.diplomacy = diplomacy
    return game


def set_right_of_passage(game: GameState, left: int, right: int, enabled: bool) -> None:
    set_right_of_passage_state(game, left, right, enabled)


@dataclass(frozen=True)
class WarDeclaration:
    aggressor: int
    defender: int
    sneak_attack: bool
    broke_passage: bool
    refuse_contact_until_turn: int


MIN_WAR_TURNS = 4


def experimental_war_age(game: GameState, first: int, second: int) -> int:
    """Use the declared date, or the negotiation deadline in an older save."""
    memory = game.diplomacy.war_memories.get((first, second))
    if memory is not None and memory.ended is None:
        return max(0, game.turn - memory.started)
    deadlines = [relation.refuse_contact_until_turn for pair in ((first, second), (second, first))
                 if (relation := game.diplomacy.relationships.get(pair)) is not None
                 and relation.at_war and relation.refuse_contact_until_turn >= 0]
    started = max(0, min(deadlines, default=MIN_WAR_TURNS) - MIN_WAR_TURNS)
    return max(0, game.turn - started)


def declare_war_state(game: GameState, aggressor: int, defender: int, *, rng: Random) -> tuple[GameState, WarDeclaration]:
    _validate_pair(game, aggressor, defender)
    diplomacy = game.diplomacy
    if diplomacy.locked_peace(aggressor, defender):
        raise ValueError('Locked allies cannot declare war on each other')
    if diplomacy.at_war(aggressor, defender):
        raise ValueError('Civilizations are already at war')
    owners = {city.id: city.owner for city in game.cities}
    known = game.visibility[defender].known
    sneak = any(unit.owner == aggressor and (unit.x, unit.y) in known
                and owners.get(game.ownership.get((unit.x, unit.y), -1)) == defender
                for unit in game.units)
    refusal = game.turn + (MIN_WAR_TURNS if diplomacy.experimental else rng.randrange(5, 16 if sneak else 12))
    game = establish_contact_state(game, aggressor, defender)
    diplomacy = game.diplomacy
    outgoing = diplomacy.relationships[aggressor, defender]
    broke_passage = outgoing.right_of_passage
    if diplomacy.experimental and any(deal.kind == DealKind.NON_AGGRESSION and deal.is_active(game.turn)
                                      for deal in outgoing.deals):
        diplomacy.change_standing(aggressor, -40)
    for pair in ((aggressor, defender), (defender, aggressor)):
        relationship = diplomacy.relationships[pair]
        relationship.deals.clear()
        relationship.at_war = True
        relationship.mutual_protection = False
        relationship.right_of_passage = False
        if pair[0] == defender:
            relationship.war_declaration_count += 1
            relationship.war_declaration_with_passage_count += int(broke_passage)
            relationship.was_sneak_attacked = sneak
            relationship.refuse_contact_until_turn = refusal
        elif diplomacy.experimental:
            relationship.refuse_contact_until_turn = refusal
        else:
            # Preserve the current engine's absolute-turn halving.
            relationship.refuse_contact_until_turn = refusal // 2
        diplomacy.relationships[pair] = relationship
    game.players[aggressor].turns_until_priority_reevaluation = 0
    game.players[defender].turns_until_priority_reevaluation = 0
    game.diplomacy = diplomacy
    if diplomacy.experimental:
        game = remember_war(game, aggressor, defender)
    return game, WarDeclaration(aggressor, defender, sneak, broke_passage, refusal)


def declare_war(game: GameState, aggressor: int, defender: int, *, rng: Random) -> WarDeclaration:
    _, declaration = declare_war_state(game, aggressor, defender, rng=rng)
    return declaration


def active_peace(game: GameState, first: int, second: int) -> bool:
    for pair in ((first, second), (second, first)):
        relation = game.diplomacy.relationships.get(pair)
        if relation is not None and any(
            deal.kind == DealKind.PEACE and deal.duration > 0
            and deal.start <= game.turn < deal.start + deal.duration for deal in relation.deals
        ):
            return True
    return False


def honor_mutual_protection(game: GameState, aggressor: int, defender: int,
                            point: tuple[int, int], *, rng: Random) -> tuple[WarDeclaration, ...]:
    _, declarations = honor_mutual_protection_state(game, aggressor, defender, point, rng=rng)
    return declarations


def honor_mutual_protection_state(game: GameState, aggressor: int, defender: int,
                                  point: tuple[int, int], *, rng: Random) -> tuple[GameState, tuple[WarDeclaration, ...]]:
    """Defensive pacts respond to attacks in the protected civilization's territory."""
    if aggressor == 0 or defender == 0 or not game.diplomacy.at_war(aggressor, defender):
        return game, ()
    claim = game.ownership.get(point)
    if not any(city.owner == defender and (city.id == claim or (city.x, city.y) == point)
               for city in game.cities):
        return game, ()
    declarations: list[WarDeclaration] = []
    for player in game.players_in_order():
        ally = player.civilization
        if ally in (0, aggressor, defender) or player.defeated or not player.included:
            continue
        pact = game.diplomacy.relationships.get((defender, ally))
        if (pact is None or not pact.mutual_protection or game.diplomacy.at_war(ally, defender)
                or game.diplomacy.at_war(ally, aggressor) or game.diplomacy.locked_peace(ally, aggressor)):
            continue
        if game.diplomacy.experimental and active_peace(game, ally, aggressor):
            continue
        game, declaration = declare_war_state(game, ally, aggressor, rng=rng)
        if game.diplomacy.experimental and any(deal.kind == DealKind.DEFENSIVE_PACT and deal.is_active(game.turn)
                                               for deal in pact.deals):
            game.diplomacy.change_standing(ally, 3)
        declarations.append(declaration)
    return game, tuple(declarations)


def accepts_contact(game: GameState, receiver: int, sender: int) -> bool:
    _validate_pair(game, receiver, sender)
    if game.diplomacy.locked_war(receiver, sender):
        return False
    if not game.diplomacy.at_war(receiver, sender):
        return True
    relationship = game.diplomacy.relationships.get((receiver, sender))
    return relationship is not None and game.turn >= relationship.refuse_contact_until_turn


def sign_peace_state(game: GameState, left: int, right: int) -> GameState:
    """Apply an agreed peace; caller handles negotiation and refusal checks."""
    from .deal_lifecycle import register_deal_state

    _validate_pair(game, left, right)
    if game.diplomacy.locked_war(left, right):
        raise ValueError('Locked enemies cannot sign peace')
    if not game.diplomacy.at_war(left, right):
        raise ValueError('Civilizations are not at war')
    duration = game.scenario.rules.deal_duration
    deal = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.PEACE, DealDirection.EXCHANGE,
                         duration=duration, start=game.turn)
    return register_deal_state(game, left, right, deal)


def sign_peace(game: GameState, left: int, right: int) -> None:
    sign_peace_state(game, left, right)
