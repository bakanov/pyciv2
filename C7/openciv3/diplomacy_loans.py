"""Collect diplomatic debt after the ordinary treasury phase."""
from .diplomacy import Loan
from .game_state import GameState


def settle_loans(game: GameState) -> GameState:
    remaining: list[Loan] = []
    diplomacy = game.diplomacy
    for loan in diplomacy.loans:
        if loan.next_turn > game.turn:
            remaining.append(loan)
            continue
        borrower, lender = game.players[loan.borrower], game.players[loan.lender]
        if lender.defeated and not borrower.defeated:
            continue
        due = loan.amount_due
        paid = 0 if borrower.defeated else min(due, max(0, borrower.gold))
        borrower.gold -= paid
        lender.gold += paid
        game.players[loan.borrower] = borrower
        game.players[loan.lender] = lender
        if paid < due:
            diplomacy.change_standing(loan.borrower, -12)
        elif paid == loan.remaining:
            diplomacy.change_standing(loan.borrower, 2)
        else:
            remaining.append(Loan(loan.borrower, loan.lender, loan.remaining - paid,
                                  loan.installments - 1, game.turn + 1, loan.market))
    diplomacy.loans = remaining
    game.diplomacy = diplomacy
    return game
