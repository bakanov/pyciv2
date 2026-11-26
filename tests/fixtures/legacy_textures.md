# Legacy texture assignment vectors

Generated once with .NET 8 using the unchanged `TerrainTextureFiles.cs` class.
Source SHA-256: `4091bd19f40fa6bd7ee7f22da56619a35015ac6041ac80f0414a2534c56caacb`.
A temporary harness supplied the tile, terrain and map data structures.

For each seed, one System.Random instance serves all 4096 N/NW/NE/center
combinations from the Cartesian product of `(0,1,2,3,4,11,12,13)` in that order.
Each combination is submitted as a one-tile map to the original assignment
method. Successful results append sheet and index as little-endian Int32s;
exceptions append (-1,-1). `sha` hashes the complete result stream and `errors`
counts unsupported junctions. Flood plains are included separately from desert
to verify normalization. Both seeds happen to give identical random variants
for the two all-sea/all-ocean cases in this stream.

The fixture tests need no .NET runtime. Additional tests cover map-edge coast
fallbacks, full-water variant diversity, metadata preservation and generated
landforms after elevation and biome assignment.
