// Expose the checked-in engine's city data through the same API as fresh transpilation.
pub fn py__civ3_console__native_api__city_plot_data(
    session: &mut py__civ3_console__session__ConsoleSession,
    city_id: i64,
) -> rt::Result<String> {
    let city = city_for_plot_command(session, city_id)?;
    let game = &session.controller.game;
    let plots: Vec<_> = city_plots(game, &city, false)?
        .into_iter()
        .map(|plot| {
            (
                plot.point.0,
                plot.point.1,
                plot.blocked,
                plot.polluted,
                plot.amounts,
            )
        })
        .collect();
    let world = &game.world;
    rt::to_json(&(world.width, world.height, world.wrap_x, world.wrap_y, plots))
        .map(|value| value.to_string())
}

struct CityPlotData {
    point: (i64, i64),
    blocked: bool,
    polluted: bool,
    amounts: Vec<i64>,
}

fn city_for_plot_command(
    session: &mut py__civ3_console__session__ConsoleSession,
    city_id: i64,
) -> rt::Result<py__openciv3__cities__City> {
    let controls =
        py__civ3_console__session__ConsoleSession__escaped_5f636974795f636f6e74726f6c73(session)?;
    py__openciv3__human_cities__HumanCities__city(
        &controls,
        &py__openciv3__human_cities__CityRequest {
            city: city_id,
            turn: session.controller.game.turn,
        },
    )
}

fn workable_city_tiles_snapshot(
    game: &py__openciv3__game_state__GameState,
    city: &py__openciv3__cities__City,
    center: &py__openciv3__world__Tile,
) -> rt::Result<Vec<py__openciv3__world__Tile>> {
    let world = &game.world;
    let rules = &game.scenario.rules;
    let owners: std::collections::BTreeMap<_, _> = game
        .cities
        .iter()
        .map(|city| (city.id, city.owner))
        .collect();
    let centers: std::collections::BTreeSet<_> =
        game.cities.iter().map(|city| (city.x, city.y)).collect();
    let candidates = py__strategy__grid__within_rank(
        world,
        center,
        py__openciv3__rules__RuleCatalog__workable_rank(rules)?,
    )?;
    Ok(candidates
        .into_iter()
        .filter(|tile| {
            let point = (tile.x, tile.y);
            !centers.contains(&point)
                && game
                    .ownership
                    .get(&point)
                    .and_then(|owner| owners.get(owner))
                    == Some(&city.owner)
        })
        .collect())
}

fn city_resident_choices_snapshot(
    game: &py__openciv3__game_state__GameState,
    city: &py__openciv3__cities__City,
    resident_index: i64,
) -> rt::Result<Vec<py__openciv3__citizen_orders__CitizenAssignment>> {
    let resident_index = usize::try_from(resident_index)
        .ok()
        .filter(|&index| index < city.residents.len())
        .filter(|_| game.cities.iter().any(|other| other.id == city.id))
        .ok_or("City or resident no longer exists")?;
    let kinds = &game.scenario.rules.citizens;
    let player = &game.players[rt::index(game.players.len(), city.owner)?];
    let mut choices: Vec<_> = kinds
        .iter()
        .enumerate()
        .filter(|(_, kind)| {
            !kind.default_citizen
                && (kind.prerequisite < 0 || player.known_technologies.contains(&kind.prerequisite))
        })
        .map(
            |(index, _)| py__openciv3__citizen_orders__CitizenAssignment {
                citizen_type: index as i64,
                tile: None,
            },
        )
        .collect();
    let Some(default) = kinds.iter().position(|kind| kind.default_citizen) else {
        return Ok(choices);
    };
    let center = py__openciv3__world__WorldMap__tile_at(&game.world, city.x, city.y)?
        .ok_or("City is outside the map")?;
    let mut occupied = std::collections::BTreeSet::new();
    for other in &game.cities {
        for (index, resident) in other.residents.iter().enumerate() {
            if other.id == city.id && index == resident_index {
                continue;
            }
            occupied.extend(resident.tile_worked);
        }
    }
    choices.extend(
        workable_city_tiles_snapshot(game, city, &center)?
            .into_iter()
            .map(|tile| (tile.x, tile.y))
            .filter(|point| !occupied.contains(point))
            .map(|point| py__openciv3__citizen_orders__CitizenAssignment {
                citizen_type: default as i64,
                tile: Some(point),
            }),
    );
    Ok(choices)
}

fn city_plots(
    game: &py__openciv3__game_state__GameState,
    city: &py__openciv3__cities__City,
    unworked_yields: bool,
) -> rt::Result<Vec<CityPlotData>> {
    let world = &game.world;
    let rules = &game.scenario.rules;
    let center = py__openciv3__world__WorldMap__tile_at(world, city.x, city.y)?
        .ok_or("City is outside the map")?;
    let hydro = py__openciv3__hydrology__Hydrology__from_world(world)?;
    let player = &game.players[rt::index(game.players.len(), city.owner)?];
    let civilization = Some(
        game.scenario.civilizations[rt::index(game.scenario.civilizations.len(), city.owner)?]
            .clone(),
    );
    let buildings: Vec<_> = py__openciv3__building_effects__effective_buildings(
        city,
        &game.cities,
        &game.players,
        world,
        rules,
    )?
    .into_iter()
    .map(|building| rt::at(&rules.buildings, building.building))
    .collect::<Result<_, _>>()?;
    let government = rt::index(rules.governments.len(), player.government)?;
    let full_rules = if rules.governments[government].tile_penalty {
        let mut full = rules.clone();
        full.governments[government].tile_penalty = false;
        Some(full)
    } else {
        None
    };
    let occupied: std::collections::BTreeSet<_> = game
        .cities
        .iter()
        .filter(|neighbor| neighbor.id != city.id)
        .flat_map(|neighbor| {
            neighbor
                .residents
                .iter()
                .filter_map(|resident| resident.tile_worked)
        })
        .collect();
    let worked: std::collections::BTreeSet<_> = city
        .residents
        .iter()
        .filter_map(|resident| resident.tile_worked)
        .collect();
    let candidates = workable_city_tiles_snapshot(game, city, &center)?;
    let center_city = Some(city.clone());
    let mut plots = Vec::new();
    for tile in std::iter::once(&center).chain(candidates.iter()) {
        let point = (tile.x, tile.y);
        let is_center = point == (center.x, center.y);
        let amounts = if is_center || unworked_yields || worked.contains(&point) {
            let city_option = if is_center { &center_city } else { &None };
            let freshwater =
                is_center && py__openciv3__hydrology__Hydrology__fresh_access(&hydro, world, tile)?;
            let coastal =
                is_center && py__openciv3__hydrology__Hydrology__coastal(&hydro, world, tile)?;
            let river = Some(py__openciv3__hydrology__river_edges(world, tile)? != 0);
            let calculate = |rules| {
                py__openciv3__yields__tile_yield(
                    tile,
                    player,
                    &civilization,
                    rules,
                    city_option,
                    freshwater,
                    coastal,
                    &buildings,
                    &river,
                )
            };
            let value = calculate(rules)?;
            let full = match full_rules.as_ref() {
                Some(full_rules) => calculate(full_rules)?,
                None => value.clone(),
            };
            vec![
                value.food,
                value.shields,
                value.commerce,
                full.food - value.food,
                full.shields - value.shields,
                full.commerce - value.commerce,
            ]
        } else {
            Vec::new()
        };
        plots.push(CityPlotData {
            point,
            blocked: occupied.contains(&point),
            polluted: tile.overlays & 64 != 0,
            amounts,
        });
    }
    Ok(plots)
}

fn work_city_plot(
    session: &mut py__civ3_console__session__ConsoleSession,
    city_id: i64,
    x: i64,
    y: i64,
) -> rt::Result<String> {
    let mut city = city_for_plot_command(session, city_id)?;
    let game = &mut session.controller.game;
    let Some(tile) = py__openciv3__world__WorldMap__tile_at(&game.world, x, y)? else {
        return Ok("City assignments unchanged".into());
    };
    let point = (tile.x, tile.y);
    let center = (city.x, city.y);
    let plots = city_plots(game, &city, point == center)?;
    if !plots
        .iter()
        .any(|plot| plot.point == point && !plot.blocked)
    {
        return Ok("City assignments unchanged".into());
    }

    let rules = &game.scenario.rules;
    let citizens = &rules.citizens;
    let player = &game.players[rt::index(game.players.len(), city.owner)?];
    let specialists: Vec<_> = citizens
        .iter()
        .enumerate()
        .filter(|(_, kind)| {
            !kind.default_citizen
                && (kind.prerequisite < 0 || player.known_technologies.contains(&kind.prerequisite))
        })
        .map(|(index, _)| index)
        .collect();
    let default = citizens
        .iter()
        .position(|kind| kind.default_citizen)
        .ok_or("No default citizen")?;
    if point == center {
        let corruption = *py__openciv3__corruption__corruption_levels(game)?
            .get(&city.id)
            .ok_or("Unknown city corruption")?;
        let hydro = Some(py__openciv3__hydrology__Hydrology__from_world(&game.world)?);
        let entertainer = specialists
            .iter()
            .copied()
            .rev()
            .max_by_key(|&index| citizens[index].luxuries);
        let mut candidates: Vec<_> = plots.iter().skip(1).filter(|plot| !plot.blocked).collect();
        let mut food = plots[0].amounts[0];
        let food_per_citizen = py__openciv3__rules__RuleCatalog__food_per_citizen(rules)?;
        for (index, original) in std::mem::take(&mut city.residents).into_iter().enumerate() {
            let target = (index as i64 + 1) * food_per_citizen + 2 - food;
            let mut best = None;
            let mut score = 0.0;
            for (candidate, plot) in candidates.iter().enumerate() {
                let value = py__civ__economy__Yield {
                    food: plot.amounts[0],
                    shields: plot.amounts[1],
                    commerce: plot.amounts[2],
                };
                let current = py__openciv3__yields__tile_assignment_score(&value, target)?;
                if current > score {
                    best = Some(candidate);
                    score = current;
                }
            }
            let mut resident = original;
            resident.tile_worked = best.map(|candidate| candidates[candidate].point);
            resident.citizen_type = if best.is_some() {
                default as i64
            } else {
                *specialists
                    .first()
                    .ok_or("No workable tile or specialist is available in this city")?
                    as i64
            };
            city.residents.push(resident);
            let unhappy = py__openciv3__citizen_moods__recalculate_moods(
                game,
                city.clone(),
                corruption,
                None,
                &hydro,
                &None,
            )?;
            if let Some(entertainer) = entertainer.filter(|_| unhappy) {
                city.residents[index].tile_worked = None;
                city.residents[index].citizen_type = entertainer as i64;
            } else if let Some(candidate) = best {
                food += candidates.remove(candidate).amounts[0];
            }
        }
    } else if let Some(resident) = city
        .residents
        .iter_mut()
        .find(|resident| resident.tile_worked == Some(point))
    {
        resident.citizen_type = *specialists
            .first()
            .ok_or("No specialist is available in this city")?
            as i64;
        resident.tile_worked = None;
    } else {
        let worker = city
            .residents
            .iter_mut()
            .min_by_key(|resident| {
                plots
                    .iter()
                    .find(|plot| Some(plot.point) == resident.tile_worked)
                    .map_or(0, |plot| plot.amounts.iter().take(3).sum::<i64>())
            })
            .ok_or("No citizen is available")?;
        worker.citizen_type = default as i64;
        worker.tile_worked = Some(point);
    }

    let destination = game
        .cities
        .iter_mut()
        .find(|existing| existing.id == city_id)
        .ok_or("Unknown city")?;
    *destination = city;
    py__openciv3__citizen_moods__recalculate_all_moods(game, &None)?;
    Ok("City assignments updated".into())
}
