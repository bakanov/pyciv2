"""Civ III ambient-sound (.amb) files: MIDI-timed unit animation sound effects."""
from dataclasses import dataclass
from pathlib import Path

_HEADER_SIZE = 8  # 4-byte chunk tag + 4-byte size field

_PRGM = 0x6D677270  # "prgm"
_KMAP = 0x70616D6B  # "kmap"
_GLBL = 0x6C626C67  # "glbl"
_MTHD = 0x6468544D  # "MThd"
_MTRK = 0x6B72544D  # "MTrk"


@dataclass(frozen=True)
class Sfx:
    delay_start: float  # seconds before start playing
    wav_name: str
    speed_random: bool
    min_random_speed: int  # per cent increase/decrease
    max_random_speed: int
    volume_random: bool
    min_random_volume: int  # per cent of original 100%
    max_random_volume: int


@dataclass(frozen=True)
class _PrgmChunk:
    size: int
    index: int
    randomize_playback_speed: bool
    randomize_volume: bool
    max_random_speed: int
    min_random_speed: int
    max_random_volume: int
    min_random_volume: int
    effect_name: str
    var_name: str  # matches _KmapChunk.var_name


@dataclass(frozen=True)
class _KmapChunk:
    size: int  # not always accurate; e.g. GalleyAttack.amb
    var_name: str  # matches _PrgmChunk.var_name
    item_count: int
    data_size: int
    wav_file_name: str  # first item's name; the legacy reader reads only items[0]


@dataclass(frozen=True)
class _GlblChunk:
    size: int
    data_size: int


@dataclass(frozen=True)
class _MidiEvent:
    size: int
    time_delta: int


@dataclass(frozen=True)
class _TrackNameEvent(_MidiEvent):
    track_name: str


@dataclass(frozen=True)
class _SmpteOffsetEvent(_MidiEvent):
    frames_per_second: float
    hours: int
    minutes: int
    seconds: int
    frames: int
    sub_frames: int


@dataclass(frozen=True)
class _TimeSignatureEvent(_MidiEvent):
    numerator: int
    pow: int
    metronome_pulse: int
    num_32_notes_per_beat: int


@dataclass(frozen=True)
class _SetTempoEvent(_MidiEvent):
    microseconds_per_quarter_note: int


@dataclass(frozen=True)
class _NoteEvent(_MidiEvent):
    channel_number: int
    key: int
    velocity: int


@dataclass(frozen=True)
class _ControlChangeEvent(_MidiEvent):
    channel_number: int
    controller_number: int
    value: int


@dataclass(frozen=True)
class _ProgramChangeEvent(_MidiEvent):
    channel_number: int
    program_number: int


@dataclass
class _SoundTrack:
    track_name_event: _TrackNameEvent | None = None
    smpte_offset_event: _SmpteOffsetEvent | None = None  # only on the info track
    time_signature_event: _TimeSignatureEvent | None = None  # only on the info track
    set_tempo_event: _SetTempoEvent | None = None  # only on the info track
    control_change_events: tuple[_ControlChangeEvent, ...] = ()
    program_change_event: _ProgramChangeEvent | None = None
    note_on_event: _NoteEvent | None = None
    note_off_event: _NoteEvent | None = None

    def is_info_track(self) -> bool:
        return self.smpte_offset_event is not None


@dataclass(frozen=True)
class _MidiData:
    header_size: int  # 6 for standard midi files
    midi_format: int  # always 1 in Civ3
    track_count: int
    ticks_per_quarter_note: int
    sound_tracks: tuple[_SoundTrack, ...]


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def u8(self, offset: int) -> int:
        if not 0 <= offset < len(self.data):
            raise ValueError("Truncated AMB data")
        return self.data[offset]

    def i16be(self, offset: int) -> int:
        return int.from_bytes(self._take(offset, 2), "big", signed=True)

    def i32(self, offset: int) -> int:
        return int.from_bytes(self._take(offset, 4), "little", signed=True)

    def i32be(self, offset: int) -> int:
        return int.from_bytes(self._take(offset, 4), "big", signed=True)

    def i24be(self, offset: int) -> int:
        return int.from_bytes(self._take(offset, 3), "big")

    def _take(self, offset: int, count: int) -> bytes:
        end = offset + count
        if offset < 0 or end > len(self.data):
            raise ValueError("Truncated AMB data")
        return self.data[offset:end]

    def null_terminated(self, offset: int) -> str:
        end = offset
        while end < len(self.data) and self.data[end] != 0:
            end += 1
        if end >= len(self.data):
            raise ValueError("Unterminated AMB string")
        return self.data[offset:end].decode("utf-8", errors="replace")

    def variable_length(self, offset: int) -> tuple[int, int]:
        value = 0
        length = 0
        while True:
            byte = self.u8(offset + length)
            value |= byte & 0x7F
            if byte & 0x80:
                value <<= 7
                length += 1
            else:
                return length + 1, value


def _normalize_volume(volume: int) -> int:
    # MIDI bounds volume at 127; rescale to an even 100.
    return int(volume * (100 / 127))


def _normalize_speed(speed: int) -> int:
    # Speed 100 corresponds to roughly a 6% increase/decrease.
    return int(6 * (speed / 100))


def _parse_track_name(reader: _Reader, event_offset: int, time_delta: int) -> _TrackNameEvent:
    size = reader.u8(event_offset + 2)
    name = reader._take(event_offset + 3, size).decode("ascii", errors="replace")
    return _TrackNameEvent(size, time_delta, name)


def _parse_smpte_offset(reader: _Reader, event_offset: int, time_delta: int) -> _SmpteOffsetEvent:
    size = reader.u8(event_offset + 2)
    rate = reader.u8(event_offset + 3)
    fps = {(True, True): 30.0, (True, False): 29.97, (False, True): 25.0,
           (False, False): 24.0}[(bool(rate & 0x20), bool(rate & 0x40))]
    return _SmpteOffsetEvent(size, time_delta, fps, rate & 0x1F,
                             reader.u8(event_offset + 4), reader.u8(event_offset + 5),
                             reader.u8(event_offset + 6), reader.u8(event_offset + 7))


def _parse_time_signature(reader: _Reader, event_offset: int, time_delta: int) -> _TimeSignatureEvent:
    size = reader.u8(event_offset + 2)
    return _TimeSignatureEvent(size, time_delta, reader.u8(event_offset + 3),
                               reader.u8(event_offset + 4), reader.u8(event_offset + 5),
                               reader.u8(event_offset + 6))


def _parse_set_tempo(reader: _Reader, event_offset: int, time_delta: int) -> _SetTempoEvent:
    size = reader.u8(event_offset + 2)
    return _SetTempoEvent(size, time_delta, reader.i24be(event_offset + 3))


def _parse_sound_track(reader: _Reader, offset: int) -> tuple[_SoundTrack, int]:
    track_size = reader.i32be(offset + 4)
    offset += _HEADER_SIZE
    track_end = offset + track_size
    track = _SoundTrack()
    controls: list[_ControlChangeEvent] = []
    time_delta_offset = 0
    while offset < track_end:
        length, value = reader.variable_length(offset)
        event_offset = offset + length
        event_type = reader.u8(event_offset)
        event_id = reader.u8(event_offset + 1)
        time_delta = time_delta_offset + value
        advance = 0
        if event_type == 0xFF:
            if event_id == 0x2F:  # end of track; the legacy reader does not accumulate its delta
                offset += 4
                continue
            event: _MidiEvent
            if event_id == 0x03:
                event = track.track_name_event = _parse_track_name(reader, event_offset, time_delta)
            elif event_id == 0x51:
                event = track.set_tempo_event = _parse_set_tempo(reader, event_offset, time_delta)
            elif event_id == 0x54:
                event = track.smpte_offset_event = _parse_smpte_offset(reader, event_offset, time_delta)
            elif event_id == 0x58:
                event = track.time_signature_event = _parse_time_signature(reader, event_offset, time_delta)
            else:
                raise ValueError(f"Unknown AMB meta event id: {event_id:#x}")
            advance = event.size + 4
        else:
            high_nibble = event_type >> 4
            low_nibble = event_type & 0x0F
            if high_nibble == 0x8:
                track.note_off_event = _NoteEvent(length + 3, time_delta, low_nibble,
                                                  reader.u8(event_offset + 1), reader.u8(event_offset + 2))
                advance = length + 3
            elif high_nibble == 0x9:
                track.note_on_event = _NoteEvent(length + 3, time_delta, low_nibble,
                                                 reader.u8(event_offset + 1), reader.u8(event_offset + 2))
                advance = length + 3
            elif high_nibble == 0xB:
                controls.append(_ControlChangeEvent(length + 3, time_delta, low_nibble,
                                                    reader.u8(event_offset + 1), reader.u8(event_offset + 2)))
                advance = length + 3
            elif high_nibble == 0xC:
                track.program_change_event = _ProgramChangeEvent(length + 2, time_delta, low_nibble,
                                                                 reader.u8(event_offset + 1))
                advance = length + 2
            else:
                raise ValueError(f"Unknown AMB midi event type: {event_type:#x}")
        time_delta_offset += time_delta
        offset += advance
    track.control_change_events = tuple(controls)
    return track, track_end


def _parse(data: bytes) -> tuple[list[_PrgmChunk], list[_KmapChunk], _MidiData]:
    reader = _Reader(data)
    prgm_chunks: list[_PrgmChunk] = []
    kmap_chunks: list[_KmapChunk] = []
    midi: _MidiData | None = None
    tracks: list[_SoundTrack] = []
    offset = 0
    while offset < len(data):
        header = reader.i32(offset)
        if header == _PRGM:
            flags = reader.u8(offset + 12)
            effect_name = reader.null_terminated(offset + 36)
            var_name = reader.null_terminated(offset + 36 + len(effect_name.encode("utf-8")) + 1)
            prgm = _PrgmChunk(reader.i32(offset + 4), reader.i32(offset + 8),
                              bool(flags & 1), bool(flags & 2),
                              reader.i32(offset + 16), reader.i32(offset + 20),
                              reader.i32(offset + 24), reader.i32(offset + 28),
                              effect_name, var_name)
            prgm_chunks.append(prgm)
            offset += prgm.size + _HEADER_SIZE
        elif header == _KMAP:
            var_name = reader.null_terminated(offset + 20)
            base = offset + 20 + len(var_name.encode("utf-8")) + 1
            item_count = reader.i32(base)
            wav_name = reader.null_terminated(base + 20)
            item_size = 12 + len(wav_name.encode("utf-8")) + 1
            kmap = _KmapChunk(reader.i32(offset + 4), var_name, item_count,
                              reader.i32(base + 4), wav_name)
            kmap_chunks.append(kmap)
            # The legacy reader advances by the shared item size for every item.
            offset += 24 + len(var_name.encode("utf-8")) + 1 + _HEADER_SIZE + item_count * item_size
        elif header == _GLBL:
            glbl = _GlblChunk(reader.i32(offset + 4), reader.i32(offset + 8))
            offset += glbl.size + _HEADER_SIZE
        elif header == _MTHD:
            midi = _MidiData(reader.i32be(offset + 4), reader.i16be(offset + 8),
                             reader.i16be(offset + 10), reader.i16be(offset + 12), ())
            offset += 14
        elif header == _MTRK:
            track, offset = _parse_sound_track(reader, offset)
            tracks.append(track)
        else:
            raise ValueError(f"Unknown AMB chunk header: {header:#x} at offset {offset}")
    if midi is None:
        raise ValueError("AMB file has no MThd section")
    return prgm_chunks, kmap_chunks, _MidiData(midi.header_size, midi.midi_format,
                                               midi.track_count, midi.ticks_per_quarter_note,
                                               tuple(tracks))


def parse_amb(data: bytes, *, name: str = "") -> tuple[Sfx, ...]:
    """Decode an .amb file's timed sound effects. `name` enables legacy broken-file fixes."""
    prgm_chunks, kmap_chunks, midi = _parse(data)
    info_track = next((track for track in midi.sound_tracks if track.is_info_track()), None)
    if info_track is None or info_track.set_tempo_event is None:
        raise ValueError("No AMB info track found")
    seconds_per_quarter = info_track.set_tempo_event.microseconds_per_quarter_note / 1_000_000
    seconds_per_tick = seconds_per_quarter / midi.ticks_per_quarter_note if midi.ticks_per_quarter_note > 0 else 0.0

    sound_effects: list[Sfx] = []
    # Skip the first track: it carries tempo/timing info, not a sound.
    for index, track in enumerate(midi.sound_tracks[1:]):
        if track.note_on_event is None or track.note_off_event is None:
            continue
        # Some files have fewer prgm/kmap chunks than sound tracks; the legacy
        # reader crashes on these, but its missing-wav handling shows the intent
        # is to skip sounds without data, so treat a missing chunk as no wav.
        prgm = prgm_chunks[index] if index < len(prgm_chunks) else None
        wav_name = kmap_chunks[index].wav_file_name if index < len(kmap_chunks) else ""
        if not wav_name:
            # Correct some known broken .amb files.
            if name.endswith("ArcherRun.amb") and index == 2:
                wav_name = "ArchRunBreath1.wav"
            elif name.endswith("ArcherRun.amb") and index == 3:
                wav_name = "ArchRunBreath2.wav"
            else:
                continue
        if prgm is None:
            continue
        sound_effects.append(Sfx(
            delay_start=track.note_on_event.time_delta * seconds_per_tick,
            wav_name=wav_name,
            speed_random=prgm.randomize_playback_speed,
            min_random_speed=_normalize_speed(prgm.min_random_speed),
            max_random_speed=_normalize_speed(prgm.max_random_speed),
            volume_random=prgm.randomize_volume,
            min_random_volume=_normalize_volume(prgm.min_random_volume),
            max_random_volume=_normalize_volume(prgm.max_random_volume),
        ))
    sound_effects.sort(key=lambda effect: effect.delay_start)
    return tuple(sound_effects)


def read_amb(path: Path) -> tuple[Sfx, ...]:
    if path.suffix.lower() != ".amb":
        raise ValueError(f"Only .amb files are supported: {path}")
    return parse_amb(path.read_bytes(), name=path.name)
