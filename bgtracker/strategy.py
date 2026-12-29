"""Observed board summaries and bounded, read-only positioning experiments."""
from collections import Counter
from dataclasses import replace

from bgtracker.data import cards
from bgtracker.sim.client import SimClient, SimResult
from bgtracker.sim.mapper import to_battle_info
from bgtracker.state.game import BoardSnapshot, PlayerBoard


def tribes(board: PlayerBoard) -> Counter:
    return Counter(t for m in board.minions for t in cards.tribes(m.card_id) if t != "ALL")


def composition(board: PlayerBoard) -> str:
    leaders = tribes(board).most_common(2)
    if not leaders:
        return "Unclassified"
    tribe, count = leaders[0]
    if count < 3 or (len(leaders) > 1 and leaders[1][1] == count):
        return "Mixed"
    return cards.tribe_name(tribe)


def summary(board: PlayerBoard) -> str:
    ms = board.minions
    parts = [composition(board), f"{sum(m.attack for m in ms)} ATK / {sum(m.health for m in ms)} HP"]
    for key, label in (("divine_shield", "Shield"), ("venomous", "Venomous"),
                       ("reborn", "Reborn"), ("resilient", "Resilient")):
        count = sum(getattr(m, key) for m in ms)
        if count:
            parts.append(f"{count} {label}")
    return " · ".join(parts)


def reorder(snapshot: BoardSnapshot, order: tuple[int, ...]) -> BoardSnapshot:
    board = snapshot.friendly
    if board is None or sorted(order) != list(range(len(board.minions))):
        raise ValueError("Expected each friendly slot exactly once")
    ms = tuple(replace(board.minions[i], position=n) for n, i in enumerate(order, 1))
    return replace(snapshot, friendly=replace(board, minions=ms))


async def estimate(sim: SimClient, snapshot: BoardSnapshot, trials: int) -> SimResult:
    info = to_battle_info(snapshot)
    if info is None:
        raise ValueError("Unsupported or incomplete board")
    return await sim.simulate(info, sims=trials, background=True)


async def suggest(sim: SimClient, snapshot: BoardSnapshot) -> tuple[tuple[int, ...], float] | None:
    """Screen lead changes and reversal. Confirm independently to reduce selection bias."""
    if not snapshot.friendly or len(snapshot.friendly.minions) < 2:
        return None
    slots = tuple(range(len(snapshot.friendly.minions)))
    options = [(i,) + slots[:i] + slots[i+1:] for i in slots[1:]]
    options.extend([slots[::-1], slots[1:] + slots[:1]])
    scores = {}
    for order in dict.fromkeys(options):
        result = await estimate(sim, reorder(snapshot, order), 200)
        if result.sims_run >= 100:
            scores[order] = result.won_percent
    if not scores:
        return None
    best = max(scores, key=scores.get)
    base = await estimate(sim, snapshot, 2000)
    alt = await estimate(sim, reorder(snapshot, best), 2000)
    gain = alt.won_percent - base.won_percent
    hp = snapshot.friendly.health + snapshot.friendly.armor
    safe = 0 < snapshot.damage_cap < hp
    if (min(base.sims_run, alt.sims_run) >= 1500 and gain >= 5
            and (safe or alt.lost_lethal_percent <= base.lost_lethal_percent + 1)):
        return best, gain
    return None
