import json
import math

from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.AudioServer import AudioServer
from py4godot.classes.AudioStream import AudioStream
from py4godot.classes.AudioStreamMP3 import AudioStreamMP3
from py4godot.classes.AudioStreamOggVorbis import AudioStreamOggVorbis
from py4godot.classes.AudioStreamPlayer import AudioStreamPlayer
from py4godot.classes.AudioStreamWAV import AudioStreamWAV
from py4godot.classes.FileAccess import FileAccess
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
    _streams: dict[str, AudioStream]
    _music: AudioStreamPlayer
    _channels: dict[str, list[AudioStreamPlayer]]

    def _ready(self) -> None:
        self._services = self.get_node("/root/GlobalSingleton")
        self._channels = {bus: [] for bus in POLYPHONY}
        self._music = cast(AudioStreamPlayer, self.get_node("MusicPlayer"))
        self.reload_catalog()
        for bus in VOLUME_KEYS:
            self.set_volume_percent(bus, self.get_volume(bus))

    def _exit_tree(self) -> None:
        self.stop_music()
        for players in self._channels.values():
            for player in players:
                player.stop()
        self._channels.clear()
        self._streams.clear()

    def reload_catalog(self) -> None:
        self.stop_music()
        for players in self._channels.values():
            for player in players:
                player.stop()
                player.queue_free()
            players.clear()
        self._streams = {}
        self._paths = json.loads(str(self._services.call("GetAudioCatalog")))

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

    def load_stream(self, relative_path: str) -> AudioStream | None:
        if not relative_path:
            return None
        if relative_path in self._streams:
            return self._streams[relative_path]
        path = str(self._services.call("ResolveAudioFile", relative_path))
        if not path:
            return None
        extension = path.lower()
        if extension.endswith(".wav"):
            stream = AudioStreamWAV.load_from_file(path)
        elif extension.endswith(".mp3"):
            stream = AudioStreamMP3.new()
            stream.data = FileAccess.get_file_as_bytes(path)
            if stream.get_length() <= 0:
                return None
            stream.loop = True
        elif extension.endswith(".ogg") or extension.endswith(".oga"):
            stream = AudioStreamOggVorbis.load_from_file(path)
            if stream:
                stream.loop = True
        else:
            raise ValueError("Unsupported audio file: " + relative_path)
        if stream:
            self._streams[relative_path] = stream
        return stream

    def play_music(self, key: str) -> None:
        stream = self.load_stream(self.resolve_key(key))
        if stream:
            self.stop_music()
            self._music.stream = stream
            self._music.play()

    def stop_music(self) -> None:
        self._music.stop()

    def play_sound(self, bus: str, key: str) -> None:
        self.play_path(bus, self.resolve_key(key))

    def play_path(self, bus: str, path: str) -> None:
        stream = self.load_stream(path)
        if stream is None:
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
            player.stop()
        players.append(player)
        player.stream = stream
        player.play()
