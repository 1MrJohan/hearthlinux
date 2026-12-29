"""Bounded position search, snapshot isolation, historical evidence."""
import asyncio
from dataclasses import replace

import pytest

from bgtracker import strategy
from bgtracker.app import Pipeline, failure_detail
from bgtracker.data import cards
from bgtracker.diagnostics import Status
from bgtracker.history import review
from bgtracker.history.db import HistoryDB
from bgtracker.parse import events as ev
from bgtracker.sim.client import SimResult, UnsupportedCombatCardsError
from bgtracker.state.game import BoardSnapshot, Minion, PlayerBoard


def snapshot():
    ms = tuple(Minion(i, "BG_EX1_506", i, i, 10, resilient=i == 1) for i in range(1, 4))
    mine = PlayerBoard(1, 1, "HERO_A", 100, 15, 0, 4, ms)
    theirs = replace(mine, bg_player_id=4, hero_entity_id=101)
    return BoardSnapshot(8, mine, theirs, 5)


def test_moves_preserve_entities_and_renumber_slots():
    snap = snapshot()
    other = strategy.reorder(snap, (2, 0, 1))
    assert other.opponent is snap.opponent
    assert [(m.entity_id, m.position) for m in other.friendly.minions] == [(3, 1), (1, 2), (2, 3)]
    assert snap.friendly.minions[0].position == 1
    with pytest.raises(ValueError):
        strategy.reorder(snap, (0, 0, 1))


def test_scout_counts_dual_types_without_forcing_a_winner(monkeypatch):
    board = snapshot().friendly
    monkeypatch.setattr(cards, "tribes", lambda _: ("MURLOC", "DRAGON"))
    assert strategy.composition(board) == "Mixed"
    monkeypatch.setattr(cards, "tribes", lambda _: ("MURLOC",))
    assert strategy.summary(board) == "Murloc · 6 ATK / 30 HP · 1 Resilient"


@pytest.mark.parametrize("gain, samples, expected", [(8, 2000, True), (3, 2000, False), (9, 100, False)])
def test_position_search_confirms_winner_on_fresh_trials(monkeypatch, gain, samples, expected):
    calls = []

    class Sim:
        async def simulate(self, info, sims, background):
            assert background
            calls.append(sims)
            lead = info.friendly.minions[0].entity_id
            odds = 50 + (gain if lead == 2 else 0)
            return SimResult(odds, 0, 100-odds, 5, 5, sims_run=min(sims, samples))

    monkeypatch.setattr(strategy, "to_battle_info", lambda s: s)
    result = asyncio.run(strategy.suggest(Sim(), snapshot()))
    assert calls[-2:] == [2000, 2000]
    assert calls[:-2] == [200] * 4
    assert result == (((1, 0, 2), gain) if expected else None)


def test_session_replay_uses_only_observed_eliminations_and_retains_predictions(tmp_path):
    db = HistoryDB(tmp_path / "history.db")
    pipe = Pipeline(None, db)
    events = []
    pipe.listeners.append(lambda e, _: events.append(e))
    snap = snapshot()
    game = db.start_game("same")
    prediction = SimResult(85, 10, 5, 5, 5, lost_lethal_percent=2)
    db.record_combat(game, snap, prediction, "loss")
    assert not review.game_detail(db, game)[0].eliminated
    for _ in range(2):
        asyncio.run(pipe.handle([ev.GameStart(log_id="same"), ev.TurnChange(8),
                                 ev.CombatStart(snap), ev.GameEnd(6, frozenset({1}))],
                                historical=True))
    last = [e for e in events if isinstance(e, ev.SessionSummary)][-1]
    assert last.places == (6,)
    assert "Unexpected elimination" in last.highlight
    [(fight, stored, known)] = review.replay(db, game)
    assert known and stored == snap
    assert fight.likelihood == 5
    assert replace(fight, is_ghost=True).likelihood is None
    assert "2.0%" in fight.verdict()
    db.close()


def test_stats_require_placement_and_final_board(tmp_path, monkeypatch):
    monkeypatch.setattr(cards, "tribes", lambda _: ("MURLOC",))
    db = HistoryDB(tmp_path / "history.db")
    for place, turn in [(3, 8), (7, 9), (None, 8)]:
        game = db.start_game()
        db.record_combat(game, snapshot(), None, None)
        db.end_game(game, place, turn)
    rows = review.breakdown(db)
    assert ("Composition", "No final board", 1, 7, 0) in rows
    assert ("Composition", "Murloc", 1, 3, 100) in rows
    assert next(r for r in rows if r[0] == "Hero")[2:] == (2, 5, 50)
    db.close()


def test_compatibility_preserves_unsupported_card_ids():
    status = Status()
    exc = UnsupportedCombatCardsError("missing behavior", ["TEST_A", "TEST_B"])
    for _ in range(2):
        status.problem(failure_detail(exc))
    text = next(v for k, v, _ in status.rows() if k == "Patch compatibility")
    assert all(t in text for t in ("2 ×", "TEST_A", "TEST_B"))
