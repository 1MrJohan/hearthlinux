# Send "cards discarded this game" to the simulator

Date: 2026-12-07

## The fight

Game 737, turn 13 (session `Hearthstone_2026_12_07_17_51_00`). Forecast: loss
100%. Result: win. This was *after* minion script data started being sent
(2026-12-07-minion-script-data-design.md), and that data was in the input.

The board held a Tainted Tormentor (`BG37_049`): "Whenever you summon an
Aberration, give it +3 Attack. *(Improved by each card you've discarded this
game!)*". Its own `TAG_SCRIPT_DATA_NUM_1` read 165 and was sent. The simulator
does not use it (`cards/impl/minion/tainted-tormentor.js`, 1.1.786):

```js
const bonus = 3 * mult * (1 + (input.hero.globalInfo.CardsDiscardedThisGame ?? 0));
```

With no `globalInfo.CardsDiscardedThisGame` the bonus is +3. In the real fight
two Underrot Infestors died into 1/1 Tentacles carrying their attack plus 165,
and those Tentacles killed 250-500 health Dragons. Seven implementations in
the package read this counter.

Re-simulating the stored row, two runs each: win 0.0 / 0.0% as sent,
82.5 / 82.5% with `CardsDiscardedThisGame = 54`.

## Where the number is

On the **player entity**, under a tag the `hearthstone` package (9.24.0) has no
name for: **4768**. hslog keeps an unnamed tag under its integer, so it is
readable; it just cannot be written as a `GameTag` member.

Identified from the log rather than from any reference:

- at the turn-13 transition tag 4768 on the local player was 54, and the
  Tormentor read 165 = 3 x (1 + 54);
- for the rest of the game they moved in step: 55 -> 168, 56 -> 171,
  57 -> 174, 58 -> 177, 60 -> 183;
- it only ever increments, 60 times over the game, once per discard.

Other players' entities carry the tag too, but it changed only once or twice
each in this game, so an opponent's count is at best partially visible. It is
read the same way for both sides and is simply absent where the log does not
show it; the opponent's fight is then simulated as before this change.

## Decision

`_global_info` reads tag 4768 off the player entity and sends it as
`CardsDiscardedThisGame`, non-zero only, alongside the eight counters already
read there. The tag is a named module constant with the evidence beside it.

Rejected: back-deriving the count from the Tormentor's own number
(165 / 3 - 1). It works only when that card is on the board, needs the golden
multiplier, and the other six readers of the counter would still get nothing.

## Evidence beyond the one fight

Every `CombatStart` in the five session logs on disk, with and without the
counter, on 1.1.786, scored against the recorded outcome:

- 242 combats; 54 carry a non-zero count (all from 2026-12-07 — the discard
  mechanic is Season 15's).
- 43 decided, non-ghost: **win Brier 0.094 -> 0.068, loss Brier 0.095 ->
  0.071**.
- 4 fights move by 3 points or more; the win forecast moved toward the
  outcome in 3 and away in 1 (a lost fight, 30% -> 43% win).

`resim` cannot measure it for rows stored before this: their `global_info`
has no such key.

## What this does not fix

The simulator reads about fifty `globalInfo` counters and the tracker now
sends eleven. Any of the rest can produce the same failure — an implemented
card quietly simulated at its base value, nothing failing closed. Land
Upheaver also accepts one (`FrostlingBonus`, elementals played), masked there
because its script data is sent. Each needs its tag found in a log the way
this one was; that audit is not done.
