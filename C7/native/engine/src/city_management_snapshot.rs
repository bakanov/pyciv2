// Adapt the checked-in engine snapshot to the city commands exported by fresh transpilation.

type GameState = py__openciv3__game_state__GameState;
type City = py__openciv3__cities__City;
type Session = py__civ3_console__session__ConsoleSession;

fn abandonment_city(session: &mut Session, city_id: i64, turn: i64) -> rt::Result<City> {
    let controls = py__civ3_console__session__ConsoleSession__cities(session)?;
    py__openciv3__human_cities__HumanCities__city(
        &controls,
        &py__openciv3__human_cities__CityRequest {
            city: city_id,
            turn,
        },
    )
}

fn survives_abandonment(
    game: &GameState,
    city_id: i64,
    owner: i64,
    removed: &std::collections::BTreeSet<i64>,
) -> rt::Result<bool> {
    if let Some(survives) =
        py__openciv3__unit_lifecycle__regicide_survival_after_removal(game, owner, removed)?
    {
        return Ok(survives);
    }
    if game
        .cities
        .iter()
        .any(|city| city.id != city_id && city.owner == owner && !city.residents.is_empty())
    {
        return Ok(true);
    }
    const BUILD_CITY: i64 = 1 << 22;
    let prototypes = &game.scenario.rules.units;
    for unit in game
        .units
        .iter()
        .filter(|unit| unit.owner == owner && !removed.contains(&unit.id))
    {
        if prototypes[rt::index(prototypes.len(), unit.prototype)?].orders & BUILD_CITY != 0 {
            return Ok(true);
        }
    }
    Ok(false)
}

fn abandonment_quote(session: &mut Session, city_id: i64) -> rt::Result<String> {
    let city = abandonment_city(session, city_id, session.controller.game.turn)?;
    let game = &session.controller.game;
    let garrison: std::collections::BTreeSet<_> = game
        .units
        .iter()
        .filter(|unit| unit.owner == city.owner && (unit.x, unit.y) == (city.x, city.y))
        .map(|unit| unit.id)
        .collect();
    let mut message = format!("Abandon {} permanently?", city.name);
    if !garrison.is_empty() {
        message.push_str(&format!(
            "\nUnits in the city will be lost ({}).",
            garrison.len()
        ));
    }
    if !survives_abandonment(game, city.id, city.owner, &garrison)? {
        message.push_str("\nThis will eliminate your civilization.");
    }
    Ok(message)
}

fn raze_cities_snapshot(mut game: GameState, cities: &[City]) -> rt::Result<GameState> {
    if cities.is_empty() {
        return Ok(game);
    }
    if let Some(max_id) = game.cities.iter().map(|city| city.id).max() {
        game.next_city_id = game
            .next_city_id
            .max(max_id.checked_add(1).ok_or("integer overflow")?);
    }
    let ids: std::collections::BTreeSet<_> = cities.iter().map(|city| city.id).collect();
    let coordinates: std::collections::BTreeSet<_> =
        cities.iter().map(|city| (city.x, city.y)).collect();
    game.cities.retain(|city| !ids.contains(&city.id));
    for tile in &mut game.world.tiles {
        if coordinates.contains(&(tile.x, tile.y)) {
            tile.overlay_terrain = tile.base_terrain;
            tile.overlays = 0;
            tile.ruin = 1;
            tile.installation_owner = None;
        }
    }
    game.scenario.world = Some(game.world.clone());
    py__openciv3__city_culture__refresh_ownership_state(game)
}

fn mark_defeated_snapshot(game: &mut GameState, owner: i64) -> rt::Result<()> {
    let index = rt::index(game.players.len(), owner)?;
    game.players[index].defeated = true;
    game.players[index].contacts.clear();
    for player in &mut game.players {
        player.contacts.remove(&owner);
    }
    game.diplomacy
        .relationships
        .retain(|&(first, second), _| first != owner && second != owner);
    Ok(())
}

fn abandon_city_snapshot(session: &mut Session, city_id: i64, turn: i64) -> rt::Result<String> {
    let city = abandonment_city(session, city_id, turn)?;
    let mut game =
        raze_cities_snapshot(session.controller.game.clone(), std::slice::from_ref(&city))?;
    let garrison: Vec<_> = game
        .units
        .iter()
        .filter(|unit| unit.owner == city.owner && (unit.x, unit.y) == (city.x, city.y))
        .cloned()
        .collect();
    (game, _) = py__openciv3__unit_lifecycle__remove_units_state(game, &garrison)?;
    let player_index = rt::index(game.players.len(), city.owner)?;
    if !game.players[player_index].defeated
        && !survives_abandonment(&game, city.id, city.owner, &Default::default())?
    {
        mark_defeated_snapshot(&mut game, city.owner)?;
        let remaining: Vec<_> = game
            .units
            .iter()
            .filter(|unit| unit.owner == city.owner)
            .cloned()
            .collect();
        (game, _) = py__openciv3__unit_lifecycle__remove_units_state(game, &remaining)?;
    }

    let replacement = py__openciv3__city_lifecycle__relocate_capital(&game, city.owner, &None)?;
    if let Some(capital) = replacement {
        let destination = game
            .cities
            .iter_mut()
            .find(|other| other.id == capital.id)
            .ok_or("Missing capital")?;
        *destination = capital;
    }
    let buildings = &game.scenario.rules.buildings;
    let mut parts = Vec::new();
    for item in city.buildings {
        if buildings[rt::index(buildings.len(), item.building)?].spaceship_part >= 0 {
            parts.push(item);
        }
    }
    if let Some(capital) = game
        .cities
        .iter_mut()
        .find(|other| other.owner == city.owner && other.capital)
    {
        capital.buildings.extend(parts);
    }
    session.controller.game = game;
    let controls = py__civ3_console__session__ConsoleSession__units(session)?;
    let (controls, _) = py__openciv3__human_units__HumanUnits__after_order_state(controls)?;
    session._units = Some(controls);
    Ok(format!("{} abandoned", city.name))
}

fn city_food_snapshot(
    game: &GameState,
    city: &City,
    food: &py__openciv3__city_economy__CityFood,
    buildings: &[py__openciv3__cities__CityBuilding],
) -> rt::Result<serde_json::Value> {
    const RETAIN_FOOD: i64 = 1 << 9;
    let rules = &game.scenario.rules.buildings;
    let mut retained = 0;
    for building in buildings {
        if rules[rt::index(rules.len(), building.building)?].effects & RETAIN_FOOD != 0
            && city.food_stored >= food.food_box / 2
        {
            retained = food.food_box / 2;
            break;
        }
    }
    let blocked = food.surplus >= 0 && !py__openciv3__city_growth__can_grow(game, city, None, 1)?;
    let turns = if food.surplus < 0 {
        Some(-1)
    } else if blocked {
        None
    } else if city.food_stored >= food.food_box {
        Some(1)
    } else {
        food.turns
    };
    Ok(serde_json::json!({
        "produced": food.produced, "consumed": food.consumed, "surplus": food.surplus,
        "stored": city.food_stored, "box": food.food_box, "retained": retained,
        "turns": turns, "blocked_by_size": blocked, "population_gain": i64::from(turns.is_some_and(|turns| turns > 0)),
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn city_management_food_storage_tracks_granary_and_starvation() -> rt::Result<()> {
        let source = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("src")
            .canonicalize()?;
        // The game reads its bundled rules relative to the project directory.
        std::env::set_current_dir(source.join("../../.."))?;
        let mut session = py__civ3_console__native_api__create_session("Rome", "Chieftain")?;
        let (mut session, _) = py__civ3_console__native_api__advance(&mut session)?;
        let (mut session, _) = py__civ3_console__native_api__execute(&mut session, "select 0")?;
        let (mut session, _) = py__civ3_console__native_api__execute(&mut session, "found Rome")?;
        let city_id = session.controller.game.cities[0].id;
        let owner = session.controller.game.cities[0].owner;
        let year = session.controller.game.year;
        let granary = session
            .controller
            .game
            .scenario
            .rules
            .buildings
            .iter()
            .position(|building| building.effects & (1 << 9) != 0)
            .ok_or("Missing granary rule")?;
        {
            let city = &mut session.controller.game.cities[0];
            city.buildings.push(py__openciv3__cities__CityBuilding {
                building: granary as i64,
                built_by: owner,
                year,
                total_culture: 0,
                unit_production_progress: 0,
            });
            city.food_stored = 12;
        }
        let data = py__civ3_console__native_api__city_interface_data(&mut session, city_id)?;
        let info: serde_json::Value = serde_json::from_str(&data).expect("City interface JSON");
        let food = &info["food"];
        assert_eq!(food["stored"], 12);
        assert_eq!(food["retained"], food["box"].as_i64().unwrap() / 2);
        assert!(food["retained"].as_i64().unwrap() > 0);
        let city = &session.controller.game.cities[0];
        let deficit = py__openciv3__city_economy__CityFood {
            produced: 1,
            consumed: 3,
            surplus: -2,
            food_box: 20,
            turns: None,
        };
        let report = city_food_snapshot(&session.controller.game, city, &deficit, &city.buildings)?;
        assert_eq!(report["turns"], -1);
        assert_eq!(report["surplus"], -2);
        assert_eq!(report["retained"], 10);
        Ok(())
    }
}
