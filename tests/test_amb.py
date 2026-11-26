import struct
import unittest

from openciv3.amb import parse_amb


def prgm(index, *, random_speed=False, random_volume=False, max_speed=0, min_speed=0,
         max_volume=0, min_volume=0, effect='Effect', var='var'):
    flags = (1 if random_speed else 0) | (2 if random_volume else 0)
    body = struct.pack('<iB3x', index, flags)
    body += struct.pack('<iiii', max_speed, min_speed, max_volume, min_volume)
    body += b'\xfa\x00\x00\x00'  # early chunk terminator
    body += effect.encode() + b'\x00' + var.encode() + b'\x00'
    return b'prgm' + struct.pack('<i', len(body)) + body


def kmap(var, wav, *, item_count=1):
    body = struct.pack('<B3x', 0) + struct.pack('<ii', 0, 0)
    body += var.encode() + b'\x00'
    body += struct.pack('<ii', item_count, 0)
    for _ in range(item_count):
        body += struct.pack('<iii', 0, 0, 0) + wav.encode() + b'\x00'
    body += b'\xfa\x00\x00\x00'
    return b'kmap' + struct.pack('<i', len(body)) + body


def glbl():
    body = struct.pack('<iii', 0, 0, 0) + b'\xcd\xcd\xcd\xcd'
    return b'glbl' + struct.pack('<i', len(body)) + body


def mthd(track_count, *, ticks=96, fmt=1):
    return b'MThd' + struct.pack('>iHHH', 6, fmt, track_count, ticks)


def varlen(value):
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.insert(0, (value & 0x7F) | 0x80)
        value >>= 7
    return bytes(out)


def meta(event_id, payload, delta=0):
    return varlen(delta) + bytes((0xFF, event_id, len(payload))) + payload


def note(kind, key, velocity, channel=0, delta=0):
    return varlen(delta) + bytes((kind << 4 | channel, key, velocity))


def end_track(delta=0):
    return varlen(delta) + b'\xff\x2f\x00'


def mtrk(events):
    body = b''.join(events)
    return b'MTrk' + struct.pack('>i', len(body)) + body


def info_track(*, microseconds=500000, fps_bits=0x60):
    return mtrk([
        meta(0x03, b'Info'),
        meta(0x54, bytes((fps_bits, 0, 0, 0, 0))),
        meta(0x58, bytes((4, 2, 24, 8))),
        meta(0x51, microseconds.to_bytes(3, 'big')),
        end_track(),
    ])


def sound_track(name, delay_ticks, *, channel=0):
    return mtrk([
        meta(0x03, name.encode()),
        note(0x9, 60, 100, channel, delta=delay_ticks),
        note(0x8, 60, 0, channel),
        end_track(),
    ])


def amb_file(*, prgms, kmaps, tracks, ticks=96):
    return (b''.join(prgms) + b''.join(kmaps) + glbl() + mthd(len(tracks) + 1, ticks=ticks)
            + info_track() + b''.join(tracks))


class AmbTests(unittest.TestCase):
    def test_parses_timed_sound_effects_with_normalized_ranges(self):
        data = amb_file(
            prgms=[prgm(1, random_speed=True, random_volume=True, max_speed=200, min_speed=-200,
                        max_volume=127, min_volume=75, var='a'),
                   prgm(2, var='b')],
            kmaps=[kmap('a', 'Foot1.wav'), kmap('b', 'Foot2.wav')],
            tracks=[sound_track('one', 48), sound_track('two', 96)],
        )
        effects = parse_amb(data)
        self.assertEqual(len(effects), 2)
        first, second = effects
        self.assertEqual(first.wav_name, 'Foot1.wav')
        self.assertAlmostEqual(first.delay_start, 0.25)  # 48 ticks * (0.5s / 96)
        self.assertTrue(first.speed_random)
        self.assertEqual((first.min_random_speed, first.max_random_speed), (-12, 12))
        self.assertTrue(first.volume_random)
        self.assertEqual((first.min_random_volume, first.max_random_volume), (59, 100))
        self.assertEqual(second.wav_name, 'Foot2.wav')
        self.assertAlmostEqual(second.delay_start, 0.5)
        self.assertFalse(second.speed_random)

    def test_effects_are_sorted_by_delay(self):
        data = amb_file(
            prgms=[prgm(1, var='a'), prgm(2, var='b')],
            kmaps=[kmap('a', 'Late.wav'), kmap('b', 'Early.wav')],
            tracks=[sound_track('one', 96), sound_track('two', 12)],
        )
        self.assertEqual([e.wav_name for e in parse_amb(data)], ['Early.wav', 'Late.wav'])

    def test_info_track_frame_rates_parse(self):
        for fps_bits in (0x00, 0x20, 0x40, 0x60):  # 24, 29.97, 25, 30 fps
            data = amb_file(prgms=[prgm(1, var='a')], kmaps=[kmap('a', 'A.wav')],
                            tracks=[sound_track('one', 1)])
            data = data.replace(meta(0x54, bytes((0x60, 0, 0, 0, 0))),
                                meta(0x54, bytes((fps_bits, 0, 0, 0, 0))), 1)
            self.assertEqual(len(parse_amb(data)), 1)

    def test_missing_wav_uses_archer_run_fix_or_skips(self):
        data = amb_file(
            prgms=[prgm(i, var=f'v{i}') for i in range(4)],
            kmaps=[kmap('v0', 'Run1.wav'), kmap('v1', 'Run2.wav'), kmap('v2', ''), kmap('v3', '')],
            tracks=[sound_track('a', 1), sound_track('b', 2), sound_track('c', 3), sound_track('d', 4)],
        )
        self.assertEqual([e.wav_name for e in parse_amb(data)], ['Run1.wav', 'Run2.wav'])
        fixed = parse_amb(data, name='ArcherRun.amb')
        self.assertEqual([e.wav_name for e in fixed],
                         ['Run1.wav', 'Run2.wav', 'ArchRunBreath1.wav', 'ArchRunBreath2.wav'])

    def test_tracks_without_chunks_are_skipped(self):
        # Some files have more sound tracks than prgm/kmap chunks; skip the extras.
        data = amb_file(
            prgms=[prgm(1, var='a')],
            kmaps=[kmap('a', 'Only.wav')],
            tracks=[sound_track('one', 1), sound_track('two', 2), sound_track('three', 3)],
        )
        self.assertEqual([e.wav_name for e in parse_amb(data)], ['Only.wav'])

    def test_rejects_unknown_chunk_and_missing_info_track(self):
        with self.assertRaises(ValueError):
            parse_amb(b'XXXX' + bytes(32))
        no_info = (prgm(1, var='a') + kmap('a', 'A.wav') + glbl() + mthd(2)
                   + sound_track('one', 1) + sound_track('two', 2))
        with self.assertRaises(ValueError):
            parse_amb(no_info)

    def test_rejects_truncated_data(self):
        data = amb_file(prgms=[prgm(1, var='a')], kmaps=[kmap('a', 'A.wav')],
                        tracks=[sound_track('one', 1)])
        with self.assertRaises(ValueError):
            parse_amb(data[:len(data) // 2])


if __name__ == '__main__':
    unittest.main()
