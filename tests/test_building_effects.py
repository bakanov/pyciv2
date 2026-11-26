from dataclasses import replace
import unittest

from openciv3.building_effects import culture_rates, effective_buildings
from openciv3.building_rules import BuildingEffect
from openciv3.cities import CityBuilding
from openciv3.json_rules import decode_buildings
from openciv3.players import initialize_players
import test_cities


class BuildingEffectTests(unittest.TestCase):
    def fixture(self):
        definition = test_cities.CityInitializationTests().definition()
        from openciv3.cities import initialize_cities
        base = initialize_cities(definition)[0]
        cities = [replace(base, buildings=[CityBuilding(1, 2, -1000)]),
                  replace(base, id=1, x=2, buildings=[]), replace(base, id=2, x=1, y=1, buildings=[])]
        tiles = tuple(replace(tile, continent=1 if tile.y else 0) for tile in definition.world.tiles)
        world = replace(definition.world, tiles=tiles)
        building, wonder = definition.rules.buildings
        rules = replace(definition.rules, buildings=(replace(building, culture=2),
                        replace(wonder, culture=3, effects=BuildingEffect.WONDER,
                                gain_in_every_city=-1, gain_in_every_city_on_continent=0, rendered_obsolete_by=7)))
        players = initialize_players(definition)
        players[2].known_technologies.clear()
        return cities, players, world, rules

    def test_continental_grants_and_obsolescence(self) -> None:
        cities, players, world, rules = self.fixture()
        self.assertEqual([entry.building for entry in effective_buildings(cities[1], cities, players, world, rules)], [0])
        self.assertEqual(effective_buildings(cities[2], cities, players, world, rules), [])
        players[2].known_technologies.add(7)
        self.assertEqual(effective_buildings(cities[1], cities, players, world, rules), [])
        self.assertEqual([entry.building for entry in effective_buildings(cities[0], cities, players, world, rules)], [1])

    def test_constructed_buildings_suppress_grants_and_preserve_dates(self) -> None:
        cities, players, world, rules = self.fixture()
        cities[1].buildings = [CityBuilding(0, 1, 100)]
        entries = effective_buildings(cities[1], cities, players, world, rules)
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0].built_by, entries[0].year), (1, 100))
        cities[1].owner = 1
        cities[1].buildings = []
        self.assertEqual(effective_buildings(cities[1], cities, players, world, rules), [])

    def test_culture_aging_and_virtual_buildings_inherit_wonder_date(self) -> None:
        cities, players, world, rules = self.fixture()
        self.assertEqual(culture_rates(cities, players, world, rules, -1000), {0: 5, 1: 2, 2: 0})
        self.assertEqual(culture_rates(cities, players, world, rules, 0), {0: 10, 1: 4, 2: 0})
        self.assertEqual(culture_rates(cities, players, world, rules, -2000), {0: 5, 1: 2, 2: 0})

    def test_json_wonder_grants_across_continents_and_preserves_signed_moods(self) -> None:
        cities, players, world, rules = self.fixture()
        decoded = decode_buildings({'unitPrototypes': [], 'governments': [], 'buildings': [
            {'name': 'Temple', 'contentFacesInCity': 2, 'contentFacesInAllCities': -3},
            {'name': 'Wonder', 'contentFacesInCity': -1, 'contentFacesInAllCities': 4,
             'greatWonderProperties': {'buildingGainedInEveryCity': 'Temple'}},
        ]}, {}, {})
        self.assertEqual((decoded[0].content_faces, decoded[0].unhappy_faces_all_cities), (2, 3))
        self.assertEqual((decoded[1].unhappy_faces, decoded[1].content_faces_all_cities), (1, 4))
        self.assertEqual([entry.building for entry in effective_buildings(
            cities[2], cities, players, world, replace(rules, buildings=decoded))], [0])
