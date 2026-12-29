# Combat prediction coverage and missing odds

Of 708 recorded fights in games 785–844, the mapper declined 32 Broodmother,
three Invocation and five Embrace Your Rage forecasts. Preserve the original
live odds and record the actual failure reason with each new missing result.

## Inputs

- Onyxia's NUM_1 is the current Whelp size. Game 829 starts at 1 and reaches
  9. SCORE_VALUE_2 starts at zero every fight in that capture. Firestone 2.1.4
  initializes Avenge from its own threshold and scoreValue2. Supply observed
  progress when available. Require a positive Whelp size.
- The four Invocation token implementations check used. The opponent's
  Fire Invocation in game 837 carries BACON_HERO_POWER_ACTIVATED before its
  trigger while EXHAUSTED is false. Preserve explicit activation state.
- In game 839 turn 3, Y'Shaarj's power 1271 is active at combat start. A
  later trigger creates BG36_100 in PLAY for controller 16 with CREATOR 1271.
  Freeze the original boards as usual. Only for an active power, defer delivery
  until its matching summon is visible or the opening window ends. Match both
  controller and creator, exclude hand copies and never add the summon to the
  starting seven. Firestone receives its card ID in info. Block if unavailable.
  A shop forecast must never reuse the revealed result of a previous roll.

## History and verification

Add a nullable reason via the normal combat column migration and carry it
through both end paths. A replay cannot overwrite a saved prediction or its
original failure reason with catch-up status. Older rows can identify relevant
powers from the stored board but cannot establish the original error. Label
those as context. Never backfill simulated odds as live results.

Verify with synthetic log boundaries, real captures, controlled Firestone
fights, a history copy, calibration, the GTK demo and the full test suite.

## Verification on December 28

- A copy of games 785–844 yielded 36 newly simulatable boards at 1,200 trials
  each (mean 919 ms). The 23 decided, non-ghost results had a win Brier of
  0.133. There is no earlier prediction to compare for these fights.
- Replaying the original logs of games 829, 837 and 839 into an isolated
  database gave 9/9, 11/11 and 10/10 predictions at 8,000 trials each.
  The last log recovered one additional roll from the 40 missing fights.
  Games 808 and 819 lack the three other rolls in their stored snapshots
  and their original logs are unavailable.
- At scale 1.4 on a 2560 × 1440 display, the saved Tavern Buffs position
  obscured the default next-opponent forecast. The unplaced guide now
  finds a free vertical slot if one is available. Saved positions are
  preserved. The demo showed both shop estimates and missing-roll messages.
- In a separate 800-combat resim, 758 rows had comparable predictions, 38
  previously blank rows returned odds, and four lacked a recorded Y’Shaarj
  summon. Win Brier went from 0.040 to 0.038 on 663 comparable decided fights.
  These scores describe the existing coverage, not the newly modeled powers.
  The median was 8,000 trials and 1,019 ms. One run returned 3,598 trials.
