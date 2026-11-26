# Legacy resource-placement reference vectors

Produced once with .NET 8 using unchanged resource-placement methods from
`C7Engine/MapGenerator.cs`, from `AddResources` through
`CalculateBonusResourceTerrainScores`. Source SHA-256:
`bcb71704a072515be4a42a3658ffeff014fa1a2522a8c4bcaa4f9ead4b81de84`.
A temporary harness supplied terrain/resource objects, neighbors, continents,
and rank-distance membership; placement decisions remained in the original code.
Fixture tests do not require .NET.

Worlds are 80 by 60, wrapped on both axes, with row-ordered tiles. Continent
IDs are 0 at x < 32, 1 at 32 <= x < 48, and 2 at x >= 48. Base terrains are
respectively grassland (2), coast (11), and plains (1). On land, overlays are
forest (7) when `(x + 3*y) % 7 == 0`, otherwise mountains (6) when
`(x + 5*y) % 11 == 0`, otherwise the base terrain. All resources start absent.

Resources 0–6 have categories luxury, luxury, strategic, strategic, bonus,
bonus, bonus, and appearance ratios 0, 100, 150, 0, 0, 0, 0. Terrain permissions:
plains/grassland allow 0,2,4; mountains allow 2; forest allows 0,1; coast allows
3,5; other terrains allow none. Resource 6 cannot be placed. Workable rank is 2.
Cases use seeds 0 and Int32.MaxValue, each with 4 and 12 civilizations.

`sha` hashes signed little-endian Int32 resource indices in tile order;
`counts` records final counts for each of the seven resources. The reference
preserves the original clustering behavior, including repeated selection of
the same neighbor counting as another placement attempt. Bonus placement
checks occupation, while luxury/strategic placement retains the original
neighbor/spacing checks and ordering. Target counts are therefore not promises
of final distinct resource counts.
