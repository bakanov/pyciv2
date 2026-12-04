"""Human spending changes and current economic forecasts."""
from dataclasses import dataclass

from .citizen_moods import recalculate_all_moods_state
from .player_economy import PlayerCommerce, player_commerce
from .players import Player
from .turn_controller import TurnController


@dataclass(frozen=True)
class SpendingRequest:
    turn: int
    science: int
    luxury: int


@dataclass
class HumanEconomy:
    controller: TurnController

    def player(self, turn: int) -> Player:
        game = self.controller.game
        human = self.controller.human_turn
        player = game.players[game.human_player]
        if (game.automating_player or human is None or human.defeated or human.turn != turn or game.turn != turn
                or player.has_played_current_turn):
            raise ValueError('Spending changes require your current turn')
        return player

    def open(self) -> SpendingRequest:
        turn = self.controller.game.turn
        player = self.player(turn)
        return SpendingRequest(turn, player.science_rate, player.luxury_rate)

    def forecast(self, request: SpendingRequest) -> PlayerCommerce:
        return player_commerce(self.controller.game, self.player(request.turn))

    def apply(self, request: SpendingRequest, science: int, luxury: int) -> None:
        self.controller = self.apply_state(request, science, luxury)

    def apply_state(self, request: SpendingRequest, science: int, luxury: int) -> TurnController:
        player = self.player(request.turn)
        if (player.science_rate, player.luxury_rate) != (request.science, request.luxury):
            raise ValueError('Spending rates changed; reopen Economy')
        if not (0 <= science <= 10 and 0 <= luxury <= 10 and science + luxury <= 10):
            raise ValueError('Science and luxury spending cannot exceed 100% combined')
        player.science_rate, player.luxury_rate = science, luxury
        player.tax_rate = 10 - science - luxury
        game = self.controller.game
        game.players[player.civilization] = player
        self.controller.game = recalculate_all_moods_state(game)
        return self.controller
