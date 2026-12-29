"""Typed events emitted by the live parser onto the app-wide queue."""

from __future__ import annotations

from dataclasses import dataclass

from bgtracker.state.game import BoardSnapshot, PlayerBoard


@dataclass(frozen=True)
class GameStart:
    game_type: int | None = None
    # Log-derived identity (game start timestamp) — stable across tracker
    # restarts that replay the same log, used to dedupe history rows.
    log_id: str | None = None


@dataclass(frozen=True)
class HeroPicked:
    card_id: str


@dataclass(frozen=True)
class TurnChange:
    turn: int


@dataclass(frozen=True)
class CombatAwaitingSummon:
    """The starting boards are frozen, but Embrace Your Rage has yet to reveal its roll."""

    snapshot: BoardSnapshot


@dataclass(frozen=True)
class CombatStart:
    snapshot: BoardSnapshot


@dataclass(frozen=True)
class CombatEnd:
    snapshot: BoardSnapshot
    # PLAYER_IDs eliminated so far, this fight included. A lethal takes the
    # loser's hero out of PLAY before this event, so the snapshot alone cannot
    # tell a kill from an opponent it simply no longer sees.
    eliminated: frozenset[int] = frozenset()


@dataclass(frozen=True)
class CombatForecast:
    """A provisional forecast for a fight already in progress.

    Raised repeatedly as a run tightens, before the `CombatStart` that carries
    the final numbers. Purely a display refresh — nothing durable should be
    derived from it, because the figures are still moving.
    """

    snapshot: BoardSnapshot


@dataclass(frozen=True)
class CombatSimulating:
    """A run has started for this fight; odds are on the way.

    Derived by the pipeline, fanned out before it awaits the simulator, and
    only when a run will actually start. It is what lets the HUD leave the
    recruit phase — and the previous fight's result — the moment combat
    begins, rather than when the first partial lands.
    """

    snapshot: BoardSnapshot


@dataclass(frozen=True)
class OddsUnavailable:
    """This fight gets no forecast, and why — short enough for the HUD.

    Derived by the pipeline right after a `CombatStart` that carries no
    prediction. See docs/superpowers/specs/2026-09-30-odds-states-design.md.
    """

    reason: str


@dataclass(frozen=True)
class TrackerNotice:
    """A problem with the tracker itself, for a player who never sees its console.

    Derived by the pipeline. `kind` groups notices that clear together ('log',
    'sim'); `text = None` clears that kind. See
    docs/superpowers/specs/2026-09-30-tracker-notices-design.md.
    """

    kind: str
    text: str | None


@dataclass(frozen=True)
class CombatResult:
    """How the fight the tracker just forecast actually went.

    Derived by the pipeline from the HP swing across the combat, not parsed —
    it exists so the overlay can show the forecast against what happened
    instead of the forecast alone. Raised alongside `CombatEnd`, which means it
    arrives while the player is still watching the battle animate: whoever
    displays it must hold it until `ShopReady`.
    """

    turn: int
    outcome: str | None      # 'win' | 'tie' | 'loss' | 'ghost' | None (unknown)
    damage: int = 0          # HP that actually changed hands


@dataclass(frozen=True)
class ShopReady:
    """The combat animation finished and the player is back at the shop.

    CombatEnd fires when the engine has *resolved* the fight, which happens
    about a second after it starts; the client then spends 20-45s animating
    it. Anything the player looks at — the phase title, the odds — must follow
    this event instead, or it changes while they are still watching the fight.
    """


@dataclass(frozen=True)
class ShopBoard:
    """The friendly board changed during the recruit phase.

    Emitted only when the projection actually differs from the last one, so a
    consumer can treat every one of these as a real change.
    """

    board: PlayerBoard
    turn: int
    damage_cap: int = 0


@dataclass(frozen=True)
class SessionSummary:
    places: tuple[int, ...]
    rating: int | None
    highlight: str
    board: PlayerBoard | None


@dataclass(frozen=True)
class PositionAdvice:
    opponent_id: int
    turn: int
    order: tuple[int, ...]
    gain: float


@dataclass(frozen=True)
class ShopForecast:
    """Odds against the next opponent's last-seen board, from the shop.

    A guess, and labelled as one: the opponent goes on buying after you last
    saw them, so `seen_turn` is how stale the board behind this number is.
    """

    opponent_id: int
    seen_turn: int
    turn: int
    win_delta: float | None = None
    reason: str | None = None


@dataclass(frozen=True)
class NextOpponent:
    player_id: int


@dataclass(frozen=True)
class Standing:
    """One player's row on the leaderboard."""

    place: int
    player_id: int          # hero PLAYER_ID tag — the stable per-player identity
    hero_card_id: str | None
    health: int = 0
    armor: int = 0
    tier: int | None = None
    dead: bool = False
    you: bool = False

    @property
    def total_health(self) -> int:
        return self.health + self.armor


@dataclass(frozen=True)
class Standings:
    """Current leaderboard order, best place first."""

    places: tuple[Standing, ...]


@dataclass(frozen=True)
class GameEnd:
    placement: int | None
    # Some final fights never transition back to the shop. Only include
    # eliminations observed during that fight, excluding a local concede.
    eliminated: frozenset[int] = frozenset()


@dataclass(frozen=True)
class RatingRead:
    """The post-game screen was read and the rating recorded. Derived by the
    pipeline, never parsed: no log carries a rating."""

    rating: int
    delta: int | None = None   # None: read off the lobby, which shows no change


@dataclass(frozen=True)
class RatingMissed:
    """No rating was read for the game that just ended — the cue for the
    manual nudge. Exactly one of these or `RatingRead` follows every GameEnd."""

    reason: str


@dataclass(frozen=True)
class LobbyTribes:
    """Tribes confirmed in this lobby so far, sorted, as the card DB names them.

    Only ever grows within a game: a tribe is added the first time Bob offers
    a single-tribe pool minion of it. The log never states the lobby's tribes,
    so a tribe not offered yet is simply absent, never guessed. See
    docs/superpowers/specs/2026-10-12-lobby-tribes-panel-design.md.
    """

    tribes: tuple[str, ...]


@dataclass(frozen=True)
class Buffs:
    """Friendly player's curated buffs and turn economy.

    entries: (label, atk, health) board-buff counters — Blood Gem, Spell
             Power, Undead, Beetle Army, Goldrinn — already baked into the board.
    shop:    (label, atk, health) tavern shop buffs — every tribe the reader
             recognizes, unfiltered. The panel draws only the Elemental row
             out of this; see overlay/window.py::set_buffs.
    gold_next_turn: net gold banked for next turn; negative if overdrawn.
    free_rerolls:   free rerolls available this turn.
    """

    entries: tuple[tuple[str, int, int], ...]
    shop: tuple[tuple[str, int, int], ...] = ()
    gold_next_turn: int = 0
    free_rerolls: int = 0


Event = (
    GameStart
    | HeroPicked
    | TurnChange
    | CombatAwaitingSummon
    | CombatStart
    | CombatForecast
    | CombatSimulating
    | OddsUnavailable
    | TrackerNotice
    | CombatEnd
    | CombatResult
    | ShopReady
    | ShopBoard
    | SessionSummary
    | PositionAdvice
    | ShopForecast
    | NextOpponent
    | Standings
    | GameEnd
    | RatingRead
    | RatingMissed
    | Buffs
    | LobbyTribes
)
