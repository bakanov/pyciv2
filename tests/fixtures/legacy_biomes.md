# Legacy biome reference vectors

Generated once using .NET 8 and the unchanged methods from
`C7Engine/MapGenerator.cs`: `SplitContinentsIntoPotentialBiomes`,
`RandomWalkAndAssignBiomeId`, `SemiRandomFloodFillExpansion`, `AssignBiomes`,
and `FillBiomeRegion`. The original `HeightMap` and `MapGenNoise` classes
provided the temperature fields. The temporary harness supplied only the
terrain and map data structures and staggered neighbor lookup; it did not
reimplement biome decisions. No .NET runtime is required by the tests.

Source MapGenerator SHA-256:
`bcb71704a072515be4a42a3658ffeff014fa1a2522a8c4bcaa4f9ead4b81de84`.

Each world is 80 by 60, wrapped horizontally, not vertically, in row order.
Base terrain is ocean when `(x + 3*y) % 7 == 0`, otherwise grassland.
For land, overlay is hills when `(x + 5*y) % 11 == 0`, otherwise mountains
when `(x + 7*y) % 13 == 0`, otherwise volcano when `(x + 9*y) % 23 == 0`,
otherwise unassigned. Python represents that last case as grassland before
biome generation, tracking assignment separately. Seeds are 0 and Int32.MaxValue;
all three temperatures and climates are covered (18 outputs).

`regions_sha` hashes little-endian signed Int32 region IDs in tile order,
including -1 for water and elevated tiles. `sha` hashes alternating base and
overlay terrain-index bytes in tile order after biome assignment and tundra
transition cleanup. All fixtures are produced by the reference, not by Python.

The compatible shuffle follows the forward Fisher–Yates loop in the
[.NET 8 source](https://github.com/dotnet/runtime/blob/v8.0.0/src/libraries/System.Private.CoreLib/src/System/Random.cs).
