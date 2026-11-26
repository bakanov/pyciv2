from dataclasses import replace

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.building_rules import BuildingEffect
from openciv3.cities import CityBuilding
from openciv3.hydrology import is_water
from openciv3.runtime import services
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D
from openciv3.trade_network import TradeNetwork
from openciv3.world import Overlay


@gdclass
class AdvisorDealSmoke(Node):
    _partner: int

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
        for city in game.cities:
            if city.owner == other.civilization:
                city.capital = False
        relation.deals.extend((
            RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=7),
            RecurringDeal(T.RESOURCE, K.RESOURCE_PER_TURN, D.OUTBOUND, resource='Iron'),
        ))

    def clear(self) -> None:
        game = services().pending_game
        assert game is not None
        for relation in game.diplomacy.relationships.values():
            relation.deals.clear()

    def prepare_resource_offer(self) -> int:
        game = services().pending_game
        assert game is not None
        seller = next(city for city in game.cities if city.owner == game.human_player and city.capital)
        buyer = next(city for city in game.cities if city.owner == self._partner)
        buyer.capital = True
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
