"""Initial scenario diplomacy, indexed by civilization and alliance IDs."""
from dataclasses import dataclass, field

from .players import Player
from .scenario_model import ScenarioOptions
from .recurring_deals import DealDirection, DealKind, DealType, RecurringDeal


INITIAL_PEACE = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.PEACE,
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


@dataclass
class Diplomacy:
    alliance_names: dict[int, str] = field(default_factory=dict)
    membership: dict[int, int] = field(default_factory=dict)
    locked_wars: set[tuple[int, int]] = field(default_factory=set)
    relationships: dict[tuple[int, int], Relationship] = field(default_factory=dict)

    def locked_peace(self, left: int, right: int) -> bool:
        alliance = self.membership.get(left)
        return left != right and alliance is not None and alliance == self.membership.get(right)

    def locked_war(self, left: int, right: int) -> bool:
        first, second = self.membership.get(left), self.membership.get(right)
        return left != right and first is not None and second is not None and (min(first, second), max(first, second)) in self.locked_wars

    def passage_grants(self, owner: int) -> frozenset[int]:
        return frozenset(other for (player, other), relation in self.relationships.items()
                         if player == owner and relation.right_of_passage and not self.at_war(owner, other))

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


def initialize_diplomacy(options: ScenarioOptions, players: list[Player]) -> Diplomacy:
    state = Diplomacy(alliance_names={i: name for i, name in enumerate(options.alliance_names) if i},
                      locked_wars=set(options.alliance_wars))
    if options.alliance_ids and len(options.alliance_ids) != len(options.allowed_civilizations):
        raise ValueError("Alliance assignments must match the GAME civilization list")
    for civilization, alliance in zip(options.allowed_civilizations, options.alliance_ids):
        if not 0 <= alliance <= 4:
            raise ValueError("Invalid scenario alliance ID")
        if civilization and alliance and players[civilization].included:
            state.membership[civilization] = alliance
    for player in players:
        for other in player.contacts:
            if (player.barbarian or not player.included or player.defeated
                    or not other or not players[other].included or players[other].defeated):
                continue
            allied = state.locked_peace(player.civilization, other)
            deals = [INITIAL_PEACE]
            if allied:
                deals.append(RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.MUTUAL_PROTECTION,
                                           DealDirection.EXCHANGE, duration=0))
            state.relationships[player.civilization, other] = Relationship(
                mutual_protection=allied, deals=deals)
    # War creates mutual contact even if the scenario omitted starting embassies.
    # Keep every matrix edge, including asymmetric and multiple-opponent entries.
    active_members = {owner: alliance for owner, alliance in state.membership.items() if not players[owner].defeated}
    for left, left_alliance in active_members.items():
        for right, right_alliance in active_members.items():
            pair = (min(left_alliance, right_alliance), max(left_alliance, right_alliance))
            if left != right and pair in state.locked_wars:
                state.relationships[left, right] = Relationship(at_war=True)
                players[left].contacts.add(right)
    return state
