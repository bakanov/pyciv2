"""Turn-guarded human research targets and free discoveries."""
from dataclasses import dataclass

from .players import Player
from .research import (
    available_technologies, claim_free_technology, queue_research, research_path, start_queued_research,
)
from .turn_controller import TurnController


@dataclass(frozen=True)
class ResearchRequest:
    turn: int
    free: bool


@dataclass
class HumanResearch:
    controller: TurnController

    def player(self, request: ResearchRequest) -> Player:
        game = self.controller.game
        human = self.controller.human_turn
        player = game.players[game.human_player]
        if (game.observer_mode or human is None or human.defeated or human.turn != request.turn or game.turn != request.turn
                or player.has_played_current_turn or request.free != (player.free_technologies > 0)):
            raise ValueError('Research choices changed; reopen Research during your turn')
        return player

    def open(self) -> ResearchRequest:
        game = self.controller.game
        request = ResearchRequest(game.turn, game.players[game.human_player].free_technologies > 0)
        self.player(request)
        return request

    def options(self, request: ResearchRequest) -> tuple[int, ...]:
        player = self.player(request)
        return tuple(index for index, tech in enumerate(self.controller.game.scenario.rules.technologies)
                     if tech.era <= player.era and index not in player.known_technologies)

    def immediate_options(self, request: ResearchRequest) -> list[int]:
        player = self.player(request)
        options = available_technologies(self.controller.game, player)
        if player.research_queue and (first := player.research_queue[0]) in options:
            options.remove(first)
            options.insert(0, first)
        return options

    def prepare_prompt(self, *, enabled: bool) -> bool:
        """Return whether a choice needs the advisor and start research automatically when configured."""
        game = self.controller.game
        if not any(city.owner == game.human_player and city.size > 0 for city in game.cities):
            return False
        request = self.open()
        player = self.player(request)
        if not request.free and player.researching is not None:
            return False
        options = self.immediate_options(request)
        if not options:
            return False
        if request.free or enabled:
            return True
        self.choose(request, options[0])
        return False

    def choose(self, request: ResearchRequest, technology: int, *, append: bool = False,
               plan_only: bool = False) -> None:
        player = self.player(request)
        if technology not in self.options(request):
            raise ValueError('This technology is no longer available')
        game = self.controller.game
        if request.free and not plan_only:
            if not claim_free_technology(game, player, technology):
                raise ValueError('Free technology cannot be claimed')
        else:
            if append:
                queue_research(game, player, technology, append=True)
                return
            if player.research_queue and player.research_queue[0] == technology:
                if player.researching == technology or start_queued_research(game, player):
                    return
            path = research_path(game, player, technology)
            # Confirming an unchanged target must not discard invested research.
            if player.research_queue == path and player.researching == path[0]:
                return
            if len(path) == 1 and path[0] == player.researching:
                player.research_queue = path
                return
            player.research_queue = path
            player.researching = path[0]
            player.beakers = 0
            player.turns_researched = 0
            game.players[player.civilization] = player
            self.controller.game = game
