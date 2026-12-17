# Avoid repeated full card scans during Timewarped Traveler trials

In the December 16 benchmark, turn six was the only timeout. Replaying
all eligible turn-six boards isolated combat 9542. The watchdog returned
804 trials in 5.4 seconds on a repeat. Interrupting a standalone run
showed Firestone 2.1.4 filtering the entire card database on Traveler's
Avenge trigger. Even a healthy worker can miss its first progress update.

Cache the eligible list by cost for the lifetime of each worker's immutable
card database. Preserve the pinned package's order, defaults, mechanic
lookup and random picker. Do not cache the draw. Compare seeded draws
with the original method and retest the recorded fight and corpus.
Keep the existing watchdog and deadlines. The upstream duration warning
flag also disables the duration limit, so let Firestone enforce its budget
with worker output still captured.

## Verification

Combat 9542 was the only one of 71 eligible turn-six fights to hit the
watchdog on a repeat of the old code. The original failure printed only
the turn, so this identification is inferred. Three runs with the cache
completed 8,000 trials each in 1.17–1.55 seconds. A standalone 250-trial
comparison with seed 9542 matched the original result object exactly
(229 wins, 7 losses, 14 ties), taking 0.53 seconds versus 9.37 seconds.

The 800-combat benchmark had no timeouts. Mean wall time was 900 ms,
median 753 ms and maximum 4,848 ms. Trial counts ranged from 5,917 to
8,000 with a median of 8,000. Brier stayed at 0.053 over 480 decided
comparisons, against 0.058 for the historically recorded predictions.
