"""Map BoardSnapshot dataclasses to the Firestone simulator's BgsBattleInfo.

Tier 0: card ids, stats, keyword booleans, tavern tier, hero HP/armor, plus
attached enchantments (cardId + script data nums). Known combat state that
cannot be represented is rejected rather than silently simulated as a vanilla
stat block.
"""

from __future__ import annotations

import re

from bgtracker.data import cards
from bgtracker.state.game import (
    BROODMOTHER, EMBRACE_YOUR_RAGE, BoardSnapshot, Minion, PlayerBoard, Quest, Secret,
)


_COMBAT_TRIGGER_TEXT = re.compile(
    r"\b(?:start of combat|deathrattle|avenge|rally|"
    r"(?:whenever|when|after)\b.{0,80}\b(?:attacks|dies|died|is summoned)|"
    r"is attacked|takes damage|deals damage)\b",
    re.IGNORECASE,
)
_COMBAT_EFFECT_TEXT = re.compile(
    r"\b(?:summon|resummon|cast|deal|destroy|trigger|attack immediately|"
    r"double|swap|set|steal|transform|remove|reborn)\b|"
    r"\b(?:give|gain)\b.{0,80}(?:[+-]\d|attack|health|stats|taunt|"
    r"divine shield|windfury|reborn|venomous|stealth)",
    re.IGNORECASE,
)
_RECRUIT_ONLY_DESTINATION = re.compile(
    r"\b(?:in (?:the|bob's) tavern|tavern is|to your hand|next turn|"
    r"spellcraft|activate)\b",
    re.IGNORECASE,
)
# Quest objectives that can advance while the boards fight, and so can hand
# out their reward mid-combat. Everything else ("Buy 8 minions", "Spend 30
# Gold") only moves in the tavern and is inert here. "cast" is a guess erring
# toward failing closed: no captured fight shows whether a combat-cast spell
# counts, and "Add cards to your hand" is known to.
_COMBAT_QUEST_TEXT = re.compile(
    r"\b(?:summon|dies?|attack(?:ed)?|destroy|deathrattles?|stats|"
    r"to your hand|cast)\b",
    re.IGNORECASE,
)
# The Old God's hidden hero secret: counts friendly Aberration deaths and
# awakens the lobby's deity (C'Thun, Y'Shaarj) mid-combat.
_DEITY_SECRET = "BG_OldGod"
UNKNOWN_RAGE_SUMMON = "Embrace Your Rage summon unknown"


def _combat_relevant(card_id: str | None) -> bool:
    if not card_id:
        return False
    card = cards.get(card_id)
    if card is None:
        return False
    # Mechanics such as DEATHRATTLE and RALLY also cover economy-only effects
    # ("Get a card", "buff the Tavern"). Those do not alter the current fight.
    # Require a trigger and an action that can change entities in combat, in
    # the same sentence, while excluding destinations whose state is already
    # reflected by a later snapshot.
    text = re.sub(r"<[^>]+>", "", card.get("text") or "").replace("\n", " ")
    for clause in re.split(r"[.!?]", text):
        if (
            _COMBAT_TRIGGER_TEXT.search(clause)
            and _COMBAT_EFFECT_TEXT.search(clause)
            and not _RECRUIT_ONLY_DESTINATION.search(clause)
        ):
            return True
    return False


def _quest_advances_in_combat(quest: Quest) -> bool:
    card = cards.get(quest.card_id) if quest.card_id else None
    if card is None:
        # Nothing to read the objective from. Treat it as the dangerous kind,
        # so the simulator package has to prove it knows the quest.
        return True
    text = re.sub(r"<[^>]+>", "", card.get("text") or "")
    return bool(_COMBAT_QUEST_TEXT.search(text))


def _power(board: PlayerBoard, used: bool = False, **info: int | str) -> dict:
    """The BgsHeroPower shape Firestone's own log converter produces."""
    return {
        "cardId": board.hero_power_id,
        "entityId": board.hero_power_entity_id,
        "used": used,
        "info": 0, "info2": 0, "info3": 0, "info4": 0, "info5": 0, "info6": 0,
        **info,
    }


def _stateless(board: PlayerBoard) -> dict:
    return _power(board)


def _rapid_reanimation(board: PlayerBoard) -> dict:
    # The sim acts only when `used` AND a minion carries BG25_HERO_103pe.
    # EXHAUSTED rather than BACON_HERO_POWER_ACTIVATED: it agreed with the
    # mark on all 139 stored boards, while no captured log has this power's
    # combat copy to show what ACTIVATED does for it.
    return _power(board, used=board.hero_power_used)


def _wax_warband(board: PlayerBoard) -> dict | None:
    # NUM_3 is the buff (+1, improving every 10 gold spent). Absent, the sim
    # falls back to +1 — a quiet floor, not an error — so fail closed instead.
    if board.hero_power_nums is None:
        return None
    # Always used: the power is passive and unconditional. Firestone gates on
    # BACON_HERO_POWER_ACTIVATED, which the opponent's combat copy carries,
    # but your own snapshot reads the recruit-phase entity, where the tag has
    # never been seen set — gating on it would silently drop your own buff.
    return _power(board, used=True, info3=board.hero_power_nums[2])


def _broodmother(board: PlayerBoard) -> dict | None:
    # Firestone initializes the Avenge threshold itself. NUM_1 already
    # includes the initial 1/1, whereas NUM_3 only counts improvements.
    if not board.hero_power_nums or board.hero_power_nums[0] < 1:
        return None
    return _power(board, info=board.hero_power_nums[0], scoreValue2=board.hero_power_avenge)


def _invocation(board: PlayerBoard) -> dict | None:
    if board.hero_power_activated is None:
        return None
    return _power(board, used=board.hero_power_activated)


def _embrace_your_rage(board: PlayerBoard) -> dict | None:
    if board.awaiting_rage or board.hero_power_activated is None:
        return None
    if not board.hero_power_summon:
        return _power(board)
    return _power(board, used=True, info=board.hero_power_summon)


# Each builder supplies the state its implementation reads or blocks the
# forecast. See the combat-hero-powers and combat-prediction-coverage specs.
_MODELED_POWERS = {
    BROODMOTHER: _broodmother,
    EMBRACE_YOUR_RAGE: _embrace_your_rage,
    "BG22_HERO_001p_t1": _invocation,        # Earth
    "BG22_HERO_001p_t2": _invocation,        # Fire
    "BG22_HERO_001p_t3": _invocation,        # Water
    "BG22_HERO_001p_t4": _invocation,        # Lightning
    "TB_BaconShop_HP_086": _stateless,        # Swatting Insects
    "TB_BaconShop_HP_069": _stateless,        # Wingmen
    "TB_BaconShop_HP_061": _stateless,        # ALL Will Burn!
    "BG20_HERO_282p": _stateless,             # Fragrant Phylactery
    "BG25_HERO_103p": _rapid_reanimation,
    "TB_BaconShop_HP_037a": _wax_warband,
}


def _hero_powers(board: PlayerBoard) -> list[dict]:
    build = _MODELED_POWERS.get(board.hero_power_id or "")
    power = build(board) if build else None
    return [power] if power else []


def _unmodeled_combat_power(board: PlayerBoard | None) -> str | None:
    """A visible hero power whose combat state the mapper cannot represent.

    Most powers only shape the recruit board and are already reflected in its
    live stats. A power that acts during combat is different — omitting it
    changes this fight, so returning odds would present a known-incomplete
    simulation as fact. Allow-listed powers are sent instead, unless their
    state predates being recorded.
    """
    if board is None or not board.hero_power_id:
        return None
    if board.hero_power_id in _MODELED_POWERS:
        return None if _hero_powers(board) else board.hero_power_id
    if _combat_relevant(board.hero_power_id):
        return board.hero_power_id
    return None


def _combat_card_ids(snapshot: BoardSnapshot) -> list[str]:
    """Combat-behavior IDs known by HearthstoneJSON and present in the input.

    The simulator's separately published card data can temporarily lag both
    the game and its behavior package. Sending this small capability hint lets
    the sidecar distinguish a harmless unknown stat block from a new combat
    effect whose metadata it cannot resolve.
    """
    result = set()
    for board in (snapshot.friendly, snapshot.opponent):
        if board is None:
            continue
        for minion in (*board.minions, *board.hand):
            if _combat_relevant(minion.card_id):
                result.add(minion.card_id)
            for enchantment in minion.enchantments:
                if _combat_relevant(enchantment.card_id):
                    result.add(enchantment.card_id)
        for trinket in board.trinkets:
            if _combat_relevant(trinket.card_id):
                result.add(trinket.card_id)
        # A sent power must be proven by the package too, whatever its text.
        if _hero_powers(board):
            result.add(board.hero_power_id)
            if _combat_relevant(board.hero_power_summon):
                result.add(board.hero_power_summon)
        # A secret is combat behavior by definition. Mark it even when its
        # wording falls outside the text heuristic so the exact Firestone
        # package/data pair has to prove it can model the entity.
        result.update(secret.card_id for secret in board.secrets if secret.card_id)
        # A quest is the opposite: inert unless its objective moves in combat.
        # One that does can complete mid-fight and grant its reward there, so
        # the package must implement that exact quest.
        result.update(
            quest.card_id
            for quest in board.quests
            if quest.card_id and _quest_advances_in_combat(quest)
        )
        # Rewards are judged like trinkets: most are economy, some act.
        for reward in board.quest_rewards:
            if _combat_relevant(reward.card_id):
                result.add(reward.card_id)
    return sorted(result)


def simulation_blocker(snapshot: BoardSnapshot) -> str | None:
    """Why this snapshot cannot produce an honest forecast, if anything."""
    if snapshot.friendly is None or snapshot.opponent is None:
        return "board incomplete"
    if snapshot.friendly.awaiting_rage or snapshot.opponent.awaiting_rage:
        return UNKNOWN_RAGE_SUMMON
    powers = tuple(
        power
        for power in (
            _unmodeled_combat_power(snapshot.friendly),
            _unmodeled_combat_power(snapshot.opponent),
        )
        if power is not None
    )
    unrecorded = tuple(p for p in powers if p in _MODELED_POWERS)
    if unrecorded:
        return f"hero power state not recorded: {', '.join(unrecorded)}"
    if powers:
        return f"combat hero power not modeled: {', '.join(powers)}"
    if any(
        not secret.card_id
        for board in (snapshot.friendly, snapshot.opponent)
        for secret in board.secrets
    ):
        return "combat secret identity hidden"
    quests = tuple(
        quest
        for board in (snapshot.friendly, snapshot.opponent)
        for quest in board.quests
        if _quest_advances_in_combat(quest)
    )
    if any(not quest.card_id for quest in quests):
        return "quest identity hidden"
    # Rows stored while quests were filed as secrets kept the id and nothing
    # else. Without the counters the simulator cannot tell a quest one kill
    # from completing from one that has barely started.
    unrecorded = tuple(q.card_id for q in quests if q.total is None)
    if unrecorded:
        return f"quest state not recorded: {', '.join(unrecorded)}"
    # Without NUM_6 Firestone awakens C'Thun whatever the lobby's deity is,
    # and without NUM_3 at 1 health. Live snapshots always carry both; combat
    # rows stored before they were read do not.
    if any(
        secret.card_id == _DEITY_SECRET and not secret.num6
        for board in (snapshot.friendly, snapshot.opponent)
        for secret in board.secrets
    ):
        return "deity secret incomplete"
    return None


def _secret(secret: Secret) -> dict:
    result = {
        "cardId": secret.card_id,
        "entityId": secret.entity_id,
        "scriptDataNum1": secret.num1,
        "scriptDataNum2": secret.num2,
    }
    # Deity only. Other secrets (BG28_603) set NUM_3/NUM_6 too, but have always
    # reached the sim without them, and nothing shows what it would do with
    # them — an explicit value changes how its `??` fallbacks resolve.
    if secret.card_id == _DEITY_SECRET:
        result["scriptDataNum3"] = secret.num3
        result["scriptDataNum6"] = secret.num6
    return result


def _entity(minion: Minion, friendly: bool) -> dict:
    entity = _entity_base(minion, friendly)
    # True or absent, never False: the simulator ORs in the Resilient it knows
    # from the card and from enchantment ids, and a missed read here must not
    # be able to argue with that. The live tag is the only source when the
    # granting enchantment is an opponent's and its card id is hidden.
    if minion.resilient:
        entity["resilient"] = True
    # The minion's own script data, where a scaling effect keeps its current
    # size: Land Upheaver's deathrattle is printed +2/+2 and was +42/+42 in
    # the fight that prompted this. Zeros are omitted, not sent — some
    # implementations fall back with `??`, which a 0 would defeat, and the tag
    # reader cannot tell an absent tag from a zero one.
    for n, value in enumerate(minion.nums, start=1):
        if value:
            entity[f"scriptDataNum{n}"] = value
    return entity


def _entity_base(minion: Minion, friendly: bool) -> dict:
    return {
        "entityId": minion.entity_id,
        "cardId": minion.card_id or "",
        "attack": minion.attack,
        "health": minion.health,
        # Read directly by effects (Captain Sanders' `e.tavernTier <= 6`,
        # avenge summons scaling) with no card-DB fallback in the simulator —
        # absent, those comparisons are silently false, not approximate.
        "tavernTier": minion.tier,
        "taunt": minion.taunt,
        "divineShield": minion.divine_shield,
        "poisonous": minion.poisonous,
        "venomous": minion.venomous,
        "windfury": minion.windfury or minion.mega_windfury,
        "reborn": minion.reborn,
        "stealth": minion.stealth,
        "friendly": friendly,
        "enchantments": [
            {
                "cardId": e.card_id or "",
                "tagScriptDataNum1": e.num1,
                "tagScriptDataNum2": e.num2,
                "timing": i,
            }
            for i, e in enumerate(minion.enchantments)
        ],
    }


def _board(board: PlayerBoard, friendly: bool) -> dict:
    # Hero powers: only the allow-listed ones, each with its full state (see
    # _MODELED_POWERS). globalInfo is safe — it only buffs minions summoned
    # during combat to match the current tribe-aura level.
    player = {
        "cardId": board.hero_card_id or "",
        "entityId": board.hero_entity_id,
        "hpLeft": board.health + board.armor,
        "tavernTier": board.tier,
        "heroPowers": _hero_powers(board),
        # PascalCase is Firestone's own shape for these two, not a typo: its
        # setup reads `quest.CardId` and `reward.CardId` verbatim. A quest
        # with no recorded state is left out; `simulation_blocker` has already
        # refused the ones where that would matter.
        "questEntities": [
            {
                "CardId": q.card_id,
                "RewardDbfId": q.reward_dbf_id,
                "ProgressCurrent": q.progress,
                "ProgressTotal": q.total,
            }
            for q in board.quests
            if q.card_id and q.total is not None
        ],
        "friendly": friendly,
    }
    # Both lists, because the simulator reads both: `questRewards` drives the
    # start-of-combat pass and every `includes()` check, the entities carry
    # each reward's own counter.
    if board.quest_rewards:
        player["questRewards"] = [r.card_id for r in board.quest_rewards]
        player["questRewardEntities"] = [
            {"CardId": r.card_id, "ScriptDataNum1": r.num1}
            for r in board.quest_rewards
        ]
    if board.global_info:
        player["globalInfo"] = board.global_info
    # Start-of-combat cards act from hand (Flighty Scout summons itself,
    # Diremuck Forager pulls Murlocs out), so a hand-based build reads as a
    # near-certain loss without this. Only ever set for the friendly board —
    # the opponent's hand is hidden, so it projects empty.
    if board.hand:
        player["hand"] = [_entity(m, friendly) for m in board.hand]
    # Equipped trinkets. Most are economy effects the simulator ignores, but
    # some act at the start of combat. Visible for both players.
    if board.trinkets:
        player["trinkets"] = [
            {
                "cardId": t.card_id,
                "entityId": t.entity_id,
                "scriptDataNum1": t.num1,
                "scriptDataNum2": t.num2,
            }
            for t in board.trinkets
        ]
    if board.secrets:
        player["secrets"] = [_secret(secret) for secret in board.secrets]
    return {
        "player": player,
        "board": [_entity(m, friendly) for m in board.minions],
    }


def to_battle_info(snapshot: BoardSnapshot) -> dict | None:
    """Simulator input for a combat snapshot; None if either board is unknown."""
    if simulation_blocker(snapshot) is not None:
        return None
    info = {
        "playerBoard": _board(snapshot.friendly, friendly=True),
        "opponentBoard": _board(snapshot.opponent, friendly=False),
        "gameState": {"currentTurn": snapshot.turn},
    }
    combat_card_ids = _combat_card_ids(snapshot)
    if combat_card_ids:
        info["trackerCombatCardIds"] = combat_card_ids
    return info
