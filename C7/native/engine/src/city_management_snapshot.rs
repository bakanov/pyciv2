// Adapt the checked-in engine snapshot to the city commands exported by fresh transpilation.

type GameState = py__openciv3__game_state__GameState;
type City = py__openciv3__cities__City;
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
