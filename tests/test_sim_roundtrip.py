"""Integration: real Node sidecar. Skipped when node isn't available."""

import asyncio
import shutil

import pytest

from bgtracker.sim.client import SimClient, UnsupportedCombatCardsError
from bgtracker.sim.mapper import to_battle_info

from .test_mapper import _with_power, snapshot_from_synthetic

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def test_winning_board_wins():
    async def run():
        # shop_workers=0: this test issues no background job, so a nonzero
        # reservation would just take a worker away from it for nothing.
        sim = SimClient(sims=2000, shop_workers=0)
        try:
            assert await sim.ping()
            # our lone 2/3 trades into a 1/7 taunt and dies first -> guaranteed loss
            result = await sim.simulate(to_battle_info(snapshot_from_synthetic()))
            assert result.lost_percent == 100
            assert result.sims_run == 2000, "every requested trial should have run"
        finally:
            await sim.close()

    asyncio.run(run())


def test_sharding_across_workers_does_not_change_the_answer():
    """Percentages come from pooled counts, never from averaged shards.

    Averaging the workers' percentages would weight a shard that stopped early
    exactly as heavily as one that finished, quietly biasing the result.
    """
    async def run(workers):
        # shop_workers=0 so the requested `workers` count is the whole
        # foreground lane, not the pool minus a background reservation this
        # test never uses.
        sim = SimClient(sims=2000, workers=workers, shop_workers=0)
        try:
            result = await sim.simulate(to_battle_info(snapshot_from_synthetic()))
            return result.lost_percent, result.sims_run
        finally:
            await sim.close()

    assert asyncio.run(run(1)) == asyncio.run(run(4)) == (100, 2000)


def test_partial_results_only_ever_grow():
    """Partials are a run tightening, not independent samples.

    A partial that reported fewer trials than one before it, or more than the
    final, would mean shard bookkeeping is double-counting.
    """
    async def run():
        sim = SimClient(sims=40000, timeout=60.0, workers=2, shop_workers=0)
        seen: list[int] = []
        try:
            final = await sim.simulate(
                to_battle_info(snapshot_from_synthetic()),
                on_partial=lambda p: seen.append(p.sims_run),
            )
        finally:
            await sim.close()
        return seen, final

    seen, final = asyncio.run(run())
    assert seen == sorted(seen), f"partials went backwards: {seen}"
    assert all(n <= final.sims_run for n in seen), f"partial exceeded final: {seen}"


def test_a_quest_reward_reaches_the_simulator_and_changes_the_fight():
    """The wiring check: `questRewards` is spelled the way Firestone reads it.

    Without the reward our 2/3 loses to the 1/7 taunt every time (see
    test_winning_board_wins). Staff of Origination gives it +12/+12 at the
    start of combat, which wins every time — so anything short of 100% means
    the reward was sent in a shape the simulator ignored.
    """
    async def run():
        sim = SimClient(sims=500, workers=1, shop_workers=0)
        info = to_battle_info(snapshot_from_synthetic())
        info["playerBoard"]["player"]["questRewards"] = ["BG24_Reward_312"]
        info["playerBoard"]["player"]["questRewardEntities"] = [
            {"CardId": "BG24_Reward_312", "ScriptDataNum1": 0}]
        info["trackerCombatCardIds"] = ["BG24_Reward_312"]
        try:
            result = await sim.simulate(info)
            assert result.won_percent == 100
        finally:
            await sim.close()

    asyncio.run(run())


def test_unknown_future_combat_card_returns_structured_error():
    """A future combat effect must fail closed until Firestone implements it."""
    async def run():
        sim = SimClient(sims=100, workers=1, shop_workers=0)
        info = to_battle_info(snapshot_from_synthetic())
        info["opponentBoard"]["board"][0]["cardId"] = "BG99_UNSUPPORTED_COMBAT"
        info["trackerCombatCardIds"] = ["BG99_UNSUPPORTED_COMBAT"]
        try:
            with pytest.raises(UnsupportedCombatCardsError) as caught:
                await sim.simulate(info)
            assert caught.value.card_ids == ("BG99_UNSUPPORTED_COMBAT",)
        finally:
            await sim.close()

    asyncio.run(run())


def test_patch_3722_straight_shot_and_unholy_ritual():
    async def run():
        sim = SimClient(sims=100, workers=1, shop_workers=0)
        try:
            info = to_battle_info(snapshot_from_synthetic())
            # A second minion guarantees Straight Shot attacks first. The
            # first swing pops both shields, the second leaves the 1/4 alive.
            # Stripping Shield on Rally instead would win the fight.
            board = info["playerBoard"]["board"]
            board.append(dict(board[0], entityId=101, attack=0, health=1))
            board[0].update(cardId="BG25_016", attack=2, health=1,
                            divineShield=True, windfury=True)
            target = info["opponentBoard"]["board"][0]
            target.update(health=4, divineShield=True)
            assert (await sim.simulate(info)).lost_percent == 100

            # A 2/3 survives a 1/2 and one Skeleton. Two would force a tie.
            info = to_battle_info(snapshot_from_synthetic())
            target = info["opponentBoard"]["board"][0]
            target.update(health=2, enchantments=[
                {"cardId": "BG37_900e", "tagScriptDataNum1": 0, "timing": 0}
            ])
            assert (await sim.simulate(info)).won_percent == 100
            target["enchantments"][0]["tagScriptDataNum1"] = 2
            assert (await sim.simulate(info)).tied_percent == 100
        finally:
            await sim.close()

    asyncio.run(run())


def test_goldrinn_bonus_applies_to_beasts_summoned_in_combat():
    async def run():
        sim = SimClient(sims=100, workers=1, shop_workers=0)
        try:
            info = to_battle_info(snapshot_from_synthetic())
            # Rat Pack dies on contact. Seven 1/1 Rats cannot finish the
            # remaining 10 health, but 7/7 Rats can.
            info["playerBoard"]["board"][0].update(cardId="BG_CFM_316", attack=8, health=8)
            info["opponentBoard"]["board"][0].update(attack=9, health=18)
            assert (await sim.simulate(info)).lost_percent == 100
            info["playerBoard"]["player"]["globalInfo"] = {
                "GoldrinnBuffAtk": 6, "GoldrinnBuffHealth": 6,
            }
            assert (await sim.simulate(info)).won_percent == 100
        finally:
            await sim.close()

    asyncio.run(run())


def test_worker_honors_firestone_duration_before_watchdog():
    async def run():
        sim = SimClient(workers=1, shop_workers=0, sims=40000)
        try:
            info = to_battle_info(snapshot_from_synthetic())
            info["options"] = {"maxAcceptableDuration": 1}
            result = await sim.simulate(info)
            assert 0 < result.sims_run < 40000
            assert result.lost_percent == 100
        finally:
            await sim.close()

    asyncio.run(run())


def test_combat_powers_change_outcomes_in_the_installed_simulator():
    async def run():
        sim = SimClient(workers=1, shop_workers=0, sims=100)
        snap = snapshot_from_synthetic()
        try:
            # A 2/3 loses to the 1/7 taunt. Fire doubles its attack.
            # Earth leaves a 1/1, Water absorbs a hit, Lightning deals 1.
            for token, result in enumerate(("tied", "won", "tied", "tied"), 1):
                active = _with_power(snap, "friendly", f"BG22_HERO_001p_t{token}",
                                     hero_power_activated=True)
                odds = await sim.simulate(to_battle_info(active))
                assert getattr(odds, result + "_percent") == 100

            for used in (False, True):
                rage = _with_power(snap, "friendly", "TB_BaconShop_HP_103",
                                   hero_power_activated=used,
                                   hero_power_summon="BG36_100" if used else None)
                odds = await sim.simulate(to_battle_info(rage))
                assert (odds.won_percent if used else odds.lost_percent) == 100

            # Four 1/1 deaths should summon a Whelp. Its size determines
            # whether the six remaining enemy health can be overcome.
            for size in (1, 12):
                onyxia = _with_power(snap, "friendly", "BG22_HERO_305p",
                                     hero_power_nums=(size, 0, size-1, 0, 0, 0))
                info = to_battle_info(onyxia)
                first = info["playerBoard"]["board"][0]
                info["playerBoard"]["board"] = [
                    dict(first, attack=1, health=1, entityId=100+i) for i in range(4)
                ]
                info["opponentBoard"]["board"][0].update(attack=1, health=10)
                odds = await sim.simulate(info)
                assert (odds.won_percent if size == 12 else odds.lost_percent) == 100
        finally:
            await sim.close()

    asyncio.run(run())
