from dataclasses import replace
import unittest

from openciv3.cities import Resident
from openciv3.citizen_allocation import allocate_citizens
from openciv3.players import initialize_players
from openciv3.rules import CitizenType
import test_borders
import test_cities
import test_yields


class CitizenAllocationTests(unittest.TestCase):
    def fixture(self):
        definition = test_cities.CityInitializationTests().definition()
        _, _, _, rules = test_yields.YieldTests().fixture()
        specialist = CitizenType(False, "Entertainer", "CTZN_Entertainer", "Entertainers", -1, 1, 0, 0, 0, 0)
        definition.rules = replace(rules, citizens=(definition.rules.citizens[0], specialist), buildings=())
        definition.world = test_borders.world_map()
        city = test_borders.city(0, 10, 10)
        city.owner = 2
        city.residents = [Resident(0, 2, 0) for _ in range(3)]
        players = initialize_players(definition)
        ownership = {(10, 10): 0, (11, 9): 0, (9, 9): 0, (12, 10): 0}
        return definition, [city], players, ownership

    def test_allocation_is_unique_owned_and_excludes_city_centers(self) -> None:
        definition, cities, players, ownership = self.fixture()
        allocate_citizens(definition, cities, players, ownership)
        assigned = [resident.tile_worked for resident in cities[0].residents]
        self.assertEqual(set(assigned), {(11, 9), (9, 9), (12, 10)})
        allocate_citizens(definition, cities, players, ownership)
        self.assertEqual([resident.tile_worked for resident in cities[0].residents], assigned)

    def test_no_tile_falls_back_to_first_unlocked_specialist(self) -> None:
        definition, cities, players, ownership = self.fixture()
        allocate_citizens(definition, cities, players, {(10, 10): 0, (11, 9): 0})
        self.assertEqual([resident.citizen_type for resident in cities[0].residents], [0, 1, 1])
        self.assertEqual([resident.tile_worked for resident in cities[0].residents], [(11, 9), None, None])

    def test_shared_tile_cannot_be_worked_by_two_cities(self) -> None:
        definition, cities, players, ownership = self.fixture()
        other = replace(cities[0], id=1, x=12, residents=[Resident(0, 2, 1, (11, 9))])
        cities.append(other)
        ownership[(12, 10)] = 1
        allocate_citizens(definition, cities, players, ownership)
        assigned = [resident.tile_worked for city in cities for resident in city.residents if resident.tile_worked is not None]
        self.assertEqual(len(assigned), len(set(assigned)))
        self.assertEqual(other.residents[0].tile_worked, (11, 9))
