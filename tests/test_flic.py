from pathlib import Path
import os
import struct
import unittest

from openciv3.flic import Flic


def chunk(kind, payload):
    return struct.pack('<IH', len(payload) + 6, kind) + payload


def frame(*chunks):
    return struct.pack('<IHH8x', 16 + sum(map(len, chunks)), 0xF1FA, len(chunks)) + b''.join(chunks)


def file_bytes(frames, width=5, height=3, directions=0, per_direction=0):
    data = bytearray(128)
    struct.pack_into('<I6H', data, 0, 128 + sum(map(len, frames)), 0xAF12, len(frames), width, height, 8, 0)
    struct.pack_into('<I', data, 80, 128)
    struct.pack_into('<6H', data, 96, directions, per_direction, 10, 20, 240, 240)
    return bytes(data) + b''.join(frames)


class FlicTests(unittest.TestCase):
    def test_full_frame_delta_row_skip_odd_pixel_and_inheritance(self):
        initial = frame(chunk(16, bytes(range(15))))
        delta = struct.pack('<HHHH', 1, 0xFFFF, 0x8009, 1) + bytes((0, 0xFE, 22, 23))
        decoded = Flic.decode(file_bytes([initial, frame(chunk(7, delta)), frame()]))
        expected = bytes((0,1,2,3,4,22,23,22,23,9,10,11,12,13,14))
        self.assertEqual(decoded.animations[0], (bytes(range(15)), expected, expected))
        self.assertEqual((decoded.offset_left, decoded.offset_top, decoded.original_width), (10,20,240))

    def test_byte_runs_and_ring_frames(self):
        run = chunk(15, bytes((2, 3, 9, 0xFE, 5, 6)))
        black = chunk(13, b'')
        decoded = Flic.decode(file_bytes([frame(run), frame(black), frame(black), frame(run)],
                                        height=1, directions=2, per_direction=1))
        self.assertEqual(decoded.animations, ((bytes((9,9,9,5,6)),), (bytes(5),)))

    def test_palette_packets_and_original_export_sentinel(self):
        palette = struct.pack('<H', 2) + bytes((2,1,10,20,30,1,1,40,50,60))
        malformed_size = struct.pack('<IH', 0xCDCDCDCD, 4) + palette
        decoded = Flic.decode(file_bytes([frame(malformed_size)]))
        self.assertEqual(decoded.palette[6:15], bytes((10,20,30,0,0,0,40,50,60)))

    def test_following_directions_can_omit_the_advertised_palette(self):
        palette = chunk(4, bytes((1, 0, 0, 1, 10, 20, 30)))
        run = chunk(15, bytes((1, 5, 0)))
        reused = bytearray(frame(run))
        struct.pack_into('<H', reused, 6, 2)
        data = file_bytes([frame(run, palette), frame(), bytes(reused), frame()],
                          height=1, directions=2, per_direction=1)
        decoded = Flic.decode(data)
        self.assertEqual(decoded.animations, ((bytes(5),), (bytes(5),)))
        self.assertEqual(decoded.palette[:3], bytes((10, 20, 30)))
        without_palette = [frame(run), frame(), bytes(reused), frame()]
        with self.assertRaisesRegex(ValueError, 'Truncated FLC data'):
            Flic.decode(file_bytes(without_palette, height=1, directions=2, per_direction=1))

    def test_reject_truncation_overflow_and_unknown_chunks(self):
        valid = file_bytes([frame(chunk(16, bytes(15)))])
        for data in (valid[:-1], file_bytes([frame(chunk(15, bytes((1,6,9))))], height=1),
                     file_bytes([frame(chunk(99,b''))]), file_bytes([frame(chunk(7, b'\x01\x00'))])):
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    Flic.decode(data)

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_real_tank_animations(self):
        root = Path(os.environ['OPENCIV3_TEST_MEDIA']) / 'Art/units/Tank'
        for name, count in (('Default',5), ('Run',14), ('AttackA',20), ('Death',15), ('Fidget',10)):
            with self.subTest(name=name):
                decoded = Flic.decode((root / f'Tank{name}.flc').read_bytes())
                self.assertEqual(len(decoded.animations),8)
                for animation in decoded.animations:
                    self.assertEqual(len(animation),count)
                    self.assertTrue(all(len(pixels)==decoded.width*decoded.height for pixels in animation))
