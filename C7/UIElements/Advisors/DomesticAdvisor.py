"""Domestic advisor over typed economy and government transitions."""
from typing import Callable, cast
from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.Label import Label
from py4godot.classes.Control import Control
from py4godot.classes.Button import Button
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.HSlider import HSlider
from py4godot.classes.HBoxContainer import HBoxContainer
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.TextureButton import TextureButton
from py4godot.classes.TextServer import OverrunBehavior
from py4godot.classes.OptionButton import OptionButton
from py4godot.classes.AcceptDialog import AcceptDialog
from py4godot.classes.ConfirmationDialog import ConfirmationDialog
from py4godot.classes.core import Vector2, Color
from openciv3.cities import CitizenMood
from openciv3.runtime import services
from openciv3.domestic_report import domestic_report
from openciv3.godot_media import load_texture, load_descriptor
from openciv3.government_transition import available_governments
from openciv3.research import estimate_research_turns


@gdclass
class DomesticAdvisor(CenterContainer):
    _connections: list[tuple[BaseButton, Callable[[], None]]]
    _rows: list[tuple[BaseButton, Callable[[], None]]]
    _refreshing: bool = False

    def _ready(self) -> None:
        self._connections = []
        self._rows = []
        self._connect(cast(BaseButton, self.get_node('Background/Close')), self.close)
        self._connect(cast(BaseButton, self.get_node('Background/ChangeGovernment')), self.change_government)
        cast(HSlider, self.get_node('Background/ScienceSlider')).value_changed.connect(self.change_science)
        cast(HSlider, self.get_node('Background/LuxurySlider')).value_changed.connect(self.change_luxury)
        cast(ConfirmationDialog, self.get_node('Revolution')).confirmed.connect(self.start_revolution)
        cast(ConfirmationDialog, self.get_node('GovernmentChoice')).confirmed.connect(self.choose_government)
        for name, method in (('MoreScience', self.more_science), ('LessScience', self.less_science),
                             ('MoreLuxury', self.more_luxury), ('LessLuxury', self.less_luxury)):
            self._connect(cast(BaseButton, self.get_node('Background/' + name)), method)
        for node, key in (('ScienceSlider', 'science'), ('LuxurySlider', 'luxury')):
            slider = cast(HSlider, self.get_node('Background/' + node))
            slider.add_theme_icon_override('grabber', load_texture('icons.' + key))
            slider.add_theme_icon_override('grabber_highlight', load_texture('icons.' + key))
        for node, key in (('EatenFood','eaten_food'), ('FullFood','full_food'), ('WastedShield','wasted_shield'),
                          ('GoodShield','good_shield'), ('WastedGold','wasted_gold'), ('GoodGold','good_gold'),
                          ('HappyFace','happy_face'), ('ContentFace','content_face'), ('Beaker','beaker'), ('TreasuryIcon','treasury')):
            cast(TextureButton, self.get_node('Background/' + node)).texture_normal = load_texture('icons.' + key)

    def _connect(self, button: BaseButton, callback: Callable[[], None]) -> None:
        button.pressed.connect(callback)
        self._connections.append((button, callback))

    def _text(self, path: str, text: str) -> None:
        cast(Label, self.get_node('Background/' + path)).text = text

    def ShowAdvisor(self) -> None:
        runtime = services()
        game = runtime.pending_game
        if game is None:
            return
        player = game.players[game.human_player]
        report = domestic_report(game, game.human_player)
        self._refreshing = True
        cast(HSlider, self.get_node('Background/ScienceSlider')).set_value_no_signal(report.science_rate)
        cast(HSlider, self.get_node('Background/LuxurySlider')).set_value_no_signal(report.luxury_rate)
        for name in ('ScienceSlider', 'LuxurySlider'):
            cast(HSlider, self.get_node('Background/' + name)).editable = not runtime.observer_mode
        for name in ('MoreScience', 'LessScience', 'MoreLuxury', 'LessLuxury'):
            cast(BaseButton, self.get_node('Background/' + name)).disabled = runtime.observer_mode
        self._text('ScienceRate', f'{report.science_rate * 10}%')
        self._text('LuxuryRate', f'{report.luxury_rate * 10}%')
        self._text('ChangeGovernment/GovernmentLabel', report.government)
        self._text('Treasury', f'Treasury: {report.treasury}')
        c = report.commerce
        self._text('IncomeDetails', f'From cities: +{report.city_income}\nFrom taxmen: +{c.specialist_taxes}\nFrom other civs: +{c.from_other_civilizations}\nFrom interest: +{c.interest}')
        self._text('ExpenseDetails', f'-{c.beakers}: Science\n-{c.happiness}: Entertainment\n-{c.corrupted}: Corruption\n-{c.maintenance}: Maintenance\n-{c.unit_support}: Unit costs\n-{c.to_other_civilizations}: To other civs')
        self._text('IncomeSummary', f'Income: {report.income}')
        self._text('ExpenseSummary', f'Expenses: {report.expenses}')
        self._text('SumSummary', f'Net gold: {c.net_gold:+d}')
        self._text('Growth', 'Growing!' if c.net_gold > 0 else 'Shrinking!' if c.net_gold < 0 else 'Balanced')
        science = 'No research selected'
        if player.researching is not None:
            turns = estimate_research_turns(game, player, player.researching, beakers_per_turn=c.beakers)
            science = game.scenario.rules.technologies[player.researching].name + (' (stalled)' if turns is None else f' ({turns} turns)')
        self._text('ScienceStatus', science)
        transition = game.scenario.rules.governments[player.government].transition_type
        self._text('Advice', f'{max(0, player.anarchy_until - game.turn)} turns of anarchy left' if transition else 'You are running OpenCiv3!')
        cast(BaseButton, self.get_node('Background/ChangeGovernment')).disabled = (
            runtime.observer_mode or (not transition and len(available_governments(game, game.human_player)) < 2))
        cast(TextureRect, self.get_node('Background/Portrait')).texture = load_descriptor(
            services().media.atlas_texture('advisor_heads', era=player.era, kind='Happy', path_key='domestic_path'), services().media)
        self._clear_rows()
        container = self.get_node('Background/ScrollContainer/VBoxContainer')
        while container.get_child_count():
            child = container.get_child(0)
            container.remove_child(child)
            child.queue_free()
        for city in report.cities:
            row = HBoxContainer.new()
            row.add_theme_constant_override('separation', 0)
            container.add_child(row)
            inset = Control.new()
            inset.custom_minimum_size = Vector2.new3(20, 0)
            row.add_child(inset)
            button = Button.new()
            button.text = city.name
            button.tooltip_text = city.name
            button.disabled = runtime.observer_mode
            button.clip_text = True
            button.text_overrun_behavior = OverrunBehavior.OVERRUN_TRIM_ELLIPSIS
            button.custom_minimum_size = Vector2.new3(142, 48)
            row.add_child(button)
            callback = self._city_callback(city.x, city.y)
            button.pressed.connect(callback)
            self._rows.append((button, callback))
            values = (
                (f'{city.food.consumed}·{city.food.surplus}', 52, 'Food eaten · Surplus'),
                (f'{city.production.lost}·{city.production.useful}', 46, 'Shields lost · Usable'),
                (f'{city.corrupted}·{city.useful_commerce}', 44, 'Commerce lost · Usable'),
                (str(city.maintenance), 60, 'Building maintenance per turn'),
                (f'{city.happy}·{city.content}', 52, 'Happy · Content citizens'),
                (str(city.beakers), 40, 'Science per turn'),
                (str(city.taxes), 48, 'Taxes per turn'),
            )
            for text, width, description in values:
                label = Label.new()
                label.text = text
                label.tooltip_text = f'{description}\n{text}'
                label.mouse_filter = 1
                label.horizontal_alignment = 1
                label.vertical_alignment = 1
                label.clip_text = True
                label.custom_minimum_size = Vector2.new3(width, 0)
                label.add_theme_color_override('font_color', Color.new4(0, 0, 0, 1))
                row.add_child(label)
            heads = Control.new()
            heads.custom_minimum_size = Vector2.new3(291, 0)
            row.add_child(heads)
            groups: dict[int, list[tuple[int, str]]] = {}
            for citizen, mood in city.residents:
                default = game.scenario.rules.citizens[citizen].default_citizen
                group = int(mood) if default else len(CitizenMood)
                groups.setdefault(group, []).append((citizen, mood.name.title() if default else 'specialist'))
            slots = len(city.residents) + max(0, len(groups) - 1)
            size = min(48.0, 232 / max(1, slots))
            x = 49 + (232 - slots * size) / 2
            for group in sorted(groups):
                for citizen, kind in groups[group]:
                    head = TextureRect.new()
                    spec = runtime.media.atlas_texture('popheads', citizen, era=player.era, kind=kind)
                    head.texture = load_descriptor(spec, runtime.media)
                    head.expand_mode = 1
                    head.mouse_filter = 2
                    heads.add_child(head)
                    head.set_position(Vector2.new3(x, (48 - size) / 2))
                    head.set_size(Vector2.new3(size, size))
                    x += size
                x += size
            label = Label.new()
            label.text = city.production_caption
            label.tooltip_text = city.production_caption
            label.mouse_filter = 1
            label.custom_minimum_size = Vector2.new3(104, 0)
            label.horizontal_alignment = 1
            label.vertical_alignment = 1
            label.clip_text = True
            label.text_overrun_behavior = OverrunBehavior.OVERRUN_TRIM_ELLIPSIS
            label.add_theme_color_override('font_color', Color.new4(0, 0, 0, 1))
            row.add_child(label)
        self._refreshing = False
        self.show()
        if transition and game.turn >= player.anarchy_until and not runtime.observer_mode:
            self.change_government()

    def _city_callback(self, x: int, y: int) -> Callable[[], None]:
        def callback() -> None:
            self.close()
            self.get_tree().current_scene.call('open_city', x, y)
        return callback

    def close(self) -> None:
        self.get_tree().current_scene.call('close_active_report')

    def _spending(self, value: float, science: bool) -> None:
        if self._refreshing:
            return
        error = self.get_tree().current_scene.call('domestic_spending', int(value), science)
        self.ShowAdvisor()
        if error:
            self._error(str(error))

    def _step(self, science: bool, delta: int) -> None:
        path = 'Background/ScienceSlider' if science else 'Background/LuxurySlider'
        value = cast(HSlider, self.get_node(path)).value
        self._spending(max(0, min(10, value + delta)), science)

    def more_science(self) -> None:
        self._step(True, 1)

    def less_science(self) -> None:
        self._step(True, -1)

    def more_luxury(self) -> None:
        self._step(False, 1)

    def less_luxury(self) -> None:
        self._step(False, -1)

    def change_science(self, value: float) -> None:
        self._spending(value, True)

    def change_luxury(self, value: float) -> None:
        self._spending(value, False)

    def change_government(self) -> None:
        game = services().pending_game
        if game is None:
            return
        player = game.players[game.human_player]
        if game.scenario.rules.governments[player.government].transition_type:
            if game.turn < player.anarchy_until:
                self._error(f'{player.anarchy_until - game.turn} turns of anarchy remain.')
                return
            choices = cast(OptionButton, self.get_node('GovernmentChoice/Choices'))
            choices.clear()
            for index in available_governments(game, game.human_player):
                choices.add_item(game.scenario.rules.governments[index].name, index)
            cast(ConfirmationDialog, self.get_node('GovernmentChoice')).popup_centered()
        else:
            cast(ConfirmationDialog, self.get_node('Revolution')).popup_centered()

    def start_revolution(self) -> None:
        error = self.get_tree().current_scene.call('domestic_revolution')
        self.ShowAdvisor()
        if error:
            self._error(str(error))

    def choose_government(self) -> None:
        index = cast(OptionButton, self.get_node('GovernmentChoice/Choices')).get_selected_id()
        error = self.get_tree().current_scene.call('domestic_government', index)
        self.ShowAdvisor()
        if error:
            self._error(str(error))

    def _error(self, text: str) -> None:
        dialog = cast(AcceptDialog, self.get_node('Error'))
        dialog.dialog_text = text
        dialog.popup_centered()

    def _clear_rows(self) -> None:
        for button, callback in self._rows:
            button.pressed.disconnect(callback)
        self._rows.clear()

    def _exit_tree(self) -> None:
        self._clear_rows()
        for button, callback in self._connections:
            button.pressed.disconnect(callback)
        self._connections.clear()
        cast(HSlider, self.get_node('Background/ScienceSlider')).value_changed.disconnect(self.change_science)
        cast(HSlider, self.get_node('Background/LuxurySlider')).value_changed.disconnect(self.change_luxury)
        cast(ConfirmationDialog, self.get_node('Revolution')).confirmed.disconnect(self.start_revolution)
        cast(ConfirmationDialog, self.get_node('GovernmentChoice')).confirmed.disconnect(self.choose_government)
