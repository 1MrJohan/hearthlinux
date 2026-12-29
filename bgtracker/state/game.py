"""Projection of the hslog entity tree into plain BG dataclasses.

These snapshots are the contract for everything downstream: the overlay,
the combat-sim mapper, and match history all consume them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from hearthstone.entities import Card, Game
from hearthstone.enums import CardType, GameTag, Zone

from bgtracker.data import cards

_ATTACHED = GameTag.ATTACHED
EMBRACE_YOUR_RAGE = "TB_BaconShop_HP_103"
BROODMOTHER = "BG22_HERO_305p"


def tag(entity, gametag, default=0):
    return entity.tags.get(gametag, default)


@dataclass(frozen=True)
class Enchantment:
    card_id: str | None
    num1: int = 0
    num2: int = 0
    # A magnetized minion leaves exactly one of these on its host, and repeats
    # of the *same* card fold into it rather than adding a second — so this
    # flag counts distinct linked cards, never magnetizations. See
    # docs/superpowers/specs/2026-08-29-magnetize-count-design.md.
    magnetic: bool = False


@dataclass(frozen=True)
class Trinket:
    """An equipped Battlegrounds trinket.

    Most trinkets are economy effects the simulator ignores, but some carry
    start-of-combat behaviour. Both players' equipped trinkets are visible, so
    unlike the hand this maps for the opponent too.
    """

    card_id: str
    entity_id: int
    num1: int = 0
    num2: int = 0


@dataclass(frozen=True)
class Secret:
    """A combat secret attached to a player.

    Opponent secret identities are hidden in the animation stream, but the
    authoritative GameState stream materializes the exact entity while it
    constructs the combat board. Keep a nullable id anyway: if a future log
    leaves the identity hidden, the mapper must fail closed rather than omit a
    known combat effect.
    """

    card_id: str | None
    entity_id: int
    num1: int = 0
    num2: int = 0
    # Only the Old God's deity secret (BG_OldGod) uses these so far: NUM_3 is
    # the deity's health, NUM_6 the dbfId of the deity it awakens. Defaulted
    # so combat rows stored before they were read still load.
    num3: int = 0
    num6: int = 0


@dataclass(frozen=True)
class Quest:
    """An accepted quest that has not been completed yet.

    A quest is a SPELL that waits in `Zone.SECRET` like a combat secret, but
    it is an objective, not an effect: "Buy 8 minions" does nothing in a
    fight. The `QUEST` tag is what separates the two. Some objectives do
    advance mid-combat (minions dying, attacking, being summoned) and can
    complete there, which is why the progress counters are kept. See
    docs/superpowers/specs/2026-11-17-quests-and-rewards-design.md.
    """

    card_id: str | None
    entity_id: int
    reward_dbf_id: int = 0
    progress: int = 0
    # None marks a quest recovered from a combat row stored while quests were
    # still filed under `secrets`: the id survived, the counters did not.
    total: int | None = None


@dataclass(frozen=True)
class QuestReward:
    """A completed quest's reward, in play for the rest of the game.

    A separate `BATTLEGROUND_QUEST_REWARD` entity created when the quest
    completes; the quest itself leaves for REMOVEDFROMGAME. Visible for both
    players. NUM_1 is the reward's own running value where it has one.
    """

    card_id: str
    entity_id: int
    num1: int = 0


@dataclass(frozen=True)
class Minion:
    entity_id: int
    card_id: str | None
    position: int
    attack: int
    health: int
    taunt: bool = False
    divine_shield: bool = False
    poisonous: bool = False
    venomous: bool = False
    windfury: bool = False
    mega_windfury: bool = False
    reborn: bool = False
    stealth: bool = False
    # Half damage when attacked. The overlay adds Rs separately to preserve flags.
    resilient: bool = False
    golden: bool = False
    tier: int = 1
    enchantments: tuple[Enchantment, ...] = ()
    # TAG_SCRIPT_DATA_NUM_1..6 off the minion itself, or () when all are zero.
    # Where a scaling effect keeps its current size ("Improved by each…"): the
    # card text and the card DB only ever show the printed base. See
    # 2026-12-07-minion-script-data-design.md.
    nums: tuple[int, ...] = ()

    @property
    def linked_cards(self) -> int:
        """Distinct magnetic cards magnetized into this minion.

        A *count of cards, not of mechs*: repeats of the same card fold into
        the one enchantment they created, so four Satellites read as one. The
        total is not in the log — see
        docs/superpowers/specs/2026-08-29-magnetize-count-design.md.
        """
        return sum(1 for e in self.enchantments if e.magnetic)

    @property
    def magnetized_stats(self) -> tuple[int, int]:
        """Attack and health magnetized in, summed across linked cards."""
        atk = sum(e.num1 for e in self.enchantments if e.magnetic)
        return atk, sum(e.num2 for e in self.enchantments if e.magnetic)

    @property
    def flags(self) -> str:
        return "".join(
            flag
            for flag, on in [
                ("T", self.taunt), ("D", self.divine_shield), ("P", self.poisonous),
                ("V", self.venomous), ("W", self.windfury or self.mega_windfury),
                ("R", self.reborn), ("S", self.stealth), ("G", self.golden),
            ]
            if on
        )

    def __str__(self) -> str:
        kw = self.flags
        return f"{self.card_id or '?'} {self.attack}/{self.health}{' [' + kw + ']' if kw else ''}"


@dataclass(frozen=True)
class PlayerBoard:
    player_id: int          # log controller id (shared slot 14 for opponents!)
    bg_player_id: int       # hero PLAYER_ID tag — the real per-player identity
    hero_card_id: str | None
    hero_entity_id: int
    health: int
    armor: int
    tier: int
    minions: tuple[Minion, ...] = ()
    # Minions held in hand. Several Battlegrounds cards act from hand at the
    # start of combat — Flighty Scout summons a copy of itself, Diremuck
    # Forager pulls Murlocs out, Choral Mrrrglr eats the hand's stats — so a
    # forecast that ignores the hand can be wildly wrong for those builds.
    # Only the friendly hand is ever populated; the opponent's is hidden.
    hand: tuple[Minion, ...] = ()
    # Equipped trinkets only — offers and rejected discoveries sit in
    # SETASIDE/REMOVEDFROMGAME, so the zone is what separates them.
    trinkets: tuple[Trinket, ...] = ()
    # Secrets are combat entities, not hero-power metadata. Firestone models
    # them directly; dropping one can turn a real loss into a reported 100%
    # win (Pack Tactics, observed 2026-08-05).
    secrets: tuple[Secret, ...] = ()
    # Quests in progress and the rewards of completed ones. Both used to be
    # lost: the quest was mistaken for a secret and the reward was not read.
    quests: tuple[Quest, ...] = ()
    quest_rewards: tuple[QuestReward, ...] = ()
    # Visible active/passive power. The mapper omits it until the required
    # per-power state is modeled, and rejects a forecast if its text acts in
    # combat — silently dropping such a power can invert the odds.
    hero_power_id: str | None = None
    hero_power_used: bool = False
    # The combat copy of the power carries its live state: Firestone's own
    # converter reads `used` off BACON_HERO_POWER_ACTIVATED (not EXHAUSTED,
    # which a passive never sets) and `info`..`info6` off NUM_1..6. None means
    # recorded before these existed — not zero, which a stored combat cannot
    # tell apart from a real 0. See 2026-09-28-combat-hero-powers-design.md.
    hero_power_entity_id: int = 0
    hero_power_activated: bool | None = None
    hero_power_nums: tuple[int, ...] | None = None
    # tribe/aura bonuses applied to minions summoned during combat; keys match
    # the simulator's BgsPlayerGlobalInfo (BloodGemAttackBonus, …)
    global_info: dict = field(default_factory=dict)
    hero_power_avenge: int = 0
    # Embrace Your Rage reveals the roll after the board is frozen.
    hero_power_summon: str | None = None

    @property
    def awaiting_rage(self) -> bool:
        return (self.hero_power_id == EMBRACE_YOUR_RAGE
                and (self.hero_power_activated is True or self.hero_power_used)
                and not self.hero_power_summon)


@dataclass(frozen=True)
class BoardSnapshot:
    turn: int
    friendly: PlayerBoard | None
    opponent: PlayerBoard | None
    damage_cap: int = 0  # BACON_COMBAT_DAMAGE_CAP; 0 = no cap active


@dataclass
class GameSummary:
    hero_card_id: str | None = None
    placement: int | None = None
    turns: int = 0
    combats: list = field(default_factory=list)


# Player-wide "tavern buff" counters that accumulate across a game, stored as
# dedicated tags on the Player entity. Each: (label, attack-tag, health-tag).
# Curated to what the Buffs panel shows — Pirate and the played-Elemental
# counter used to be here too; see
# docs/superpowers/specs/2026-07-30-buffs-panel-curation-design.md.
_BUFF_TAGS = [
    ("Blood Gem", GameTag.BACON_BLOODGEMBUFFATKVALUE, GameTag.BACON_BLOODGEMBUFFHEALTHVALUE),
    ("Spell Power", GameTag.TAVERN_SPELL_ATTACK_INCREASE, GameTag.TAVERN_SPELL_HEALTH_INCREASE),
]


@dataclass(frozen=True)
class PlayerBuffs:
    # (label, attack, health) for each buff with a nonzero value
    entries: tuple[tuple[str, int, int], ...] = ()

    def __bool__(self) -> bool:
        return bool(self.entries)


def read_buffs(game: Game, player_id: int) -> PlayerBuffs:
    """Read the accumulating tavern-buff counters off the friendly player."""
    player = next((p for p in game.players if p.player_id == player_id), None)
    if player is None:
        return PlayerBuffs()
    entries = []
    for label, atk_tag, hp_tag in _BUFF_TAGS:
        atk, hp = tag(player, atk_tag), tag(player, hp_tag)
        if atk or hp:
            entries.append((label, atk, hp))
    return PlayerBuffs(tuple(entries))


# Buffs that apply to minions *while they sit in Bob's tavern* — Nomi and the
# like. Unlike the counters above these are not player tags: the game keeps one
# enchantment per tribe attached to the player entity, and every source feeding
# that tribe stacks into the same one (Dune Dweller + Nomi + a Nomi Sticker
# magic item all read as a single +27/+27). So this is a read of a running
# total, never a count of triggers.
#
# Two things here are silent when wrong:
#   * Match the id exactly. The sibling `BG_ShopBuff*_Ench` ids are the
#     per-minion "Tavern Buffed" marks on the shop minions themselves; a prefix
#     match would sum every buffed minion in the tavern into the player total.
#   * The value is in TAG_SCRIPT_DATA_NUM_1/2. These entities carry no ATK or
#     HEALTH, so reading those yields a silent 0/0 rather than an error.
#
# `MultiRace` covers several tribes at once but the log never says which, so it
# is labelled for what it is rather than guessed at.
_SHOP_BUFFS = {
    "BG_ShopBuff": "All minions",
    "BG_ShopBuff_MultiRace": "Multi-tribe",
    "BG_ShopBuff_Beast": "Beast",
    "BG_ShopBuff_Demon": "Demon",
    "BG_ShopBuff_Dragon": "Dragon",
    "BG_ShopBuff_Elemental": "Elemental",
    "BG_ShopBuff_Mech": "Mech",
    "BG_ShopBuff_Murloc": "Murloc",
    "BG_ShopBuff_Naga": "Naga",
    "BG_ShopBuff_Pirate": "Pirate",
    "BG_ShopBuff_Quilboar": "Quilboar",
    "BG_ShopBuff_Undead": "Undead",
}


def _read_script_buffs(
    game: Game, player_id: int, mapping: dict[str, str]
) -> tuple[tuple[str, int, int], ...]:
    """Read (label, attack, health) off player-owned script-data enchantments.

    Shared shape behind both the tavern shop buffs and the played board-wide
    buffs (Undead, Beetle Army): one enchantment per source, attached to the
    player, holding a running total in TAG_SCRIPT_DATA_NUM_1/2. `mapping` is
    the only thing that differs between callers.
    """
    found: dict[str, tuple[int, int]] = {}
    for e in game.entities:
        if (
            isinstance(e, Card)
            and e.card_id in mapping
            and tag(e, GameTag.CONTROLLER) == player_id
            and tag(e, GameTag.ZONE) == Zone.PLAY
        ):
            atk = tag(e, GameTag.TAG_SCRIPT_DATA_NUM_1)
            hp = tag(e, GameTag.TAG_SCRIPT_DATA_NUM_2)
            if atk or hp:
                found[e.card_id] = (atk, hp)
    return tuple(
        (label, *found[card_id])
        for card_id, label in mapping.items()
        if card_id in found
    )


def read_shop_buffs(game: Game, player_id: int) -> tuple[tuple[str, int, int], ...]:
    """Friendly tavern-wide buffs, as (label, attack, health).

    Declared order, not discovery order, so a row keeps its place in the panel
    as its value climbs.
    """
    return _read_script_buffs(game, player_id, _SHOP_BUFFS)


# Buffs that accumulate on the board itself, in the same per-player
# TAG_SCRIPT_DATA_NUM_1/2 enchantment shape read_shop_buffs already reads — a
# different quantity from the tavern buffs above (already baked into your
# minions, not a purchasing decision) but mechanically the same read.
#
# Undead only ever sets NUM_1: the card text is "Give Attack to Undead", so
# health stays 0 rather than absent. Beetle Army sets both.
_PLAYED_SCRIPT_BUFFS = {
    "BG25_011pe": "Undead",
    "BG31_808pe": "Beetle Army",
    "BG34_Giant_362pe": "Goldrinn",
}


def read_played_buffs(game: Game, player_id: int) -> tuple[tuple[str, int, int], ...]:
    """Friendly played board-wide buffs not covered by a dedicated GameTag."""
    return _read_script_buffs(game, player_id, _PLAYED_SCRIPT_BUFFS)


def read_gold_next_turn(game: Game, player_id: int) -> int:
    """Net gold banked for next turn; negative if overdrawn."""
    player = next((p for p in game.players if p.player_id == player_id), None)
    if player is None:
        return 0
    return (tag(player, GameTag.BACON_PLAYER_EXTRA_GOLD_NEXT_TURN)
            - tag(player, GameTag.BACON_PLAYER_OVERDRAWN_GOLD_NEXT_TURN))


def read_free_rerolls(game: Game, player_id: int) -> int:
    """Free rerolls available right now, mirrored onto the reroll button itself."""
    for e in game.entities:
        if (
            isinstance(e, Card)
            and e.card_id == "Bacon_Free_Refresh_Player_Ench"
            and tag(e, GameTag.CONTROLLER) == player_id
            and tag(e, GameTag.ZONE) == Zone.PLAY
        ):
            return tag(e, GameTag.BACON_FREE_REFRESH_COUNT)
    return 0


# When an odd number of players remain, somebody is paired against a "ghost" —
# a copy of an eliminated player's board, fronted by Kel'Thuzad.
#
# The ghost's hero is a dead player's entity, so its HP is not a readable
# signal: every recorded ghost fight shows it at 0 or negative. A *win* against
# one therefore cannot be told from a tie, and app.py gives that case its own
# outcome. A ghost fight that costs you HP is still a genuine loss and records
# one — do not assume these fights are damage-free. Either way the opponent was
# a ghost, which is why history/db.py flags the row and stats.py drops the whole
# category: scoring only the fights that happen to be legible would bias the
# calibration table toward losses.
#
# Prefix match, because heroes carry `_SKIN_*` variants.
GHOST_HERO_PREFIX = "TB_BaconShop_HERO_KelThuzad"


def is_ghost(board: "PlayerBoard | None") -> bool:
    """Whether this board is the odd-player-out ghost rather than a real player."""
    return bool(board and board.hero_card_id and board.hero_card_id.startswith(GHOST_HERO_PREFIX))


# Not equipment: these sit in play announcing "the Trinket Shop opens in N
# turns". They carry the trinket card type, so only the id tells them apart.
# The number is per-set (BG30_Trinket_1st, BG34_Trinket_1st, …), so match on the
# shape rather than a frozen set of ids that silently rots when the set rotates.
# Anchored: it must not swallow the BG##_Trinket_1st_Spell "Buy a … Trinket" pool
# spells, which are already excluded by the pool-spell check above.
_TRINKET_PLACEHOLDER_RE = re.compile(r"^BG\d+_Trinket_(?:1st|2nd)$")


def _is_trinket(entity: Card) -> bool:
    """Whether an in-play card is an equipped trinket.

    Checked two ways so neither failure mode is silent: the runtime CARDTYPE
    works even with the card DB unavailable (`--no-names`), and the DB catches
    anything the game has morphed away from it. Pool spells are excluded
    explicitly — the game morphs *those* into TRINKET at runtime, which is the
    one case where the type alone would lie.
    """
    if entity.card_id in cards.pool_spell_ids():
        return False
    if entity.card_id and _TRINKET_PLACEHOLDER_RE.match(entity.card_id):
        return False
    return (
        entity.type == CardType.BATTLEGROUND_TRINKET
        or entity.card_id in cards.trinket_ids()
    )


def _minion_from(entity: Card, enchants: dict[int, list[Enchantment]]) -> Minion:
    return Minion(
        entity_id=entity.id,
        card_id=entity.card_id,
        position=tag(entity, GameTag.ZONE_POSITION),
        attack=tag(entity, GameTag.ATK),
        health=tag(entity, GameTag.HEALTH) - tag(entity, GameTag.DAMAGE),
        taunt=bool(tag(entity, GameTag.TAUNT)),
        divine_shield=bool(tag(entity, GameTag.DIVINE_SHIELD)),
        poisonous=bool(tag(entity, GameTag.POISONOUS)),
        venomous=bool(tag(entity, GameTag.VENOMOUS)),
        windfury=bool(tag(entity, GameTag.WINDFURY)),
        mega_windfury=bool(tag(entity, GameTag.MEGA_WINDFURY)),
        reborn=bool(tag(entity, GameTag.REBORN)),
        stealth=bool(tag(entity, GameTag.STEALTH)),
        resilient=bool(tag(entity, GameTag.KEYWORD_RESILIENT)),
        golden=tag(entity, GameTag.PREMIUM) > 0,
        tier=tag(entity, GameTag.TECH_LEVEL, 1),
        enchantments=tuple(enchants.get(entity.id, ())),
        nums=_minion_nums(entity),
    )


def _minion_nums(entity: Card) -> tuple[int, ...]:
    nums = tuple(tag(entity, t) for t in _SCRIPT_NUMS)
    return nums if any(nums) else ()


# Player-level [DNT] enchantments whose running total the sim applies to
# minions summoned mid-combat, as (NUM_1 key, NUM_2 key) in BgsPlayerGlobalInfo
# terms. Undead only sets NUM_1 because its bonus is attack only.
# See 2026-09-29-board-buff-global-info-design.md.
_BOARD_BUFF_ENCHANTS = {
    "BG25_011pe": ("UndeadAttackBonus", None),
    "BG31_808pe": ("BeetleAttackBuff", "BeetleHealthBuff"),
    # Persistent Beast bonus, distinct from the Beast Tavern shop buff.
    "BG34_Giant_362pe": ("GoldrinnBuffAtk", "GoldrinnBuffHealth"),
}


def _global_info(player) -> dict:
    """Tribe/aura bonuses the sim re-applies to minions summoned mid-combat.

    Keys match the simulator's BgsPlayerGlobalInfo. Read off the Player entity
    (same tags the Buffs panel uses). Only nonzero values are sent.
    """
    if player is None:
        return {}
    src = {
        "BloodGemAttackBonus": GameTag.BACON_BLOODGEMBUFFATKVALUE,
        "BloodGemHealthBonus": GameTag.BACON_BLOODGEMBUFFHEALTHVALUE,
        "ElementalAttackBuff": GameTag.BACON_ELEMENTAL_BUFFATKVALUE,
        "ElementalHealthBuff": GameTag.BACON_ELEMENTAL_BUFFHEALTHVALUE,
        "PirateAttackBuff": GameTag.BACON_PIRATE_BUFFATKVALUE,
        "PirateHealthBuff": GameTag.BACON_PIRATE_BUFFHEALTHVALUE,
        "TavernSpellAttackBuff": GameTag.TAVERN_SPELL_ATTACK_INCREASE,
        "TavernSpellHealthBuff": GameTag.TAVERN_SPELL_HEALTH_INCREASE,
        "CardsDiscardedThisGame": _CARDS_DISCARDED_THIS_GAME,
    }
    return {k: tag(player, t) for k, t in src.items() if tag(player, t)}


# Cards this player has discarded this game. hearthstone 9.24.0 has no name
# for the tag, so hslog keeps it under its number. Identified from the log:
# it sat at 54 while Tainted Tormentor read 165 = 3 x (1 + 54), and the two
# moved together for the rest of the game. See
# 2026-12-07-cards-discarded-counter-design.md.
_CARDS_DISCARDED_THIS_GAME = 4768


_SCRIPT_NUMS = (
    GameTag.TAG_SCRIPT_DATA_NUM_1, GameTag.TAG_SCRIPT_DATA_NUM_2,
    GameTag.TAG_SCRIPT_DATA_NUM_3, GameTag.TAG_SCRIPT_DATA_NUM_4,
    GameTag.TAG_SCRIPT_DATA_NUM_5, GameTag.TAG_SCRIPT_DATA_NUM_6,
)


def project_player_board(game: Game, player_id: int) -> PlayerBoard | None:
    """Project one controller's in-play hero + minions from the entity tree."""
    hero = None
    hero_power = None
    minions: list[Card] = []
    hand: list[Card] = []
    trinkets: list[Card] = []
    secrets: list[Card] = []
    quests: list[Card] = []
    quest_rewards: list[Card] = []
    enchants: dict[int, list[Enchantment]] = {}
    board_buffs: dict[str, int] = {}
    for entity in game.entities:
        if not isinstance(entity, Card):
            continue
        if tag(entity, GameTag.CONTROLLER) != player_id:
            continue
        zone = tag(entity, GameTag.ZONE)
        if zone == Zone.HAND:
            # A card with no id is an opponent's hidden card; nothing to send.
            if entity.type == CardType.MINION and entity.card_id:
                hand.append(entity)
            continue
        if zone == Zone.SECRET:
            # Quests share the zone with combat secrets. The tag is the log's
            # own answer; the card DB covers an entity that lost it.
            if tag(entity, GameTag.QUEST) or cards.is_quest(entity.card_id):
                quests.append(entity)
            else:
                secrets.append(entity)
            continue
        if zone != Zone.PLAY:
            continue
        if entity.type == CardType.BATTLEGROUND_QUEST_REWARD:
            quest_rewards.append(entity)
            continue
        if _is_trinket(entity):
            trinkets.append(entity)
            continue
        ctype = entity.type
        if ctype == CardType.MINION:
            minions.append(entity)
        elif ctype == CardType.HERO:
            hero = entity
        elif ctype == CardType.HERO_POWER:
            hero_power = entity
        elif ctype == CardType.ENCHANTMENT:
            keys = _BOARD_BUFF_ENCHANTS.get(entity.card_id)
            if keys:
                for key, num in zip(keys, (GameTag.TAG_SCRIPT_DATA_NUM_1,
                                           GameTag.TAG_SCRIPT_DATA_NUM_2)):
                    if key and tag(entity, num):
                        board_buffs[key] = tag(entity, num)
                continue
            attached = tag(entity, _ATTACHED)
            if attached:
                enchants.setdefault(attached, []).append(
                    Enchantment(
                        card_id=entity.card_id,
                        num1=tag(entity, GameTag.TAG_SCRIPT_DATA_NUM_1),
                        num2=tag(entity, GameTag.TAG_SCRIPT_DATA_NUM_2),
                        magnetic=bool(tag(entity, GameTag.MAGNETIC)),
                    )
                )
    if hero is None and not minions:
        return None
    minions.sort(key=lambda m: tag(m, GameTag.ZONE_POSITION))
    player = next((p for p in game.players if p.player_id == player_id), None)
    return PlayerBoard(
        player_id=player_id,
        bg_player_id=tag(hero, GameTag.PLAYER_ID) if hero else 0,
        hero_card_id=hero.card_id if hero else None,
        hero_entity_id=hero.id if hero else 0,
        health=(tag(hero, GameTag.HEALTH) - tag(hero, GameTag.DAMAGE)) if hero else 0,
        armor=tag(hero, GameTag.ARMOR) if hero else 0,
        tier=tag(hero, GameTag.PLAYER_TECH_LEVEL, 1) if hero else 1,
        minions=tuple(_minion_from(m, enchants) for m in minions),
        hand=tuple(_minion_from(m, enchants) for m in hand),
        trinkets=tuple(
            Trinket(
                card_id=t.card_id,
                entity_id=t.id,
                num1=tag(t, GameTag.TAG_SCRIPT_DATA_NUM_1),
                num2=tag(t, GameTag.TAG_SCRIPT_DATA_NUM_2),
            )
            for t in trinkets
        ),
        secrets=tuple(
            Secret(
                card_id=s.card_id or None,
                entity_id=s.id,
                num1=tag(s, GameTag.TAG_SCRIPT_DATA_NUM_1),
                num2=tag(s, GameTag.TAG_SCRIPT_DATA_NUM_2),
                num3=tag(s, GameTag.TAG_SCRIPT_DATA_NUM_3),
                num6=tag(s, GameTag.TAG_SCRIPT_DATA_NUM_6),
            )
            for s in sorted(secrets, key=lambda entity: entity.id)
        ),
        quests=tuple(
            Quest(
                card_id=q.card_id or None,
                entity_id=q.id,
                reward_dbf_id=tag(q, GameTag.QUEST_REWARD_DATABASE_ID),
                progress=tag(q, GameTag.QUEST_PROGRESS),
                total=tag(q, GameTag.QUEST_PROGRESS_TOTAL),
            )
            for q in sorted(quests, key=lambda entity: entity.id)
        ),
        quest_rewards=tuple(
            QuestReward(
                card_id=r.card_id,
                entity_id=r.id,
                num1=tag(r, GameTag.TAG_SCRIPT_DATA_NUM_1),
            )
            for r in sorted(quest_rewards, key=lambda entity: entity.id)
            if r.card_id
        ),
        hero_power_id=hero_power.card_id if hero_power else None,
        hero_power_used=bool(tag(hero_power, GameTag.EXHAUSTED)) if hero_power else False,
        hero_power_entity_id=hero_power.id if hero_power else 0,
        hero_power_activated=(
            bool(tag(hero_power, GameTag.BACON_HERO_POWER_ACTIVATED)) if hero_power else None
        ),
        hero_power_nums=tuple(tag(hero_power, t) for t in _SCRIPT_NUMS) if hero_power else None,
        global_info={**_global_info(player), **board_buffs},
        hero_power_avenge=(
            tag(hero_power, GameTag.SCORE_VALUE_2)
            if hero_power and hero_power.card_id == BROODMOTHER else 0
        ),
    )
