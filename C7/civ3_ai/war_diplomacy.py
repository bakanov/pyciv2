"""Local campaigns, rivalry, and temperament for the playable experimental AI."""
from dataclasses import dataclass
from enum import Enum
from math import sqrt
from random import Random

from openciv3.diplomacy_actions import active_peace, establish_contact_state
from openciv3.extended_deals import current_pact
from openciv3.game_state import GameState
from openciv3.hydrology import is_water
from openciv3.recurring_deals import DealKind
from openciv3.world import OwnerKind, Tile
from strategy.grid_geometry import distance

from .decision_noise import decision_jitter
from .diplomacy_planner import FRONT_RANGE, Briefing
from .leader_personality import LeaderPersonality, leader_emotions, leader_mood, leader_personality, rematch_pressure


class Aggressiveness(Enum):
    LESS = "less"
    BALANCED = "balanced"
    MORE = "more"

    @property
    def campaign_multiplier(self) -> float:
        return {self.LESS: 0.88, self.BALANCED: 1.0, self.MORE: 1.12}[self]


def assign_leader_personalities(game: GameState, owners: list[int]) -> dict[int, LeaderPersonality]:
    random = Random(game.seed ^ 0xC31A)
    ratings = {owner: max(0, min(4, game.scenario.civilizations[owner].aggression)) for owner in owners}
    ranks = sorted(owners, key=lambda owner: 1.5 * ratings[owner] + random.uniform(0, 4), reverse=True)
    aggressive = set(ranks[:max(1, (len(ranks) + 2) // 4)])
    if len(ranks) >= 5:
        starts = {start.owner: game.world.tile_at(start.x, start.y) for start in game.world.starts
                  if start.owner_kind == OwnerKind.CIVILIZATION}
        home = starts.get(game.human_player)
        if home is not None:
            local = [owner for owner in ranks if (tile := starts.get(owner)) is not None
                     and tile.continent == home.continent and distance(game.world, home, tile) <= FRONT_RANGE]
            if local and not aggressive.intersection(local):
                aggressive.remove(next(owner for owner in reversed(ranks) if owner in aggressive))
                aggressive.add(local[0])
    others = [owner for owner in ranks if owner not in aggressive]
    random.shuffle(others)
    manipulative = set(others[:max(1, len(ranks) // 7)])
    return {owner: leader_personality(game, owner, ratings[owner],
                                      aggressive=owner in aggressive, manipulative=owner in manipulative)
            for owner in ranks}


def territorial_contacts(game: GameState, owner: int) -> GameState:
    """Seeing another civilization's land is enough to open talks."""
    city_owners = {city.id: city.owner for city in game.cities}
    discovered = {city_owners.get(game.ownership.get(point, -1), owner)
                  for point in game.visibility[owner].visible}
    discovered.difference_update(game.players[owner].contacts)
    for rival in sorted(discovered - {0, owner}):
        if game.players[rival].included and not game.players[rival].defeated:
            game = establish_contact_state(game, owner, rival)
    return game


def known_frontiers(brief: Briefing) -> dict[int, list[Tile]]:
    """Use known towns and seen borders or troops to locate a land front."""
    game = brief.game
    borders = {rival: list(brief.centers[rival]) for rival in brief.contacts}
    city_owners = {city.id: city.owner for city in game.cities}
    for point in game.visibility[brief.owner].known:
        rival = city_owners.get(game.ownership.get(point, -1))
        if rival is not None and rival in borders:
            tile = game.world.tile_at(*point)
            if tile is not None and not is_water(tile):
                borders[rival].append(tile)
    for rival, tiles in borders.items():
        tiles.extend(tile for tile, _, _ in brief.land_forces[rival])
    return borders


@dataclass(frozen=True)
class Campaign:
    pressure: float
    attack: int
    defense: int
    distance: int


def first_human_conflict(game: GameState, rival: int) -> bool:
    return game.is_human_controlled(game.players[rival]) and not any(
        rival in (first, second) and relation.war_declaration_count
        for (first, second), relation in game.diplomacy.relationships.items()
    )


def diplomatic_reassurance(game: GameState, owner: int) -> float:
    """Active agreements with several neighbors demonstrate staying power."""
    promises = sum(
        any(deal.kind in (DealKind.NON_AGGRESSION, DealKind.DEFENSIVE_PACT) and deal.is_active(game.turn)
            for deal in relation.deals)
        for (first, other), relation in game.diplomacy.relationships.items()
        if first == owner and game.players[other].included and not game.players[other].defeated
    )
    weight = max(0.0, min(1.0, (192 - game.turn) / 48))
    return min(44, (14 + 10 * promises) if promises else 0) * weight


def campaign(brief: Briefing, rival: int, personality: LeaderPersonality,
             frontiers: dict[int, list[Tile]]) -> Campaign | None:
    game, owner = brief.game, brief.owner
    diplomacy = game.diplomacy
    if personality.manipulative or rival not in brief.contacts or rival in brief.wars or game.turn < 4:
        return None
    pact = diplomacy.relationships.get((owner, rival))
    if (diplomacy.locked_peace(owner, rival) or active_peace(game, owner, rival)
            or (pact is not None and pact.mutual_protection)):
        return None
    homes = brief.centers[owner]
    targets = frontiers.get(rival, [])
    separation = min((distance(game.world, home, tile) for home in homes for tile in targets
                      if home.continent == tile.continent), default=FRONT_RANGE + 1)
    if separation > FRONT_RANGE:
        return None
    motive = rematch_pressure(brief, rival, personality)
    if motive is None:
        return None
    front = [tile for tile in targets if brief.nearby(tile, homes)]
    attack = sum(strength for tile, strength, _ in brief.land_forces[owner] if brief.nearby(tile, front))
    defense = sum(guard for tile, _, guard in brief.land_forces[rival] if brief.nearby(tile, homes))
    defense = max(3, defense, 3 * sum(brief.nearby(tile, homes) for tile in brief.centers[rival]))
    advantage = max(-12.0, min(12.0, 4 * (sqrt(attack) - sqrt(defense))))
    emotions = leader_emotions(brief, rival, personality)
    pressure = (19 - 1.5 * separation + 3.5 * personality.aggression + 14 * personality.aggressive
                + advantage + leader_mood(game, owner, personality) + motive
                + 6 * (personality.ambition - 0.5) + 4 * emotions.anger - 7 * emotions.fear - 5 * emotions.trust
                + decision_jitter(game, owner, 'rivalry', (rival,), 8, turn=0))
    # A local raid uses troops that are already available. A distant offensive
    # needs enough cash to maintain those troops on the way to the front.
    if separation >= 5 and game.players[owner].gold + 4 * brief.net_gold < 0:
        pressure -= 14
    pressure -= (7 * min(2, brief.commercial_ties(owner, rival))
                 + 7 * min(3, brief.pact_risk(rival))
                 + 12 * diplomacy.has_passage(owner, rival, game.turn))
    if first_human_conflict(game, rival):
        pressure += 12 + min(12, (game.turn - 15) * 2) + min(78, max(0, game.turn - 130) * 1.55)
        pressure -= diplomatic_reassurance(game, rival)
        if brief.wars:
            pressure -= 12
    if current_pact(game, owner, rival, DealKind.NON_AGGRESSION):
        pressure -= (58 if game.is_human_controlled(game.players[rival]) else 40) + 8 * (personality.honor - 0.5)
    return Campaign(pressure, attack, defense, separation)


def opening_grace(game: GameState, rival: int) -> bool:
    return game.turn < 17 and first_human_conflict(game, rival)


def war_opportunity(game: GameState, aggressiveness: Aggressiveness = Aggressiveness.BALANCED) -> float:
    """Leave room for new campaigns as existing wars wind down."""
    entrants = [player for player in game.players if player.included and not player.barbarian]
    active = {player.civilization for player in entrants if not player.defeated}
    wars = sum(relationship.at_war for (left, right), relationship in game.diplomacy.relationships.items()
               if left < right and left in active and right in active)
    tolerance = 1 + (aggressiveness.campaign_multiplier - 1) / 2
    desired = max(1.0, len(entrants) / 6 * tolerance)
    return max(0.0, min(1.0, 1.95 - wars / desired))


def war_draw(game: GameState, owner: int, rival: int, role: str) -> float:
    return 0.5 + decision_jitter(game, owner, role, (rival,), 0.5)
