import json
import math

from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.AudioServer import AudioServer
from py4godot.classes.AudioStreamPlayer import AudioStreamPlayer
from py4godot.classes.Node import Node


VOLUME_KEYS: dict[str, str] = {
    "Master": "MasterVolume", "Music": "MusicVolume", "Sfx": "SfxAudioVolume",
    "UI": "UiAudioVolume", "Ambience": "AmbienceAudioVolume",
}
POLYPHONY = {"Sfx": 32, "UI": 8, "Ambience": 8}


@gdclass
class AudioManager(Node):
    _services: Node
    _paths: dict[str, str]
    _music: AudioStreamPlayer
    _channels: dict[str, list[AudioStreamPlayer]]

    def _ready(self) -> None:
        self._services = self.get_node("/root/GlobalSingleton")
        self._channels = {bus: [] for bus in POLYPHONY}
        self._music = cast(AudioStreamPlayer, self.get_node("MusicPlayer"))
        self.reload_catalog()
        for bus in VOLUME_KEYS:
            self.set_volume_percent(bus, self.get_volume(bus))
        self._music.call("handle_main_window_close")

    def _exit_tree(self) -> None:
        self.stop_music()
        for players in self._channels.values():
            for player in players:
                self._music.call("stop_stream", player)
        self._channels.clear()
        self._music.call("clear_streams")

    def reload_catalog(self) -> None:
        self.clear_playback()
        self._paths = json.loads(str(self._services.call("GetAudioCatalog")))

    def clear_playback(self) -> None:
        self.stop_music()
        for players in self._channels.values():
            for player in players:
                self._music.call("stop_stream", player)
                player.queue_free()
            players.clear()
        self._music.call("clear_streams")

    def request_quit(self) -> None:
        # The native handler calls clear_playback back on this Python node.
        self._music.call_deferred("request_quit")

    def get_volume(self, bus: str) -> int:
        if bus not in VOLUME_KEYS:
            return -1
        return int(self._services.call("ReadAudioVolume", VOLUME_KEYS[bus]))

    def set_volume_percent(self, bus: str, volume: int) -> None:
        index = AudioServer.instance().get_bus_index(bus)
        if index < 0:
            return
        value = max(0, min(100, volume))
        AudioServer.instance().set_bus_mute(index, value == 0)
        if value:
            AudioServer.instance().set_bus_volume_db(index, 20.0 * math.log10(value / 100.0))

    def save_volume(self, bus: str, volume: int) -> None:
        if bus in VOLUME_KEYS:
            value = max(0, min(100, volume))
            self._services.call("SaveAudioVolume", VOLUME_KEYS[bus], value)
            self.set_volume_percent(bus, value)

    def resolve_key(self, key: str) -> str:
        return self._paths.get(key, "")

    def cache_path(self, relative_path: str) -> str:
        if not relative_path:
            return ""
        path = str(self._services.call("ResolveAudioFile", relative_path))
        # Scenario overlays can resolve the same relative path to different files.
        return path if path and self._music.call("cache_stream", path) else ""

    def play_music(self, key: str) -> None:
        path = self.cache_path(self.resolve_key(key))
        if path:
            self.stop_music()
            self._music.call("play_cached", path, self._music)

    def stop_music(self) -> None:
        self._music.call("stop_stream", self._music)

    def play_sound(self, bus: str, key: str) -> None:
        self.play_path(bus, self.resolve_key(key))

    def play_path(self, bus: str, path: str) -> None:
        self.play_sample(bus, path, 1.0, 0.0)

    def play_sample(self, bus: str, path: str, pitch_scale: float, volume_db: float) -> None:
        filename = self.cache_path(path)
        if not filename:
            return
        players = self._channels.get(bus)
        if players is None:
            return
        player = next((slot for slot in players if not slot.playing), None)
        if player is not None:
            players.remove(player)
        elif len(players) < POLYPHONY[bus]:
            player = AudioStreamPlayer.new()
            player.bus = bus
            self.add_child(player)
        else:
            player = players.pop(0)
            self._music.call("stop_stream", player)
        players.append(player)
        player.pitch_scale = pitch_scale
        player.volume_db = volume_db
        self._music.call("play_cached", filename, player)
