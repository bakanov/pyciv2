from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.classes.core import Vector2
from openciv3.runtime import services
from openciv3.unit_rules import UnitOrder


@gdclass
class TransportSmoke(Node):
    _unit_id: int

    def selected_id(self) -> int:
        return self._unit_id

    def prepare_transport(self) -> Vector2:
        from openciv3.city_production import create_city_unit
        from openciv3.unit_rules import UnitDomain
        game = services().pending_game
        assert game is not None
        city = next(c for c in game.cities if c.owner == game.human_player)
        rules = game.scenario.rules
        passenger_type = next(i for i, p in enumerate(rules.units)
                              if p.domain == UnitDomain.LAND and p.orders & UnitOrder.LOAD)
        carrier_type = next(i for i, p in enumerate(rules.units)
                            if p.capacity > 0 and p.orders & UnitOrder.UNLOAD)
        for unit in game.units:
            if unit.owner == game.human_player:
                unit.movement_remaining = 0
        passenger = create_city_unit(game, city, passenger_type)
        carrier = create_city_unit(game, city, carrier_type)
        second_carrier = create_city_unit(game, city, carrier_type)
        second_carrier.movement_remaining = 0
        passenger.movement_remaining = 1
        carrier.movement_remaining = 0
        self._unit_id = passenger.id
        return Vector2.new3(city.x, city.y)
