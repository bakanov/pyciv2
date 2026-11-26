"""PKWARE DCL decompression, translated from the OpenCiv3 Blast decoder."""

# Translation to managed C# of blast.c/h, published by Mark Adler. The copyright notice
# for the C implementation is included below. This implementation varies from the C
# original.
# 
# Any part of this implementation that is not covered by the original
# notice is Copyright (c) 2012 James Telfer, and is released under the Apache 2.0 license:
# see http://www.apache.org/licenses/LICENSE-2.0.html.
# 
# It should be noted that this algorithm was originally implemented by
# PKWare, and while there was no reference to their implementation
# there may be portions that come under patents originating from that
# company.
# 
# The license terms do not and cannot cover any part of this work that
# is covered by patent claims of any other entity.
# 
# 
# https://github.com/madler/zlib/blob/master/contrib/blast/
# blast.c
# 
# Copyright (C) 2003 Mark Adler
# version 1.1, 16 Feb 2003
# 
# This software is provided 'as-is', without any express or implied
# warranty.  In no event will the author be held liable for any damages
# arising from the use of this software.
# 
# Permission is granted to anyone to use this software for any purpose,
# including commercial applications, and to alter it and redistribute it
# freely, subject to the following restrictions:
# 
# 1. The origin of this software must not be misrepresented; you must not
#     claim that you wrote the original software. If you use this software
#     in a product, an acknowledgment in the product documentation would be
#     appreciated but is not required.
# 2. Altered source versions must be plainly marked as such, and must not be
#     misrepresented as being the original software.
# 3. This notice may not be removed or altered from any source distribution.
# 
# Mark Adler    madler@alumni.caltech.edu

LITERAL_LENGTHS = (11, 124, 8, 7, 28, 7, 188, 13, 76, 4, 10, 8, 12, 10, 12, 10, 8, 23, 8,
    9, 7, 6, 7, 8, 7, 6, 55, 8, 23, 24, 12, 11, 7, 9, 11, 12, 6, 7, 22, 5,
    7, 24, 6, 11, 9, 6, 7, 22, 7, 11, 38, 7, 9, 8, 25, 11, 8, 11, 9, 12,
    8, 12, 5, 38, 5, 38, 5, 11, 7, 5, 6, 21, 6, 10, 53, 8, 7, 24, 10, 27,
    44, 253, 253, 253, 252, 252, 252, 13, 12, 45, 12, 45, 12, 61, 12, 45,
    44, 173,)

LENGTH_LENGTHS = (2, 35, 36, 53, 38, 23,)

DISTANCE_LENGTHS = (2, 20, 53, 230, 247, 151, 248,)

BASE = (3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264)
EXTRA = (0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8)


Codebook = dict[tuple[int, int], int]


class _Bits:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.position = 0
        self.buffer = 0
        self.count = 0

    def take(self, width: int) -> int:
        while self.count < width:
            if self.position == len(self.data):
                raise ValueError("Truncated DCL stream")
            self.buffer |= self.data[self.position] << self.count
            self.position += 1
            self.count += 8
        value = self.buffer & ((1 << width) - 1)
        self.buffer >>= width
        self.count -= width
        return value


def _codebook(compact: tuple[int, ...]) -> Codebook:
    lengths = [item & 15 for item in compact for _ in range(1 + (item >> 4))]
    book: Codebook = {}
    code = 0
    for width in range(1, max(lengths) + 1):
        code <<= 1
        for symbol, length in enumerate(lengths):
            if length == width:
                book[width, code] = symbol
                code += 1
    return book


LITERALS = _codebook(LITERAL_LENGTHS)
LENGTHS = _codebook(LENGTH_LENGTHS)
DISTANCES = _codebook(DISTANCE_LENGTHS)


def _symbol(bits: _Bits, book: Codebook) -> int:
    code = 0
    for width in range(1, 14):
        code = (code << 1) | (bits.take(1) ^ 1)
        symbol = book.get((width, code))
        if symbol is not None:
            return symbol
    raise ValueError("Invalid DCL Huffman code")


def decompress(data: bytes) -> bytes:
    """Decode one or more concatenated, byte-aligned DCL streams."""
    bits = _Bits(data)
    output = bytearray()
    while True:
        coded = bits.take(8)
        dictionary_bits = bits.take(8)
        if coded > 1 or dictionary_bits not in (4, 5, 6):
            raise ValueError("Invalid DCL header")
        start = len(output)
        while True:
            if not bits.take(1):
                output.append(_symbol(bits, LITERALS) if coded else bits.take(8))
                continue
            symbol = _symbol(bits, LENGTHS)
            length = BASE[symbol] + bits.take(EXTRA[symbol])
            if length == 519:
                break
            width = 2 if length == 2 else dictionary_bits
            distance = (_symbol(bits, DISTANCES) << width) + bits.take(width) + 1
            if distance > len(output) - start:
                raise ValueError("DCL reference before start of stream")
            pattern = output[-distance:][:length]
            repeats, remainder = divmod(length, len(pattern))
            output.extend(pattern * repeats + pattern[:remainder])
        if bits.position == len(data):
            return bytes(output)
        bits.buffer = bits.count = 0
