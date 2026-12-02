"""Plan map animations from snapshots and the original unit clips."""
from dataclasses import dataclass, replace

from openciv3.game_state import GameState
from openciv3.hydrology import is_water
from openciv3.unit_animation import AnimationReplay, CombatReplay, UnitMoveReplay, facing, facing_toward
from openciv3.unit_media import UnitMedia
from openciv3.unit_render import original_unit_art
from openciv3.unit_rules import UnitAbility
from openciv3.units import Unit


@dataclass(frozen=True)
class AnimatedUnit:
    unit: Unit
    art: str
    action: str
    direction: str
    frames: int
    speed: int
    destination: tuple[int, int] | None = None

    @property
    def duration(self) -> float:
        if self.action in ('DEFAULT', 'FORTIFY'):
            return 0.0
        return self.frames * self.speed / 1_000

    def frame(self, elapsed: float) -> int:
        if self.duration <= 0:
            return self.frames - 1
        return min(self.frames - 1, int(max(0.0, elapsed) / self.duration * self.frames))


@dataclass(frozen=True)
class AnimationStage:
    units: tuple[AnimatedUnit, ...]
    duration: float
    effect: str | None = None


@dataclass(frozen=True)
class RunningUnit:
    replay: UnitMoveReplay
    sprite: AnimatedUnit
    started: float


def _animate_unit(unit: Unit, art: str, action: str, direction: str, media: UnitMedia,
                  destination: tuple[int, int] | None = None) -> AnimatedUnit:
    clip = media.animation(art, action)
    return AnimatedUnit(unit, art, action, direction, len(clip.animations[0]), max(1, clip.speed), destination)


def plan_animation(game: GameState, replay: AnimationReplay, media: UnitMedia) -> list[AnimationStage]:
    if isinstance(replay, CombatReplay):
        return plan_combat_playback(game, replay, media)
    if isinstance(replay, UnitMoveReplay):
        animation = plan_unit_move(game, replay, media)
    else:
        unit = replay.unit
        art = original_unit_art(game, unit, media.pedia)
        animation = _animate_unit(unit, art, replay.action, facing(unit, game.world), media)
    return [AnimationStage((animation,), animation.duration)]


def plan_unit_move(game: GameState, replay: UnitMoveReplay, media: UnitMedia) -> AnimatedUnit:
    unit = replay.unit
    art = original_unit_art(game, unit, media.pedia)
    source = replace(unit, x=replay.origin[0], y=replay.origin[1])
    return _animate_unit(source, art, 'RUN', facing(unit, game.world), media, replay.point)


def plan_combat_playback(game: GameState, replay: CombatReplay, media: UnitMedia) -> list[AnimationStage]:
    stages: list[AnimationStage] = []
    attacker, defender = replay.attacker, replay.defender
    origin = attacker.x, attacker.y
    arts: dict[int, str] = {}

    def fighter(unit: Unit, health: int, action: str, toward: tuple[int, int],
                destination: tuple[int, int] | None = None) -> AnimatedUnit | None:
        point = unit.x, unit.y
        if point not in replay.visible:
            return None
        if unit.id not in arts:
            arts[unit.id] = original_unit_art(game, unit, media.pedia)
        art = arts[unit.id]
        if action in ('FORTIFY', 'DEFAULT') or (replay.ranged and unit.id != attacker.id):
            direction = facing(unit, game.world)
        else:
            abilities = game.scenario.rules.units[unit.prototype].abilities
            rotate = not replay.ranged and action != 'RUN' and bool(abilities & UnitAbility.TURN_TO_ATTACK)
            direction = facing_toward(game.world, point, toward, rotate_before_attack=rotate)
        return _animate_unit(replace(unit, hit_points=health), art, action, direction, media, destination)

    def idle(unit: Unit, health: int) -> AnimatedUnit | None:
        return fighter(unit, health, 'FORTIFY' if unit.fortified else 'DEFAULT', (unit.x, unit.y))

    def ending(unit: Unit, health: int, opponent: tuple[int, int]) -> AnimatedUnit | None:
        if unit.id == replay.captured_ship:
            return idle(unit, 1)
        if health == 0:
            return fighter(unit, health, 'DEATH', opponent)
        promoted = replay.promoted_unit
        if promoted is not None and promoted.id == unit.id:
            return fighter(promoted, promoted.hit_points, 'VICTORY', opponent)
        return idle(unit, health)

    def add_stage(*figures: AnimatedUnit | None, primary: AnimatedUnit | None = None) -> None:
        rendered = tuple(figure for figure in figures if figure is not None)
        duration = primary.duration if primary is not None else max((figure.duration for figure in rendered), default=0.0)
        if duration:
            stages.append(AnimationStage(rendered, duration))

    attack_hp, defense_hp = attacker.hit_points, defender.hit_points if defender is not None else 0
    if replay.bombarder is not None:
        shell = fighter(replay.bombarder, replay.bombarder.hit_points, 'ATTACK1', origin)
        add_stage(idle(attacker, attack_hp), shell, primary=shell)
        attack_hp -= int(replay.defensive_hit)
    for next_attack_hp, next_defense_hp in replay.health_after_rounds:
        attack = fighter(attacker, attack_hp, 'ATTACK1', replay.target)
        defense = None
        if defender is not None:
            defense = idle(defender, defense_hp) if replay.ranged else fighter(defender, defense_hp, 'ATTACK1', origin)
        add_stage(attack, defense, primary=attack)
        attack_hp, defense_hp = next_attack_hp, next_defense_hp

    if replay.ranged and replay.target in replay.visible:
        tile = game.world.tile_at(*replay.target)
        water = tile is not None and is_water(tile)
        hits = ('hit', 'hit2', 'hit3', 'hit5')
        effects = [hits[(attacker.id + index) % len(hits)] for index in range(replay.impact_hits)]
        if not effects:
            effects = ['water miss' if water else 'miss']
        for index, name in enumerate(effects):
            clip, _ = media.trajectory(name)
            affected = None if defender is None else idle(defender, max(defense_hp, defender.hit_points - index - 1))
            launcher = idle(attacker, attack_hp) if attack_hp > 0 else None
            figures = tuple(figure for figure in (launcher, affected) if figure is not None)
            duration = len(clip.animations[0]) * max(1, clip.speed) / 1_000
            stages.append(AnimationStage(figures, duration, name))

    attack_end = None if replay.ranged and attack_hp == 0 else ending(attacker, attack_hp, replay.target)
    defense_end = None
    if defender is not None:
        if replay.retreat is not None:
            defense_end = fighter(defender, defense_hp, 'RUN', replay.retreat, replay.retreat)
        else:
            defense_end = ending(defender, defense_hp, origin)
    add_stage(attack_end, defense_end)
    return stages
