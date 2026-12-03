// Expose map inspection and stack orders for the checked-in transpiled snapshot.

const FORTIFY_ORDER: i64 = 1 << 2;

fn context_prototype<'a>(
    game: &'a GameState,
    unit: &py__openciv3__units__Unit,
) -> rt::Result<&'a py__openciv3__unit_rules__UnitPrototype> {
    let prototypes = &game.scenario.rules.units;
    Ok(&prototypes[rt::index(prototypes.len(), unit.prototype)?])
}

fn context_can_activate(game: &GameState, unit: &py__openciv3__units__Unit) -> bool {
    unit.movement_remaining > 0.0001
        || unit.worker_job.is_some()
        || unit.transported_by.is_some()
        || game
            .units
            .iter()
            .any(|other| other.transported_by == Some(unit.id))
}

fn context_units(
    game: &GameState,
    point: (i64, i64),
) -> impl Iterator<Item = &py__openciv3__units__Unit> {
    game.units.iter().filter(move |unit| {
        unit.owner == game.human_player && (unit.x, unit.y) == point && unit.hit_points > 0
    })
}

fn context_city(game: &GameState, point: (i64, i64)) -> Option<&City> {
    game.cities
        .iter()
        .find(|city| (city.x, city.y) == point && !city.residents.is_empty())
}

fn context_foreign_units(
    game: &GameState,
    point: (i64, i64),
    in_city: bool,
) -> rt::Result<Vec<&py__openciv3__units__Unit>> {
    let foreign = game.units.iter().filter(|unit| {
        unit.owner != game.human_player
            && (unit.x, unit.y) == point
            && unit.hit_points > 0
            && unit.transported_by.is_none()
    });
    if !in_city {
        return Ok(foreign.collect());
    }
    let mut defender = None;
    let mut strongest = f64::NEG_INFINITY;
    for unit in foreign {
        let strength = py__openciv3__combat_strength__combat_strength(
            game,
            unit,
            py__openciv3__combat_strength__CombatRole::DEFENSE,
            &None,
            &None,
        )? * unit.hit_points as f64;
        if strength > strongest {
            strongest = strength;
            defender = Some(unit);
        }
    }
    Ok(defender.into_iter().collect())
}

fn context_unit_nationality(
    game: &GameState,
    unit: &py__openciv3__units__Unit,
) -> rt::Result<Option<i64>> {
    const HIDDEN_NATIONALITY: i64 = 1 << 17;
    Ok((context_prototype(game, unit)?.abilities & HIDDEN_NATIONALITY == 0).then_some(unit.owner))
}

fn context_contact_targets(
    game: &GameState,
    city: Option<&City>,
    units: &[&py__openciv3__units__Unit],
) -> rt::Result<Vec<i64>> {
    let mut candidates: Vec<_> = city.map(|city| city.owner).into_iter().collect();
    for unit in units {
        if let Some(owner) = context_unit_nationality(game, unit)? {
            if !candidates.contains(&owner) {
                candidates.push(owner);
            }
        }
    }
    let mut contacts = Vec::new();
    for owner in candidates {
        if owner == 0 || owner == game.human_player {
            continue;
        }
        let player = &game.players[rt::index(game.players.len(), owner)?];
        if player.included && !player.defeated {
            contacts.push(owner);
        }
    }
    Ok(contacts)
}

fn context_civilization_name(game: &GameState, owner: i64) -> rt::Result<&str> {
    let civilizations = &game.scenario.civilizations;
    Ok(&civilizations[rt::index(civilizations.len(), owner)?].name)
}

pub fn py__civ3_console__native_api__map_context_data(
    session: &mut Session,
    x: i64,
    y: i64,
) -> rt::Result<String> {
    let controls = py__civ3_console__session__ConsoleSession__units(session)?;
    let active = py__openciv3__human_units__HumanUnits__active(&controls)?;
    let game = &session.controller.game;
    let Some(mut tile) = py__openciv3__world__WorldMap__tile_at(&game.world, x, y)? else {
        return Ok("{}".to_owned());
    };
    let point = (tile.x, tile.y);
    let known = game
        .visibility
        .get(&game.human_player)
        .ok_or("Missing map knowledge")?;
    if !known.known.contains(&point) {
        return Ok("{}".to_owned());
    }
    let visible = known.visible.contains(&point);
    let rules = &game.scenario.rules;
    let player = &game.players[rt::index(game.players.len(), game.human_player)?];
    let mut notes = Vec::new();
    if !visible {
        notes.push("Outside current sight".to_owned());
        tile.overlay_terrain = known
            .known_terrain
            .get(&point)
            .copied()
            .unwrap_or(tile.base_terrain);
        tile.overlays = known.known_overlays.get(&point).copied().unwrap_or(0);
    }
    let terrain = &rules.terrains[rt::index(rules.terrains.len(), tile.base_terrain)?].name;
    let overlay = if tile.base_terrain == tile.overlay_terrain {
        ""
    } else {
        &rules.terrains[rt::index(rules.terrains.len(), tile.overlay_terrain)?].name
    };
    let mut resource_name = "";
    if tile.resource >= 0 {
        let resource = &rules.resources[rt::index(rules.resources.len(), tile.resource)?];
        if resource.prerequisite < 0 || player.known_technologies.contains(&resource.prerequisite) {
            resource_name = &resource.name;
        }
    }
    let improvements = [
        (1, "Road"),
        (2, "Railroad"),
        (4, "Mine"),
        (8, "Irrigation"),
        (16, "Fortress"),
        (1 << 28, "Barricade"),
        (1 << 29, "Airfield"),
        (1 << 30, "Radar tower"),
        (1 << 31, "Outpost"),
        (128, "Barbarian camp"),
        (64, "Pollution"),
        (256, "Craters"),
    ];
    let mut labels: Vec<_> = improvements
        .iter()
        .filter(|&&(flag, _)| {
            tile.overlays & flag != 0
                && (flag != 1 || tile.overlays & 2 == 0)
                && (flag != 16 || tile.overlays & (1 << 28) == 0)
        })
        .map(|&(_, label)| label)
        .collect();
    if known.known_ruins.contains(&point) {
        labels.push("Ruins");
    }
    if !labels.is_empty() {
        notes.push(format!("Improvements: {}", labels.join(", ")));
    }

    let city = if visible {
        context_city(game, point)
    } else {
        None
    };
    let foreign_units = if visible {
        context_foreign_units(game, point, city.is_some())?
    } else {
        vec![]
    };
    let targets = if active {
        context_contact_targets(game, city, &foreign_units)?
    } else {
        vec![]
    };
    let mut foreign_rows = Vec::new();
    for unit in foreign_units {
        let civilization = match context_unit_nationality(game, unit)? {
            Some(owner) => context_civilization_name(game, owner)?,
            None => "",
        };
        foreign_rows.push(serde_json::json!({
            "name": unit.name, "civilization": civilization, "hp": unit.hit_points,
            "max_hp": py__openciv3__unit_turns__max_hit_points(game, unit)?,
            "icon": context_prototype(game, unit)?.icon,
        }));
    }
    let mut contacts = Vec::new();
    for target in targets {
        contacts.push(
            serde_json::json!({ "id": target, "name": context_civilization_name(game, target)? }),
        );
    }
    let foreign_city = if let Some(city) = city.filter(|city| city.owner != game.human_player) {
        Some(
            serde_json::json!({ "name": city.name, "civilization": context_civilization_name(game, city.owner)? }),
        )
    } else {
        None
    };
    let owner = city.map_or(player.civilization, |city| city.owner);
    let civilization = Some(
        game.scenario.civilizations[rt::index(game.scenario.civilizations.len(), owner)?].clone(),
    );
    let coast = if city.is_some() {
        let hydro = py__openciv3__hydrology__Hydrology__from_world(&game.world)?;
        py__openciv3__hydrology__Hydrology__coastal(&hydro, &game.world, &tile)?
    } else {
        false
    };
    let yields = snapshot_tile_yield(
        &tile,
        player,
        &civilization,
        rules,
        &city.cloned(),
        false,
        coast,
        &[],
        &Some(py__openciv3__hydrology__river_edges(&game.world, &tile)? != 0),
        true,
    )?;
    let mut units = Vec::new();
    let mut fortify = 0;
    let mut wake = 0;
    if active && visible {
        for unit in context_units(game, point) {
            let prototype = context_prototype(game, unit)?;
            if unit.fortified {
                wake += 1;
            } else if prototype.orders & FORTIFY_ORDER != 0 {
                fortify += 1;
            }
            units.push(serde_json::json!({
                "id": unit.id, "name": unit.name, "hp": unit.hit_points,
                "max_hp": py__openciv3__unit_turns__max_hit_points(game, unit)?,
                "moves": unit.movement_remaining, "fortified": unit.fortified,
                "carrier": unit.transported_by, "icon": prototype.icon,
                "can_activate": context_can_activate(game, unit),
            }));
        }
    }
    let owned = city
        .filter(|city| city.owner == game.human_player && active)
        .map(|city| serde_json::json!({ "id": city.id, "name": city.name }));
    Ok(serde_json::json!({
        "x": point.0, "y": point.1, "turn": game.turn, "active": active,
        "terrain": terrain, "overlay": overlay, "resource": resource_name,
        "yields": [yields.food, yields.shields, yields.commerce], "notes": notes,
        "city": owned, "units": units, "fortify": fortify, "wake": wake,
        "foreign_city": foreign_city, "foreign_units": foreign_rows, "contacts": contacts,
    })
    .to_string())
}

fn context_order_point(
    game: &GameState,
    x: i64,
    y: i64,
    turn: i64,
    active: bool,
) -> rt::Result<(i64, i64)> {
    let tile = py__openciv3__world__WorldMap__tile_at(&game.world, x, y)?;
    let Some(tile) = tile else {
        return Err("Tile is outside the map".into());
    };
    let point = (tile.x, tile.y);
    if game.turn != turn
        || !active
        || !game
            .visibility
            .get(&game.human_player)
            .is_some_and(|known| known.visible.contains(&point))
    {
        return Err("Map orders require a visible tile during your current turn".into());
    }
    Ok(point)
}

fn map_contact_snapshot(
    session: &mut Session,
    x: i64,
    y: i64,
    target: i64,
    turn: i64,
) -> rt::Result<String> {
    let controls = py__civ3_console__session__ConsoleSession__units(session)?;
    let active = py__openciv3__human_units__HumanUnits__active(&controls)?;
    let game = &session.controller.game;
    let point = context_order_point(game, x, y, turn, active)?;
    let city = context_city(game, point);
    let units = context_foreign_units(game, point, city.is_some())?;
    if !context_contact_targets(game, city, &units)?.contains(&target) {
        return Err("The civilization is no longer available on this tile".into());
    }
    let human = game.human_player;
    let game =
        py__openciv3__diplomacy_actions__establish_contact_state(game.clone(), human, target)?;
    let message = if py__openciv3__diplomacy_actions__accepts_contact(&game, target, human)? {
        "Audience granted".to_owned()
    } else {
        format!(
            "Audience refused: {} refused to acknowledge our envoy.",
            context_civilization_name(&game, target)?
        )
    };
    session.controller.game = game;
    Ok(message)
}

fn map_action_snapshot(
    session: &mut Session,
    verb: &str,
    x: i64,
    y: i64,
    argument: &str,
    turn: i64,
) -> rt::Result<String> {
    let mut controls = py__civ3_console__session__ConsoleSession__units(session)?;
    let mut game = session.controller.game.clone();
    let active = py__openciv3__human_units__HumanUnits__active(&controls)?;
    let point = context_order_point(&game, x, y, turn, active)?;
    let message;
    if verb == "mapactivate" {
        let id = rt::int_from_decimal(argument)?;
        let selected = context_units(&game, point)
            .find(|unit| unit.id == id)
            .ok_or("This unit is no longer available on the selected tile")?;
        if !context_can_activate(&game, selected) {
            return Err("This unit has already moved.".into());
        }
        let cancel_tasks = selected.worker_job.is_none();
        let owner = selected.owner;
        message = format!("Selected {}", selected.name);
        if cancel_tasks {
            for other in &mut game.units {
                if other.escorting == Some(id) {
                    other.escorting = None;
                }
                if let Some(task) = other.settler_mission.as_mut() {
                    if task.escort == Some(id) {
                        task.escort = None;
                    }
                }
                if other.id == id {
                    other.fortified = false;
                    other.settler_mission = None;
                    other.escorting = None;
                    other.defender_destination = None;
                    other.goto_destination = None;
                    other.action.clear();
                }
            }
            if let Some(known) = game.visibility.get_mut(&owner) {
                known.exploration_targets.remove(&id);
            }
            session.controller.ai.plans.remove(&id);
        }
        controls.selected = Some(id);
    } else {
        let fortify = match argument {
            "fortify" => true,
            "wake" => false,
            _ => return Err("Choose fortify or wake".into()),
        };
        let mut ids = std::collections::BTreeSet::new();
        for unit in context_units(&game, point) {
            if unit.fortified != fortify
                && (!fortify || context_prototype(&game, unit)?.orders & FORTIFY_ORDER != 0)
            {
                ids.insert(unit.id);
            }
        }
        for unit in &mut game.units {
            if ids.contains(&unit.id) {
                unit.fortified = fortify;
            }
        }
        controls.controller.game = game.clone();
        if fortify
            && controls
                .selected
                .is_some_and(|selected| ids.contains(&selected))
        {
            (controls, _) = py__openciv3__human_units__HumanUnits__after_order_state(controls)?;
        } else if !fortify {
            let available = py__openciv3__human_units__HumanUnits__available_units(&controls)?;
            if let Some(ready) = available.iter().find(|unit| ids.contains(&unit.id)) {
                controls.selected = Some(ready.id);
            }
        }
        message = format!(
            "{} {} units",
            if fortify { "Fortified" } else { "Woke" },
            ids.len()
        );
    }
    controls.controller.game = game.clone();
    session.controller.game = game;
    session._units = Some(controls);
    Ok(message)
}

#[cfg(test)]
mod map_context_tests {
    use super::*;

    #[test]
    fn foreign_contact_respects_visibility_nationality_and_refusal() -> rt::Result<()> {
        let source = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("src")
            .canonicalize()?;
        std::env::set_current_dir(source.join("../../.."))?;
        let mut session = py__civ3_console__native_api__create_session("Rome", "Chieftain")?;
        let (mut session, _) = py__civ3_console__native_api__advance(&mut session)?;
        let (mut session, _) = py__civ3_console__native_api__execute(&mut session, "select 0")?;
        let (mut session, _) = py__civ3_console__native_api__execute(&mut session, "found Rome")?;
        let human = session.controller.game.human_player;
        let (unit_index, enemy, prototype) = {
            let game = &session.controller.game;
            let (index, unit) = game
                .units
                .iter()
                .enumerate()
                .find(|(_, unit)| {
                    context_civilization_name(game, unit.owner).ok() == Some("Carthage")
                })
                .ok_or("Missing Carthaginian unit")?;
            (
                index,
                unit.owner,
                rt::index(game.scenario.rules.units.len(), unit.prototype)?,
            )
        };
        {
            let game = &mut session.controller.game;
            let unit = &mut game.units[unit_index];
            unit.x = 56;
            unit.y = 52;
            game.visibility
                .get_mut(&human)
                .unwrap()
                .known
                .insert((56, 52));
            game.visibility
                .get_mut(&human)
                .unwrap()
                .visible
                .insert((56, 52));
        }
        let turn = session.controller.game.turn;
        let report = py__civ3_console__native_api__map_context_data(&mut session, 56, 52)?;
        let report: serde_json::Value = serde_json::from_str(&report).expect("Map context JSON");
        assert_eq!(report["contacts"][0]["id"], enemy);
        assert!(map_contact_snapshot(&mut session, 56, 52, enemy, turn + 1).is_err());
        assert_eq!(
            map_contact_snapshot(&mut session, 56, 52, enemy, turn)?,
            "Audience granted"
        );
        assert!(session.controller.game.players[human as usize]
            .contacts
            .contains(&enemy));

        session
            .controller
            .game
            .diplomacy
            .relationships
            .get_mut(&(enemy, human))
            .unwrap()
            .at_war = true;
        session
            .controller
            .game
            .diplomacy
            .relationships
            .get_mut(&(enemy, human))
            .unwrap()
            .refuse_contact_until_turn = turn + 1;
        assert!(map_contact_snapshot(&mut session, 56, 52, enemy, turn)?
            .starts_with("Audience refused:"));

        session.controller.game.scenario.rules.units[prototype].abilities |= 1 << 17;
        let report = py__civ3_console__native_api__map_context_data(&mut session, 56, 52)?;
        let report: serde_json::Value = serde_json::from_str(&report).expect("Map context JSON");
        assert_eq!(report["foreign_units"][0]["civilization"], "");
        assert_eq!(report["contacts"], serde_json::json!([]));
        assert!(map_contact_snapshot(&mut session, 56, 52, enemy, turn).is_err());

        session
            .controller
            .game
            .visibility
            .get_mut(&human)
            .unwrap()
            .visible
            .remove(&(56, 52));
        let report = py__civ3_console__native_api__map_context_data(&mut session, 56, 52)?;
        let report: serde_json::Value = serde_json::from_str(&report).expect("Map context JSON");
        assert_eq!(report["foreign_units"], serde_json::json!([]));
        assert!(map_contact_snapshot(&mut session, 56, 52, enemy, turn).is_err());
        Ok(())
    }
}
