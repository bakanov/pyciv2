"""Run a Python game session for the Rust Godot host over standard I/O."""

from __future__ import annotations

from contextlib import redirect_stdout
import json
import os
from pathlib import Path
from random import SystemRandom
import sys
from typing import Any

from openciv3.border_render import player_colors
from openciv3.civ3_paths import case_insensitive_file
from openciv3.media import MediaCatalog
from openciv3.pedia import PediaIcons
from openciv3.savegame import load, save
from openciv3.scenario_model import ScenarioDefinition
from openciv3.settings import Settings
from openciv3.unit_media import UnitMedia

from . import native_api as api
from .session import ConsoleSession
from .turn_notices import TurnNotice, military_notice


class ReferenceHost:
    def __init__(self) -> None:
        self.session: ConsoleSession | None = None
        self.scenario: ScenarioDefinition | None = None
        self.media: UnitMedia | None = None
        self.settings = Settings(Path("C7.ini"))
        self.experimental_ai = os.environ.get('OPENCIV3_EXPERIMENTAL_AI') == '1'
        self.harbor_trade = os.environ.get('OPENCIV3_HARBOR_TRADE', '1') == '1'
        self._advice_version: tuple[object, ...] | None = None
        if media_root := os.environ.get("OPENCIV3_SELECTED_MEDIA_ROOT"):
            self.settings.set("locations", "civ3InstallDir", media_root)
        self.textures: dict[str, str] = {}

    def refresh_trade_advice(self, session: ConsoleSession) -> list[TurnNotice]:
        from .harbor_quotes import _editable
        from .harbor_recommendations import refresh_purchase_advice
        from .turn_notices import report_line

        game = session.game
        book = game.harbor_trade
        if book is None or not _editable(session):
            return []
        player = game.players[game.human_player]
        version = (id(book), game.turn, id(game.world), frozenset(player.known_technologies), frozenset(player.contacts),
                   tuple((city.id, city.owner) for city in game.cities))
        if version == self._advice_version:
            return []
        arrivals = refresh_purchase_advice(game)
        self._advice_version = version
        return [report_line(f'Trade advisor · {row.message}') for row in arrivals]

    def configure_session(self, session: ConsoleSession, *, new_game: bool = False) -> ConsoleSession:
        if self.experimental_ai:
            from civ3_ai.experimental_ai import enable_experimental_ai
            from civ3_ai.league_ai import LeagueCivilizationAI
            from civ3_ai.war_diplomacy import Aggressiveness
            if not isinstance(session.controller.ai, LeagueCivilizationAI):
                requested = os.environ.get('OPENCIV3_AI_AGGRESSIVENESS', Aggressiveness.BALANCED.value)
                try:
                    level = Aggressiveness(requested)
                except ValueError:
                    level = Aggressiveness.BALANCED
                enable_experimental_ai(session.controller, aggressiveness=level)
        if self.harbor_trade and new_game:
            from openciv3.harbor_trade import enable_harbor_trade
            enable_harbor_trade(session.game)
        return session

    def ai_aggressiveness(self, session: ConsoleSession, requested: str) -> str:
        from civ3_ai.league_ai import LeagueCivilizationAI
        from civ3_ai.war_diplomacy import Aggressiveness

        controller = session.controller
        ai = controller.ai
        if not isinstance(ai, LeagueCivilizationAI):
            raise ValueError('Experimental AI is unavailable in this session')
        editable = (controller.human_turn is not None and ai.pending_trade is None and not session.game.game_over)
        if requested:
            if not editable:
                raise ValueError('Change AI aggressiveness during your turn.')
            ai.aggressiveness = Aggressiveness(requested)
        return json.dumps({'level': ai.aggressiveness.value, 'editable': editable})

    def prepare_media(self, definition: ScenarioDefinition) -> UnitMedia | None:
        if definition.source.suffix.casefold() != ".biq":
            return None
        catalog = MediaCatalog(Path.cwd(), self.settings)
        catalog.mod_paths = list(definition.options.mod_paths)
        return UnitMedia(catalog, encoding=self.settings.scenario_encoding)

    def scenario_frame(self, session: ConsoleSession, args: list[Any], media: UnitMedia) -> tuple[list[float], list[str]]:
        commands, strings = api.render_data_with_art(session, *args[:7], media.pedia, False, *args[7:])
        # Resolve paths before handing the ordered draw list to the Rust renderer.
        # An absolute clip keeps scenario layers distinct in the texture cache.
        for offset in range(0, len(commands), 16):
            opcode = commands[offset]
            if opcode not in (1, 6):
                continue
            index = int(commands[offset + 9])
            source = strings[index]
            if Path(source).is_absolute():
                continue
            if opcode == 6:
                if source not in self.textures:
                    textures = media.catalog.resolve_all(source, required=False)
                    self.textures[source] = str(textures[0]) if textures else source
                strings[index] = self.textures[source]
            else:
                art, _, action = source.rpartition("|")
                strings[index] = str(media.animation_path(art, action))
        return commands, strings

    def base_biq(self) -> Path:
        root = self.settings.civ3_root
        if root is None:
            raise ValueError("Configure the Civilization III media directory before loading a scenario")
        default = case_insensitive_file(root, "Conquests/conquests.biq")
        if default is None:
            raise FileNotFoundError("Could not find Conquests/conquests.biq")
        return default

    def world_definition(self) -> ScenarioDefinition:
        path = self.base_biq()
        return api.read_campaign_scenario(path, path, 0, self.settings.scenario_encoding)

    def scenario_picker(self, path: str) -> dict[str, Any]:
        self.scenario = api.read_campaign_scenario(
            Path(path), self.base_biq(), SystemRandom().getrandbits(31), self.settings.scenario_encoding,
        )
        media = self.prepare_media(self.scenario)
        if media is None:
            return json.loads(api.scenario_choices(self.scenario, PediaIcons()))
        choices = json.loads(api.scenario_choices(self.scenario, media.pedia))
        for profile in choices["profiles"]:
            if profile["portrait"]:
                try:
                    profile["portrait"] = str(media.catalog.resolve(profile["portrait"]))
                except FileNotFoundError:
                    profile["portrait"] = ""
        return choices

    def start_scenario(self, civilization: str, difficulty: str) -> str:
        definition = self.scenario
        if definition is None:
            raise ValueError("Choose a scenario first")
        session, message = api.advance(self.configure_session(
            api.create_scenario_session(definition, civilization, difficulty), new_game=True))
        self.media = self.prepare_media(definition)
        self.textures.clear()
        self.session = session
        return f"{message}\n{api.status(session)}"

    def resolve_playback_clip(self, key: str) -> str:
        if not key or self.media is None:
            return ""
        art, _, action = key.rpartition("|")
        try:
            return str(self.media.animation_path(art, action))
        except (OSError, ValueError):
            return ""

    def request(self, operation: str, args: list[Any]) -> Any:
        if operation == "unit_media_settings":
            return (self.media.catalog.mod_paths, self.media.encoding) if self.media is not None else None
        if operation == "campaign_assets":
            paths = [] if self.media is None else self.media.catalog.resolve_all(args[0], required=False)
            return [str(path) for path in paths]
        if operation == "campaign_asset":
            if self.media is None:
                return ""
            candidates = self.media.catalog.resolve_all(args[0], required=False)
            return str(candidates[0]) if candidates else ""
        if operation == "prepare_scenario":
            return self.scenario_picker(*args)
        if operation == "start_scenario":
            return self.start_scenario(*args)
        if operation == "world_options":
            return api.new_world_options(self.world_definition())
        if operation == "start_world":
            plan = args[0]
            definition = self.world_definition()
            game = api.create_world_game(
                definition, plan["civilization"], plan["difficulty"], plan["size_id"], plan["seed"],
                plan["landform"], plan["ocean"], plan["age"], plan["climate"], plan["temperature"],
                plan["barbarians"], plan["opponents"], plan["domination"], plan["conquest"],
                plan.get("classic_pacing", False),
            )
            session, message = api.advance(self.configure_session(api.session_from_world(game), new_game=True))
            self.media = self.prepare_media(definition)
            self.textures.clear()
            self.session = session
            return f"{message}\n{api.status(session)}"
        if operation == "start":
            civilization, difficulty = args
            session, _ = api.advance(self.configure_session(api.create_session(civilization, difficulty), new_game=True))
            session, _ = api.execute(session, "select 0")
            session, founded = api.execute(session, f"found {civilization}")
            session, research = api.execute(session, "research Pottery")
            self.session, _ = api.execute(session, "economy 10 0")
            self.media = None
            self.textures.clear()
            return f"{founded}\n{research}\n{api.status(self.session)}"

        if operation == "load":
            session = self.configure_session(ConsoleSession(load(Path(args[0]), allow_experimental=self.experimental_ai)))
            if session.units.active:
                session, _ = api.cycle_unit(session)
            self.media = self.prepare_media(session.game.scenario)
            self.textures.clear()
            self._advice_version = None
            self.session = session
            return f"Loaded Python save\n{api.status(self.session)}"

        session = self.session
        if session is None:
            raise ValueError("Start a campaign first")
        if operation == "trade_options":
            if self.experimental_ai and args[0] == '':
                from .experimental_treaties import incoming_treaty
                treaty = incoming_treaty(session)
                if treaty is not None:
                    return json.dumps({'experimental_treaty': treaty})
            return api.trade_options(session, *args)
        if operation == "quote_trade":
            return api.quote_trade(session, *args)
        if operation == "save":
            save(session.controller, Path(args[0]))
            return f"Saved Python game\n{api.status(session)}"
        if operation == "snapshot":
            self.refresh_trade_advice(session)
            return (
                api.map_data(session),
                api.minimap_data(session),
                api.selected_unit_id(session),
                api.unit_interface_data(session),
                api.status(session),
            )
        if operation == "focus":
            return api.campaign_focus(session.game)
        if operation == "capital_focus":
            return api.capital_focus(session.game)
        if operation == "route_preview":
            return api.route_preview(session, *args)
        if operation == "debug_move_barbarian":
            return api.debug_move_barbarian(session, *args)
        if operation == "debug_units":
            return api.debug_units(session)
        if operation == "unit_order_motion":
            if self.media is None:
                return api.standalone_unit_order_motion(session, args[0])
            return api.unit_order_motion(session, args[0], self.media.pedia, False)
        if operation == "unit_motion":
            if self.media is None:
                return api.unit_motion_data(session)
            return api.unit_motion_data_with_art(session, self.media.pedia, False)
        if operation == "frame":
            return (api.render_data(session, *args) if self.media is None
                    else self.scenario_frame(session, args, self.media))
        if operation == "map_options_report":
            return api.map_options_report(session)
        if operation == "riot_warning":
            return api.riot_warning(session)
        if operation == "victory_interface":
            return api.victory_interface(session)
        if operation == "advisor_interface":
            if args[0] == 'harbor-exchange':
                from .harbor_exchange import exchange
                try:
                    options = json.loads(args[1])
                    response = exchange(session, str(options.get('page', 'shop')), int(options.get('city', -1)),
                                        str(options.get('accept', '')), int(options.get('venue', -1)), fields=options)
                    if response.get('notice'):
                        self._advice_version = None
                except (ValueError, TypeError, AttributeError, OverflowError) as error:
                    response = {'error': str(error)}
                return json.dumps(response)
            if self.experimental_ai and args[0] == 'experimental-aggressiveness':
                return self.ai_aggressiveness(session, args[1])
            if self.experimental_ai and args[0] in ('experimental-treaties', 'experimental-quote'):
                from .experimental_treaties import quote_treaty, treaty_options
                try:
                    data = (treaty_options(session, args[1]) if args[0] == 'experimental-treaties'
                            else quote_treaty(session, json.loads(args[1])))
                except (ValueError, AttributeError) as error:
                    data = {'error': str(error)}
                return json.dumps(data)
            if self.media is None:
                return api.advisor_interface(session, *args)
            return api.advisor_interface_with_art(session, *args, self.media.pedia)
        if operation == "map_context":
            return api.map_context_data(session, *args)
        if operation == "city_plots":
            return api.city_plot_data(session, *args)
        if operation == "city":
            if self.media is None:
                return api.city_interface_data(session, *args)
            data = json.loads(api.city_interface_with_art(session, *args, self.media.pedia, False))
            for option in (data["production"], *data["production_choices"]):
                if option["art"]:
                    key = f'{option["art"]}|DEFAULT'
                    option["art"] = self.resolve_playback_clip(key) or option["art"]
            return json.dumps(data)
        if operation == "pedia":
            return api.civilization_pedia(session, *args)
        if operation == "select":
            self.session, message = api.select_tile(session, *args)
            return message
        if operation == "cycle":
            self.session, message = api.cycle_unit(session, *args)
            return message
        if operation == "bombard_replay":
            if self.media is None:
                self.session, message, battle = api.bombard_replay(session, *args)
                return message, battle
            self.session, message, battle = api.bombard_replay_with_art(session, args[0], args[1], self.media.pedia, False, args[2] if len(args) > 2 else "")
            return message, battle
        if operation == "move_replay":
            if self.media is None:
                self.session, message, movement, battle, notice = api.move_replay(session, *args)
                return message, movement, battle, notice
            self.session, message, movement, battle, notice = api.move_replay_with_art(
                session, args[0], args[1], self.media.pedia, False,
                args[2] if len(args) > 2 else "", args[3] if len(args) > 3 else False,
            )
            return message, movement, battle, notice
        if operation == "automation_replay":
            session.game.unit_sound_cues = []
            if self.media is None:
                self.session, message, route, notices = api.automation_replay(session, *args)
            else:
                self.session, message, route, notices = api.automation_replay_with_art(
                    session, *args, self.media.pedia, False)
            return message, route, notices, self.take_unit_audio(self.session)
        if operation in ("command", "command_audio", "unit_order", "turn_playback"):
            from .autopilot import autopilot_notices, policy_audit_notices, start_autopilot, stop_autopilot

            battles: list[api.TurnBattle] = []
            routes: list[api.TurnRoute] = []
            turn_notices: list[TurnNotice] = []
            watching = session.game.autopilot_mode
            previous_turn = session.game.turn
            previous_owners = {}
            if watching and operation == "turn_playback":
                previous_owners = {city.id: city.owner for city in session.game.cities}
            if operation != "command":
                session.game.unit_sound_cues = []
            if operation == "command" and args == ["autopilot on"]:
                message = start_autopilot(session)
            elif self.experimental_ai and operation == 'command' and args[0].startswith('experimental-treaty '):
                from .experimental_treaties import sign_treaty
                try:
                    message = sign_treaty(session, json.loads(args[0].removeprefix('experimental-treaty ')))
                except (ValueError, AttributeError) as error:
                    message = str(error)
            elif operation in ("command", "command_audio"):
                session, message = api.execute(session, *args)
                if watching and not session.game.autopilot_mode:
                    stop_autopilot(session)
            elif operation == "unit_order":
                session, message, turn_notices = api.execute_unit_order(session, *args)
            elif self.media is None:
                session, message, battles, routes, turn_notices = api.turn_playback(session, *args)
            else:
                session, message, battles, routes, turn_notices = api.turn_playback_with_art(
                    session, *args, self.media.pedia, False)
            self.session = session
            self._advice_version = None
            audio = self.take_unit_audio(session) if operation != "command" else []
            _, cities = api.execute(session, "cities")
            status = f"{message}\n{api.status(session)}\n{cities}"
            if operation == "turn_playback":
                turn_notices = [*policy_audit_notices(session, previous_turn), *turn_notices]
                turn_notices.extend(self.refresh_trade_advice(session))
                if watching:
                    turn_notices.extend(autopilot_notices(session, previous_owners))
                elif self.experimental_ai and session.controller.human_turn is not None:
                    from civ3_ai.league_ai import LeagueCivilizationAI
                    ai = session.controller.ai
                    if isinstance(ai, LeagueCivilizationAI):
                        game = session.game
                        rival = ai.take_hostility_warning(game)
                        if rival is not None:
                            name = game.scenario.civilizations[rival].name
                            turn_notices.append(military_notice(game, f"{name} is growing hostile toward us.", 1))
                return status, battles, routes, turn_notices, audio
            if operation in ("command_audio", "unit_order"):
                return status, turn_notices, audio
            return status
        raise ValueError(f"Unknown reference host operation: {operation}")

    def take_unit_audio(self, session: ConsoleSession) -> list[api.UnitAudioCue]:
        game = session.game
        pending = game.unit_sound_cues or []
        game.unit_sound_cues = None
        if not pending:
            return []
        if self.media is None:
            return api.unit_audio(game, pending)
        return api.unit_audio_with_art(game, pending, self.media.pedia, False)


def main() -> None:
    host = ReferenceHost()
    protocol = sys.stdout
    with redirect_stdout(sys.stderr):
        for line in sys.stdin:
            try:
                request = json.loads(line)
                result = {"ok": host.request(request["op"], request["args"])}
                response = json.dumps(result, ensure_ascii=False, allow_nan=False)
            except Exception as error:
                if host.session is not None:
                    host.session.game.unit_sound_cues = None
                response = json.dumps({"error": str(error) or type(error).__name__})
            protocol.write(response + "\n")
            protocol.flush()


if __name__ == "__main__":
    main()
