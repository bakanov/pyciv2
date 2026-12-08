"""Track weak civilizations and assign the recovery policy between turns."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import isfinite, log1p

from openciv3.city_economy import city_production
from openciv3.corruption import corruption_levels
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
from openciv3.player_economy import loan_payment_due, player_commerce
from openciv3.unit_entry import can_defend_on_land


LEARNED_POLICY_START_TURN = 50
FIRST_POLICY_AUDIT = 100
POLICY_AUDIT_INTERVAL = 20
ASSIGNMENTS_PER_AUDIT = 3
ROBUST_POLICY_NAME = 'robust handwritten policy'
# Require a meaningful gain before using an incumbent's recovery to help another seat.
RECOVERY_MARGIN = 1.0


@dataclass(frozen=True)
class Standing:
    owner: int
    strength: float
    cities: int
    population: int
    territory: int
    shields: int
    technologies: int
    science: int
    gold: int
    net_gold: int
    debt: int
    unguarded: int
    disorder: int
    wars: int


@dataclass(frozen=True)
class Intervention:
    since: int
    strength: float
    cities: int

    def __post_init__(self) -> None:
        if self.since < FIRST_POLICY_AUDIT or self.cities < 0 or not isfinite(self.strength):
            raise ValueError('Invalid policy intervention')


@dataclass(frozen=True)
class PolicyAuditState:
    last_turn: int = 0
    interventions: dict[int, Intervention] = field(default_factory=dict)

    def __post_init__(self) -> None:
        valid_turn = (self.last_turn == 0 or self.last_turn >= FIRST_POLICY_AUDIT
                      and (self.last_turn - FIRST_POLICY_AUDIT) % POLICY_AUDIT_INTERVAL == 0)
        if not valid_turn or any(owner <= 0 or entry.since > self.last_turn
                                 for owner, entry in self.interventions.items()):
            raise ValueError('Invalid policy audit state')


@dataclass(frozen=True)
class AuditReport:
    turn: int
    capacity: int
    standings: tuple[Standing, ...]
    gains: dict[int, float]
    assigned: tuple[int, ...]
    released: tuple[int, ...]
    protected: tuple[int, ...]


def performance(game: GameState, owners: set[int], living: set[int]) -> list[Standing]:
    """Use current strength and ability to sustain it across different eras."""
    cities = defaultdict(list)
    city_owners = {city.id: city.owner for city in game.cities}
    for city in game.cities:
        if city.owner in owners and city.size > 0:
            cities[city.owner].append(city)
    territory = Counter(city_owners.get(city_id) for city_id in game.ownership.values())
    garrisons = {(unit.owner, unit.x, unit.y) for unit in game.units
                 if unit.owner in owners and unit.escorting is None and can_defend_on_land(game, unit)}
    hydro = Hydrology.from_world(game.world)
    result = []
    for owner in sorted(owners):
        player = game.players[owner]
        towns = cities[owner]
        count = len(towns)
        corruption = corruption_levels(game, owner=owner) if towns else {}
        population = sum(city.size for city in towns)
        shields = sum(city_production(game, city, corruption[city.id], hydro).useful for city in towns)
        budget = player_commerce(game, player, hydro=hydro)
        debt = sum(loan.remaining for loan in game.diplomacy.loans if loan.borrower == owner and loan.lender in living)
        dues = loan_payment_due(game, owner)
        net = budget.net_gold - budget.wealth - dues
        expenses = max(1, budget.maintenance + budget.unit_support + dues)
        reserve = max(0, player.gold - debt / 2) / max(10, expenses * 6)
        unguarded = sum((owner, city.x, city.y) not in garrisons for city in towns)
        disorder = sum(city.disorder for city in towns)
        wars = sum(game.diplomacy.at_war(owner, rival) for rival in living if rival != owner)
        technology = len(player.known_technologies)
        strength = (18 * log1p(count) + 6 * log1p(population) + 4 * log1p(territory[owner])
                    + 7 * log1p(shields) + 5 * log1p(technology) + 4 * log1p(max(0, budget.beakers))
                    + 3 * log1p(min(reserve, 12)) + 3 * max(-2, min(2, net / max(4, expenses)))
                    - (5 * unguarded + 10 * disorder + 2 * wars) / max(1, count))
        result.append(Standing(owner, round(strength, 3), count, population, territory[owner], shields, technology,
                               budget.beakers, player.gold, net, debt, unguarded, disorder, wars))
    return sorted(result, key=lambda row: (row.strength, row.owner))


@dataclass
class PolicyAudit:
    state: PolicyAuditState = field(default_factory=PolicyAuditState)
    reports: list[AuditReport] = field(default_factory=list)
    autopilot_policy_pinned: bool = False

    def uses_robust_policy(self, game: GameState, owner: int) -> bool:
        player = game.players[owner]
        return (player.included and not player.barbarian and not player.defeated and not game.is_human_controlled(player)
                and (game.turn < LEARNED_POLICY_START_TURN or owner in self.state.interventions))

    def robust_owners(self, game: GameState) -> frozenset[int]:
        owners = range(len(game.players)) if game.turn < LEARNED_POLICY_START_TURN else self.state.interventions
        return frozenset(owner for owner in owners if self.uses_robust_policy(game, owner))

    def roster(self, game: GameState) -> tuple[set[int], set[int]]:
        living = {player.civilization for player in game.players
                  if player.included and not player.barbarian and not player.defeated}
        eligible = {owner for owner in living if not game.is_human_controlled(game.players[owner])}
        if self.autopilot_policy_pinned and game.autopilot_mode:
            eligible.discard(game.human_player)
        return living, eligible

    @staticmethod
    def capacity(living: set[int]) -> int:
        return len(living) * 2 // 5

    def enforce_capacity(self, game: GameState) -> tuple[int, ...]:
        current = self.state.interventions
        if not current:
            return ()
        living, eligible = self.roster(game)
        members = {owner: entry for owner, entry in current.items() if owner in eligible}
        excess = len(members) - self.capacity(living)
        if excess > 0:
            strongest = reversed(performance(game, set(members), living)[-excess:])
            for row in strongest:
                del members[row.owner]
        if members != current:
            self.state = PolicyAuditState(self.state.last_turn, members)
        return tuple(sorted(current.keys() - members.keys()))

    def review(self, game: GameState) -> AuditReport | None:
        turn = game.turn
        if (game.game_over or turn < FIRST_POLICY_AUDIT or turn <= self.state.last_turn
                or (turn - FIRST_POLICY_AUDIT) % POLICY_AUDIT_INTERVAL):
            return None
        living, eligible = self.roster(game)
        capacity = self.capacity(living)
        standings = performance(game, eligible, living)
        current = self.state.interventions
        members = {owner: entry for owner, entry in current.items() if owner in eligible}
        excess = len(members) - capacity
        if excess > 0:
            for row in [row for row in reversed(standings) if row.owner in members][:excess]:
                del members[row.owner]
        unassisted = [row for row in standings if row.owner not in members]
        gains = {row.owner: round(row.strength - members[row.owner].strength, 3)
                 for row in standings if row.owner in members}
        assigned = []
        if not members:
            assigned = [row.owner for row in unassisted[:min(ASSIGNMENTS_PER_AUDIT, capacity)]]
        else:
            recovering = [row for row in reversed(standings) if row.owner in gains and gains[row.owner] >= RECOVERY_MARGIN
                          and row.cities >= members[row.owner].cities
                          and turn - members[row.owner].since >= POLICY_AUDIT_INTERVAL]
            for donor, candidate in zip(recovering, unassisted[:ASSIGNMENTS_PER_AUDIT]):
                if donor.strength - candidate.strength < RECOVERY_MARGIN:
                    break
                if len(members) + len(assigned) >= capacity:
                    del members[donor.owner]
                assigned.append(candidate.owner)
        renewed = {row.owner: Intervention(members[row.owner].since if row.owner in members else turn,
                                          row.strength, row.cities)
                   for row in standings if row.owner in members or row.owner in assigned}
        self.state = PolicyAuditState(turn, renewed)
        report = AuditReport(turn, capacity, tuple(standings), gains, tuple(assigned),
                             tuple(sorted(current.keys() - renewed.keys())), tuple(sorted(renewed)))
        self.reports.append(report)
        return report
