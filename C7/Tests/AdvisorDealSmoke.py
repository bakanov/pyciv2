from base64 import b64encode
from dataclasses import replace
from random import Random

from civ3_ai.civilization_ai import AITradePause
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.atlas import crop_region
from openciv3.building_rules import BuildingEffect
from openciv3.cities import CityBuilding
from openciv3.diplomacy_actions import accepts_contact, declare_war
from openciv3.hydrology import is_water
from openciv3.pcx import Pcx
from openciv3.pedia import PediaIcons
from openciv3.runtime import services
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D
from openciv3.trade_network import TradeNetwork
from openciv3.turn_controller import TurnController
from openciv3.world import Overlay


@gdclass
class AdvisorDealSmoke(Node):
    _partner: int
    _wartime_partner: int
    _wartime_gold: tuple[int, int]
    _trade_controller: TurnController

    def prepare(self) -> None:
        game = services().pending_game
        assert game is not None
        owner = game.human_player
        other = next(player for player in game.players if player.civilization in game.players[owner].contacts
                     and not player.barbarian and player.included and not player.defeated
                     and not game.diplomacy.at_war(owner, player.civilization))
        self._partner = other.civilization
        relation = game.diplomacy.relationships[owner, other.civilization]
        relation.right_of_passage = True
        relation.mutual_protection = True
        relation.deals.extend((
            RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=7),
            RecurringDeal(T.RESOURCE, K.RESOURCE_PER_TURN, D.OUTBOUND, resource='Iron'),
        ))

    def clear(self) -> None:
        game = services().pending_game
        assert game is not None
        for relation in game.diplomacy.relationships.values():
            relation.deals.clear()

    def original_portrait_pixels(self, civilization: int) -> str:
        runtime = services()
        game = runtime.pending_game
        assert game is not None and runtime.settings.civ3_root is not None
        player = game.players[civilization]
        race = game.scenario.civilizations[civilization].civilopedia_entry.upper()
        pedia = PediaIcons.load_layers(runtime.media.resolve_all('Text/PediaIcons.txt'))
        path = runtime.media.resolve(pedia.leader_portraits[race])
        assert path.is_relative_to(runtime.settings.civ3_root)
        _, _, rgba = Pcx.decode(path.read_bytes()).rgba(
            crop_region('leader', 0, player.era), shadows=False, transparent=frozenset((255,)))
        return b64encode(rgba).decode('ascii')

    def prepare_resource_offer(self) -> int:
        game = services().pending_game
        assert game is not None
        seller = next(city for city in game.cities if city.owner == game.human_player and city.capital)
        buyer = next(city for city in game.cities if city.owner == self._partner and city.capital)
        rules = game.scenario.rules
        airport = replace(rules.buildings[0], effects=BuildingEffect.ALLOWS_AIR_TRADE, rendered_obsolete_by=-1)
        resource = next(index for index, item in enumerate(rules.resources) if item.name == 'Iron')
        resources = tuple(replace(item, prerequisite=-1) if index == resource else item
                          for index, item in enumerate(rules.resources))
        game.scenario.rules = replace(rules, buildings=(*rules.buildings, airport), resources=resources)
        for city in (seller, buyer):
            city.buildings.append(CityBuilding(len(rules.buildings), city.owner))

        center = game.world.tile_at(seller.x, seller.y)
        assert center is not None
        neighbor = next(tile for tile in game.world.neighbors(center) if not is_water(tile)
                        and not any((city.x, city.y) == (tile.x, tile.y) for city in game.cities))
        deposits = {(center.x, center.y), (neighbor.x, neighbor.y)}
        game.ownership.update(dict.fromkeys(deposits, seller.id))
        game.world = replace(game.world, tiles=tuple(
            replace(tile, resource=resource, overlays=tile.overlays | Overlay.ROAD) if (tile.x, tile.y) in deposits
            else replace(tile, resource=-1) if tile.resource == resource else tile for tile in game.world.tiles))
        game.scenario.world = game.world
        return self._partner

    def check_resource_offer(self) -> bool:
        game = services().pending_game
        assert game is not None
        owner = game.human_player
        outgoing = game.diplomacy.relationships[owner, self._partner].deals
        incoming = game.diplomacy.relationships[self._partner, owner].deals
        return any(deal.resource == 'Iron' and deal.direction == D.OUTBOUND and deal.duration == 20
                   and deal.counterpart() in incoming
                   and TradeNetwork(game, owner=owner).delivery_status(owner, self._partner, deal) == 'Delivering'
                   for deal in outgoing)

    def prepare_wartime_contact(self) -> int:
        game = services().pending_game
        assert game is not None
        owner = game.human_player
        target = next(player.civilization for player in game.players if player.included and not player.defeated
                      and player.civilization in game.players[owner].contacts and player.civilization != self._partner
                      and not game.diplomacy.at_war(owner, player.civilization)
                      and not game.diplomacy.locked_peace(owner, player.civilization))
        declare_war(game, owner, target, rng=Random(4))
        assert not accepts_contact(game, target, owner)
        self._wartime_partner = target
        self._wartime_gold = game.players[owner].gold, game.players[target].gold
        return target

    def allow_peace_talks(self) -> None:
        game = services().pending_game
        assert game is not None
        game.diplomacy.relationships[self._wartime_partner, game.human_player].refuse_contact_until_turn = game.turn

    def check_peace_treaty(self) -> bool:
        game = services().pending_game
        assert game is not None
        owner, target = game.human_player, self._wartime_partner
        if game.diplomacy.at_war(owner, target) or (game.players[owner].gold, game.players[target].gold) != self._wartime_gold:
            return False
        return all(any(deal.kind is K.PEACE and deal.start == game.turn and deal.duration == game.scenario.rules.deal_duration
                       for deal in game.diplomacy.relationships[pair].deals)
                   for pair in ((owner, target), (target, owner)))

    def prepare_incoming_offer(self) -> str:
        runtime = services()
        game = runtime.pending_game
        assert game is not None
        self.clear()
        human, partner = game.players[game.human_player], game.players[self._partner]
        known = human.known_technologies | partner.known_technologies
        human.known_technologies = set(known)
        partner.known_technologies = set(known)
        human.gold = partner.gold = 100
        human.has_played_current_turn = True
        partner.turns_until_priority_reevaluation = 10
        for pair in tuple(game.diplomacy.relationships):
            if self._partner in pair and game.human_player not in pair:
                del game.diplomacy.relationships[pair]
        controller = TurnController(game, Random(1))
        pending = controller.ai.play_turn(game, self._partner, rng=controller.rng)
        assert isinstance(pending, AITradePause)
        assert pending.offer.gives.gold == 20 and pending.offer.receives.resources
        enemy = next(player.civilization for player in game.players
                     if player.included and not player.defeated and not player.barbarian
                     and player.civilization not in (game.human_player, self._partner)
                     and not game.diplomacy.at_war(self._partner, player.civilization)
                     and not game.diplomacy.locked_peace(self._partner, player.civilization))
        controller._pending_declaration = declare_war(game, self._partner, enemy, rng=controller.rng)
        runtime.pending_controller = self._trade_controller = controller
        trader, adversary = game.scenario.civilizations[self._partner], game.scenario.civilizations[enemy]
        return f'{trader.name} declared war on {adversary.name}.'

    def check_counteroffer(self, accepted: bool, resumed: bool) -> bool:
        controller = self._trade_controller
        human, partner = controller.game.players[controller.game.human_player], controller.game.players[self._partner]
        if accepted:
            return ((controller.ai.pending_trade is None) == resumed and partner.has_played_current_turn == resumed
                    and (human.gold, partner.gold) == (119, 81) and self.check_resource_offer())
        return (controller.ai.pending_trade is not None and not partner.has_played_current_turn
                and (human.gold, partner.gold) == (100, 100) and not self.check_resource_offer())
