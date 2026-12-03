// Match the current terrain atlas rules while the checked-in transpilation is refreshed separately.

fn terrain_feature_sprite_snapshot(
    world: &py__openciv3__world__WorldMap,
    tile: &py__openciv3__world__Tile,
    known: Option<&indexmap::IndexMap<(i64, i64), i64>>,
) -> rt::Result<Option<py__openciv3__terrain_features__FeatureSprite>> {
    type Sprite = py__openciv3__terrain_features__FeatureSprite;
    const HILLY: [i64; 3] = [5, 6, 10];
    let terrain = tile.overlay_terrain;
    if terrain == 2 && py__openciv3__world__Tile__bonus_grassland(tile)? {
        return Ok(Some(Sprite {
            texture: "terrain.tnt".into(),
            column: 0,
            row: 3,
            height: 64,
            offset_y: -32,
            layer: 3,
        }));
    }
    if !matches!(terrain, 5..=10) {
        return Ok(None);
    }

    let mut small = false;
    let mut neighbor_terrain = [-1; 4];
    for (index, (dx, dy)) in [(-1, -1), (1, -1), (-1, 1), (1, 1)].into_iter().enumerate() {
        if let Some(neighbor) =
            py__openciv3__world__WorldMap__tile_at(world, tile.x + dx, tile.y + dy)?
        {
            small |= py__openciv3__hydrology__is_water(&neighbor)?;
            neighbor_terrain[index] = match known {
                Some(known) => known
                    .get(&(neighbor.x, neighbor.y))
                    .copied()
                    .unwrap_or(neighbor.base_terrain),
                None => neighbor.overlay_terrain,
            };
        }
    }

    let size = if small { "small" } else { "large" };
    let sprite = match terrain {
        7 | 8 | 9 => {
            let (texture, columns, offset_y, layer) = match terrain {
                8 => (
                    format!("terrain.jungle.{size}"),
                    if small { 6 } else { 4 },
                    -56,
                    0,
                ),
                9 => (
                    format!("terrain.marsh.{size}"),
                    if small { 5 } else { 4 },
                    -32,
                    1,
                ),
                _ if tile.bonuses & (1 << 5) != 0 => {
                    let ground = match tile.base_terrain {
                        2 => "forest",
                        1 => "plains",
                        _ => "tundra",
                    };
                    (format!("terrain.pine.{ground}"), 6, -56, 0)
                }
                _ => {
                    let ground = match tile.base_terrain {
                        2 => "",
                        1 => "plains.",
                        _ => "tundra.",
                    };
                    (
                        format!("terrain.forest.{ground}{size}"),
                        if small { 5 } else { 4 },
                        -56,
                        0,
                    )
                }
            };
            Sprite {
                texture,
                column: tile.x.rem_euclid(columns),
                row: tile.y.rem_euclid(2),
                height: 88,
                offset_y,
                layer,
            }
        }
        _ => {
            let connections: i64 = neighbor_terrain
                .iter()
                .enumerate()
                .filter(|(_, neighbor)| HILLY.contains(neighbor))
                .map(|(index, _)| 1 << index)
                .sum();
            let forests = neighbor_terrain.iter().filter(|&&kind| kind == 7).count();
            let jungles = neighbor_terrain.iter().filter(|&&kind| kind == 8).count();
            let vegetation = if terrain == 6 && tile.bonuses & (1 << 4) != 0 {
                "snow"
            } else if forests + jungles == 0
                || !neighbor_terrain
                    .iter()
                    .all(|kind| HILLY.contains(kind) || matches!(kind, 7 | 8))
            {
                "base"
            } else if forests > jungles || (forests == jungles && tile.x % 2 == 0) {
                "forest"
            } else {
                "jungle"
            };
            let (kind, height, offset_y) = match terrain {
                5 => ("hill", 72, -40),
                6 => ("mountain", 88, -56),
                _ => ("volcano", 88, -56),
            };
            Sprite {
                texture: format!("terrain.{kind}.{vegetation}"),
                column: connections % 4,
                row: connections / 4,
                height,
                offset_y,
                layer: 2,
            }
        }
    };
    Ok(Some(sprite))
}
