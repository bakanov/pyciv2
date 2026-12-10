"""Versioned, self-contained Python saves taken during a human turn."""
from dataclasses import MISSING, dataclass, fields, replace
import gzip
import json
import os
from pathlib import Path
from random import Random
import re
import tempfile
from typing import cast

from civ3_ai.civilization_ai import CivilizationAI, UnitPlan
from .building_rules import Building, BuildingEffect, decode_biq_building_effects, decode_biq_extra_naval_movement
from .cities import built_great_wonders, restore_biq_wealth
from .diplomacy import establish_alliance_contacts
from .game_state import GameState
from .global_rules import GlobalRules
from .rules import ExperienceLevel, ImprovementYields, Technology, Terrain, WorkerJob, Yield
from .binary import Record
from .scenario_model import (
    CAPTURE_THE_UNIT, CITY_ELIMINATION, REGICIDE_MODES, REVERSE_CAPTURE_THE_FLAG, VICTORY_POINT_SCORING,
    WONDER_VICTORY, ScenarioOptions, biq_game_flags,
)
from .save_codec import decode, encode
from .trade_offer_history import TradeOfferHistory
from civ3_ai.strategic_ai import StrategyUpdate
from .turn_controller import HumanTurn, TurnController
from .unit_rules import UnitAbility, UnitPrototype, decode_biq_orders

FORMAT = 'OpenCiv3 Python'
VERSION = 42
FIRST_EXPERIMENTAL_VERSION = 43
EXPERIMENTAL_VERSION = 44
MAX_SAVE_BYTES = 64 * 1024 * 1024
type RandomState = tuple[int, tuple[int, ...], float | None]


def suggested_filename(game: GameState) -> str:
    civilization = game.scenario.civilizations[game.human_player]
    leader = civilization.leader or 'Leader'
    people = civilization.noun or civilization.name or 'People'
    date = game.scenario.options.calendar.display(game.turn)
    name = f'{leader} of the {people}-Turn {game.turn:03d}-{date}.c7py'
    return '_'.join(part for part in re.split(r'[\x00/]+', name) if part)


@dataclass(frozen=True)
class Snapshot:
    game: GameState
    random_state: RandomState
    plans: dict[int, UnitPlan]
    strategy_updates: dict[int, StrategyUpdate]
    human_turn: HumanTurn
    ai_aggressiveness: str | None = None


def dumps(controller: TurnController) -> bytes:
    turn = controller.human_turn
    game = controller.game
    if (turn is None or turn.turn != game.turn or turn.owner != game.human_player
            or game.players[turn.owner].has_played_current_turn or controller.ai.pending_trade is not None
            or turn.defeated != game.players[turn.owner].defeated):
        raise ValueError('Save requires an active human turn without a pending trade')
    if type(controller.rng) is not Random:
        raise ValueError('Custom random generators cannot be restored from a save')
    if game.scenario.world != game.world:
        raise ValueError('Game contains inconsistent world maps')
    game.validate()
    version = EXPERIMENTAL_VERSION if game.diplomacy.experimental else VERSION
    ai_aggressiveness = None
    policy_audit = None
    if version == EXPERIMENTAL_VERSION:
        from civ3_ai.league_ai import LeagueCivilizationAI
        if isinstance(controller.ai, LeagueCivilizationAI):
            ai_aggressiveness = controller.ai.aggressiveness.value
            if controller.ai.policy_audit is not None:
                policy_audit = encode(controller.ai.policy_audit.state)
    snapshot = Snapshot(game, cast(RandomState, controller.rng.getstate()),
                        controller.ai.plans, controller.ai.strategy_updates, turn, ai_aggressiveness)
    payload = encode(snapshot)
    saved_snapshot = _saved_members(payload, 'Snapshot')
    saved_game = _saved_members(saved_snapshot['game'], 'GameState')
    if game.harbor_trade is None:
        saved_game.pop('harbor_trade')
    elif (not game.harbor_trade.accounts and game.harbor_trade.accounts_since is None
          and not any((game.harbor_trade.receipts, game.harbor_trade.margins, game.harbor_trade.leases,
                       game.harbor_trade.entries))):
        # Keep pristine scenario openings byte-compatible with the original trade saves.
        book = _saved_members(saved_game['harbor_trade'], 'HarborTrade')
        book.pop('accounts')
        book.pop('accounts_since')
        if not game.harbor_trade.wallets and not game.harbor_trade.vendor_leases and not game.harbor_trade.orders:
            book.pop('wallets')
            book.pop('vendor_leases')
    if game.harbor_trade is not None:
        ledger_fields = _saved_members(saved_game['harbor_trade'], 'HarborTrade')
        for key, default in _NEW_MARKET_FIELDS:
            if ledger_fields.get(key) == default:
                ledger_fields.pop(key)
        if not (game.harbor_trade.listings or game.harbor_trade.hosting_contracts or game.harbor_trade.market_events
                or game.harbor_trade.hosting_income or game.harbor_trade.next_listing_id != 1
                or game.harbor_trade.next_event_id != 1 or game.harbor_trade.last_listing_round != -1):
            for key in ('listings', 'hosting_contracts', 'market_events', 'hosting_income', 'next_listing_id',
                        'next_event_id', 'notice_read_id', 'last_listing_round'):
                ledger_fields.pop(key)
    if game.harbor_trade is not None and game.harbor_trade.orders:
        _saved_members(saved_game['harbor_trade'], 'HarborTrade')['order_funding'] = 'personal-sale'
    if version == VERSION and game.harbor_trade is None:
        saved_snapshot.pop('ai_aggressiveness')
        diplomacy = _saved_members(saved_game['diplomacy'], 'Diplomacy')
        for field in ('experimental', 'reputation', 'loans', 'war_memories'):
            diplomacy.pop(field)
    envelope: dict[str, object] = {'format': FORMAT, 'version': version, 'snapshot': payload}
    history = controller.offer_history
    if history.declined or history.notes:
        envelope['trade_offer_history'] = encode(history)
    if policy_audit is not None:
        envelope['policy_audit'] = policy_audit
    raw = json.dumps(envelope,
                     ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_SAVE_BYTES:
        raise ValueError('Save exceeds the supported size')
    return raw


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON member in save')
        result[key] = value
    return result


def loads(raw: bytes, *, allow_experimental: bool = False) -> TurnController:
    if len(raw) > MAX_SAVE_BYTES:
        raise ValueError('Save exceeds the supported size')
    try:
        envelope: object = json.loads(raw, object_pairs_hook=_unique_object)
        names = {'format', 'version', 'snapshot'}
        if (not isinstance(envelope, dict) or not names <= set(envelope)
                or set(envelope) - names - {'policy_audit', 'trade_offer_history'}):
            raise ValueError('Not a Python save file')
        if (envelope['format'] != FORMAT or type(envelope['version']) is not int
                or not 1 <= envelope['version'] <= EXPERIMENTAL_VERSION):
            raise ValueError('Unsupported save format or version')
        experimental = envelope['version'] >= FIRST_EXPERIMENTAL_VERSION
        if 'policy_audit' in envelope and envelope['version'] < EXPERIMENTAL_VERSION:
            raise ValueError('Unsupported policy audit in save')
        if experimental and not allow_experimental:
            raise ValueError('Open this save in Experimental AI mode')
        if envelope['version'] == 1:
            _upgrade_v1(envelope['snapshot'])
        if envelope['version'] in (1, 2):
            _upgrade_v2(envelope['snapshot'])
        if envelope['version'] < 41:
            _upgrade_rules(envelope['snapshot'], envelope['version'])
        if envelope['version'] < 5:
            _upgrade_calendar(envelope['snapshot'])
        if envelope['version'] < 13:
            saved_game = _saved_members(_saved_members(envelope['snapshot'], 'Snapshot')['game'], 'GameState')
            saved_game.setdefault('player_order', [])
        if envelope['version'] < 18:
            _upgrade_tiles(envelope['snapshot'])
        if envelope['version'] < 19:
            saved_game = _saved_members(_saved_members(envelope['snapshot'], 'Snapshot')['game'], 'GameState')
            visibility = saved_game['visibility']
            if not isinstance(visibility, list):
                raise ValueError('Invalid saved visibility')
            for pair in visibility:
                if not isinstance(pair, list) or len(pair) != 2:
                    raise ValueError('Invalid saved visibility entry')
                _saved_members(pair[1], 'TileKnowledge').setdefault('known_terrain', [])
        if envelope['version'] < 40:
            saved_game = _saved_members(_saved_members(envelope['snapshot'], 'Snapshot')['game'], 'GameState')
            units = saved_game['units']
            if not isinstance(units, list):
                raise ValueError('Invalid saved units')
            for unit in units:
                fields = _saved_members(unit, 'Unit')
                if envelope['version'] < 30:
                    fields.setdefault('facing_override', None)
                if (mission := fields.get('settler_mission')) is not None:
                    _saved_members(mission, 'SettlerMission').setdefault('remaining_steps', [])
        if envelope['version'] < 37:
            saved_game = _saved_members(_saved_members(envelope['snapshot'], 'Snapshot')['game'], 'GameState')
            players = saved_game['players']
            if not isinstance(players, list):
                raise ValueError('Invalid saved players')
            for player in players:
                fields = _saved_members(player, 'Player')
                if envelope['version'] < 35:
                    fields.setdefault('cities_lost', 0)
                if envelope['version'] < 36:
                    fields.setdefault('victory_points', 0)
                fields.setdefault('golden_age_turns', None)
        if envelope['version'] < 39:
            _upgrade_river_crossings(envelope['snapshot'])
        if envelope['version'] < 42:
            _upgrade_building_unit_progress(envelope['snapshot'])
        saved_snapshot = _saved_members(envelope['snapshot'], 'Snapshot')
        saved_snapshot.setdefault('ai_aggressiveness', None)
        saved_game = _saved_members(saved_snapshot['game'], 'GameState')
        saved_game.setdefault('city_foundings', [])
        saved_cities = saved_game['cities']
        if not isinstance(saved_cities, list):
            raise ValueError('Invalid saved cities')
        for saved_city in saved_cities:
            _saved_members(saved_city, 'City').setdefault('is_village', False)
        legacy_food_orders = False
        legacy_fee_orders = False
        legacy_designations = False
        if (saved_book := saved_game.setdefault('harbor_trade', None)) is not None:
            book = _saved_members(saved_book, 'HarborTrade')
            legacy_designations = 'designations' not in book
            legacy_cash = 'wallets' not in book
            if 'order_funding' in book:
                if book.pop('order_funding') != 'personal-sale' or legacy_cash or not book.get('orders'):
                    raise ValueError('Invalid saved food order funding')
            else:
                legacy_fee_orders = not legacy_cash and bool(book.get('orders'))
            book.setdefault('wallets', [])
            book.setdefault('vendor_leases', [])
            for key, default in (('listings', []), ('hosting_contracts', []), ('market_events', []),
                                 ('hosting_income', []), ('next_listing_id', 1), ('next_event_id', 1),
                                 ('notice_read_id', 0), ('last_listing_round', -1)):
                book.setdefault(key, default)
            for ledger_key, kind, field_name in (('wallets', 'TraderWallet', 'hosting_paid'),
                                                 ('wallets', 'TraderWallet', 'loan_gold'),
                                                 ('wallets', 'TraderWallet', 'refund_quarters'),
                                                 ('wallets', 'TraderWallet', 'treasury_gold'),
                                                 ('accounts', 'MarketAccount', 'hosting_fees')):
                records = book.get(ledger_key, [])
                if not isinstance(records, list):
                    raise ValueError('Invalid saved market account')
                for pair in records:
                    if not isinstance(pair, list) or len(pair) != 2:
                        raise ValueError('Invalid saved market account entry')
                    _saved_members(pair[1], kind).setdefault(field_name, 0)
            _upgrade_market_terms(book)
            # Old food orders drew from the national treasury and carried no local hold.
            # No valid purchase authorization can be reconstructed for them.
            if legacy_cash and (old_orders := book.get('orders')):
                if not isinstance(old_orders, list):
                    raise ValueError('Invalid saved food orders')
                for old_order in old_orders:
                    _saved_members(old_order, 'FoodOrder').setdefault('wholesale_limit', 0)
                legacy_food_orders = True
            if 'accounts' not in book and 'accounts_since' not in book:
                # The previous format stored national revenue and a bounded journal.
                # Neither can reconstruct individual market volumes or waived fees.
                history = any(book.get(k) for k in ('receipts', 'margins', 'leases', 'entries'))
                book['accounts'] = []
                book['accounts_since'] = saved_game['turn'] if history else None
        saved_diplomacy = _saved_members(saved_game['diplomacy'], 'Diplomacy')
        saved_diplomacy.setdefault('experimental', experimental)
        saved_diplomacy.setdefault('reputation', [])
        saved_diplomacy.setdefault('loans', [])
        _set_saved_defaults(saved_diplomacy, 'loans', 'Loan', (('market', None),))
        saved_diplomacy.setdefault('war_memories', [])
        snapshot = decode(envelope['snapshot'], Snapshot)
        assert isinstance(snapshot, Snapshot)
        game = snapshot.game
        if legacy_food_orders and game.harbor_trade is not None:
            sponsors = {o.sponsor for o in game.harbor_trade.orders}
            if any(not 0 < owner < len(game.players) for owner in sponsors):
                raise ValueError('Invalid saved food order sponsor')
            game.harbor_trade.record(game.turn, sponsors, 'Earlier food orders had no market funds reserved. '
                                     'Sell goods at a market and place a new order there.')
            game.harbor_trade.orders.clear()
        elif legacy_fee_orders and game.harbor_trade is not None:
            ledger = game.harbor_trade
            # Earlier wallets could reserve earned fees without a personal sale.
            # Validate the original order and balance before migrating that one case.
            ledger.validate(len(game.players), len(game.scenario.rules.resources), allow_legacy_fee_holds=True)
            released = [o for o in ledger.orders
                        if not ledger.opened(o.cargo.buyer, o.cargo.market) or
                        (o.cargo.brokered and not ledger.opened(o.cargo.market_owner, o.cargo.market))]
            if released:
                released_set = set(released)
                ledger.orders = [o for o in ledger.orders if o not in released_set]
                for order in released:
                    parties = {order.sponsor, order.cargo.buyer}
                    if order.cargo.brokered:
                        parties.add(order.cargo.market_owner)
                    ledger.record(game.turn, parties, 'Earlier food order released. '
                                  'The buyer and any broker must first sell goods at the selected market.')
        if (game.diplomacy.experimental != experimental
                or (not experimental and (game.diplomacy.war_memories or snapshot.ai_aggressiveness is not None
                                          or (game.harbor_trade is None
                                              and (game.diplomacy.reputation or game.diplomacy.loans))))):
            raise ValueError('Save has inconsistent experimental rules')
        for (owner, rival), memory in game.diplomacy.war_memories.items():
            reverse = game.diplomacy.war_memories.get((rival, owner))
            if (owner == rival or not 0 < owner < len(game.players) or not 0 < rival < len(game.players)
                    or reverse is None or memory.started != reverse.started or memory.ended != reverse.ended
                    or max(memory.started, memory.ended if memory.ended is not None else 0) > game.turn):
                raise ValueError('Save contains invalid bilateral war history')
        if envelope['version'] < 41:
            _restore_biq_rule_fields(game, restore_masks=envelope['version'] < 38)
        if envelope['version'] < 19:
            for knowledge in game.visibility.values():
                for point in knowledge.known:
                    tile = game.world.tile_at(*point)
                    if tile is not None:
                        knowledge.known_terrain.setdefault(point, tile.overlay_terrain)
        turn = snapshot.human_turn
        if (turn.owner != game.human_player or turn.turn != game.turn
                or game.players[turn.owner].has_played_current_turn
                or not game.players[turn.owner].included
                or turn.defeated != game.players[turn.owner].defeated):
            raise ValueError('Save has an invalid human turn')
        # The game and scenario must share the current map after reconstruction.
        if game.scenario.world != game.world:
            raise ValueError('Save contains inconsistent world maps')
        biq_tiles = game.scenario.scenario.sections.get('TILE', ())
        if (envelope['version'] < 39 and game.scenario.source.suffix.casefold() == '.biq'
                and len(biq_tiles) == len(game.world.tiles)):
            game.world = replace(game.world, biq_river_crossings=True)
        if envelope['version'] < 36 and len(biq_tiles) == len(game.world.tiles):
            _restore_biq_victory_flags(game, envelope['version'])
        if (envelope['version'] < 25 and game.scenario.source.suffix.casefold() == '.biq'
                and len(biq_tiles) == len(game.world.tiles)):
            # Older Python saves reversed the BIQ placement fields. SAV tiles
            # use their own layout, and generated maps do not have BIQ tile records.
            game.world = replace(game.world, tiles=tuple(
                replace(tile, city=tile.colony, colony=tile.city)
                if (tile.city != tile.colony and len(row) >= 24
                    and tile.city == int.from_bytes(row[22:24], 'little', signed=True)
                    and tile.colony == int.from_bytes(row[20:22], 'little', signed=True))
                else tile for tile, row in zip(game.world.tiles, biq_tiles, strict=True)))
        game.scenario.world = game.world
        game.validate()
        game.diplomacy, game.players = establish_alliance_contacts(game.diplomacy, game.players)
        restore_biq_wealth(game.cities, game.scenario.rules)
        if game.harbor_trade is not None:
            from .harbor_trade import HarborMarket
            from .trade_infrastructure import install_trade_infrastructure
            install_trade_infrastructure(game)
            if legacy_designations:
                HarborMarket(game).restore_designations()
            HarborMarket(game).refresh_leases()
        rng = Random()
        rng.setstate(snapshot.random_state)
        controller = TurnController(game, rng, CivilizationAI(snapshot.plans, snapshot.strategy_updates))
        controller._human_turn = turn
        if 'trade_offer_history' in envelope:
            offer_history = decode(envelope['trade_offer_history'], TradeOfferHistory)
            assert isinstance(offer_history, TradeOfferHistory)
            offer_history.validate(game)
            controller.offer_history = offer_history
        if experimental:
            from civ3_ai.experimental_ai import enable_experimental_ai
            from civ3_ai.league_ai import LeagueCivilizationAI
            from civ3_ai.policy_audit import PolicyAuditState
            from civ3_ai.war_diplomacy import Aggressiveness
            level = (Aggressiveness.BALANCED if snapshot.ai_aggressiveness is None
                     else Aggressiveness(snapshot.ai_aggressiveness))
            enable_experimental_ai(controller, aggressiveness=level)
            if 'policy_audit' in envelope:
                audit = decode(envelope['policy_audit'], PolicyAuditState)
                ai = controller.ai
                if (not isinstance(audit, PolicyAuditState) or audit.last_turn > game.turn
                        or any(owner >= len(game.players) for owner in audit.interventions)
                        or not isinstance(ai, LeagueCivilizationAI) or ai.policy_audit is None):
                    raise ValueError('Invalid policy audit in save')
                ai.policy_audit.state = audit
                ai.policy_audit.enforce_capacity(game)
                ai.bind_harbor_policies(game)
        return controller
    except (TypeError, KeyError, IndexError, AttributeError, RecursionError, UnicodeError, OverflowError) as error:
        raise ValueError('Malformed Python save') from error


def _restore_biq_rule_fields(game: GameState, *, restore_masks: bool) -> None:
    """Recover fields from embedded BIQ records without renumbering the saved rules."""
    scenario = game.scenario
    if not any(section in source.sections for source in (scenario.scenario, scenario.defaults)
               for section in ('PRTO', 'BLDG')):
        return
    rules = scenario.rules
    units = list(rules.units)
    buildings = list(rules.buildings)
    if restore_masks:
        unit_source = scenario.scenario if 'PRTO' in scenario.scenario.sections else scenario.defaults
        for index, (raw, unit) in enumerate(zip(unit_source.sections.get('PRTO', ()), rules.units)):
            record = Record(raw, 'PRTO', unit_source.encoding)
            if (record.text(40, 32) == unit.civilopedia_entry
                    and int(unit.orders) == int.from_bytes(record.bytes(168, 20), 'little')):
                units[index] = replace(unit, orders=decode_biq_orders(record))

    building_source = scenario.scenario if 'BLDG' in scenario.scenario.sections else scenario.defaults
    old_towns_only = 1 << 128
    for index, (raw, building) in enumerate(zip(building_source.sections.get('BLDG', ()), rules.buildings)):
        record = Record(raw, 'BLDG', building_source.encoding)
        if record.text(100, 32) != building.civilopedia_entry:
            continue
        saved = int(building.effects)
        effects = building.effects
        if restore_masks and saved & ~old_towns_only == int.from_bytes(record.bytes(236, 16), 'little'):
            effects = decode_biq_building_effects(record)
            if saved & old_towns_only:
                effects = BuildingEffect(int(effects) | int(BuildingEffect.TOWNS_ONLY))
        extra_movement = building.extra_naval_movement or decode_biq_extra_naval_movement(record)
        if effects != building.effects or extra_movement != building.extra_naval_movement:
            buildings[index] = replace(building, effects=effects, extra_naval_movement=extra_movement)
    scenario.rules = replace(rules, units=tuple(units), buildings=tuple(buildings))
    if restore_masks:
        game.great_wonders_built.update(built_great_wonders(game.cities, scenario))


def _restore_biq_victory_flags(game: GameState, version: int) -> None:
    scenario = game.scenario
    if scenario.source.suffix.casefold() != '.biq':
        return
    records = scenario.scenario.sections.get('GAME', ())
    if not records:
        return

    # Old authored-map snapshots only saved the first byte of BIQ game flags.
    raw = biq_game_flags(Record(records[0], 'GAME', scenario.scenario.encoding))
    recoverable = CAPTURE_THE_UNIT | REVERSE_CAPTURE_THE_FLAG | WONDER_VICTORY
    if version < 35:
        recoverable |= CITY_ELIMINATION | VICTORY_POINT_SCORING
        if raw & REGICIDE_MODES:
            king_owners = {unit.owner for unit in game.units
                           if game.scenario.rules.units[unit.prototype].abilities & UnitAbility.KING}
            if all(player.civilization in king_owners for player in game.players
                   if player.included and not player.barbarian and not player.defeated):
                recoverable |= REGICIDE_MODES
    flags = scenario.options.victory_flags | raw & recoverable
    scenario.options = replace(scenario.options, victory_flags=flags)


def _upgrade_v1(snapshot: object) -> None:
    """Add empty deals only at the known relationship location in v1 saves.

    Leave all other fields intact for the strict typed decoder to validate.
    Never accept a v2 deal payload disguised as an older save.
    """
    def fields(value: object, tag: str) -> dict[str, object]:
        if not isinstance(value, dict) or set(value) != {'type', 'fields'} or value['type'] != tag:
            raise ValueError('Invalid version-one save structure')
        result = value['fields']
        if not isinstance(result, dict):
            raise ValueError('Invalid version-one save fields')
        return cast(dict[str, object], result)

    game = fields(fields(snapshot, 'Snapshot')['game'], 'GameState')
    diplomacy = fields(game['diplomacy'], 'Diplomacy')
    relationships = diplomacy['relationships']
    if not isinstance(relationships, list):
        raise ValueError('Invalid version-one relationships')
    original = {'at_war', 'mutual_protection', 'war_declaration_count',
                'war_declaration_with_passage_count', 'was_sneak_attacked',
                'refuse_contact_until_turn', 'right_of_passage'}
    for pair in relationships:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError('Invalid version-one relationship entry')
        relationship = fields(pair[1], 'Relationship')
        if set(relationship) != original:
            raise ValueError('Invalid version-one relationship fields')
        relationship['deals'] = []


def save(controller: TurnController, path: Path, *, overwrite: bool = True) -> None:
    """Publish the destination only after a complete compressed save is flushed."""
    raw = dumps(controller)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            with gzip.GzipFile(fileobj=stream, mode='wb', mtime=0) as compressed:
                compressed.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def load(path: Path, *, allow_experimental: bool = False) -> TurnController:
    with gzip.open(path, 'rb') as stream:
        raw = stream.read(MAX_SAVE_BYTES + 1)
    return loads(raw, allow_experimental=allow_experimental)


def _upgrade_v2(snapshot: object) -> None:
    """Add transition deadlines to the player records of pre-v3 saves."""
    def fields(value: object, tag: str) -> dict[str, object]:
        if not isinstance(value, dict) or set(value) != {'type', 'fields'} or value['type'] != tag:
            raise ValueError('Invalid pre-v3 save structure')
        result = value['fields']
        if not isinstance(result, dict):
            raise ValueError('Invalid pre-v3 fields')
        return cast(dict[str, object], result)
    game = fields(fields(snapshot, 'Snapshot')['game'], 'GameState')
    players = game['players']
    if not isinstance(players, list):
        raise ValueError('Invalid pre-v3 players')
    for value in players:
        player = fields(value, 'Player')
        if 'anarchy_until' in player:
            raise ValueError('Unexpected transition deadline in old save')
        player['anarchy_until'] = 0


def _saved_members(value: object, tag: str) -> dict[str, object]:
    if not isinstance(value, dict) or set(value) != {'type', 'fields'} or value['type'] != tag:
        raise ValueError(f'Invalid saved {tag} record')
    result = value['fields']
    if not isinstance(result, dict):
        raise ValueError(f'Invalid saved {tag} fields')
    return cast(dict[str, object], result)


_NEW_MARKET_FIELDS: tuple[tuple[str, object], ...] = (
    ('commission_turns', []), ('treasury_commissions', []), ('warehouse', []),
    ('next_warehouse_id', 1), ('food_agreements', []), ('purchase_advice', []), ('designations', []),
)


def _set_saved_defaults(parent: dict[str, object], key: str, tag: str,
                        defaults: tuple[tuple[str, object], ...]) -> list[dict[str, object]]:
    entries = parent.get(key, [])
    if not isinstance(entries, list):
        raise ValueError(f'Invalid saved {tag} list')
    records = [_saved_members(item, tag) for item in entries]
    for fields in records:
        for field, default in defaults:
            fields.setdefault(field, default)
    return records


def _upgrade_market_terms(book: dict[str, object]) -> None:
    for field, default in _NEW_MARKET_FIELDS:
        book.setdefault(field, default)
    _set_saved_defaults(book, 'listings', 'StandingListing',
                        (('seek_hub', False), ('stock_authorized', False), ('funded_bid', True)))
    _set_saved_defaults(book, 'vendor_leases', 'VendorLease', (('commission', None),))
    cargo_records: tuple[tuple[str, str, tuple[tuple[str, object], ...]], ...] = (
        ('leases', 'ResourceLease', (('commission', None),)),
        ('orders', 'FoodOrder', ()),
        ('hosting_contracts', 'HostingContract', ()),
        ('food_agreements', 'FoodAgreement', ()),
        ('warehouse', 'WarehouseLot', ()),
    )
    for key, tag, defaults in cargo_records:
        for fields in _set_saved_defaults(book, key, tag, defaults):
            cargo = _saved_members(fields['cargo'], 'Cargo')
            cargo.setdefault('introduced', False)
            cargo.setdefault('warehouse', None)


def _upgrade_building_unit_progress(snapshot: object) -> None:
    game = _saved_members(_saved_members(snapshot, 'Snapshot')['game'], 'GameState')
    cities = game['cities']
    if not isinstance(cities, list):
        raise ValueError('Invalid saved cities')
    for city in cities:
        buildings = _saved_members(city, 'City')['buildings']
        if not isinstance(buildings, list):
            raise ValueError('Invalid saved city buildings')
        for item in buildings:
            _saved_members(item, 'CityBuilding').setdefault('unit_production_progress', 0)


def _upgrade_calendar(snapshot: object) -> None:
    game = _saved_members(_saved_members(snapshot, 'Snapshot')['game'], 'GameState')
    scenario = _saved_members(game['scenario'], 'ScenarioDefinition')
    options = _saved_members(scenario['options'], 'ScenarioOptions')
    added = {'start_day', 'start_hour', 'negative_label', 'positive_label'}
    for item in fields(ScenarioOptions):
        if item.name in added:
            options.setdefault(item.name, encode(item.default))


def _upgrade_tiles(snapshot: object) -> None:
    game = _saved_members(_saved_members(snapshot, 'Snapshot')['game'], 'GameState')
    scenario = _saved_members(game['scenario'], 'ScenarioDefinition')
    for source in (game, scenario):
        world = _saved_members(source['world'], 'WorldMap')
        tiles = world['tiles']
        if not isinstance(tiles, list):
            raise ValueError('Invalid saved map tiles')
        for tile in tiles:
            values = _saved_members(tile, 'Tile')
            values.setdefault('freshwater', None)
            values.setdefault('installation_owner', None)


def _upgrade_river_crossings(snapshot: object) -> None:
    game = _saved_members(_saved_members(snapshot, 'Snapshot')['game'], 'GameState')
    scenario = _saved_members(game['scenario'], 'ScenarioDefinition')
    for source in (game, scenario, _saved_members(scenario['scenario'], 'Scenario'),
                   _saved_members(scenario['defaults'], 'Scenario')):
        if source['world'] is not None:
            _saved_members(source['world'], 'WorldMap').setdefault('biq_river_crossings', False)


def _upgrade_rules(snapshot: object, version: int) -> None:
    """Restore rules fields added since the original save schema."""
    game = _saved_members(_saved_members(snapshot, 'Snapshot')['game'], 'GameState')
    scenario = _saved_members(game['scenario'], 'ScenarioDefinition')
    catalog = _saved_members(scenario['rules'], 'RuleCatalog')
    rule_field_versions = {
        GlobalRules: {'improvement_draw_order': 34},
        Building: {'provides_walls': 26, 'population_cost': 27, 'extra_naval_movement': 41},
        UnitPrototype: {'unproducible': 28},
        Terrain: {'impassable_to': 31, 'allowed_base_terrains': 32, 'sight_height': 33},
    }
    for group, model in (('global_rules', GlobalRules), ('terrains', Terrain),
                         ('buildings', Building), ('technologies', Technology),
                         ('experience_levels', ExperienceLevel), ('units', UnitPrototype), ('worker_jobs', WorkerJob)):
        defaults = {item.name: encode(item.default) for item in fields(model)
                    if item.default is not MISSING and (version < 24 or
                        version < rule_field_versions.get(model, {}).get(item.name, 24))}
        if version >= 24 and not defaults:
            continue
        rows = catalog[group]
        if not isinstance(rows, list):
            raise ValueError(f'Invalid saved rule group: {group}')
        for row in rows:
            values = _saved_members(row, model.__name__)
            if version < 24 and model is Terrain and 'railroad_bonus' in values:
                if 'improvement_yields' in values:
                    raise ValueError('Save contains conflicting terrain improvement rules')
                railroad = values.pop('railroad_bonus')
                if railroad is not None:
                    irrigation, mine, road = (values[name] for name in ('irrigation_bonus', 'mining_bonus', 'road_bonus'))
                    if not all(type(bonus) is int for bonus in (irrigation, mine, road, railroad)):
                        raise ValueError('Invalid saved terrain improvement bonus')
                    values['improvement_yields'] = encode(ImprovementYields(
                        Yield(max(0, cast(int, irrigation)), 0, 0),
                        Yield(0, max(0, cast(int, mine)), 0),
                        Yield(0, 0, max(0, cast(int, road))),
                        Yield(0, 0, cast(int, railroad)),
                    ))
            for key, default in defaults.items():
                values.setdefault(key, default)
