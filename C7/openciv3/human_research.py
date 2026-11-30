"""Turn-guarded human research targets and free discoveries."""
from dataclasses import dataclass

from .players import Player
from .research import claim_free_technology, queue_research, research_path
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
        if (human is None or human.defeated or human.turn != request.turn or game.turn != request.turn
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

    def choose(self, request: ResearchRequest, technology: int, *, append: bool = False) -> None:
        player = self.player(request)
        if technology not in self.options(request):
            raise ValueError('This technology is no longer available')
        game = self.controller.game
        if request.free:
            if not claim_free_technology(game, player, technology):
                raise ValueError('Free technology cannot be claimed')
        else:
            if append:
                queue_research(game, player, technology, append=True)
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
