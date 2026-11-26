"""Godot technology cards backed by immutable typed report data."""
import re
from typing import cast
from py4godot.classes.ResourceLoader import ResourceLoader
from py4godot.classes.Font import Font
from openciv3.worker_rules import order_key
from py4godot.classes.TextureButton import TextureButton
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.Label import Label
from py4godot.classes.core import Vector2, Color
from openciv3.science_report import TechCard, TechState
from openciv3.godot_media import load_texture, load_descriptor
from openciv3.pedia import PediaIcons
from openciv3.runtime import services
from openciv3.unit_media import unit_icon_index

ERA_KEYS = ('ancient', 'middle', 'industrial', 'modern')


def create_card(card: TechCard, pedia: PediaIcons, summary: str = '') -> TextureButton:
    button = TextureButton.new()
    state = 'in_progress' if card.state == TechState.QUEUED else card.state.value
    button.texture_normal = load_texture(f'tech_boxes.{state}.{ERA_KEYS[card.era]}.{card.size_key}')
    width = button.texture_normal.get_width()
    button.custom_minimum_size = button.texture_normal.get_size()
    tooltip = f'{card.tooltip}\n\n{summary}' if summary else card.tooltip
    button.tooltip_text = tooltip
    label = Label.new()
    label.text = card.caption
    label.tooltip_text = tooltip
    label.add_theme_font_size_override('font_size', 11)
    colors = {TechState.KNOWN: (0, 0, 0.8), TechState.IN_PROGRESS: (0.25, 0.4, 0.85),
              TechState.QUEUED: (0.25, 0.4, 0.85), TechState.POSSIBLE: (0.3, 0.4, 0.15)}
    r, g, b = colors.get(card.state, (0.3, 0.3, 0.3))
    label.add_theme_color_override('font_color', Color.new4(r, g, b, 1))
    font = 'Bold' if card.state == TechState.IN_PROGRESS else 'Italic' if card.optional else 'Regular'
    label.add_theme_font_override('font', cast(Font, ResourceLoader.instance().load('res://Fonts/NotoSans-' + font + '.ttf')))
    label.clip_text = True
    label.mouse_filter = 2
    button.add_child(label)
    label.set_position(Vector2.new3(12, 13))
    label.set_size(Vector2.new3(width - 24, 18))
    catalog = services().media
    game = services().pending_game
    technology = game.scenario.rules.technologies[card.index] if game is not None else None
    path = pedia.technology_icons.get(card.civilopedia, '') or (technology.small_icon_path if technology else '')
    descriptor = catalog.technology_thumbnail(technology.media_key if technology else '', path)
    if descriptor is not None:
        try:
            texture = load_descriptor(descriptor, catalog)
        except FileNotFoundError:
            pass
        else:
            icon = TextureRect.new()
            icon.texture = texture
            icon.mouse_filter = 2
            button.add_child(icon)
            icon.set_position(Vector2.new3(12, 32))
    if game is not None:
        columns = max(1, (width - 54) // 25)
        rows = 2 if card.size_key == 'large' else 1
        for index, effect in enumerate(card.effects[:columns * rows]):
            icon = TextureRect.new()
            rules = game.scenario.rules
            if effect.kind == 'unit':
                era = game.scenario.era_identifier(game.players[game.human_player].era)
                descriptor = catalog.atlas_texture('unit_icons', unit_icon_index(rules.units[effect.index], pedia, era=era))
            elif effect.kind in ('building', 'obsolete'):
                building = rules.buildings[effect.index]
                row = building.icon_row if building.icon_row >= 0 else pedia.building_row(
                    building.civilopedia_entry, effect.index)
                descriptor = catalog.atlas_texture('building_icons.small', row)
            elif effect.kind == 'resource':
                descriptor = catalog.atlas_texture('resources.large', rules.resources[effect.index].icon)
            else:
                key = re.sub(r'(?<!^)(?=[A-Z])', '_', order_key(rules.worker_jobs[effect.index])).lower()
                descriptor = catalog.texture('ui.unit_control.unit_' + key + '.normal')
            icon.texture = load_descriptor(descriptor, catalog)
            icon.expand_mode = 1
            icon.stretch_mode = 5
            icon.mouse_filter = 2
            button.add_child(icon)
            icon.set_position(Vector2.new3(51 + index % columns * 25, 32 + index // columns * 25))
            icon.set_size(Vector2.new3(24, 24))
            if effect.kind == 'obsolete':
                cross = Label.new()
                cross.text = '×'
                cross.add_theme_color_override('font_color', Color.new4(1, 0, 0, 1))
                cross.mouse_filter = 2
                icon.add_child(cross)
    if card.optional:
        marker = TextureRect.new()
        marker.texture = load_texture('tech_boxes.non_required')
        marker.mouse_filter = 2
        button.add_child(marker)
        marker.set_position(Vector2.new3(width - 20, 0))
    return button
