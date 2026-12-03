// Adapt the checked-in engine snapshot's existing movement planner to the route UI.
// Fresh transpilation exports this API from civ3_console/native_api.py.
pub fn py__civ3_console__native_api__route_preview(
    session: &mut py__civ3_console__session__ConsoleSession,
    x: i64,
    y: i64,
) -> rt::Result<Option<((i64, i64), Vec<(i64, i64)>, i64, Vec<(i64, i64)>, bool)>> {
    let controls = py__civ3_console__session__ConsoleSession__units(session)?;
    if !py__openciv3__human_units__HumanUnits__active(&controls)? {
        return Ok(None);
    }
    let Some(unit) = py__openciv3__human_units__HumanUnits__current(&controls)? else {
        return Ok(None);
    };
    let game = &session.controller.game;
    let kind =
        &game.scenario.rules.units[rt::index(game.scenario.rules.units.len(), unit.prototype)?];
    const AIR: i64 = 2;
    const IMMOBILE: i64 = 1 << 10;
    const GO_TO: i64 = 1 << 4;
    if unit.movement_remaining <= 0.0001
        || kind.domain == AIR
        || kind.abilities & IMMOBILE != 0
        || kind.orders & GO_TO == 0
    {
        return Ok(None);
    }
    let destination = py__openciv3__world__WorldMap__tile_at(&game.world, x, y)?;
    let Some(tile) = destination.as_ref() else {
        return Ok(None);
    };
    let passage = std::collections::BTreeSet::new();
    let path = py__openciv3__pathfinding__find_path(game, &unit, tile, &passage)?;
    let (turns, stops) =
        py__openciv3__pathfinding__UnitPath__estimate(&path, game, &unit, &passage)?;
    let point = (tile.x, tile.y);
    let known = game
        .visibility
        .get(&unit.owner)
        .ok_or("Missing player map knowledge")?;
    use py__openciv3__unit_entry__EntryIntent as Intent;
    let encounter = known.visible.contains(&point)
        && matches!(
            py__openciv3__unit_entry__resolve_entry(game, &unit, &destination, true)?,
            Intent::FIGHT
                | Intent::WAR_DECLARATION
                | Intent::NOTICE_CITY
                | Intent::NOTICE_UNIT
                | Intent::NOTICE_ALLIANCE
        );
    let mut hazards = Vec::new();
    const SINKING_FLAGS: i64 = (1 << 11) | (1 << 12);
    if !stops.is_empty() && kind.abilities & SINKING_FLAGS != 0 {
        let safe = py__openciv3__naval_risk__safe_sea_travel(game, unit.owner)?;
        for (x, y) in stops
            .into_iter()
            .filter(|point| known.known.contains(point))
        {
            if let Some(tile) = py__openciv3__world__WorldMap__tile_at(&game.world, x, y)? {
                if py__openciv3__naval_risk__hazardous_waters(kind, &tile, safe)? {
                    hazards.push((x, y));
                }
            }
        }
    }
    let mut steps = Vec::new();
    if path.reachable && !path.steps.is_empty() {
        steps.push((unit.x, unit.y));
        steps.extend(path.steps);
    }
    Ok(Some((point, steps, turns, hazards, encounter)))
}

type MeleeFigure = (i64, (i64, i64), i64, i64, i64, Vec<String>, bool);
type DefensiveBombard = (MeleeFigure, bool);
type MeleePlayback = (
    i64,
    MeleeFigure,
    MeleeFigure,
    Vec<(i64, i64)>,
    i64,
    Option<DefensiveBombard>,
    Option<(i64, i64)>,
    bool,
);

type BombardPlayback = (
    MeleeFigure,
    Option<MeleeFigure>,
    (i64, i64),
    i64,
    i64,
    bool,
    bool,
);

type TurnBattle = (Option<MeleePlayback>, Option<BombardPlayback>);

pub fn py__civ3_console__native_api__turn_playback(
    session: &mut py__civ3_console__session__ConsoleSession,
    command: &str,
) -> rt::Result<(
    py__civ3_console__session__ConsoleSession,
    String,
    Vec<TurnBattle>,
)> {
    let mut battles = Vec::new();
    match command {
        "end" | "end interactive" => {
            let turn = session.controller.game.turn;
            py__openciv3__turn_controller__TurnController__end_human_turn(
                &mut session.controller,
                turn,
            )?;
        }
        "trade accept" | "trade decline" => {
            let event = py__openciv3__turn_controller__TurnController__respond_to_trade(
                &mut session.controller,
                command == "trade accept",
            )?;
            record_turn_battles(event.as_ref(), &mut battles);
        }
        _ => return Err(format!("Unknown turn command: {command}").into()),
    }
    let message = advance_to_human_with_battles(session, command != "end", Some(&mut battles))?;
    Ok((session.clone(), message, battles))
}

fn record_turn_battles(event: &dyn std::any::Any, battles: &mut Vec<TurnBattle>) {
    let record = |moves: &[py__openciv3__unit_movement__MoveResult],
                  battles: &mut Vec<TurnBattle>| {
        for movement in moves {
            if let Some(battle) = melee_playback_snapshot(movement, 0) {
                battles.push((Some(battle), None));
            }
        }
    };
    if let Some(event) = event.downcast_ref::<py__openciv3__turn_controller__BarbariansMoved>() {
        for unit in &event.units {
            record(&unit.moves, battles);
        }
    } else if let Some(event) =
        event.downcast_ref::<py__openciv3__turn_controller__CivilizationMoved>()
    {
        for unit in &event.units {
            record(&unit.moves, battles);
            if let Some(playback) = unit
                .bombing
                .as_ref()
                .and_then(|result| result.playback.clone())
            {
                battles.push((None, Some(playback)));
            }
        }
    }
}

fn visible_melee_figures(
    game: &py__openciv3__game_state__GameState,
    attacker: &py__openciv3__units__Unit,
    defender: &py__openciv3__units__Unit,
    origin: (i64, i64),
    target: (i64, i64),
) -> rt::Result<Option<(MeleeFigure, MeleeFigure)>> {
    let known = game.visibility.get(&game.human_player);
    let visible = |unit: &py__openciv3__units__Unit, point| {
        unit.owner == game.human_player || known.is_some_and(|known| known.visible.contains(&point))
    };
    let (attacker_visible, defender_visible) =
        (visible(attacker, origin), visible(defender, target));
    if !attacker_visible && !defender_visible {
        return Ok(None);
    }
    let figure = |unit, point, visible| {
        if visible {
            combat_figure_snapshot(game, unit, point)
        } else {
            Ok(hidden_combat_figure(point))
        }
    };
    Ok(Some((
        figure(attacker, origin, attacker_visible)?,
        figure(defender, target, defender_visible)?,
    )))
}

fn defensive_bombard_figure(
    game: &py__openciv3__game_state__GameState,
    unit: Option<i64>,
    target: (i64, i64),
) -> rt::Result<Option<MeleeFigure>> {
    let Some(bombarder) = unit.and_then(|id| game.units.iter().find(|unit| unit.id == id)) else {
        return Ok(None);
    };
    let known = game.visibility.get(&game.human_player);
    let figure = if bombarder.owner == game.human_player
        || known.is_some_and(|known| known.visible.contains(&target))
    {
        combat_figure_snapshot(game, bombarder, target)?
    } else {
        hidden_combat_figure(target)
    };
    Ok(Some(figure))
}

fn hidden_combat_figure(point: (i64, i64)) -> MeleeFigure {
    (-1, point, 0, 0, 0, Vec::new(), false)
}

fn combat_figure_snapshot(
    game: &py__openciv3__game_state__GameState,
    unit: &py__openciv3__units__Unit,
    point: (i64, i64),
) -> rt::Result<MeleeFigure> {
    let colors = py__openciv3__border_render__player_colors(&game.players)?;
    let prototypes = &game.scenario.rules.units;
    let kind = &prototypes[rt::index(prototypes.len(), unit.prototype)?];
    let art = py__openciv3__standalone__replacement_art(&kind.name).unwrap_or_default();
    let owner = if unit.owner != game.human_player && kind.abilities & (1 << 17) != 0 {
        0
    } else {
        unit.owner
    };
    let rest = if unit.fortified { "FORTIFY" } else { "DEFAULT" };
    let clips = if art.is_empty() {
        vec![String::new(); 5]
    } else {
        ["ATTACK1", "DEATH", "VICTORY", rest, "RUN"]
            .map(|action| format!("{art}|{action}"))
            .to_vec()
    };
    Ok((
        unit.id,
        point,
        colors.get(&owner).copied().unwrap_or_default(),
        unit.hit_points,
        py__openciv3__unit_turns__max_hit_points(game, unit)?,
        clips,
        kind.abilities & (1 << 26) != 0,
    ))
}

pub fn py__civ3_console__native_api__bombard_replay(
    session: &mut py__civ3_console__session__ConsoleSession,
    x: i64,
    y: i64,
) -> rt::Result<(
    py__civ3_console__session__ConsoleSession,
    String,
    Option<BombardPlayback>,
)> {
    let controls = py__civ3_console__session__ConsoleSession__units(session)?;
    let attacker = py__openciv3__human_units__HumanUnits__escaped_5f72657175697265(&controls)?;
    let game = &mut session.controller.game;
    let tile = py__openciv3__world__WorldMap__tile_at(&game.world, x, y)?
        .ok_or("Target is outside the map")?;
    let result = fire_bombardment_state(
        game,
        &attacker,
        &tile,
        session.controller.rng.clone(),
        false,
    )?;
    let (controls, _) = py__openciv3__human_units__HumanUnits__after_order_state(
        py__civ3_console__session__ConsoleSession__units(session)?,
    )?;
    session._units = Some(controls);
    Ok((session.clone(), result.description, result.playback))
}

fn melee_playback_snapshot(
    result: &py__openciv3__unit_movement__MoveResult,
    prefix: usize,
) -> Option<MeleePlayback> {
    let battle = result.combat.as_ref()?;
    if battle.health_after_rounds.is_empty() {
        return None;
    }
    let cue = result.attack_cue.as_ref()?;
    let (attacker, defender) = cue.figures.clone()?;
    let defensive_bombard = cue
        .bombard_figure
        .clone()
        .map(|bombarder| (bombarder, battle.bombard_hit && attacker.0 >= 0));
    let rounds = battle
        .health_after_rounds
        .iter()
        .map(|&(first, second)| {
            (
                if attacker.0 >= 0 { first } else { 0 },
                if defender.0 >= 0 { second } else { 0 },
            )
        })
        .collect();
    let promoted = battle
        .promotion
        .as_ref()
        .filter(|promotion| promotion.unit_id == attacker.0 || promotion.unit_id == defender.0)
        .map_or(-1, |promotion| promotion.unit_id);
    let retreat = battle
        .defender_state
        .as_ref()
        .filter(|_| {
            defender.0 >= 0
                && battle.outcome == py__openciv3__combat__CombatOutcome::DEFENDER_RETREATED
        })
        .map(|unit| (unit.x, unit.y));
    let advances = result.status == py__openciv3__unit_movement__MoveStatus::MOVED
        && attacker.0 >= 0
        && defender.0 >= 0;
    Some((
        prefix as i64,
        attacker,
        defender,
        rounds,
        promoted,
        defensive_bombard,
        retreat,
        advances,
    ))
}

// The older snapshot does not contain MoveResult.move_replay. Its movement
// function writes successful moves back in path order, so only pair that
// committed prefix with the animation coordinates.
pub fn py__civ3_console__native_api__move_replay(
    session: &mut py__civ3_console__session__ConsoleSession,
    x: i64,
    y: i64,
) -> rt::Result<(
    py__civ3_console__session__ConsoleSession,
    String,
    (i64, i64, String, Vec<((i64, i64), (i64, i64))>),
    Option<MeleePlayback>,
)> {
    let controls = py__civ3_console__session__ConsoleSession__units(session)?;
    let unit =
        py__openciv3__human_units__HumanUnits__current(&controls)?.ok_or("Select a unit first")?;
    let before = session.controller.game.clone();
    let game = &before;
    let kind =
        &game.scenario.rules.units[rt::index(game.scenario.rules.units.len(), unit.prototype)?];
    let art = py__openciv3__standalone__replacement_art(&kind.name)
        .map(|name| format!("{name}|RUN"))
        .unwrap_or_default();
    let tint = py__openciv3__border_render__player_colors(&game.players)?
        .get(&unit.owner)
        .copied()
        .unwrap_or(0);
    let tile = py__openciv3__world__WorldMap__tile_at(&game.world, x, y)?
        .ok_or("Destination is outside the map")?;
    let path = py__openciv3__pathfinding__find_path(
        game,
        &unit,
        &tile,
        &std::collections::BTreeSet::new(),
    )?;
    let (controller, progress) =
        py__openciv3__human_units__HumanUnits__move_to_state(controls, x, y)?;
    session.controller = controller;
    let mut origin = (unit.x, unit.y);
    let mut steps = Vec::new();
    let mut messages = Vec::new();
    let mut battle = None;
    for (movement, destination) in progress.moves.iter().zip(path.steps) {
        messages.push(format!("Move: {:?}", movement.status).to_ascii_lowercase());
        if movement.combat.is_some() {
            battle = melee_playback_snapshot(movement, steps.len());
        }
        if movement.status == py__openciv3__unit_movement__MoveStatus::MOVED {
            steps.push((origin, destination));
        }
        origin = destination;
    }
    if let Some(stopped) = progress.stopped {
        if battle.is_none() {
            battle = melee_playback_snapshot(&stopped, steps.len());
        }
        messages.push(format!(
            "Stopped: {}",
            format!("{:?}", stopped.status).to_ascii_lowercase()
        ));
    }
    if messages.is_empty() {
        messages.push("No movement performed".into());
    }
    let (controls, _) = py__openciv3__human_units__HumanUnits__after_order_state(
        py__civ3_console__session__ConsoleSession__units(session)?,
    )?;
    session._units = Some(controls);
    Ok((
        session.clone(),
        messages.join("\n"),
        (unit.id, tint, art, steps),
        battle,
    ))
}

// The foreign movement renderer consumes the same visibility-filtered data from both engines.
pub fn py__civ3_console__native_api__unit_motion_data(
    session: &mut py__civ3_console__session__ConsoleSession,
) -> rt::Result<Vec<(i64, (i64, i64), Option<(i64, i64)>, String)>> {
    let game = &session.controller.game;
    let visible = &game
        .visibility
        .get(&game.human_player)
        .ok_or("Missing map visibility")?
        .visible;
    let prototypes = &game.scenario.rules.units;
    let mut rows = Vec::new();
    for unit in &game.units {
        let point = (unit.x, unit.y);
        if unit.owner == game.human_player || unit.hit_points <= 0 || !visible.contains(&point) {
            continue;
        }
        if unit.transported_by.is_some() {
            continue;
        }
        if unit.fortified || unit.worker_job.is_some() {
            rows.push((unit.id, point, None, String::new()));
            continue;
        }
        let previous = (unit.previous_x, unit.previous_y);
        let kind = &prototypes[rt::index(prototypes.len(), unit.prototype)?];
        let art = py__openciv3__standalone__replacement_art(&kind.name)
            .map(|name| format!("{name}|RUN"))
            .unwrap_or_default();
        rows.push((
            unit.id,
            point,
            visible.contains(&previous).then_some(previous),
            art,
        ));
    }
    Ok(rows)
}

#[cfg(test)]
mod combat_playback_tests {
    use super::*;

    fn campaign_after_first_turn() -> rt::Result<py__civ3_console__session__ConsoleSession> {
        std::env::set_current_dir(std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../.."))?;
        let mut session = py__civ3_console__native_api__create_session("Rome", "Chieftain")?;
        let (mut session, _) = py__civ3_console__native_api__advance(&mut session)?;
        let (mut session, _) = py__civ3_console__native_api__execute(&mut session, "select 0")?;
        let (mut session, _) = py__civ3_console__native_api__execute(&mut session, "found Rome")?;
        let (session, _) = py__civ3_console__native_api__execute(&mut session, "end")?;
        Ok(session)
    }

    fn field_battle(
        defender_type: &str,
    ) -> rt::Result<(py__civ3_console__session__ConsoleSession, i64, i64)> {
        let mut session = campaign_after_first_turn()?;
        let attacker = py__civ3_console__native_api__debug_move_barbarian(&mut session, 58, 52)?
            .parse::<i64>()?;
        let game = &mut session.controller.game;
        game.barbarian_activity = 3;
        let human = game.human_player;
        let prototype = game
            .scenario
            .rules
            .units
            .iter()
            .position(|unit| unit.name == defender_type)
            .ok_or("Missing defender prototype")? as i64;
        let defender = game
            .units
            .iter_mut()
            .find(|unit| unit.owner == human)
            .ok_or("Missing human unit")?;
        defender.name = defender_type.into();
        defender.prototype = prototype;
        defender.x = 56;
        defender.y = 52;
        defender.hit_points = 2;
        defender.movement_remaining = 2.0;
        let defender = defender.id;
        let barbarian = game
            .units
            .iter_mut()
            .find(|unit| unit.id == attacker)
            .unwrap();
        barbarian.fortified = false;
        barbarian.movement_remaining = 1.0;
        barbarian.hit_points = 3;
        game.visibility = py__openciv3__visibility__update_visibility(
            &game.world,
            &game.cities,
            &game.units,
            &game.scenario.rules,
            &game.ownership,
            game.visibility.clone(),
            None,
            &None,
        )?;
        Ok((session, attacker, defender))
    }

    #[test]
    fn barbarian_turn_replays_visible_fighters_and_commits_the_outcome() -> rt::Result<()> {
        let (session, attacker, defender) = field_battle("Warrior")?;
        let human = session.controller.game.human_player;
        for origin_visible in [true, false] {
            let mut session = session.clone();
            session.controller.rng = rt::random_new(4);
            let game = &mut session.controller.game;
            if !origin_visible {
                game.visibility
                    .get_mut(&human)
                    .unwrap()
                    .visible
                    .remove(&(58, 52));
            }
            let (next, message, battles) =
                py__civ3_console__native_api__turn_playback(&mut session, "end interactive")?;
            assert!(message.contains("Human turn 2 ready"), "{message}");
            assert_eq!(battles.len(), 1);
            let (_, attacker_figure, defender_figure, rounds, _, _, _, _) =
                battles[0].0.as_ref().unwrap();
            assert_eq!(
                attacker_figure.0,
                if origin_visible { attacker } else { -1 }
            );
            assert_eq!(attacker_figure.5.is_empty(), !origin_visible);
            assert_eq!(defender_figure.0, defender);
            let (attacker_hp, defender_hp) = *rounds.last().unwrap();
            let units = &next.controller.game.units;
            assert!(units.iter().all(|unit| unit.id != defender));
            assert_eq!(defender_hp, 0);
            let survivor = units.iter().find(|unit| unit.id == attacker).unwrap();
            assert_eq!((survivor.x, survivor.y), (56, 52));
            if origin_visible {
                assert_eq!(survivor.hit_points, attacker_hp);
            } else {
                assert!(rounds.iter().all(|&(attack_hp, _)| attack_hp == 0));
            }
        }
        Ok(())
    }

    #[test]
    fn defensive_shot_preserves_precombat_health_and_spends_the_charge() -> rt::Result<()> {
        let (mut session, attacker, defender) = field_battle("Warrior")?;
        let game = &mut session.controller.game;
        let prototype = game
            .scenario
            .rules
            .units
            .iter()
            .position(|unit| unit.name == "Catapult")
            .ok_or("Missing Catapult prototype")? as i64;
        let mut bombarder = game
            .units
            .iter()
            .find(|unit| unit.id == defender)
            .unwrap()
            .clone();
        bombarder.id = game.next_unit_id;
        game.next_unit_id += 1;
        bombarder.name = "Catapult".into();
        bombarder.prototype = prototype;
        bombarder.fortified = true;
        bombarder.defensive_bombards_remaining = 1;
        let bombarder_id = bombarder.id;
        game.units.push(bombarder);
        let before = game.units.iter().find(|unit| unit.id == attacker).unwrap();
        let tile = py__openciv3__world__WorldMap__tile_at(&game.world, 56, 52)?;
        let battle = py__openciv3__unit_movement__move_unit(
            game,
            before,
            &tile,
            &std::collections::BTreeSet::new(),
            None,
            &Some(rt::random_new(1)),
        )?;
        let (_, attacker, _, _, _, defensive_bombard, _, _) =
            melee_playback_snapshot(&battle, 0).unwrap();
        let (firing, hit) = defensive_bombard.unwrap();
        assert_eq!(firing.0, bombarder_id);
        assert!(hit);
        assert_eq!(attacker.3, 3);
        let next = commit_ai_combat(game.clone(), &battle)?;
        assert_eq!(
            next.units
                .iter()
                .find(|unit| unit.id == bombarder_id)
                .unwrap()
                .defensive_bombards_remaining,
            0,
        );
        Ok(())
    }

    #[test]
    fn defender_retreat_reports_the_destination_and_moves_both_units() -> rt::Result<()> {
        let (mut session, attacker, defender) = field_battle("Horseman")?;
        session.controller.rng = rt::random_new(7);
        let (next, _, battles) =
            py__civ3_console__native_api__turn_playback(&mut session, "end interactive")?;
        let (_, _, retreating, rounds, _, _, destination, advances) =
            battles[0].0.as_ref().unwrap();
        assert_eq!(retreating.0, defender);
        assert_eq!(*destination, Some((54, 52)));
        assert!(*advances);
        assert_eq!(rounds.last().unwrap().1, 1);
        let game = &next.controller.game;
        let point = |id| {
            let unit = game.units.iter().find(|unit| unit.id == id).unwrap();
            (unit.x, unit.y)
        };
        assert_eq!(point(defender), (54, 52));
        assert_eq!(point(attacker), (56, 52));
        Ok(())
    }

    #[test]
    fn ai_aircraft_replays_a_bombardment_and_commits_damage() -> rt::Result<()> {
        const AIR_DOMAIN: i64 = 2;
        const BOMBING_ORDER: i64 = 1 << 38;
        let mut session = campaign_after_first_turn()?;
        let game = &mut session.controller.game;
        let human = game.human_player;
        let opponent = game
            .players
            .iter()
            .find(|player| {
                player.included && player.civilization != 0 && player.civilization != human
            })
            .ok_or("Missing rival player")?
            .civilization;
        let catapult = game
            .scenario
            .rules
            .units
            .iter()
            .position(|unit| unit.name == "Catapult")
            .ok_or("Missing Catapult prototype")?;
        let aircraft = &mut game.scenario.rules.units[catapult];
        aircraft.domain = AIR_DOMAIN;
        aircraft.orders |= BOMBING_ORDER;
        aircraft.operational_range = 4;
        aircraft.bombard_strength = 50;
        let warrior = game
            .scenario
            .rules
            .units
            .iter()
            .position(|unit| unit.name == "Warrior")
            .ok_or("Missing Warrior prototype")? as i64;
        let defender = game
            .units
            .iter_mut()
            .find(|unit| unit.owner == human)
            .ok_or("Missing human unit")?;
        defender.name = "Warrior".into();
        defender.prototype = warrior;
        defender.x = 56;
        defender.y = 52;
        defender.hit_points = 2;
        let defender = defender.id;
        let bomber = game
            .units
            .iter_mut()
            .find(|unit| unit.owner == opponent)
            .ok_or("Missing rival unit")?;
        bomber.x = 58;
        bomber.y = 52;
        bomber.name = "Catapult".to_owned();
        bomber.prototype = catapult as i64;
        bomber.movement_remaining = 1.0;
        let bomber = bomber.clone();
        let (mut game, _) = py__openciv3__diplomacy_actions__declare_war_state(
            game.clone(),
            opponent,
            human,
            rt::random_new(1),
        )?;
        game.visibility = py__openciv3__visibility__update_visibility(
            &game.world,
            &game.cities,
            &game.units,
            &game.scenario.rules,
            &game.ownership,
            game.visibility.clone(),
            None,
            &None,
        )?;
        let action = py__civ3_ai__civilization_ai__escaped_5f706c61795f6169726372616674(
            &mut game,
            &bomber,
            rt::random_new(4),
        )?;
        let event = py__openciv3__turn_controller__CivilizationMoved {
            owner: opponent,
            units: vec![action],
            declaration: None,
        };
        let mut battles = Vec::new();
        record_turn_battles(&event, &mut battles);
        let [(None, Some((attacker, Some(target), point, hits, hp, _, _)))] = battles.as_slice()
        else {
            panic!("Expected one visible bombardment");
        };
        assert_eq!(
            (attacker.0, target.0, *point),
            (bomber.id, defender, (56, 52))
        );
        assert_eq!((*hits, *hp), (1, 1));
        assert_eq!(
            game.units
                .iter()
                .find(|unit| unit.id == defender)
                .unwrap()
                .hit_points,
            *hp
        );
        assert_eq!(
            game.units
                .iter()
                .find(|unit| unit.id == bomber.id)
                .unwrap()
                .movement_remaining,
            0.0
        );
        Ok(())
    }

    #[test]
    fn bombardment_commits_hits_and_spends_movement_even_on_a_miss() -> rt::Result<()> {
        let mut session = campaign_after_first_turn()?;
        let defender = py__civ3_console__native_api__debug_move_barbarian(&mut session, 56, 52)?
            .parse::<i64>()
            .unwrap();
        let game = &mut session.controller.game;
        let catapult = game
            .scenario
            .rules
            .units
            .iter()
            .position(|unit| unit.name == "Catapult")
            .ok_or("Missing Catapult prototype")? as i64;
        let human_player = game.human_player;
        let launcher = game
            .units
            .iter_mut()
            .find(|unit| unit.owner == human_player)
            .ok_or("Missing human unit")?;
        let launcher_id = launcher.id;
        launcher.name = "Catapult".into();
        launcher.prototype = catapult;
        launcher.movement_remaining = 1.0;
        game.units
            .iter_mut()
            .find(|unit| unit.id == defender)
            .unwrap()
            .hit_points = 2;
        let (session, _) =
            py__civ3_console__native_api__execute(&mut session, &format!("select {launcher_id}"))?;

        for (seed, expected_hits) in [(1, 1), (2, 0)] {
            let mut session = session.clone();
            session.controller.rng = rt::random_new(seed);
            let (_, _, replay) =
                py__civ3_console__native_api__bombard_replay(&mut session, 56, 52)?;
            let replay = replay.expect("Visible bombardment replay");
            assert_eq!(replay.3, expected_hits);
            let game = &session.controller.game;
            let unit = |id| game.units.iter().find(|unit| unit.id == id).unwrap();
            assert_eq!(unit(defender).hit_points, 2 - expected_hits);
            assert_eq!(unit(launcher_id).movement_remaining, 0.0);
            assert!(py__civ3_console__native_api__bombard_replay(&mut session, 56, 52).is_err());
        }
        Ok(())
    }
}
