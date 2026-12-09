"""Initial scenario diplomacy, indexed by civilization and alliance IDs."""
from dataclasses import dataclass, field

from .players import Player
from .scenario_model import ScenarioOptions
from .recurring_deals import DealDirection, DealKind, DealType, RecurringDeal


INITIAL_PEACE = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.PEACE,
                              DealDirection.EXCHANGE, duration=0)
ALLIANCE_PROTECTION = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.MUTUAL_PROTECTION,
                                    DealDirection.EXCHANGE, duration=0)


@dataclass
class Relationship:
    at_war: bool = False
    mutual_protection: bool = False
    war_declaration_count: int = 0
    war_declaration_with_passage_count: int = 0
    was_sneak_attacked: bool = False
    refuse_contact_until_turn: int = -1
    right_of_passage: bool = False
    deals: list[RecurringDeal] = field(default_factory=list)


@dataclass(frozen=True)
class Loan:
    borrower: int
    lender: int
    remaining: int
    installments: int
    next_turn: int
    market: int | None = None

    def __post_init__(self) -> None:
        if (min(self.borrower, self.lender, self.remaining, self.installments) < 1
                or self.borrower == self.lender or self.next_turn < 0 or (self.market is not None and self.market < 0)):
            raise ValueError('Invalid diplomatic loan')

    @property
    def amount_due(self) -> int:
        return (self.remaining + self.installments - 1) // self.installments


@dataclass(frozen=True)
class WarMemory:
    """One side's losses in the current or most recent war with a rival."""
    started: int
    starting_cities: int
    starting_strength: int
    ended: int | None = None
    military_lost: int = 0
    cities_lost: int = 0
    tribute_paid: int = 0

    def __post_init__(self) -> None:
        if (min(self.started, self.starting_cities, self.starting_strength, self.military_lost, self.cities_lost) < 0
                or (self.ended is not None and self.ended < self.started)):
            raise ValueError('Invalid war memory')


@dataclass
class Diplomacy:
    alliance_names: dict[int, str] = field(default_factory=dict)
    membership: dict[int, int] = field(default_factory=dict)
    locked_wars: set[tuple[int, int]] = field(default_factory=set)
    relationships: dict[tuple[int, int], Relationship] = field(default_factory=dict)
    experimental: bool = False
    reputation: dict[int, int] = field(default_factory=dict)
    loans: list[Loan] = field(default_factory=list)
    war_memories: dict[tuple[int, int], WarMemory] = field(default_factory=dict)

    def standing(self, owner: int) -> int:
        return self.reputation.get(owner, 65)

    def change_standing(self, owner: int, delta: int) -> None:
        self.reputation[owner] = max(0, min(100, self.standing(owner) + delta))

    def locked_peace(self, left: int, right: int) -> bool:
        alliance = self.membership.get(left)
        return left != right and alliance is not None and alliance == self.membership.get(right)

    def locked_war(self, left: int, right: int) -> bool:
        first, second = self.membership.get(left), self.membership.get(right)
        return left != right and first is not None and second is not None and (min(first, second), max(first, second)) in self.locked_wars

    def has_passage(self, traveler: int, host: int, turn: int | None = None) -> bool:
        relation = self.relationships.get((traveler, host))
        if relation is None or not relation.right_of_passage or self.at_war(traveler, host):
            return False
        if not self.experimental or turn is None:
            return True
        grants = [deal for deal in relation.deals if grants_passage(deal)]
        # A legacy save or a directly granted right can carry the flag alone.
        return not grants or any(deal.is_active(turn) for deal in grants)

    def passage_grants(self, owner: int, turn: int | None = None) -> frozenset[int]:
        return frozenset(other for player, other in self.relationships
                         if player == owner and self.has_passage(owner, other, turn))

    def active_trade_embargoes(self, turn: int) -> set[tuple[int, int]]:
        """Return embargoed trade pairs as sorted civilization IDs."""
        pairs: set[tuple[int, int]] = set()
        for (left, right), relationship in self.relationships.items():
            if self.at_war(left, right) or self.at_war(right, left):
                continue
            locked_peace = self.locked_peace(left, right)
            for deal in relationship.deals:
                target = deal.against
                if (deal.kind == DealKind.TRADE_EMBARGO and target is not None
                        and target not in (left, right) and deal.is_active(turn, locked_peace=locked_peace)):
                    for signer in (left, right):
                        pairs.add((min(signer, target), max(signer, target)))
        return pairs

    def at_war(self, left: int, right: int) -> bool:
        if left == right:
            return False
        if left == 0 or right == 0:
            return True
        relationship = self.relationships.get((left, right))
        return relationship is not None and relationship.at_war


def grants_passage(deal: RecurringDeal) -> bool:
    return deal.kind == DealKind.RIGHT_OF_PASSAGE or (
        deal.kind == DealKind.ACCESS_GRANT and deal.direction == DealDirection.INBOUND)


def establish_alliance_contacts(state: Diplomacy, players: list[Player]) -> tuple[Diplomacy, list[Player]]:
    """Introduce active scenario allies, keeping any diplomacy already on record."""
    members = {owner: alliance for owner, alliance in state.membership.items()
               if players[owner].included and not players[owner].defeated}
    for left, alliance in members.items():
        for right, other_alliance in members.items():
            if left == right or alliance != other_alliance:
                continue
            player = players[left]
            contacts = player.contacts
            contacts.add(right)
            player.contacts = contacts
            players[left] = player
            pair = (left, right)
            relationship = state.relationships.get(pair)
            if relationship is None:
                relationship = Relationship(deals=[INITIAL_PEACE])
            relationship.mutual_protection = True
            deals = relationship.deals
            if not any(deal.kind == DealKind.MUTUAL_PROTECTION for deal in deals):
                deals.append(ALLIANCE_PROTECTION)
                relationship.deals = deals
            state.relationships[pair] = relationship
    return state, players


def initialize_diplomacy(options: ScenarioOptions, players: list[Player]) -> Diplomacy:
    state, _ = initialize_diplomacy_state(options, players)
    return state


def initialize_diplomacy_state(options: ScenarioOptions, players: list[Player]) -> tuple[Diplomacy, list[Player]]:
    state = Diplomacy(alliance_names={i: name for i, name in enumerate(options.alliance_names) if i},
                      locked_wars=set(options.alliance_wars))
    if options.alliance_ids and len(options.alliance_ids) != len(options.allowed_civilizations):
        raise ValueError("Alliance assignments must match the GAME civilization list")
    for civilization, alliance in zip(options.allowed_civilizations, options.alliance_ids):
        if not 0 <= alliance <= 4:
            raise ValueError("Invalid scenario alliance ID")
        if civilization and alliance and players[civilization].included:
            state.membership[civilization] = alliance
    state, players = establish_alliance_contacts(state, players)
    for player in players:
        for other in player.contacts:
            if (player.barbarian or not player.included or player.defeated
                    or not other or not players[other].included or players[other].defeated):
                continue
            pair = (player.civilization, other)
            if pair not in state.relationships:
                state.relationships[pair] = Relationship(deals=[INITIAL_PEACE])
    # War creates mutual contact even if the scenario omitted starting embassies.
    # Keep every matrix edge, including asymmetric and multiple-opponent entries.
    active_members = {owner: alliance for owner, alliance in state.membership.items() if not players[owner].defeated}
    for left, left_alliance in active_members.items():
        for right, right_alliance in active_members.items():
            pair = (min(left_alliance, right_alliance), max(left_alliance, right_alliance))
            if left != right and pair in state.locked_wars:
                state.relationships[left, right] = Relationship(at_war=True)
                player = players[left]
                contacts = player.contacts
                contacts.add(right)
                player.contacts = contacts
                players[left] = player
    return state, players
