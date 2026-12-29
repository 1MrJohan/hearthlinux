"""New hero powers from December captures, from parser to recorded reason."""

import asyncio
from dataclasses import replace

import pytest

from bgtracker.app import Pipeline
from bgtracker.history import review
from bgtracker.history.db import HistoryDB
from bgtracker.parse import events as ev
from bgtracker.parse.exporter import LiveGameProcessor
from bgtracker.sim.mapper import simulation_blocker, to_battle_info

from .synthetic import rage_game, recruit_phase_game
from .test_mapper import _with_power, snapshot_from_synthetic
from .test_shop_forecast import StubSim


def _start(events):
    [snapshot] = [e.snapshot for e in events if isinstance(e, ev.CombatStart)]
    return snapshot


def test_broodmother_uses_whelp_size_and_current_progress():
    b = recruit_phase_game()
    b.entity(7, "BG22_HERO_305p", CARDTYPE="HERO_POWER", ZONE="PLAY", CONTROLLER=1,
             TAG_SCRIPT_DATA_NUM_1=9, TAG_SCRIPT_DATA_NUM_3=8, SCORE_VALUE_2=2)
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    b.tag_change(7, "TAG_SCRIPT_DATA_NUM_1", 10)
    snap = _start(LiveGameProcessor().feed(b.lines))
    info = to_battle_info(snap)
    [p] = info["playerBoard"]["player"]["heroPowers"]
    assert (p["info"], p["scoreValue2"]) == (9, 2)
    assert p["cardId"] in info["trackerCombatCardIds"]


@pytest.mark.parametrize("nums", [None, (), (0, 0, 0), (-1, 0, 0)])
def test_broodmother_without_a_size_blocks(nums):
    snap = _with_power(snapshot_from_synthetic(), "opponent", "BG22_HERO_305p",
                       hero_power_nums=nums)
    assert simulation_blocker(snap) == "hero power state not recorded: BG22_HERO_305p"


@pytest.mark.parametrize("token", range(1, 5))
def test_invocation_requires_activation_state_and_ignores_exhausted(token):
    for active in (True, False, None):
        snap = _with_power(snapshot_from_synthetic(), "opponent", f"BG22_HERO_001p_t{token}",
                           hero_power_used=not active, hero_power_activated=active)
        info = to_battle_info(snap)
        if active is None:
            assert info is None
        else:
            [power] = info["opponentBoard"]["player"]["heroPowers"]
            assert power["used"] is active
            assert power["cardId"] in info["trackerCombatCardIds"]


@pytest.mark.parametrize("friendly", [True, False])
def test_rage_resolves_across_reads_without_resnapshotting(friendly):
    proc = LiveGameProcessor()
    lines = rage_game(friendly=friendly).lines
    split = next(i for i, line in enumerate(lines) if "BlockType=TRIGGER" in line)
    before = proc.feed(lines[:split])
    assert any(isinstance(e, ev.CombatAwaitingSummon) for e in before)
    assert not any(isinstance(e, ev.CombatStart) for e in before)
    after = proc.feed(lines[split:])
    snap = _start(after)
    assert snap.friendly.minions[0].attack == 2
    assert len(snap.friendly.minions) == len(snap.opponent.minions) == 1
    info = to_battle_info(snap)
    player = info["playerBoard" if friendly else "opponentBoard"]["player"]
    [power] = player["heroPowers"]
    assert power["used"] and power["info"] == "BG36_100"
    assert power["entityId"] == 1271
    assert not info["opponentBoard"]["player"].get("hand")


def test_rage_waits_for_both_sides_and_accepts_a_late_creator_tag():
    proc = LiveGameProcessor()
    lines = rage_game(mirror=True).lines
    split = next(i for i, line in enumerate(lines) if "tag=CREATOR value=1272" in line)
    before = proc.feed(lines[:split])
    assert not any(isinstance(e, ev.CombatStart) for e in before)
    snap = _start(proc.feed(lines[split:]))
    assert snap.friendly.hero_power_summon == "BG_CS2_065"
    assert snap.opponent.hero_power_summon == "BG36_100"
    assert simulation_blocker(snap) is None


def test_input_ending_during_a_roll_releases_only_one_snapshot():
    proc = LiveGameProcessor()
    lines = rage_game().lines
    split = next(i for i, line in enumerate(lines) if "BlockType=TRIGGER" in line)
    proc.feed(lines[:split])
    snap = _start(proc.finalize())
    assert snap.opponent.awaiting_rage
    assert not proc.finalize()


@pytest.mark.parametrize("kwargs", [{"reveal": False}, {"reveal": False, "final": True},
                                    {"attack": True}])
def test_unresolved_rage_releases_one_blocked_snapshot_before_end(kwargs):
    events = LiveGameProcessor().feed(rage_game(**kwargs).lines)
    snap = _start(events)
    assert simulation_blocker(snap) == "Embrace Your Rage summon unknown"
    assert to_battle_info(snap) is None
    boundaries = (ev.CombatStart, ev.CombatEnd, ev.GameEnd)
    assert next(type(e) for e in events if isinstance(e, boundaries)) is ev.CombatStart


def test_shop_power_activation_invalidates_previous_board():
    b = recruit_phase_game()
    b.entity(7, "TB_BaconShop_HP_103", CARDTYPE="HERO_POWER", ZONE="PLAY", CONTROLLER=1)
    b.tag_change("GameEntity", "TURN", 1)
    proc = LiveGameProcessor()
    before = proc.feed(b.lines)
    [original] = [e.board for e in before if isinstance(e, ev.ShopBoard)]
    assert not original.awaiting_rage
    b.tag_change(7, "EXHAUSTED", 1)
    after = proc.feed(b.lines[-1:])
    [activated] = [e.board for e in after if isinstance(e, ev.ShopBoard)]
    assert activated.awaiting_rage


def test_unused_rage_needs_no_summon():
    events = LiveGameProcessor().feed(rage_game(used=False, reveal=False).lines)
    assert not any(isinstance(e, ev.CombatAwaitingSummon) for e in events)
    info = to_battle_info(_start(events))
    [power] = info["opponentBoard"]["player"]["heroPowers"]
    assert not power["used"]


def test_historical_opening_with_live_reveal_does_not_run_old_combat():
    proc = LiveGameProcessor()
    lines = rage_game().lines
    split = next(i for i, line in enumerate(lines) if "BlockType=TRIGGER" in line)
    sim = StubSim()
    pipe = Pipeline(sim, None)
    asyncio.run(pipe.handle(proc.feed(lines[:split]), historical=True))
    asyncio.run(pipe.handle(proc.feed(lines[split:])))
    assert sim.calls == []


def test_rage_summon_stays_in_history_but_is_not_reused_for_shop(tmp_path, monkeypatch):
    db = HistoryDB(tmp_path / "history.db")
    sim = StubSim()
    pipe = Pipeline(sim, db)
    updates = []
    pipe.listeners.append(lambda event, result: updates.append(event))
    snap = _start(LiveGameProcessor().feed(rage_game().lines))
    snap = replace(snap, opponent=replace(snap.opponent, bg_player_id=4))
    monkeypatch.setattr("bgtracker.app.SHOP_DEBOUNCE", 0)

    async def run():
        await pipe.handle([ev.GameStart(), ev.CombatStart(snap), ev.CombatEnd(snap),
                           ev.TurnChange(4), ev.NextOpponent(4), ev.ShopBoard(snap.friendly, 4)])
        await pipe._shop_task

    asyncio.run(run())
    assert sim.lanes == [False]
    [forecast] = [e for e in updates if isinstance(e, ev.ShopForecast)]
    assert forecast.reason == "Y’Shaarj’s summon is unknown until combat"
    [(fight, stored, _)] = review.replay(db, 1)
    assert stored.opponent.hero_power_summon == "BG36_100"
    assert fight.predicted_win is not None and not fight.prediction_reason
    db.close()


@pytest.mark.parametrize("final", [True, False])
def test_history_keeps_real_failure_across_catchup_then_clears_on_success(tmp_path, final):
    db = HistoryDB(tmp_path / "history.db")
    pipe = Pipeline(StubSim(), db)
    events = LiveGameProcessor().feed(rage_game(reveal=False, final=final).lines)
    asyncio.run(pipe.handle(events))
    asyncio.run(pipe.handle(events, historical=True))
    [fight] = review.game_detail(db, 1)
    assert fight.predicted_win is None
    assert "Y’Shaarj" in fight.missing_odds()
    resolved = LiveGameProcessor().feed(rage_game(final=final).lines)
    asyncio.run(pipe.handle(resolved))
    asyncio.run(pipe.handle(resolved, historical=True))
    [fight] = review.game_detail(db, 1)
    assert fight.predicted_win is not None and fight.prediction_reason is None
    db.close()


def test_legacy_row_shows_power_as_context_only(tmp_path, monkeypatch):
    db = HistoryDB(tmp_path / "history.db")
    snap = _with_power(snapshot_from_synthetic(), "friendly", "BG22_HERO_305p")
    db.record_combat(db.start_game(), snap, None, "loss")
    monkeypatch.setattr(review.cards, "name", lambda _: "Broodmother")
    [fight] = review.game_detail(db, 1)
    assert fight.prediction_reason is None
    assert fight.missing_odds() == "reason not recorded · Broodmother present"
    db.close()
