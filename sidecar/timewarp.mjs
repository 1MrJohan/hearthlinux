// Firestone 2.1.4 scans every Hearthstone card on each Traveler trigger.
// Only the cost varies within one worker's immutable database. Keep the
// original draw order and RNG, including the empty-pool behavior.
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { GameTag } = require('@firestone-hs/reference-data');
const { hasMechanic } = require('@firestone-hs/simulate-bgs-battle/dist/utils.js');
const { pickRandom } = require('@firestone-hs/simulate-bgs-battle/dist/services/utils.js');

export function cacheTimewarpPools(cardsData, cards) {
    const pools = new Map();
    cardsData.getRandomMinorTimewarpCard = (cost = 1) => {
        if (!pools.has(cost)) {
            pools.set(cost, cards.getCards().filter(card =>
                !card.premium && hasMechanic(card, GameTag.BACON_TIMEWARPED)
                && (card.techLevel ?? 3) <= 4 && (card.cost ?? 1) === cost
            ));
        }
        return pickRandom(pools.get(cost))?.id;
    };
}
