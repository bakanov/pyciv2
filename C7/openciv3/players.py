"""Mutable player state initialized from a selected Conquests scenario."""
from dataclasses import dataclass, field
from typing import Literal

from .scenario_model import ScenarioDefinition

StrategicPriority = Literal['expansion', 'exploration', 'war']


@dataclass
class Player:
    civilization: int
    included: bool
    human: bool
    can_be_picked: bool
    government: int
    era: int
    gold: int
    primary_color: int
    secondary_color: int
    known_technologies: set[int] = field(default_factory=set)
    science_rate: int = 5
    tax_rate: int = 5
    luxury_rate: int = 0
    skip_first_turn: bool = False
    has_played_current_turn: bool = False
    contacts: set[int] = field(default_factory=set)
    start_embassies: bool = False
    defeated: bool = False
    anarchy_until: int = 0
    researching: int | None = None
    last_gold_per_turn: int = 0
    beakers: int = 0
    turns_researched: int = 0
    free_technologies: int = 0
    research_queue: list[int] = field(default_factory=list)
    strategic_priorities: tuple[StrategicPriority, ...] = ()
    turns_until_priority_reevaluation: int = 0
    cities_lost: int = 0
    victory_points: int = 0
    golden_age_turns: int | None = None  # None means the civilization has never had one.

    @property
    def barbarian(self) -> bool:
        return self.civilization == 0

    @property
    def sits_out_first_turn(self) -> bool:
        return self.barbarian or self.skip_first_turn


def initialize_players(definition: ScenarioDefinition) -> list[Player]:
    """Preserve civilization indices so BIQ ownership references remain stable."""
    chosen = next((civ.index for civ in definition.playable
                   if civ.name == definition.selected_civilization), None)
    if chosen is None or definition.selected_difficulty not in {level.name for level in definition.difficulties}:
        raise ValueError("Select a playable civilization and difficulty before initializing players")
    rules = definition.rules
    if not rules.governments or len(rules.global_rules) != 1:
        raise ValueError("Player initialization needs governments and one global rules record")
    default_government = next((i for i, government in enumerate(rules.governments) if government.default_type), 0)
    allowed = set(definition.options.allowed_civilizations)
    playable = {civ.index for civ in definition.playable}
    players = [Player(civ.index, civ.index in allowed or civ.is_barbarian,
                      civ.index == chosen, civ.index in playable, default_government, 0,
                      rules.global_rules[0].starting_treasury if not definition.slots and civ.index in allowed else 0,
                      civ.primary_color, civ.secondary_color,
                      has_played_current_turn=civ.is_barbarian)
               for civ in definition.civilizations]
    for index, slot in enumerate(definition.slots):
        civilization = definition.assigned_civilizations[index]
        if civilization < 0:
            continue
        player = players[civilization]
        if not 0 <= slot.government < len(rules.governments):
            raise ValueError(f"LEAD[{index}] refers to invalid government {slot.government}")
        if not 0 <= slot.era < definition.era_count:
            raise ValueError(f"LEAD[{index}] refers to invalid era {slot.era}")
        player.government = slot.government
        player.era = slot.era
        player.gold = slot.cash
        player.skip_first_turn = slot.skip_first_turn
        player.can_be_picked = slot.human_allowed
        player.start_embassies = slot.start_embassies
        if slot.color > 0:
            player.primary_color = slot.color
        player.known_technologies.update(definition.civilizations[civilization].starting_techs)
        player.known_technologies.update(slot.starting_techs)
        players[civilization] = player
    if not definition.slots:
        for civilization in range(len(players)):
            player = players[civilization]
            if player.included and not player.barbarian:
                player.known_technologies.update(definition.civilizations[civilization].starting_techs)
                players[civilization] = player
    for player in players:
        if any(not 0 <= technology < len(rules.technologies) for technology in player.known_technologies):
            raise ValueError(f"Civilization {player.civilization} has an invalid starting technology")
    # Match ImportEmbassies: these flags establish mutual contact. Actual embassy
    # and alliance/deal state are separate and must not be inferred here.
    with_embassies = {player.civilization for player in players if player.start_embassies and not player.barbarian}
    for civilization in with_embassies:
        player = players[civilization]
        player.contacts.update(with_embassies - {civilization})
        players[civilization] = player
    return players
