"""Install merchant rules while keeping saved catalog IDs."""

from dataclasses import replace

from .building_rules import TRADE_HARBOR_ENTRY, is_regular_harbor, is_trade_harbor
from .game_state import GameState
from .merchant_units import install_merchant_units
from .rules import RuleCatalog
from .unit_animation import worker_animation
from .worker_rules import improvement_for
from .world import Overlay


def _advance(rules: RuleCatalog, name: str) -> int | None:
    identifier = f'tech_{name.casefold()}'
    return next((i for i, tech in enumerate(rules.technologies)
                 if tech.civilopedia_entry.casefold() == identifier or tech.name.casefold() == name.casefold()), None)


def install_trade_infrastructure(game: GameState) -> None:
    rules = game.scenario.rules
    construction, monarchy = _advance(rules, 'Construction'), _advance(rules, 'Monarchy')
    if construction is not None and not any(improvement_for(job) == Overlay.COBBLESTONE_ROAD
                                            for job in rules.worker_jobs):
        basic = [(i, job) for i, job in enumerate(rules.worker_jobs) if improvement_for(job) == Overlay.ROAD]
        if basic:
            road = basic[0][1]
            paving_id = len(rules.worker_jobs)
            paving = replace(road, name='Cobblestone Road', civilopedia_entry='TFRM_Cobblestone_Road',
                             order='BuildCobblestoneRoad', prerequisite=construction,
                             improvement=Overlay.COBBLESTONE_ROAD, required_resources=(),
                             turns_to_complete=max(road.turns_to_complete + 1, (road.turns_to_complete * 3 + 1) // 2),
                             animation=worker_animation(road))
            road_ids = {index for index, _ in basic}
            units = tuple(replace(unit, worker_jobs=unit.worker_jobs | {paving_id})
                          if unit.worker_jobs is not None and road_ids.intersection(unit.worker_jobs) else unit
                          for unit in rules.units)
            rules = replace(rules, worker_jobs=(*rules.worker_jobs, paving), units=units)
    if monarchy is not None and not any(map(is_trade_harbor, rules.buildings)):
        base = next((building for building in rules.buildings if is_regular_harbor(building)), None)
        if base is not None:
            trade_harbor = replace(
                base, name='Trade Harbor', civilopedia_entry=TRADE_HARBOR_ENTRY,
                description='A Harbor with facilities for cheaper sea freight and visiting-merchant imports.',
                required_advance=monarchy, cost=max(base.cost + 1, (3 * base.cost + 1) // 2),
            )
            rules = replace(rules, buildings=(*rules.buildings, trade_harbor))
    game.scenario.rules = rules
    install_merchant_units(game.scenario)
