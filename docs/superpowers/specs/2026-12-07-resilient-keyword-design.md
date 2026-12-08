# Read the Resilient keyword off the minion and send it to the simulator

Date: 2026-12-07

## What changed in the game

Patch 37.2 (2026-12-01, Battlegrounds Season 15) added a combat keyword,
**Resilient**, carried as `GameTag.KEYWORD_RESILIENT` (4983). Firestone
1.1.786 models it in `simulation/attack.js`:

```js
let damageDealt = (entity.damageMultiplier || 1) * bumpInto.attack;
if (entity.resilient && attacked) {
    damageDealt = Math.ceil(damageDealt / 2);
}
```

Half damage, rounded up, when the minion is the one being attacked.

## What the simulator works out for itself

`BoardEntity.resilient` is an input field, and `addImpliedMechanics`
(`utils.js`) also sets it without being told, from two things:

- the **card**: any card whose printed mechanics include the keyword (Hardy
  Felhound, Nonchalant Napper, Imp-erial, Timewarped Mosher, Timewarped
  Bronze Gatekeeper);
- three **enchantment card ids** on the minion: `BG37_312e4` ("Resilient
  until next turn"), `BG37_Giant_502e` (Moshed) and `BG37_Giant_532e/_Ge`
  (a magnetized Bronze Gatekeeper).

It only ever sets the flag, never clears it. So a first reading says the
mapper has nothing to do: we already send card ids and enchantments.

## Why that is not enough — the captured fight

Session log `Hearthstone_2026_12_07_15_27_37`, game 730, turn 10. The
opponent's Timewarped Converter (`BG37_Giant_528`, no printed keyword) is
created for combat as entity 12236 and, inside the board set-up block:

```
15:47:34.155 TAG_CHANGE Entity=12236 tag=DIVINE_SHIELD value=1
15:47:34.155 TAG_CHANGE Entity=12236 tag=REBORN value=1
15:47:34.155 TAG_CHANGE Entity=12236 tag=WINDFURY value=1
15:47:34.155 TAG_CHANGE Entity=12236 tag=TAUNT value=1
15:47:34.155 TAG_CHANGE Entity=12236 tag=KEYWORD_RESILIENT value=1
15:47:34.155 TAG_CHANGE Entity=12236 tag=VENOMOUS value=1
15:47:34.155 FULL_ENTITY - Creating ID=12237 CardID=
```

Two facts from that:

1. **A granted Resilient lands on the host minion**, as a plain `TAG_CHANGE`,
   in the same burst as the five keywords the tracker already reads. The
   stored row for this fight has all five of those set on the Converter, so
   the snapshot is taken late enough to see the sixth.
2. **The enchantment that granted it has no card id.** Entity 12237 is
   created with `CardID=` empty — it is the opponent's, and hidden. The row's
   enchantment list for the Converter is `BG36_305e, BG20_GEMe, BG20_GEMe2`:
   nothing the simulator's id list can turn back into a keyword.

So for an opponent the tag on the minion is the *only* evidence, and the
tracker was dropping it twice over: `hearthstone` 9.22.0 did not know the tag
(the line raised `NoSuchEnum` and was discarded), and `Minion` had nowhere to
put it. The failure does not fail closed — the fight is simulated with the
minion taking full damage and a confident number comes back.

## Decision

Read `GameTag.KEYWORD_RESILIENT` in `_minion_from` like every other keyword,
carry it as `Minion.resilient`, and send `resilient: true` on the simulator
entity.

- **Sent as `true` or omitted, never `false`.** The simulator ORs in what it
  knows from the card and the enchantment ids. `false` is harmless today, but
  omitting the key means a missed read can never be a second opinion against
  the simulator's own knowledge of a printed keyword.
- **Not a display flag.** `Minion.flags` and the overlay's keyword pips are
  unchanged. Pip colours are tokens from the Dark Oak handoff and it has none
  for Resilient; adding one is a skin decision, not a patch catch-up.

Rejected: deriving the flag from enchantment ids on our side. It is the list
the simulator already keeps, and the captured case is exactly the one where
no id is visible.

## Verification

- Replaying the captured log through the new read: the turn-10 snapshot's
  opponent Converter has `resilient=True` and the mapper emits it; no other
  minion in the session does.
- Effect on that one fight, 1.1.786, two runs each: win 45.4 / 46.9% without
  the flag, 44.9 / 45.1% with it. Inside Monte Carlo noise — the Converter
  also had Divine Shield and Venomous and was not what the fight turned on.
  The read is right; this capture is not one where it moves the number.

## History rows

`Minion` is stored as JSON and rebuilt with `Minion(**row)`. Rows written
before this have no `resilient` key and take the default `False`. That is
right for everything before 2026-12-01 and wrong, unrecoverably, for the few
Season 15 fights recorded on 2026-12-07 before this change — the line was
dropped by the parser, so the row never knew. A row written by this version
cannot be read by an older tracker; that matters only for a rollback.
