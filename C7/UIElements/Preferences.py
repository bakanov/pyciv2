from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.CheckBox import CheckBox
from py4godot.classes.HSlider import HSlider
from py4godot.classes.Label import Label
from py4godot.classes.LineEdit import LineEdit
from py4godot.classes.Node import Node


SLIDERS: dict[str, str] = {
    "Master": "MasterVolume", "Music": "MusicVolume", "Sfx": "SfxVolume",
    "UI": "UiVolume", "Ambience": "AmbienceVolume",
}
PREVIEWS: dict[str, str] = {
    "Sfx": "extra.warrior.victory", "UI": "buttons.button_1", "Ambience": "ambience.oriole",
}


@gdclass
class Preferences(CenterContainer):
    _services: Node
    _audio: Node
    _count: LineEdit
    _autosave: CheckBox
    _volumes: dict[str, HSlider]
    _labels: dict[str, Label]
    _dragging: set[str]

    def _ready(self) -> None:
        self._services = self.get_node("/root/GlobalSingleton")
        self._audio = self.get_node("/root/GlobalAudioManager")
        research = cast(CheckBox, self.get_node("%PromptForResearch"))
        research.set_pressed_no_signal(bool(self._services.call("GetResearchPrompt")))
        research.call("UpdateVisuals")
        self._count = cast(LineEdit, self.get_node("%AutosaveCount"))
        self._autosave = cast(CheckBox, self.get_node("%AutosaveToggle"))
        self.display_autosaves(int(self._services.call("GetAutosaveCount")))
        self._volumes = {}
        self._labels = {}
        self._dragging = set()
        for bus, name in SLIDERS.items():
            row = self.get_node("Background/Rows/AudioSection/" + name + "Row")
            slider = cast(HSlider, row.get_node(name))
            label = cast(Label, row.get_node(name + "Value"))
            self._volumes[bus] = slider
            self._labels[bus] = label
            value = int(self._audio.call("get_volume", bus))
            slider.set_value_no_signal(value)
            label.text = self.volume_text(value)

    def research_toggled(self, enabled: bool) -> None:
        self._services.call("SetResearchPrompt", enabled)

    def display_autosaves(self, value: int) -> None:
        enabled = value > 0
        self._count.visible = enabled
        self._count.text = str(value)
        self._autosave.set_pressed_no_signal(enabled)
        self._autosave.call("set_label", "Enable autosaving" + ("    #Saves to keep: " if enabled else ""))
        self._autosave.call("UpdateVisuals")

    def save_count(self, value: int) -> None:
        self.display_autosaves(int(self._services.call("SaveAutosaveCount", value)))

    def parsed_count(self) -> int:
        try:
            return int(str(self._count.text).strip())
        except ValueError:
            return int(self._services.call("DefaultAutosaveCount"))

    def autosave_toggled(self, enabled: bool) -> None:
        value = self.parsed_count()
        if enabled and value <= 0:
            value = int(self._services.call("DefaultAutosaveCount"))
        self.save_count(value if enabled else 0)

    def finish_edit(self) -> None:
        self.save_count(self.parsed_count())

    def submit_count(self, text: str) -> None:
        self.finish_edit()

    def volume_text(self, value: int) -> str:
        return str(value) + "%" if value else "Off"

    def volume_changed(self, value: float, bus: str) -> None:
        percent = int(value)
        self._labels[bus].text = self.volume_text(percent)
        if bus in self._dragging:
            self._audio.call('set_volume_percent', bus, percent)
        else:
            self._audio.call('save_volume', bus, percent)

    def drag_started(self, bus: str) -> None:
        self._dragging.add(bus)

    def drag_ended(self, changed: bool, bus: str) -> None:
        self._dragging.discard(bus)
        self._audio.call("save_volume", bus, int(self._volumes[bus].value))
        if bus in PREVIEWS:
            self._audio.call("play_sound", bus, PREVIEWS[bus])
