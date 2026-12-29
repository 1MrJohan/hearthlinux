"""Build tiny synthetic Power.log content for pipeline tests.

Real captured fixtures (tests/fixtures/*.power.log) are the ground truth once
logging is enabled in-game; this keeps the pipeline testable before then.
"""

from __future__ import annotations

from bgtracker.parse import events as ev
from bgtracker.parse.exporter import LiveGameProcessor

PREFIX = "D 00:00:{sec:02d}.0000000 GameState.DebugPrintPower() - "


class LogBuilder:
    def __init__(self):
        self.lines: list[str] = []
        self._sec = 0

    def add(self, msg: str, indent: int = 0) -> "LogBuilder":
        self._sec = min(self._sec + 1, 59)
        self.lines.append(PREFIX.format(sec=self._sec) + "    " * indent + msg)
        return self

    def entity(self, eid: int, card_id: str, **tags) -> "LogBuilder":
        self.add(f"FULL_ENTITY - Creating ID={eid} CardID={card_id}")
        for tag, value in tags.items():
            self.add(f"tag={tag} value={value}", indent=1)
        return self

    def tag_change(self, entity, tag: str, value) -> "LogBuilder":
        return self.add(f"TAG_CHANGE Entity={entity} tag={tag} value={value}")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def minimal_bg_game() -> LogBuilder:
    """One-combat BG game: our 2/3 vs an enemy 1/7 taunt, we place 3rd."""
    b = LogBuilder()
    b.add("CREATE_GAME")
    b.add("GameEntity EntityID=1", indent=1)
    b.add("tag=TURN value=1", indent=2)
    b.add("Player EntityID=2 PlayerID=1 GameAccountId=[hi=1 lo=1]", indent=1)
    b.add("Player EntityID=3 PlayerID=2 GameAccountId=[hi=1 lo=2]", indent=1)
    # heroes in play
    b.entity(4, "TB_BaconShop_HERO_11", CARDTYPE="HERO", ZONE="PLAY", CONTROLLER=1,
             HEALTH=40, PLAYER_TECH_LEVEL=2)
    b.entity(5, "TB_BaconShop_HERO_22", CARDTYPE="HERO", ZONE="PLAY", CONTROLLER=2,
             HEALTH=30, PLAYER_TECH_LEVEL=1)
    # revealed card in OUR hand -> friendly-player detection says player 1
    b.entity(6, "BG_EX1_506", CARDTYPE="MINION", ZONE="HAND", CONTROLLER=1)
    b.tag_change("GameEntity", "TURN", 2)
    # boards
    b.entity(7, "BG_EX1_506", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=1,
             ATK=2, HEALTH=3, ZONE_POSITION=1)
    b.entity(8, "BG_CS2_065", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=2,
             ATK=1, HEALTH=7, TAUNT=1, ZONE_POSITION=1)
    # an equipped trinket (PLAY) and one merely offered (SETASIDE): only the
    # equipped one is real, and the zone is the only thing telling them apart
    b.entity(9, "BG30_MagicItem_988", CARDTYPE="BATTLEGROUND_TRINKET",
             ZONE="PLAY", CONTROLLER=1, TAG_SCRIPT_DATA_NUM_1=3)
    b.entity(10, "BG30_MagicItem_820", CARDTYPE="BATTLEGROUND_TRINKET",
             ZONE="SETASIDE", CONTROLLER=1)
    # combat phase round-trip
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 1)
    # result
    b.tag_change(4, "PLAYER_LEADERBOARD_PLACE", 3)
    b.tag_change("GameEntity", "STATE", "COMPLETE")
    return b


def secret_bg_game() -> LogBuilder:
    """Combat whose opponent materializes after a secret is revealed.

    This is the ordering captured from the 2026-08-05 Pack Tactics miss: the
    phase flips first, then GameState exposes the secret, and only afterward
    creates the opponent combat hero. The pending-combat snapshot must retain
    the secret when that board finally becomes complete.
    """
    b = recruit_phase_game()
    b.tag_change(5, "ZONE", "SETASIDE")
    b.entity(7, "BG_CS2_065", CARDTYPE="MINION", ZONE="SETASIDE", CONTROLLER=2,
             ATK=1, HEALTH=7, TAUNT=1, ZONE_POSITION=1)
    b.tag_change("GameEntity", "TURN", 2)
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    b.entity(8, "TB_Bacon_Secrets_15", CARDTYPE="SPELL", ZONE="SECRET",
             CONTROLLER=2, SECRET=1)
    b.tag_change(7, "ZONE", "PLAY")
    b.tag_change(5, "ZONE", "PLAY")
    return b


def deity_bg_game() -> LogBuilder:
    """Combat where the friendly player holds the Old God's deity secret.

    Tag values are from the 2026-09-22 Aberration capture, turn 10: the
    countdown resets to 3 each combat, NUM_2/3 are the deity's grown stats
    and NUM_6 is golden Y'Shaarj's dbfId after it was tripled.
    """
    b = recruit_phase_game()
    b.entity(7, "BG_EX1_506", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=1,
             ATK=2, HEALTH=3, ZONE_POSITION=1)
    b.entity(8, "BG_CS2_065", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=2,
             ATK=1, HEALTH=7, ZONE_POSITION=1)
    b.entity(9, "BG_OldGod", CARDTYPE="SPELL", ZONE="SECRET", CONTROLLER=1,
             TAG_SCRIPT_DATA_NUM_1=3, TAG_SCRIPT_DATA_NUM_2=248,
             TAG_SCRIPT_DATA_NUM_3=254, TAG_SCRIPT_DATA_NUM_6=134634)
    b.tag_change("GameEntity", "TURN", 2)
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    return b


def recruit_phase_game() -> LogBuilder:
    """A bare two-player recruit phase: heroes in play, friendly player
    established via a revealed hand card. Callers add whatever entities or
    tag changes they need to test."""
    b = LogBuilder()
    b.add("CREATE_GAME")
    b.add("GameEntity EntityID=1", indent=1)
    b.add("tag=TURN value=1", indent=2)
    b.add("Player EntityID=2 PlayerID=1 GameAccountId=[hi=1 lo=1]", indent=1)
    b.add("Player EntityID=3 PlayerID=2 GameAccountId=[hi=1 lo=2]", indent=1)
    b.entity(4, "TB_BaconShop_HERO_11", CARDTYPE="HERO", ZONE="PLAY", CONTROLLER=1,
             HEALTH=40, PLAYER_TECH_LEVEL=2)
    b.entity(5, "TB_BaconShop_HERO_22", CARDTYPE="HERO", ZONE="PLAY", CONTROLLER=2,
             HEALTH=30, PLAYER_TECH_LEVEL=1)
    # revealed card in OUR hand -> friendly-player detection says player 1
    b.entity(6, "BG_EX1_506", CARDTYPE="MINION", ZONE="HAND", CONTROLLER=1)
    return b


def feed_buffs(builder: LogBuilder) -> list:
    """Feed the log, with a trailing packet so the last one is exported.

    A packet is only exported once something follows it — the tailer has to
    assume a final line may still be half-written.
    """
    builder.tag_change("GameEntity", "TURN", 2)
    return LiveGameProcessor().feed(builder.lines)


def buffs_from(builder: LogBuilder) -> ev.Buffs | None:
    emitted = [e for e in feed_buffs(builder) if isinstance(e, ev.Buffs)]
    return emitted[-1] if emitted else None


def magnetized_bg_game() -> LogBuilder:
    """A shop board where a Satellite is magnetized onto our Mech.

    Mirrors the shape captured on 2026-08-29: the magnetized minion becomes a
    MAGNETIC enchantment attached to the host, and a second Satellite of the
    same card folds into that one enchantment by growing its script data
    rather than creating a second entity.
    """
    b = recruit_phase_game()
    b.entity(7, "BG_BOT_312", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=1,
             ATK=3, HEALTH=4, ZONE_POSITION=1)
    b.entity(20, "BG31_171te", CARDTYPE="ENCHANTMENT", ZONE="PLAY", CONTROLLER=1,
             ATTACHED=7, MAGNETIC=1, TAG_SCRIPT_DATA_NUM_1=4, TAG_SCRIPT_DATA_NUM_2=4)
    # A board-changing tag is what marks the shop board dirty, and a following
    # packet is what exports the one before it.
    b.tag_change(7, "ZONE_POSITION", 1)
    b.tag_change("GameEntity", "TURN", 4)
    return b


def magnetize_fold(b: LogBuilder, ench: int, host: int, value: int) -> LogBuilder:
    """One more Satellite of the same card: the enchantment grows in place."""
    b.tag_change(ench, "TAG_SCRIPT_DATA_NUM_1", value)
    b.tag_change(ench, "TAG_SCRIPT_DATA_NUM_2", value)
    b.tag_change(host, "ZONE_POSITION", 1)
    b.tag_change("GameEntity", "TURN", 4)
    return b


def quest_bg_game() -> LogBuilder:
    """Combat where we hold a quest in progress and the opponent a reward.

    Shapes are from the 2026-11-14 capture: an accepted quest is a SPELL in
    Zone.SECRET tagged QUEST=1 with its counters on the entity, and a
    completed one is replaced by a BATTLEGROUND_QUEST_REWARD in PLAY.
    """
    b = recruit_phase_game()
    b.entity(7, "BG_EX1_506", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=1,
             ATK=2, HEALTH=3, ZONE_POSITION=1)
    b.entity(8, "BG_CS2_065", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=2,
             ATK=1, HEALTH=7, ZONE_POSITION=1)
    b.entity(9, "BG27_Quest_802", CARDTYPE="SPELL", ZONE="SECRET", CONTROLLER=1,
             QUEST=1, QUEST_PROGRESS=21, QUEST_PROGRESS_TOTAL=30,
             QUEST_REWARD_DATABASE_ID=104673)
    b.entity(10, "BG24_Reward_111", CARDTYPE="BATTLEGROUND_QUEST_REWARD",
             ZONE="PLAY", CONTROLLER=2, TAG_SCRIPT_DATA_NUM_1=4)
    # an offered-but-declined reward waits in SETASIDE and is not equipped
    b.entity(11, "BG24_Reward_312", CARDTYPE="BATTLEGROUND_QUEST_REWARD",
             ZONE="SETASIDE", CONTROLLER=1)
    b.tag_change("GameEntity", "TURN", 2)
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    return b


def goldrinn_game() -> LogBuilder:
    """Persistent Beast bonus at combat start, followed by a new trigger."""
    game = recruit_phase_game()
    game.entity(7, "BG_EX1_506", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=1,
                ATK=2, HEALTH=3, ZONE_POSITION=1)
    game.entity(8, "BG_CS2_065", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=2,
                ATK=1, HEALTH=7, ZONE_POSITION=1)
    game.entity(20, "BG34_Giant_362pe", CARDTYPE="ENCHANTMENT", CONTROLLER=1,
                ATTACHED=2, ZONE="PLAY", TAG_SCRIPT_DATA_NUM_1=32, TAG_SCRIPT_DATA_NUM_2=28)
    game.entity(21, "BG34_Giant_362pe", CARDTYPE="ENCHANTMENT", CONTROLLER=1,
                ATTACHED=2, ZONE="SETASIDE", TAG_SCRIPT_DATA_NUM_1=88)
    game.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    game.tag_change(20, "TAG_SCRIPT_DATA_NUM_1", 38)
    game.tag_change(20, "TAG_SCRIPT_DATA_NUM_2", 34)
    game.tag_change("GameEntity", "BOARD_VISUAL_STATE", 1)
    return game


def amalgam_play(*, extra_end: bool, card_id: str = "BG37_Giant_911") -> LogBuilder:
    """December 15: a shop choice attacks its target inside a PLAY block."""
    game = recruit_phase_game()
    game.entity(7, card_id, CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=1,
                ATK=4, HEALTH=4, ZONE_POSITION=1)
    game.entity(8, "BG_CS2_065", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=2,
                ATK=1, HEALTH=7, ZONE_POSITION=1)
    source = f"[entityName=Amalgam id=7 zone=PLAY zonePos=1 cardId={card_id} player=1]"
    game.add(f"BLOCK_START BlockType=PLAY Entity={source} EffectCardId= EffectIndex=0 Target=0 SubOption=-1")
    game.add(f"BLOCK_START BlockType=POWER Entity={source} EffectCardId= EffectIndex=0 Target=0 SubOption=-1")
    game.add("BLOCK_END")
    # The reply and all of its follow-up triggers share one timestamp.
    game._sec = 59
    game.add(f"BLOCK_START BlockType=ATTACK Entity={source} EffectCardId= EffectIndex=1 Target=8 SubOption=-1")
    game.add("BLOCK_END")
    if extra_end:
        game.add("BLOCK_END")
    game.add("BLOCK_START BlockType=TRIGGER Entity=7 EffectCardId= EffectIndex=0 Target=0 SubOption=-1")
    game.tag_change(7, "ATK", 9)
    game.add("BLOCK_END")
    game.tag_change(2, "NUM_OPTIONS_PLAYED_THIS_TURN", 2)
    game.add("BLOCK_END")
    game.tag_change("GameEntity", "TURN", 2)
    game.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    return game


def final_combat(victim: int | None = 4, *, concede: bool = False) -> LogBuilder:
    """December 16: lethal damage, GRAVEYARD and COMPLETE without another shop."""
    b = minimal_bg_game()
    del b.lines[-4:]  # replace the shop/combat round trip and placement
    b.tag_change(2, "CONTROLLER", 1)
    b.tag_change(2, "HERO_ENTITY", 4)
    b.tag_change(4, "PLAYER_ID", 5)
    b.tag_change(5, "PLAYER_ID", 6)
    b.tag_change("GameEntity", "TURN", 28)
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    if concede:
        b.tag_change(2, "3479", 1)
    if victim:
        b.tag_change(victim, "DAMAGE", 43)
        b.tag_change(victim, "ZONE", "GRAVEYARD")
    b.tag_change("GameEntity", "STATE", "COMPLETE")
    b.tag_change(4, "PLAYER_LEADERBOARD_PLACE", 1 if victim == 5 else 3)
    return b


def shop_cap_change() -> LogBuilder:
    b = recruit_phase_game()
    b.tag_change("GameEntity", "TURN", 1)
    b.tag_change("GameEntity", "BACON_COMBAT_DAMAGE_CAP", 10)
    b.tag_change("GameEntity", "TURN", 2)
    return b


def rage_game(*, friendly: bool = False, used: bool = True, reveal: bool = True,
              attack: bool = False, final: bool = False, mirror: bool = False) -> LogBuilder:
    """Game 839 T3. The hero power summons in PLAY after combat starts."""
    b = recruit_phase_game()
    pid = 1 if friendly else 2
    b.entity(7, "BG_EX1_506", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=1,
             ATK=2, HEALTH=3, ZONE_POSITION=1)
    b.entity(8, "BG_CS2_065", CARDTYPE="MINION", ZONE="PLAY", CONTROLLER=2,
             ATK=1, HEALTH=7, ZONE_POSITION=1)
    b.entity(1271, "TB_BaconShop_HP_103", CARDTYPE="HERO_POWER", ZONE="PLAY",
             CONTROLLER=pid, BACON_HERO_POWER_ACTIVATED=int(used), EXHAUSTED=int(used))
    if mirror:
        b.entity(1272, "TB_BaconShop_HP_103", CARDTYPE="HERO_POWER", ZONE="PLAY",
                 CONTROLLER=3 - pid, BACON_HERO_POWER_ACTIVATED=1)
    b.tag_change("GameEntity", "TURN", 6)
    b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 2)
    b.tag_change(1271, "BACON_HERO_POWER_ACTIVATED", 0)
    b.tag_change(7, "ATK", 95)
    b.entity(1382, "BG_EX1_506", CARDTYPE="MINION", ZONE="PLAY",
             CONTROLLER=3 - pid, CREATOR=1271)
    b.entity(1383, "BG_EX1_506", CARDTYPE="MINION", ZONE="HAND",
             CONTROLLER=pid, CREATOR=1271)
    b.entity(1384, "BG_EX1_506", CARDTYPE="MINION", ZONE="PLAY",
             CONTROLLER=pid, CREATOR=77)
    if attack:
        b.add("BLOCK_START BlockType=ATTACK Entity=7 EffectCardId= EffectIndex=1 Target=8 SubOption=-1")
        b.add("BLOCK_END")
    if reveal:
        b.add("BLOCK_START BlockType=TRIGGER Entity=1271 EffectCardId= EffectIndex=0 Target=0 SubOption=-1")
        b.entity(1386, "BG36_100", CONTROLLER=pid, CARDTYPE="MINION", ZONE="PLAY",
                 ATK=1, HEALTH=3, ZONE_POSITION=2, CREATOR=1271)
        b.add("BLOCK_END")
    if mirror:
        b.entity(1387, "BG_CS2_065", CONTROLLER=3 - pid, CARDTYPE="MINION", ZONE="PLAY")
        b.tag_change(1387, "CREATOR", 1272)
    if not final:
        b.tag_change("GameEntity", "BOARD_VISUAL_STATE", 1)
    b.tag_change(4, "PLAYER_LEADERBOARD_PLACE", 3)
    b.tag_change("GameEntity", "STATE", "COMPLETE")
    return b
