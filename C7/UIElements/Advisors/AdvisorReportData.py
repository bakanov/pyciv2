"""Godot adapter for immutable advisor snapshots."""
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.classes.Texture2D import Texture2D
from openciv3.advisor_reports import culture_report, military_report, resource_report, foreign_report, foreign_deals_report
from openciv3.godot_media import load_descriptor, unit_media
from openciv3.runtime import services
from openciv3.unit_media import unit_icon_index


@gdclass
class AdvisorReportData(Node):
    def Refresh(self, page: str, tab: str, view: Node) -> Texture2D:
        runtime = services()
        game = runtime.pending_game
        if game is None:
            raise ValueError('An advisor requires a game')
        owner = game.human_player
        if page == 'Culture':
            for row in culture_report(game, owner):
                view.call('add_city', row.name, row.culture, row.per_turn)
        elif page == 'Military':
            report = military_report(game, owner)
            era = game.scenario.era_identifier(game.players[owner].era)
            pedia = unit_media().pedia if era and runtime.media.resolve_all('Text/PediaIcons.txt', required=False) else None
            for unit in report.units:
                prototype = game.scenario.rules.units[unit.prototype]
                icon_index = unit_icon_index(prototype, pedia, era=era)
                icon = load_descriptor(runtime.media.atlas_texture('unit_icons', icon_index), runtime.media)
                view.call('add_unit', unit.name, unit.count, icon)
            view.call('show_support', report.support.total, report.support.allowed, report.support.cost)
        elif page == 'Trade':
            for resource in resource_report(game, owner):
                icon = load_descriptor(runtime.media.atlas_texture('resources.large', game.scenario.rules.resources[resource.resource].icon), runtime.media)
                view.call('add_resource', resource.name, resource.luxury, resource.controlled, resource.connected, icon)
        elif page == 'Foreign':
            if tab == 'Trades':
                for deal in foreign_deals_report(game, owner):
                    item = f'{deal.item} · {deal.status}' if deal.status else deal.item
                    view.call('add_deal', deal.nation, deal.direction, item)
            else:
                for other in foreign_report(game, owner):
                    if tab == 'Treaties':
                        terms = ['At war' if other.at_war else 'At peace']
                        if other.right_of_passage:
                            terms.append('Right of passage')
                        if other.mutual_protection:
                            terms.append('Mutual protection pact')
                        view.call('add_leader', other.name, ' · '.join(terms))
                    else:
                        view.call('add_leader', other.name, other.leader)
        else:
            raise ValueError('Unknown advisor: ' + page)
        return load_descriptor(runtime.media.atlas_texture('advisor_heads', era=game.players[owner].era,
            kind='Happy', path_key=page.lower() + '_path'), runtime.media)
