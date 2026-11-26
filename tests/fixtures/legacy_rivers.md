# Legacy river reference vectors

Generated once with .NET 8 from unchanged `MapGenerator.cs` methods:
`AddRivers`, `flowRiver`, `setRiverFlags`, `calculateRiverDescentScore`,
`FindPotentialRiverSources`, and `AddFloodPlains`. Cardinal crossings use
unchanged `Tile.UpdateCardinalRiverFlags` and `CrossesRiverAtCorner` methods.
Original `HeightMap` and `MapGenNoise` provide the height field. A temporary
harness supplied terrain data, tile properties and staggered neighbor lookup.
The resulting fixture tests require no .NET runtime.

MapGenerator SHA-256:
`bcb71704a072515be4a42a3658ffeff014fa1a2522a8c4bcaa4f9ead4b81de84`.

Maps are 80 by 60 with wrapping on both axes. Tiles are row ordered.
Base terrain is ocean where x < 8 or x > 72, otherwise desert where
`(x + 3*y) % 9 == 0`, otherwise grassland. Land overlays are hills where
`(x + 5*y) % 17 == 0`, otherwise the base terrain. Both seed 0 and
Int32.MaxValue are tested with each ocean-coverage setting (60, 70, 80).

`sha` hashes three bytes per tile: all eight river-crossing flags, base terrain,
and overlay terrain after flood-plain conversion. Counts record riverside tiles
and flood plains. The port preserves the original neighbor-minus-current height
score, tie order, depth limit and branching RNG order.

Unwrapped boundaries are tested separately for repeatability and reciprocal
edges. Unlike the original code, the Python port never mutates a shared missing
tile sentinel; off-map neighbors have no river flags. These fixtures deliberately
use wrapping to compare river decisions without the original sentinel's state
leaking between cases.
