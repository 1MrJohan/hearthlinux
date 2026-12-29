"""Pure sidecar compatibility policy, exercised through Node without workers."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

ROOT = Path(__file__).parent.parent


def _check(
    cards: dict,
    mappings: list[str],
    ids: list[str],
    combat_ids: list[str] | None = None,
    secrets: list[str] | None = None,
    powers: list[str] | None = None,
    quests: list[str] | None = None,
    rewards: list[str] | None = None,
    summon: str | None = None,
) -> dict:
    script = """
import { checkBattleCompatibility } from './sidecar/compatibility.mjs';
const payload = JSON.parse(process.argv[1]);
const allCards = { getCard: (id) => payload.cards[id] ?? {} };
const implemented = new Set(payload.mappings);
const minions = payload.ids.map((cardId) => ({ cardId, enchantments: [] }));
const input = {
  playerBoard: {
    player: {
      secrets: payload.secrets.map((cardId, entityId) => ({ cardId, entityId })),
      heroPowers: payload.powers.map((cardId, entityId) => ({ cardId, entityId })),
      questEntities: payload.quests.map((CardId) => ({ CardId })),
      questRewardEntities: payload.rewards.map((CardId) => ({ CardId })),
    },
    board: minions,
  },
  opponentBoard: { player: {}, board: [] },
  trackerCombatCardIds: payload.combatIds,
};
if (payload.summon) {
  input.playerBoard.player.heroPowers.push({
    cardId: "TB_BaconShop_HP_103", used: true, info: payload.summon
  });
}
console.log(JSON.stringify(checkBattleCompatibility(input, allCards, implemented)));
"""
    payload = json.dumps({
        "cards": cards,
        "mappings": mappings,
        "ids": ids,
        "combatIds": combat_ids or [],
        "secrets": secrets or [],
        "powers": powers or [],
        "quests": quests or [],
        "rewards": rewards or [],
        "summon": summon,
    })
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script, payload],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(done.stdout)


def test_mapped_effect_without_card_data_fails_closed():
    assert _check({}, ["NEW_DEATHRATTLE"], ["NEW_DEATHRATTLE"]) == {
        "missingData": ["NEW_DEATHRATTLE"],
        "unsupported": [],
    }


def test_unmapped_cards_are_not_guessed_unsupported():
    cards = {
        "COMBAT": {
            "id": "COMBAT",
            "mechanics": ["TRIGGER_VISUAL"],
            "text": "Whenever a friendly Beast attacks, give it +2/+2.",
        },
        "RECRUIT": {
            "id": "RECRUIT",
            "mechanics": ["TRIGGER_VISUAL"],
            "text": "After you buy a minion, give it +1/+1.",
        },
    }
    # Firestone also has legacy switch-based implementations, so the absence
    # of a mapping is not evidence that a described effect is unsupported.
    assert _check(cards, [], ["COMBAT", "RECRUIT"]) == {
        "missingData": [],
        "unsupported": [],
    }


def test_tracker_marks_new_combat_effect_missing_from_sidecar_data():
    assert _check({}, [], ["BG36_202"], combat_ids=["BG36_202"]) == {
        "missingData": [],
        "unsupported": ["BG36_202"],
    }


def test_secret_effect_is_included_in_compatibility_check():
    assert _check({}, [], [], combat_ids=["UNKNOWN_SECRET"], secrets=["UNKNOWN_SECRET"]) == {
        "missingData": [],
        "unsupported": ["UNKNOWN_SECRET"],
    }


def test_sent_hero_power_is_included_in_compatibility_check():
    """A package that drops a power's implementation must fail closed."""
    assert _check({}, [], [], combat_ids=["DROPPED_POWER"], powers=["DROPPED_POWER"]) == {
        "missingData": [],
        "unsupported": ["DROPPED_POWER"],
    }


def test_mapped_combat_effect_with_data_is_allowed():
    cards = {
        "SUPPORTED": {
            "id": "SUPPORTED",
            "mechanics": ["DEATHRATTLE"],
            "text": "Deathrattle: Summon a 2/2 Beast.",
        },
    }
    assert _check(cards, ["SUPPORTED"], ["SUPPORTED"]) == {
        "missingData": [],
        "unsupported": [],
    }


def test_pinned_package_catalog_includes_current_bg36_combat_effects():
    script = """
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { implementedCardIds } from './sidecar/compatibility.mjs';
const require = createRequire(join(process.cwd(), 'sidecar', 'package.json'));
const dist = join(dirname(require.resolve(
  '@firestone-hs/simulate-bgs-battle/package.json',
)), 'dist');
const ids = implementedCardIds(dist);
console.log(JSON.stringify({
  legacySwitch: ids.has('BG29_611'),
  packTactics: ids.has('TB_Bacon_Secrets_15'),
  tastyLobster: ids.has('BG36_202'),
  cageGnawer: ids.has('BG36_211_G'),
  heroPowers: ['TB_BaconShop_HP_086', 'TB_BaconShop_HP_069', 'TB_BaconShop_HP_061',
               'BG20_HERO_282p', 'BG25_HERO_103p', 'TB_BaconShop_HP_037a']
    .every((id) => ids.has(id)),
}));
"""
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(done.stdout) == {
        "legacySwitch": True,
        "packTactics": True,
        "tastyLobster": True,
        "cageGnawer": True,
        "heroPowers": True,
    }


def test_card_cache_must_be_newer_than_behavior_package():
    script = """
import { cacheIsFresh } from './sidecar/compatibility.mjs';
const day = 24 * 60 * 60 * 1000;
const now = 10 * day;
console.log(JSON.stringify({
  currentPair: cacheIsFresh({mtimeMs: 9 * day}, {mtimeMs: 8 * day}, now, 7 * day),
  packageNewer: cacheIsFresh({mtimeMs: 8 * day}, {mtimeMs: 9 * day}, now, 7 * day),
  cacheExpired: cacheIsFresh({mtimeMs: 2 * day}, {mtimeMs: 1 * day}, now, 7 * day),
}));
"""
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(done.stdout) == {
        "currentPair": True,
        "packageNewer": False,
        "cacheExpired": False,
    }


def test_quests_and_rewards_are_checked_despite_firestones_pascal_case():
    """These two carry `CardId`, not `cardId`; a walk that reads only the
    latter would wave every unimplemented quest and reward through."""
    assert _check(
        {}, [], [], combat_ids=["NEW_QUEST", "NEW_REWARD"],
        quests=["NEW_QUEST"], rewards=["NEW_REWARD"],
    ) == {"missingData": [], "unsupported": ["NEW_QUEST", "NEW_REWARD"]}


def test_card_refresh_rejects_error_documents_before_cache_replacement():
    script = """
import assert from 'node:assert/strict';
import { validateCardData } from './sidecar/compatibility.mjs';
for (const body of ['<html>', '{}', '[]', '[null]', '[{"id":"bad"}]']) {
    assert.throws(() => validateCardData(body));
}
validateCardData('[{"id":"BG25_016","name":"Straight Shot"}]');
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, check=True)


def test_timewarp_cache_preserves_firestone_draws_and_scans_once_per_cost():
    script = """
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { cacheTimewarpPools } from './sidecar/timewarp.mjs';
const require = createRequire(join(process.cwd(), 'sidecar', 'package.json'));
const { withRng, createSeededRng } = require('@firestone-hs/simulate-bgs-battle');
const { CardsData } = require('@firestone-hs/simulate-bgs-battle/dist/cards/cards-data.js');
const records = [
    {id: 'default'}, {id: 'four', techLevel: 4, cost: 1},
    {id: 'major', techLevel: 5}, {id: 'premium', premium: true},
    {id: 'two', cost: 2}, {id: 'ordinary', mechanics: []},
].map(card => ({mechanics: ['BACON_TIMEWARPED'], ...card}));
let scans = 0;
const cards = {getCards: () => { scans++; return records; }};
const data = new CardsData(cards, false);
const draw = () => withRng(createSeededRng(42), () => Array.from(
    {length: 100}, (_, i) => data.getRandomMinorTimewarpCard([undefined, 1, 2, 3][i % 4])
));
const expected = draw();
assert.deepEqual(new Set(expected), new Set(['default', 'four', 'two', undefined]));
scans = 0;
cacheTimewarpPools(data, cards);
assert.deepEqual(draw(), expected);
assert.equal(scans, 3);
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, check=True)


def test_rage_requires_metadata_even_for_a_plain_summon():
    assert _check({}, [], [], summon="UNKNOWN_MINION") == {
        "missingData": ["UNKNOWN_MINION"], "unsupported": [],
    }
    assert _check({"NEW": {"id": "NEW"}}, [], [], combat_ids=["NEW"], summon="NEW") == {
        "missingData": [], "unsupported": ["NEW"],
    }
