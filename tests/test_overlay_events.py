"""Event -> panel wiring in OverlayApp, against a recording stand-in window.

No display and no layer shell: OverlayApp is built with __new__ so only the
listener logic under test runs.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from bgtracker.parse import events as ev
from bgtracker.sim.client import SimResult
from bgtracker.state.game import BoardSnapshot, Minion, PlayerBoard
from bgtracker.state.opponents import OpponentMemory

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
pytest.importorskip("gi.repository.Gtk4LayerShell")

from bgtracker.overlay.app import OverlayApp  # noqa: E402


class RecordingWindow:
    """Captures every set_*/clear_* call the app makes."""

    def __init__(self):
        self.calls: list[tuple[str, tuple]] = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args))
        return record

    def last(self, name: str):
        for call, args in reversed(self.calls):
            if call == name:
                return args
        return None


def _board(hp: int = 20, tier: int = 3, player_id: int = 1) -> PlayerBoard:
    return PlayerBoard(
        player_id=player_id, bg_player_id=player_id,
        hero_card_id="TB_BaconShop_HERO_34",
        hero_entity_id=player_id, health=hp, armor=0, tier=tier,
        minions=(Minion(entity_id=2, card_id="CS2_065", position=1, attack=1, health=3),),
    )


def _app(mmr_prompt: bool = True) -> tuple[OverlayApp, RecordingWindow]:
    from bgtracker.config import Config

    app = OverlayApp.__new__(OverlayApp)
    window = RecordingWindow()
    app.window = window
    app.pipeline = None
    # The end-of-game handler consults the live Config, which the real
    # SettingsService owns and hands to everything downstream unchanged.
    app.settings = SimpleNamespace(cfg=Config(mmr_prompt=mmr_prompt))
    # What the real constructor does: an empty display, and a record of what
    # the window has been told so far so `render` can emit only differences.
    app.reset_state()
    return app, window


ODDS = SimResult(won_percent=63, tied_percent=9, lost_percent=28,
                 avg_damage_won=14, avg_damage_lost=9)
SNAPSHOT = BoardSnapshot(turn=7, friendly=_board(18), opponent=_board(27, 5))


def _prepare_opponent_hover(app: OverlayApp) -> PlayerBoard:
    board = _board(27, 5, player_id=4)
    memory = OpponentMemory()
    memory.record(6, board)
    app.pipeline = SimpleNamespace(memory=memory)
    app.on_event(ev.Standings(places=(
        ev.Standing(
            place=1, player_id=4, hero_card_id="TB_BaconShop_HERO_34",
            health=27,
        ),
        ev.Standing(
            place=2, player_id=5, hero_card_id="TB_BaconShop_HERO_52",
            health=24,
        ),
    )), None)
    app.on_event(ev.NextOpponent(player_id=4), None)
    return board


def test_phase_title_flips_across_a_whole_game():
    """Hero select -> combat -> recruit -> combat -> game over."""
    app, win = _app()
    seen = []

    app.on_event(ev.GameStart(), None)
    seen.append(win.last("set_phase")[0])
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    seen.append(win.last("set_phase")[0])
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.ShopReady(), None)
    seen.append(win.last("set_phase")[0])
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    seen.append(win.last("set_phase")[0])
    app.on_event(ev.GameEnd(placement=1), None)
    seen.append(win.last("set_phase")[0])

    assert seen == [
        "Hero Select", "Combat Forecast", "Recruit Phase",
        "Combat Forecast", "Game Over",
    ]


def test_combat_display_survives_the_engine_resolving_the_fight():
    """CombatEnd fires ~1s in; the player watches for 20-45s more.

    Acting on it flips the HUD to Recruit Phase and collapses the odds while
    the battle is still animating on screen.
    """
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    assert win.last("set_phase")[0] == "Combat Forecast"
    assert win.last("set_forecast_live") is None, "forecast collapsed too early"
    assert win.last("clear_board") is None, "enemy board cleared mid-animation"


def test_shop_ready_ends_the_combat_display():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_phase") == ("Recruit Phase", "18 HP · Tavern 3")
    assert win.last("set_forecast_live") == (False,)
    assert win.last("set_combat") == (False,)


def test_a_provisional_forecast_shows_before_the_run_finishes():
    """A heavy 7v7 board takes seconds to simulate; the odds block should not
    sit empty until then."""
    app, win = _app()
    rough = SimResult(won_percent=60, tied_percent=10, lost_percent=30,
                      avg_damage_won=13, avg_damage_lost=8, sims_run=400)
    app.on_event(ev.CombatForecast(snapshot=SNAPSHOT), rough)
    assert win.last("set_odds") == (60, 10, 30)
    assert win.last("set_phase")[0] == "Combat Forecast"

    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    assert win.last("set_odds") == (63, 9, 28), "final numbers did not replace the partial"


def test_a_forecast_without_numbers_is_ignored():
    """The guard is on the prediction, not the event: a partial with nothing in
    it must not blank a forecast already on screen."""
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatForecast(snapshot=SNAPSHOT), None)
    assert win.last("set_odds") == (63, 9, 28)


def test_the_result_waits_for_the_animation_to_finish():
    """CombatResult arrives ~1s into a fight the player watches for 20-45s.

    Showing it the moment it lands spoils the battle they are still watching,
    so it is banked and revealed at ShopReady — the same rule the phase title
    already follows.
    """
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatResult(turn=7, outcome="win", damage=14), None)
    assert win.last("set_result") is None, "result revealed mid-animation"

    app.on_event(ev.ShopReady(), None)
    assert win.last("set_result") == ("win", 14)


def test_the_forecast_stays_open_through_the_recruit_phase():
    """The forecast only becomes checkable once the fight is over, so that is
    the worst possible moment to hide it behind a hover."""
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatResult(turn=7, outcome="loss", damage=9), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_odds") == (63, 9, 28)
    assert win.last("set_result") == ("loss", 9)


def test_a_repeated_result_is_shown_again_for_the_next_fight():
    """Two combats in a row with the same (outcome, damage) — back-to-back ties
    are common — must each show their result caption.

    The renderer skips a setter whose value has not changed, and set_odds hides
    the result widget when the next fight's forecast arrives, so the second
    identical result has to be pushed afresh or it silently never reappears.
    """
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatResult(turn=7, outcome="tie", damage=0), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_result") == ("tie", 0)

    # A second fight: a different forecast (so set_odds fires and clears the
    # result widget), but the identical outcome.
    other = SimResult(won_percent=20, tied_percent=60, lost_percent=20,
                      avg_damage_won=0, avg_damage_lost=0)
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), other)
    mark = len(win.calls)   # everything past here belongs to the 2nd fight's end
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatResult(turn=7, outcome="tie", damage=0), None)
    app.on_event(ev.ShopReady(), None)
    assert ("set_result", ("tie", 0)) in win.calls[mark:], \
        "the second identical result was never re-shown"


def test_a_result_from_a_fight_with_no_forecast_is_still_shown():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatResult(turn=7, outcome="tie", damage=0), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_result") == ("tie", 0)


def test_a_new_game_clears_the_previous_result():
    app, win = _app()
    # The full sequence, so the result genuinely reaches the screen: ShopReady
    # only reveals it when a combat was actually being watched.
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatResult(turn=7, outcome="win", damage=14), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_result") == ("win", 14)

    app.on_event(ev.GameStart(), None)
    assert win.last("set_result") == (None, 0)


def test_a_result_that_never_reached_the_screen_needs_no_clearing():
    """A CombatResult with no combat behind it is banked and dropped.

    ShopReady is gated on having been in combat, so this one never becomes
    visible — and a new game therefore has nothing to clear. Asserted because
    the overlay only pushes values that changed, which makes "no call" a
    meaningful outcome rather than an accident.
    """
    app, win = _app()
    app.on_event(ev.CombatResult(turn=7, outcome="win", damage=14), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_result") is None, "revealed a result outside combat"
    app.on_event(ev.GameStart(), None)
    assert win.last("set_result") is None


def test_the_shop_forecast_says_how_stale_its_board_is():
    """The opponent keeps buying after you last saw them, so the number is a
    guess and has to admit it."""
    app, win = _app()
    board = _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8), ODDS)
    shown = win.last("set_hover_board")
    assert shown[2] == board
    assert "next opponent" in shown[1]
    text = shown[5]
    assert "63" in text and "28" in text
    assert "2 turns old" in text


def test_a_board_seen_this_turn_is_not_called_stale():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=8, turn=8), ODDS)
    assert "current" in win.last("set_hover_board")[5]


def test_next_opponent_stays_hidden_until_hovered():
    app, win = _app()
    _prepare_opponent_hover(app)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8), ODDS)
    assert app.state.next_forecast is not None
    assert win.last("set_hover_board") is None


def test_another_opponents_hover_never_shows_the_next_forecast():
    app, win = _app()
    _prepare_opponent_hover(app)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8), ODDS)
    app._on_hover_slot(1)
    shown = win.last("set_hover_board")
    assert "next opponent" not in shown[1]
    assert shown[5] is None


def test_leaving_an_opponent_clears_the_hover_popout():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    assert win.last("set_hover_board") is not None
    app._on_hover_slot(None)
    assert win.last("clear_hover_board") == ()


def test_a_new_opponent_drops_the_previous_forecast():
    """Odds for the player you are no longer facing are worse than none."""
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8), ODDS)
    assert win.last("set_hover_board")[5] is not None
    app.on_event(ev.NextOpponent(player_id=5), None)
    assert app.state.next_forecast is None
    shown = win.last("set_hover_board")
    assert "next opponent" not in shown[1]
    assert shown[5] is None


def test_an_unavailable_shop_forecast_replaces_stale_odds():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    event = ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8)
    app.on_event(event, ODDS)
    app.on_event(event, None)
    assert win.last("set_hover_board")[5] == "Odds unavailable for this board"
    reason = "Y’Shaarj’s summon is unknown until combat"
    app.on_event(ev.ShopForecast(4, 6, 8, reason=reason), None)
    assert win.last("set_hover_board")[5] == app.state.estimate == reason


def test_a_friendly_board_change_keeps_the_odds_labelled_as_recalculating():
    """Hiding them blanked the line on every buy, sell and reposition, while
    the board was being arranged against it. The label keeps it honest: it no
    longer claims its age, so it cannot pass for the new board's number."""
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8), ODDS)
    app.on_event(ev.ShopBoard(board=SNAPSHOT.friendly, turn=8), None)
    text = win.last("set_hover_board")[5]
    assert text.startswith("Win 63")
    assert text.endswith("recalculating…")
    assert "turns old" not in text


def test_a_failed_recalculation_does_not_leave_the_old_odds_standing():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    event = ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8)
    app.on_event(event, ODDS)
    app.on_event(ev.ShopBoard(board=SNAPSHOT.friendly, turn=8), None)
    app.on_event(event, None)
    app.on_event(ev.ShopBoard(board=SNAPSHOT.friendly, turn=8), None)
    assert win.last("set_hover_board")[5] == "Odds unavailable for this board"


def test_a_board_change_before_any_forecast_shows_nothing():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    app.on_event(ev.ShopBoard(board=SNAPSHOT.friendly, turn=8), None)
    assert win.last("set_hover_board")[5] is None


def test_the_shop_forecast_is_labelled_and_carries_lethal_risk():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    lethal = SimResult(won_percent=41, tied_percent=12, lost_percent=47,
                       avg_damage_won=6, avg_damage_lost=9, lost_lethal_percent=9.4)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8), lethal)
    assert win.last("set_hover_board")[5] == (
        "Win 41  ·  Tie 12  ·  Loss 47  ·  ☠ 9%  ·  2 turns old"
    )


def test_a_safe_board_carries_no_lethal_term():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    app.on_event(ev.ShopForecast(opponent_id=4, seen_turn=6, turn=8), ODDS)
    assert "☠" not in win.last("set_hover_board")[5]


def test_the_rail_rings_the_next_opponent_by_player_id():
    app, win = _app()
    _prepare_opponent_hover(app)
    app.on_event(ev.NextOpponent(player_id=5), None)
    app._flush()
    assert win.last("set_next_opponent") == (5,)


def test_shop_ready_outside_combat_is_ignored():
    """The marker also fires around hero select; it must not clobber the phase."""
    app, win = _app()
    app.on_event(ev.GameStart(), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_phase")[0] == "Hero Select"


def test_the_first_turn_ends_hero_select():
    """No fight precedes turn 1, so no ShopReady can flip the title."""
    app, win = _app()
    app.on_event(ev.GameStart(), None)
    app.on_event(ev.HeroPicked(card_id="TB_BaconShop_HERO_34"), None)
    assert win.last("set_phase")[0] == "Hero Select"
    app.on_event(ev.Standings(places=(_you(hp=30, armor=12, tier=1),)), None)
    app.on_event(ev.TurnChange(turn=1), None)
    assert win.last("set_phase") == ("Recruit Phase", "42 HP · Tavern 1")


def test_levelling_mid_phase_updates_the_recruit_meta():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_phase") == ("Recruit Phase", "18 HP · Tavern 3")
    app.on_event(ev.Standings(places=(_you(hp=18, tier=4),)), None)
    assert win.last("set_phase") == ("Recruit Phase", "18 HP · Tavern 4")


def test_your_row_taking_damage_mid_fight_does_not_reach_the_hud():
    """The leaderboard hero takes the damage while the fight still animates."""
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.Standings(places=(_you(hp=9, tier=3),)), None)
    assert win.last("set_phase")[0] == "Combat Forecast"
    assert "9 HP" not in win.last("set_phase")[1]
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_phase") == ("Recruit Phase", "9 HP · Tavern 3")


def _you(hp: int, tier: int | None, armor: int = 0) -> ev.Standing:
    return ev.Standing(place=1, player_id=1, hero_card_id="TB_BaconShop_HERO_34",
                       health=hp, armor=armor, tier=tier, you=True)


def test_phase_meta_reports_your_hp_not_the_opponents():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    assert win.last("set_phase")[1].startswith("18 HP")   # friendly board
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_phase")[1] == "18 HP · Tavern 3"


def test_medallion_keeps_its_combat_emphasis_for_the_whole_visible_fight():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    assert win.last("set_combat") == (True,)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    assert win.last("set_combat") == (True,), "lost combat emphasis mid-animation"
    app.on_event(ev.ShopReady(), None)
    assert win.last("set_combat") == (False,)


def test_turn_number_tracks_turn_changes():
    app, win = _app()
    app.on_event(ev.TurnChange(turn=7), None)
    assert win.last("set_turn") == (7,)
    app.on_event(ev.GameStart(), None)
    assert win.last("set_turn") == (None,)


def test_visible_combat_keeps_its_turn_until_the_animation_finishes():
    """GameState advances almost immediately, while PowerTaskList keeps the
    player in combat for another 20-45 seconds."""
    app, win = _app()
    app.on_event(ev.TurnChange(turn=7), None)
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)

    # The engine has resolved combat 7 and entered its internal turn 8, but
    # the player is still watching combat 7 and its forecast.
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.TurnChange(turn=8), None)
    assert win.last("set_turn") == (7,)
    assert app.state.turn == 7

    app.on_event(ev.ShopReady(), None)
    assert win.last("set_turn") == (8,)
    assert app.state.turn == 8


def test_combat_start_shows_the_forecast():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    assert win.last("set_odds") == (63, 9, 28)
    assert win.last("set_damage") == ("14", "9")


def test_odds_survive_the_end_of_combat():
    """The forecast is the reason the overlay exists.

    Combat resolves in seconds and the sim is awaited before the overlay is
    even told about it, so clearing on CombatEnd leaves almost no window to
    read the numbers — and none at all afterwards, when you are shopping and
    actually want to know how the fight went.
    """
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    assert win.last("set_odds") == (63, 9, 28), "odds were cleared when combat ended"
    assert win.last("set_damage") == ("14", "9"), "damage forecast was cleared too"


def test_a_new_combat_replaces_the_previous_forecast():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    later = SimResult(won_percent=10, tied_percent=5, lost_percent=85,
                      avg_damage_won=2, avg_damage_lost=20)
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), later)
    assert win.last("set_odds") == (10, 5, 85)


def test_combat_without_a_prediction_clears_stale_odds():
    """A board the mapper can't handle must not leave the last fight's numbers up."""
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatEnd(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), None)
    assert win.last("set_odds") == (None, None, None)
    assert win.last("set_status") == ("No odds",)


def test_simulating_leaves_the_recruit_phase_and_the_last_result_behind():
    """Until the first partial, the HUD kept the previous fight's pinned result."""
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatResult(turn=7, outcome="win", damage=14), None)
    app.on_event(ev.ShopReady(), None)
    app.on_event(ev.CombatSimulating(snapshot=SNAPSHOT), None)
    assert win.last("set_phase")[0] == "Combat Forecast"
    assert win.last("set_status") == ("Simulating…",)
    assert win.last("set_result") == (None, 0)
    assert win.last("set_odds") == (None, None, None)


def test_waiting_for_a_summon_clears_previous_odds_until_the_reveal():
    app, win = _app()
    app.on_event(ev.CombatStart(SNAPSHOT), ODDS)
    app.on_event(ev.CombatAwaitingSummon(SNAPSHOT), None)
    assert win.last("set_phase")[0] == "Combat Forecast"
    assert win.last("set_status") == ("Waiting for Y’Shaarj’s summon…",)
    assert win.last("set_odds") == (None, None, None)
    app.on_event(ev.CombatSimulating(SNAPSHOT), None)
    assert win.last("set_status") == ("Simulating…",)
    app.on_event(ev.CombatStart(SNAPSHOT), ODDS)
    assert win.last("set_odds") == (63, 9, 28)


def test_the_hud_names_why_a_fight_has_no_odds():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), None)
    app.on_event(ev.OddsUnavailable(reason="Y’Shaarj’s summon wasn’t recorded"), None)
    assert win.last("set_status") == ("No odds · Y’Shaarj’s summon wasn’t recorded",)


def test_a_failed_run_keeps_its_partial_odds_as_provisional():
    app, win = _app()
    app.on_event(ev.CombatSimulating(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatForecast(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), None)
    app.on_event(ev.OddsUnavailable(reason="simulator crashed"), None)
    assert win.last("set_odds") == (63, 9, 28)
    assert win.last("set_status") == ("Provisional · simulator crashed",)


def test_the_next_fight_does_not_inherit_provisional_odds():
    app, win = _app()
    app.on_event(ev.CombatForecast(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), None)
    later = BoardSnapshot(turn=8, friendly=SNAPSHOT.friendly, opponent=SNAPSHOT.opponent)
    app.on_event(ev.CombatStart(snapshot=later), None)
    assert win.last("set_odds") == (None, None, None)
    assert win.last("set_status") == ("No odds",)


def test_a_later_supported_combat_clears_the_unavailable_message():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), None)
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    assert win.last("set_status") == ("",)


def test_new_game_clears_the_forecast():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.GameStart(), None)
    assert win.last("set_odds") == (None, None, None)


def test_game_end_clears_the_forecast():
    app, win = _app()
    app.on_event(ev.CombatStart(snapshot=SNAPSHOT), ODDS)
    app.on_event(ev.GameEnd(placement=3), None)
    assert win.last("set_odds") == (None, None, None)


# -- the end-of-game MMR nudge -----------------------------------------
# The rating is read off the post-game banner when it can be; the nudge asks
# only when that read has given up, at the one moment the number is still on
# screen. It is a hole in the overlay's click-through guarantee for as long as
# it is up, so when it comes down matters as much as when it goes up.
def _missed(app) -> None:
    app.on_event(ev.GameEnd(placement=3), None)
    app.on_event(ev.RatingMissed(reason="not seen on screen"), None)


def test_game_end_alone_does_not_ask_yet():
    """The screen read is still running; asking now would flash the nudge up
    and take it down again a second later."""
    app, win = _app()
    app.on_event(ev.GameEnd(placement=3), None)
    assert win.last("set_mmr_prompt") is None


def test_a_missed_read_asks_for_a_rating():
    app, win = _app()
    _missed(app)
    assert win.last("set_mmr_prompt") == (True,)


def test_a_game_that_ended_without_a_placement_still_asks():
    """`finalize()` flushes a GameEnd carrying None when the placement tags
    never arrived. The game is still over, and the rating still moved."""
    app, win = _app()
    app.on_event(ev.GameEnd(placement=None), None)
    app.on_event(ev.RatingMissed(reason="not seen on screen"), None)
    assert win.last("set_mmr_prompt") == (True,)


def test_a_screen_read_shows_the_rating_and_does_not_ask():
    app, win = _app()
    app.on_event(ev.GameEnd(placement=3), None)
    app.on_event(ev.RatingRead(rating=6143, delta=44), None)
    assert win.last("set_mmr_prompt") is None
    assert app.state.status == "MMR 6143 (+44)"


def test_a_loss_shows_its_sign():
    app, _ = _app()
    app.on_event(ev.RatingRead(rating=6099, delta=-98), None)
    assert app.state.status == "MMR 6099 (-98)"


def test_the_next_game_takes_the_nudge_down():
    """Also what keeps catch-up quiet: a replayed GameEnd is followed by a
    miss, and every catch-up game but the last is followed by a GameStart."""
    app, win = _app()
    _missed(app)
    app.on_event(ev.GameStart(), None)
    assert win.last("set_mmr_prompt") == (False,)


def test_the_nudge_times_out():
    app, win = _app()
    _missed(app)
    app._mmr_timed_out()
    assert win.last("set_mmr_prompt") == (False,)
    assert app.state.mmr_prompt is False


def test_the_setting_suppresses_the_nudge_entirely():
    app, win = _app(mmr_prompt=False)
    _missed(app)
    assert win.last("set_mmr_prompt") is None
    assert app.state.mmr_prompt is False


def test_turning_the_setting_off_takes_a_visible_nudge_down():
    """Every setting applies live; this one would otherwise wait for a game."""
    app, win = _app()
    _missed(app)
    app.settings.cfg.mmr_prompt = False
    app._apply_overlay({"mmr_prompt"})
    assert win.last("set_mmr_prompt") == (False,)


def test_a_lobby_reading_shows_the_rating_alone():
    app, win = _app()
    app.on_event(ev.GameEnd(placement=4), None)
    app.on_event(ev.RatingRead(rating=6069), None)
    assert app.state.status == "MMR 6069"
    assert win.last("set_mmr_prompt") is None


def test_a_tracker_notice_shows_while_idle():
    """The tracker is launched by the game; its console is read by nobody."""
    app, win = _app()
    app.on_event(ev.TrackerNotice(kind="sim", text="Combat simulator not running — odds are off"), None)
    assert win.last("set_status") == ("Combat simulator not running — odds are off",)


def test_a_missing_log_outranks_a_missing_simulator():
    app, win = _app()
    app.on_event(ev.TrackerNotice(kind="sim", text="sim down"), None)
    app.on_event(ev.TrackerNotice(kind="log", text="restart Hearthstone"), None)
    assert win.last("set_status") == ("restart Hearthstone",)
    app.on_event(ev.TrackerNotice(kind="log", text=None), None)
    assert win.last("set_status") == ("sim down",)
    app.on_event(ev.TrackerNotice(kind="sim", text=None), None)
    assert win.last("set_status") == ("waiting for game…",)


def test_a_notice_never_overwrites_a_game_in_progress():
    app, win = _app()
    app.on_event(ev.GameStart(), None)
    app.on_event(ev.TrackerNotice(kind="sim", text="sim down"), None)
    assert win.last("set_status") == ("Waiting — choose your hero",)


def test_guide_waits_for_shop_and_discards_stale_suggestions():
    app, win = _app()
    app.on_event(ev.CombatStart(SNAPSHOT), ODDS)
    _prepare_opponent_hover(app)
    app.on_event(ev.TurnChange(8), None)
    app.on_event(ev.ShopForecast(4, 6, 8, 6.2), ODDS)
    app.on_event(ev.PositionAdvice(4, 8, (1, 0), 7), None)
    assert not app.state.guide
    app.on_event(ev.ShopReady(), None)
    guide, = win.last("set_guide")
    assert "2 turns old" in guide[1] and "+6.2" in guide[3] and "2 1" in guide[4]
    app.on_event(ev.ShopBoard(_board(), 8), None)
    assert app.state.guide[-2:] == ("", "")
    app.on_event(ev.NextOpponent(5), None)
    assert "Not scouted" in app.state.guide[1]
    app.on_event(ev.GameEnd(4), None)
    assert not app.state.guide


def test_session_carries_rating_but_drops_recap_at_game_start():
    app, win = _app()
    app.on_event(ev.GameEnd(1), None)
    app.on_event(ev.SessionSummary((1, 7), 5000, "T9 · win", _board()), None)
    app.on_event(ev.RatingRead(5020, 20), None)
    session, rating, recap = win.last("set_session")
    assert "4.0 avg" in session[0] and "50%" in session[1]
    assert rating == "MMR 5020 (+20)" and "T9" in recap
    assert app.state.board is not None
    app.on_event(ev.GameStart(), None)
    assert app.state.board is None
    assert win.last("set_session") == (session, rating, "")
    app._manual_rating(None, 5100)
    assert win.last("set_session")[1] == "Latest MMR 5100"


def test_observed_tiers_accumulate_for_the_same_player():
    app, win = _app()
    _prepare_opponent_hover(app)
    app._on_hover_slot(0)
    for tier in (2, 2, 4):
        app.on_event(ev.Standings((ev.Standing(1, 4, "HERO", tier=tier),)), None)
    assert "Tiers 2 → 4" in win.last("set_hover_board")[1]
