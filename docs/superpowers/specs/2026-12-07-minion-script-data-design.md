# Send each minion's own script data to the simulator

Date: 2026-12-07

## The fight that prompted this

Game 735, turn 9 (session `Hearthstone_2026_12_07_17_51_00`). Forecast: win 1%,
tie 3%, loss 96%. Result: win, 15 damage dealt.

The friendly board held a Land Upheaver (`BG37_014`): "Deathrattle: Give your
Elementals +2/+2. *(Improved by each Elemental you played this game!)*". The
printed +2/+2 is the base. The current size lives on the minion:

```
FULL_ENTITY - Creating ID=8977 CardID=BG37_014      (the combat copy)
    tag=TAG_SCRIPT_DATA_NUM_1 value=2
    tag=TAG_SCRIPT_DATA_NUM_2 value=2
TAG_CHANGE Entity=8977 tag=TAG_SCRIPT_DATA_NUM_1 value=42
TAG_CHANGE Entity=8977 tag=TAG_SCRIPT_DATA_NUM_2 value=42
```

Firestone 1.1.786 reads exactly that (`cards/impl/minion/land-upheaver.js`):

```js
const attack = Math.max(minion.scriptDataNum1 || 0, fromGlobal);
```

and the mapper never sent it, so the fight was simulated with a +2/+2
deathrattle on a board where it was +42/+42. Re-simulating the stored row, two
runs each:

| input | win | tie | loss |
|---|---|---|---|
| as sent | 1.1 / 0.9% | 2.8 / 3.2% | 96.1 / 95.9% |
| with `scriptDataNum1/2 = 42` on the Upheaver | 97.8 / 97.9% | 1.2 / 1.4% | 1.0 / 0.7% |

## How wide the gap is

Not a Season 15 gap and not one card. In the pinned package 62 minion
implementations read `scriptDataNum1..6` off the minion itself (93 files read
`scriptDataNum1` counting trinkets, secrets and hero powers, which the mapper
already sends). The mapper has sent script data for secrets, trinkets, quests
and the six modelled hero powers since each was added, and never for a board
or hand minion. It went unnoticed while scaling minions were rare; Season 15's
"Improved by each…" cards made it decide fights.

It does not fail closed. The card is implemented, the catalog says so, and the
implementation quietly falls back to its printed value.

## Decision

`Minion.nums` carries `TAG_SCRIPT_DATA_NUM_1..6` read off the minion entity,
and the mapper sends each non-zero one as `scriptDataNum<n>` on board and hand
entities — the same field names Firestone's own input uses.

- **All six, not just 1 and 2.** Four minion implementations and the deity
  code read 3, 4 or 6. Reading all six costs nothing and avoids a second
  version of this bug.
- **Zeros are omitted, not sent.** Some implementations fall back with `??`
  (`entity.scriptDataNum1 ?? default`), which a `0` would defeat, and `tag()`
  cannot tell an absent tag from a zero one. Omitting a zero is exactly the
  input the simulator got before this change.
- **`nums` is `()` when all six are zero**, so the common case stores nothing
  new in a history row.

### Timing: the combat copy starts at the printed value

The opponent's board is read from combat copies, and the capture shows a copy
is *created* with the printed `2` and corrected to `42` by `TAG_CHANGE`. Both
happen in the burst that follows `BOARD_VISUAL_STATE = 2`, the same burst that
sets the granted keywords the tracker already reads correctly (see
2026-12-07-resilient-keyword-design.md), so the existing snapshot point is
late enough. A snapshot taken any earlier would read the printed value and
look right. `tests/test_mapper.py` pins the corrected value for that reason.

### Rejected

- **An allow-list of cards whose script data is trusted.** It is the
  hero-power design, and right there because a bare hero power id with
  `info = 0` actively misleads. Here the default — nothing sent — is the
  misleading input, and the list would need 62 entries on day one.
- **`globalInfo.FrostlingBonus`** (elementals played this game), which Land
  Upheaver also accepts. No player-level tag for it was found in this
  session (only a grep for ELEMENTAL-named tags, not an exhaustive search),
  and it would fix one card.

## Evidence beyond the one fight

Every `CombatStart` in the five session logs still on disk (2026-11-23 to
2026-12-07), simulated with and without the minions' script data on 1.1.786,
scored against the outcome recorded in `history.db`:

- 221 combats; **211 have script data on at least one minion**.
- 184 decided, non-ghost: **win Brier 0.067 -> 0.062, loss Brier 0.083 ->
  0.071**.
- Most do not move: 8 decided fights shift by 3 points or more. The gain is a
  few large corrections (1% -> 98% on a won fight; a 90% loss forecast for a
  tie -> 22%), not a general drift.
- It is not uniformly better. Two won fights went from 98% and 100% to 88% and
  90%. Counted one by one, the win forecast moved toward the outcome in 3 of
  the 8 and away in 5; Brier improves because the moves toward are far larger
  than the moves away. Which cards are behind the two losses of confidence is
  not established.

`resim` cannot measure this change: stored rows have no `nums`, so they replay
with the same input as before. It is run only to show nothing else moved.

## History rows

Rows written before this have no `nums` key and rebuild as `()`: they
re-simulate as they were predicted, which keeps `resim`'s then-vs-now honest
for them. JSON turns the tuple into a list, so `_minions_from` converts it
back — a list would make the rebuilt `Minion` unequal to the recorded one.
As with `resilient`, a row written by this version cannot be read by an older
tracker.
