"""Recruitment through the normal player Exchange and economic round."""

from dataclasses import replace
from unittest import TestCase

from civ3_console.reference_host import ReferenceHost
from civ3_console.session import ConsoleSession
from openciv3.city_lifecycle import transfer_city_state
from openciv3.diplomacy import Relationship
from openciv3.harbor_recruitment import _advance_gaps
from openciv3.harbor_routes import is_harbor
from openciv3.harbor_trade import HarborMarket, clear_harbor_markets
from openciv3.production_eligibility import can_train, unit_upgrade_candidates
from openciv3.research import acquire_technology, research_path
from openciv3.savegame import dumps, loads
from openciv3.trade_infrastructure import install_trade_infrastructure
from openciv3.trade_calculator import quote_unit_import

from harbor_shop_play import advisor, port_session


class RecruitmentTests(TestCase):
    def setUp(self):
        self.session = port_session()
        self.game = self.session.game
        self.owner = self.game.human_player
        self.player = self.game.players[self.owner]
        self.ostia, self.puteoli = self.game.cities[:2]
        self.rules = self.game.scenario.rules
        self.technologies = {kind.name: i for i, kind in enumerate(self.rules.technologies)}
        self.prototypes = {kind.name: i for i, kind in enumerate(self.rules.units)}
        self.ranks = {rank.name: i for i, rank in enumerate(self.rules.experience_levels)}

    def view(self, port=None, accept=''):
        return advisor(self.session, page='recruitment', city=(port or self.ostia).id, accept=accept)

    def offer(self, rows, unit, rank='Veteran'):
        return next(row for row in rows if row['prototype'] == self.prototypes[unit]
                    and row['experience'] == self.ranks[rank])

    def test_live_catalogue_uses_inclusive_window_and_next_era_branches(self):
        rows = self.view()['rows']
        self.assertEqual(self.offer(rows, 'Pikeman')['advances'], 3)
        musket = self.offer(rows, 'Musketman')
        self.assertEqual(musket['advances'], 5)
        self.assertIn('Gunpowder in the next era', musket['details'])
        self.assertEqual(self.offer(rows, 'Cannon')['advances'], 7)
        self.assertNotIn(self.prototypes['Cavalry'], {row['prototype'] for row in rows})

        acquire_technology(self.game, self.player, self.technologies['Mysticism'])
        rows = self.view()['rows']
        self.assertEqual(self.offer(rows, 'Cavalry')['advances'], 7)
        self.assertNotIn(self.prototypes['Pikeman'], {row['prototype'] for row in rows})
        self.assertTrue(all(3 <= row['advances'] <= 7 for row in rows))

        acquire_technology(self.game, self.player, self.technologies['Polytheism'])
        self.assertEqual(self.player.era, 1)
        # Chivalry takes three advances in a complete plan even though its branches each take two.
        self.assertEqual(self.offer(self.view()['rows'], 'Samurai')['advances'], 3)

        metallurgy = self.technologies['Metallurgy']
        techs = tuple(replace(tech, era=self.player.era + 2) if i == metallurgy else tech
                      for i, tech in enumerate(self.rules.technologies))
        self.game.scenario.rules = replace(self.rules, technologies=techs)
        self.assertNotIn(self.prototypes['Cannon'], {row['prototype'] for row in self.view()['rows']})

    def test_a_qualifying_branch_can_lie_between_shorter_and_longer_ones(self):
        template = self.rules.technologies[0]
        prerequisites = [(), *((index - 1,) for index in range(1, 10)), (1, 4, 8)]
        technologies = tuple(replace(template, name=f'Advance {index}', prerequisites=parents)
                             for index, parents in enumerate(prerequisites))
        self.game.scenario.rules = replace(self.rules, technologies=technologies)
        self.player.known_technologies = {0}

        self.assertEqual(_advance_gaps(self.game, self.player, {0, 2, 3, 7, 8, 10}), {3: 3, 7: 7, 10: 5})

    def test_first_harbor_and_market_have_offers_in_the_ancient_era(self):
        self.player.known_technologies = set(self.game.scenario.civilizations[self.owner].starting_techs)
        for name in ('Map Making', 'Currency'):
            self.player.known_technologies.update(research_path(self.game, self.player, self.technologies[name]))
        self.player.gold = 800
        rows = self.view()['rows']

        self.assertEqual(self.player.era, 0)
        self.assertNotIn(self.prototypes['Galley'], {row['prototype'] for row in rows})
        self.assertEqual(self.offer(rows, 'Pikeman')['advances'], 3)
        offer = self.offer(rows, 'Samurai', 'Elite')
        self.assertTrue(3 <= offer['advances'] <= 7)
        self.assertIn('Elite Samurai at Ostia', self.view(accept=offer['id'])['notice'])
        self.assertEqual(self.player.gold, 800 - offer['price'])

    def test_recruitment_ranks_use_the_ruleset_names(self):
        self.player.gold = 800
        ranks = tuple(replace(rank, name=name) for rank, name in
                      zip(self.rules.experience_levels, ('Рекрут', 'Солдат', 'Ветеран', 'Элита'), strict=True))
        self.game.scenario.rules = replace(self.rules, experience_levels=ranks)
        rows = self.view()['rows']
        veteran = self.offer(rows, 'Samurai')
        elite = self.offer(rows, 'Samurai', 'Elite')

        self.assertTrue(veteran['label'].startswith('Ветеран Samurai'))
        self.assertTrue(elite['label'].startswith('Элита Samurai'))
        self.assertGreater(elite['price'], veteran['price'])
        self.assertIn('Элита Samurai at Ostia', self.view(accept=elite['id'])['notice'])

    def test_purchase_ignores_foreign_unit_requirements_and_keeps_rank_in_save(self):
        self.player.gold = 1500
        monarchy = self.technologies['Monarchy']
        knight = self.prototypes['Knight']
        saltpeter = next(i for i, resource in enumerate(self.rules.resources) if resource.name == 'Saltpeter')
        foreign = next(city.owner for city in self.game.cities if city.owner != self.owner)
        units = tuple(replace(kind, prerequisite=monarchy, available_to=(foreign,),
                              required_resources=(saltpeter,), population_cost=8) if i == knight else kind
                      for i, kind in enumerate(self.rules.units))
        self.game.scenario.rules = replace(self.rules, units=units)
        self.assertNotIn(monarchy, self.player.known_technologies)
        self.assertNotIn(saltpeter, HarborMarket(self.game).network(self.owner).resources_available(self.puteoli))
        self.assertFalse(can_train(self.game, self.puteoli, knight))

        known = self.player.known_technologies.copy()
        population, shields = self.puteoli.size, self.puteoli.shields_stored
        view = self.view(self.puteoli)
        self.assertIn('at Ostia', view['status'])
        veteran = self.offer(view['rows'], 'Knight')
        elite = self.offer(view['rows'], 'Knight', 'Elite')
        self.assertEqual(veteran['advances'], 3)
        self.assertIn('Monarchy', veteran['details'])
        self.assertGreater(elite['price'], veteran['price'])
        self.assertIn('error', self.view(self.ostia, accept=elite['id']))
        initial_ids = {unit.id for unit in self.game.units}
        purchased = self.view(self.puteoli, accept=elite['id'])
        self.assertIn(f'Elite Knight at Puteoli for {elite["price"]} treasury gold', purchased['notice'])
        unit, = [unit for unit in self.game.units if unit.id not in initial_ids]
        self.assertEqual((unit.prototype, unit.owner, unit.nationality), (knight, self.owner, self.owner))
        self.assertEqual((unit.x, unit.y), (self.puteoli.x, self.puteoli.y))
        self.assertEqual((unit.experience, unit.hit_points, unit.movement_remaining), (self.ranks['Elite'], 5, 0))
        self.assertEqual(self.player.gold, 1500 - elite['price'])
        self.assertEqual(self.player.known_technologies, known)
        self.assertEqual((self.puteoli.size, self.puteoli.shields_stored), (population, shields))
        self.assertFalse(can_train(self.game, self.puteoli, knight))
        self.assertFalse(self.game.harbor_trade.wallets)
        self.assertTrue(HarborMarket(self.game).designated_market(self.ostia.id).locked)
        self.assertIn('error', self.view(self.puteoli, accept=elite['id']))
        self.assertEqual(self.player.gold, 1500 - elite['price'])
        veteran = self.offer(purchased['rows'], 'Knight')
        self.assertIn('Veteran Knight', self.view(self.puteoli, accept=veteran['id'])['notice'])
        second, = [recruit for recruit in self.game.units if recruit.id not in initial_ids | {unit.id}]
        self.assertEqual((second.experience, second.hit_points), (self.ranks['Veteran'], 4))
        self.assertEqual(self.player.gold, 1500 - elite['price'] - veteran['price'])

        restored = ConsoleSession(loads(dumps(self.session.controller)))
        self.assertEqual(next(recruit for recruit in restored.game.units if recruit.id == unit.id), unit)
        ledger = advisor(restored, page='ledger')['rows']
        self.assertTrue(any('Elite Knight recruited at Puteoli' in row['label'] for row in ledger))
        host = ReferenceHost()
        host.session = restored
        host.request('command', ['end'])
        recruit = next(recruit for recruit in host.session.game.units if recruit.id == unit.id)
        self.assertGreater(recruit.movement_remaining, 0)
        host.session.game.validate()

    def test_rome_can_recruit_japans_samurai_in_the_packaged_campaign(self):
        japan = next(civ.index for civ in self.game.scenario.civilizations if civ.name == 'Japan')
        self.assertFalse(self.game.players[japan].included)
        index = self.prototypes['Samurai']
        samurai = self.rules.units[index]
        self.assertEqual(samurai.available_to, (japan,))
        self.assertEqual(samurai.prerequisite, self.technologies['Chivalry'])
        self.assertNotIn(samurai.prerequisite, self.player.known_technologies)
        gear = frozenset(samurai.required_resources)
        self.assertFalse(gear & HarborMarket(self.game).network(self.owner).resources_available(self.ostia).keys())
        self.assertIn(index, unit_upgrade_candidates(self.game, japan, self.prototypes['Horseman']))
        self.assertNotIn(index, unit_upgrade_candidates(self.game, self.owner, self.prototypes['Horseman']))

        self.player.gold = 800
        offers = self.view()['rows']
        veteran = self.offer(offers, 'Samurai')
        elite = self.offer(offers, 'Samurai', 'Elite')
        self.assertEqual((veteran['origin'], veteran['advances']), ('Japan', 4))
        self.assertGreater(elite['price'], veteran['price'])
        recruit_id = self.game.next_unit_id
        self.assertIn('Elite Samurai', self.view(accept=elite['id'])['notice'])
        recruit = next(unit for unit in self.game.units if unit.id == recruit_id)
        self.assertEqual((recruit.prototype, recruit.owner, recruit.experience), (index, self.owner, self.ranks['Elite']))
        self.assertEqual(self.player.gold, 800 - elite['price'])
        self.assertNotIn(samurai.prerequisite, self.player.known_technologies)

        self.player.known_technologies.add(samurai.prerequisite)
        self.assertFalse(can_train(self.game, self.ostia, index, extra_resources=gear))
        install_trade_infrastructure(self.game)
        self.assertEqual(self.game.scenario.rules.units, self.rules.units)
        restored = loads(dumps(self.session.controller)).game
        self.assertEqual(restored.scenario.rules.units, self.rules.units)
        self.assertEqual(next(unit for unit in restored.units if unit.id == recruit_id), recruit)

        restored.players[japan].included = True
        restored.players[japan].known_technologies.add(samurai.prerequisite)
        restored = transfer_city_state(restored, restored.cities[1], japan)
        japanese_port = next(city for city in restored.cities if city.owner == japan)
        self.assertTrue(can_train(restored, japanese_port, index, extra_resources=gear))

    def test_funds_research_turn_and_charter_are_revalidated(self):
        view = self.view()
        quote = self.offer(view['rows'], 'Pikeman')
        self.assertEqual(quote['action'], '')
        self.assertIn('treasury gold', self.view(accept=quote['id'])['error'])
        self.player.gold = 1000
        units = len(self.game.units)
        self.game.game_over = True
        self.assertIn('during your turn', self.view(accept=quote['id'])['error'])
        self.game.game_over = False
        acquire_technology(self.game, self.player, self.technologies['Mysticism'])
        self.assertIn('no longer available', self.view(accept=quote['id'])['error'])
        quote = self.offer(self.view()['rows'], 'Cannon')
        self.game.harbor_trade.merchants = frozenset()
        self.assertIn('requires a merchant charter', self.view()['status'])
        self.assertIn('requires a merchant charter', self.view(accept=quote['id'])['error'])
        self.assertEqual((self.player.gold, len(self.game.units)), (1000, units))

    def test_designated_exchange_and_open_harbor_are_required(self):
        self.game.harbor_trade.designations.clear()
        self.assertEqual(self.view()['rows'], [])
        HarborMarket(self.game).designate(self.owner, self.ostia.id)
        self.player.gold = 500
        quote = self.offer(self.view()['rows'], 'Pikeman')
        for port in (self.ostia, self.puteoli):
            port.buildings[:] = [item for item in port.buildings if not is_harbor(self.rules.buildings[item.building])]
        self.assertEqual(self.view()['sites'], [])
        self.assertIn('open harbor', self.view(accept=quote['id'])['error'])
        self.assertEqual(self.player.gold, 500)

    def test_ai_uses_the_desk_to_strengthen_a_wartime_port(self):
        rival = next(city.owner for city in self.game.cities if city.owner != self.owner)
        self.game.human_player = rival
        self.game.players[rival].human = True
        self.player.human = False
        self.player.gold = 1500
        units = {unit.id for unit in self.game.units}
        clear_harbor_markets(self.game)
        self.assertEqual({unit.id for unit in self.game.units}, units)
        peace_gold = self.player.gold
        self.game.turn += 1
        self.game.diplomacy.relationships[self.owner, rival] = Relationship(at_war=True)
        self.game.diplomacy.relationships[rival, self.owner] = Relationship(at_war=True)

        clear_harbor_markets(self.game)

        recruit, = [unit for unit in self.game.units if unit.id not in units]
        self.assertEqual(recruit.owner, self.owner)
        self.assertIn((recruit.x, recruit.y), ((self.ostia.x, self.ostia.y), (self.puteoli.x, self.puteoli.y)))
        self.assertGreater(self.rules.units[recruit.prototype].defense, 0)
        self.assertGreaterEqual(self.player.gold, peace_gold - peace_gold // 3)
        self.assertLess(self.player.gold, peace_gold)


class UnitImportPriceTests(TestCase):
    def test_premium_and_experience_fees(self):
        veteran = quote_unit_import(40, 4, elite=False, trade_harbor=False)
        elite = quote_unit_import(40, 4, elite=True, trade_harbor=False)
        trade_harbor = quote_unit_import(40, 4, elite=False, trade_harbor=True)
        self.assertEqual((veteran.training, veteran.premium, veteran.rank, veteran.total), (160, 80, 40, 280))
        self.assertEqual((elite.total, trade_harbor.total), (320, 240))
        self.assertGreater(quote_unit_import(1, 0, elite=True, trade_harbor=True).total,
                           quote_unit_import(1, 0, elite=False, trade_harbor=True).total)
