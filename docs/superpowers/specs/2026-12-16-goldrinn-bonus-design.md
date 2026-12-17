# Carry the persistent Beast bonus into combat

Patch 37.2.2 raises Goldrinn's Deathrattle to +6/+6. In the December 14
16:27 session, player 1's in-play enchantment BG34_Giant_362pe (entity 7496)
reports TAG_SCRIPT_DATA_NUM_1 and NUM_2 at 8 each, then 14 each. The tracker
already reads the stats of Beasts on the board. Newly summoned Beasts also
need the existing bonus.

Use the existing controller-scoped in-play enchantment projection to pass
these totals as GoldrinnBuffAtk and GoldrinnBuffHealth. Firestone 2.1.4
reads them in add-minion-to-board and increases them on subsequent triggers.
Keep the starting minions' live stats unchanged. Do not infer a total from
death counts, a Tavern enchantment, or a previous opponent snapshot.
Historical boards lacking the counters keep their existing behavior.

Verify the projected payload with a synthetic game, replay the December 14
capture, and test a summon against the actual sidecar.

## Verification

The December 14 replay produced ten boards with nonzero counters, including
two opponents. The friendly turn 9 and 10 snapshots carried +8/+8 and
+32/+28. The Rat Pack integration test changed a guaranteed loss into a
guaranteed win when newly summoned Rats received the recorded bonus.

The Firestone 2.1.4 benchmark replayed 800 historical fights. Of 534
comparable predictions, 480 had a win or loss. Brier improved from 0.058
to 0.053 against stored predictions. Median trials were 8,000 (minimum
6,404), with 745 ms median and 907 ms mean wall time. One fight timed out.
This measures the simulator against historical snapshots. Those snapshots
lack the new Beast counters, so the benchmark cannot measure their effect.
