# Legacy map RNG and elevation reference

`legacy_elevation.json` was generated with .NET SDK 8.0.134 on Linux x86_64.
The tests consume stored constants and do not require .NET.

Random vectors use System.Random(seed) for seeds 0, 1, -1, 12345,
Int32.MaxValue and Int32.MinValue. Each generator makes 30 calls each to
Next(), Next(100), NextDouble(), and Next(Int32.MinValue, Int32.MaxValue),
in that order, preserving the intervening state transitions.

Elevation vectors run the unmodified AddHillsAndMountains method extracted
from MapGenerator.cs, together with the original HeightMap and OpenSimplex
classes. A minimal map adapter supplies an 80x60 staggered grid, horizontal
wrapping, no vertical wrapping and the eight rank-one neighbors. Base and
initial overlay terrain are ocean (13) where (x + 3*y) % 7 == 0 and grassland
(2) elsewhere. The fixture covers seeds 0 and Int32.MaxValue with all three
world ages. Each case records SHA-256 of row-ordered overlay indices and
terrain counts. The lightweight adapter only provides topology and terrain
identity; the legacy method performs all elevation and random decisions.

MapGenerator.cs SHA-256 at extraction: `bcb71704a072515be4a42a3658ffeff014fa1a2522a8c4bcaa4f9ead4b81de84`
