"""Leader traits, emotions, and responses to remembered diplomatic events."""
from dataclasses import dataclass

from openciv3.diplomacy import WarMemory
from openciv3.extended_deals import ExtendedDeal
from openciv3.game_state import GameState
from openciv3.recurring_deals import DealKind
from openciv3.war_history import armed_strength

from .decision_noise import decision_jitter
from .diplomacy_planner import Briefing


@dataclass(frozen=True)
class LeaderPersonality:
    aggression: int
    aggressive: bool = False
    manipulative: bool = False
    cowardice: float = 0.5
    vengeance: float = 0.5
    honor: float = 0.5
    sociability: float = 0.5
    ambition: float = 0.5
    greed: float = 0.5
    temper: float = 0.5


def leader_personality(game: GameState, owner: int, aggression: int, *,
                       aggressive: bool, manipulative: bool) -> LeaderPersonality:
    def trait(name: str, offset: float = 0) -> float:
        draw = 0.5 + decision_jitter(game, owner, name, (), 0.45, turn=0)
        return max(0.0, min(1.0, draw + offset))

    return LeaderPersonality(
        aggression, aggressive, manipulative,
        cowardice=trait('cowardice', (2 - aggression) / 18),
        vengeance=trait('vengeance'), honor=trait('honor'),
        sociability=trait('sociability'), ambition=trait('ambition', (aggression - 2) / 18),
        greed=trait('greed'), temper=trait('temper'),
    )


def leader_mood(game: GameState, owner: int, personality: LeaderPersonality) -> float:
    # A bad mood colors several turns and every relationship. It is reproducible
    # across a reload and does not consume movement or combat randomness.
    period = 7
    epoch, step = divmod(game.turn + owner % period, period)
    strength = 10 + 8 * personality.temper
    earlier = decision_jitter(game, owner, 'aggression mood', (), strength, turn=epoch)
    later = decision_jitter(game, owner, 'aggression mood', (), strength, turn=epoch + 1)
    return earlier + (later - earlier) * step / period


@dataclass(frozen=True)
class WarDefeat:
    memory: WarMemory
    crushing: bool


def remembered_defeat(game: GameState, owner: int, rival: int) -> WarDefeat | None:
    memories = game.diplomacy.war_memories
    own = memories.get((owner, rival))
    other = memories.get((rival, owner))
    if own is None or other is None or own.ended is None:
        return None
    territory = own.cities_lost - other.cities_lost
    if territory < 0 or (territory == 0 and own.military_lost <= other.military_lost and own.tribute_paid <= 0):
        return None
    crushing = (own.cities_lost > 0 and own.cities_lost * 3 >= own.starting_cities
                or own.military_lost >= max(3, (own.starting_strength + 1) // 2))
    return WarDefeat(own, crushing)


def rematch_pressure(brief: Briefing, rival: int, personality: LeaderPersonality) -> float | None:
    """Return no campaign if a recent crushing defeat still rules out revenge."""
    game, owner = brief.game, brief.owner
    defeat = remembered_defeat(game, owner, rival)
    if defeat is None:
        return 0.0
    memory = defeat.memory
    assert memory.ended is not None
    elapsed = game.turn - memory.ended
    recovered = (len(brief.centers[owner]) >= memory.starting_cities
                 and armed_strength(game, owner) >= max(1, memory.starting_strength)
                 and game.players[owner].gold + 4 * brief.net_gold >= 0)
    if defeat.crushing:
        recovery_time = 64 + round(38 * personality.cowardice) + min(24, memory.cities_lost * 8)
        if elapsed < recovery_time:
            return None
        return -max(0.0, (recovery_time + 40 - elapsed) / 3) - (0 if recovered else 16)
    if not recovered:
        return -14 - 8 * personality.cowardice
    resentment = max(0.0, 1 - elapsed / 130)
    return (14 + 23 * personality.vengeance) * resentment


@dataclass(frozen=True)
class LeaderEmotions:
    fear: float
    anger: float
    trust: float


def leader_emotions(brief: Briefing, rival: int, personality: LeaderPersonality) -> LeaderEmotions:
    game, owner = brief.game, brief.owner
    politics = game.diplomacy
    relationship = politics.relationships.get((owner, rival))
    deals = relationship.deals if relationship is not None else ()
    agreements = sum(deal.is_active(game.turn) and deal.kind in (
        DealKind.NON_AGGRESSION, DealKind.DEFENSIVE_PACT, DealKind.ACCESS_GRANT,
        DealKind.RESOURCE_PER_TURN, DealKind.LUXURY_PER_TURN, DealKind.GOLD_PER_TURN,
    ) for deal in deals)
    standing = (politics.standing(rival) - 65) / 45
    trust = min(0.45, 0.14 * agreements) + standing * (0.5 + 0.5 * personality.honor)
    fear = max(0.0, (brief.ratio(rival, owner) - 1) / 2) * (0.3 + 0.7 * personality.cowardice)
    anger = max(0.0, leader_mood(game, owner, personality) / 28) + max(0.0, -standing) * 0.25
    defeat = remembered_defeat(game, owner, rival)
    if defeat is not None:
        ended = defeat.memory.ended
        assert ended is not None
        memory = max(0.0, 1 - (game.turn - ended) / 140)
        trust -= 0.2 * memory
        fear += (0.35 if defeat.crushing else 0.1) * memory * personality.cowardice
        anger += memory * personality.vengeance * (0.45 if defeat.crushing else 0.8)
    elif (ongoing := politics.war_memories.get((owner, rival))) is not None and ongoing.ended is None:
        losses = min(1.0, ongoing.cities_lost + ongoing.military_lost / max(1, ongoing.starting_strength))
        fear += 0.5 * losses * personality.cowardice
        anger += 0.35 * losses * personality.vengeance
    elif relationship is not None and relationship.was_sneak_attacked:
        anger += 0.17 * personality.vengeance
    return LeaderEmotions(min(1.0, fear), min(1.0, anger), max(-1.0, min(1.0, trust)))


def treaty_emotion(brief: Briefing, deal: ExtendedDeal, personality: LeaderPersonality, *,
                   proposing: bool, gold_value: float) -> float:
    partner = deal.recipient if proposing else deal.requester
    emotions = leader_emotions(brief, partner, personality)
    money = (personality.greed - 0.5) * max(-2.0, min(2.0, gold_value)) * 0.6
    goodwill = 0.7 * emotions.trust + 0.4 * (personality.sociability - 0.5)
    if deal.kind == 'peace':
        return money + 0.6 * emotions.fear - 0.42 * emotions.anger
    if deal.kind == 'loan':
        return money + 0.45 * emotions.trust
    if deal.kind in ('joint_war', 'sponsor_war'):
        return money + goodwill + 0.7 * (personality.ambition - 0.5) - 0.45 * emotions.fear
    return money + goodwill + 0.48 * emotions.fear - 0.32 * emotions.anger
