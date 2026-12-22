// What this Mac's page tells the daemon while it shows a value of Dot's vault (item 3772): for as long as it does, a
// run's screenshots, looks and the live screen leave Dot's windows out (vault/shown.py). A value is drawn only once the
// daemon noted it, and is hidden again when a note fails. Tried without a browser (tests/js/vaultshown.test.js).

import { UNREACHABLE } from "./errors.js";

/** How long the daemon holds the answer of a renewal: the most it takes (`NOTE_HELD_MOST_S` of vault/shown.py). */
export const NOTE_HELD_S = 3;
/**
 * A renewal not answered in this long is a failed one. A note covers thirty seconds (`COVERED_FOR_S`) from when the daemon
 * had it, and the next one goes `NOTE_HELD_S` later: what is shown is hidden before the mark can lapse. It is over the
 * twenty seconds the eye shows a secret for, so that the two do not race.
 */
export const NOTE_LATE_MS = 24_000;

/** `asked`, or a failure once it takes longer than a note may. */
function inTime(asked) {
  return new Promise((resolve, reject) => {
    const late = setTimeout(() => reject(new Error(UNREACHABLE)), NOTE_LATE_MS);
    asked.then(resolve, reject).finally(() => clearTimeout(late));
  });
}

/**
 * The notes of one dialog. `ask(heldS)` sends one note, which the daemon answers after `heldS` seconds; the next one goes
 * as it answers, so that no timer of the page paces them. `lost(error)` runs when a renewal fails, with nothing held any
 * more. A `holder` is whatever shows a value (a box).
 * @param {(heldS: number) => Promise<unknown>} ask
 * @param {(error: Error) => void} lost
 */
export function shownNotes(ask, lost) {
  const holders = new Set();
  /** @type {Promise<void> | null} the first note of the round under way; null while nothing is held */
  let first = null;
  let round = 0;

  function end() {
    holders.clear();
    first = null;
    round += 1;
  }

  async function renew(mine) {
    try {
      while (round === mine) {
        await inTime(ask(NOTE_HELD_S));
      }
    } catch (error) {
      if (round === mine) {
        end();
        lost(error);
      }
    }
  }

  function start() {
    round += 1;
    const mine = round;
    first = inTime(ask(0)).then(
      () => void renew(mine),
      (error) => {
        if (round === mine) {
          end();
        }
        throw error;
      },
    );
  }

  /** The last one, as the last value leaves the screen: the daemon covers its whole time from here. */
  function last() {
    end();
    ask(0).catch((error) => console.warn("the note that a value was hidden failed; the mark lapses by itself", error));
  }

  return {
    holds: (holder) => holders.has(holder),
    /** Settles once the daemon noted it, with whether `holder` still wants to show; throws when it could not be told. */
    async hold(holder) {
      holders.add(holder);
      if (first === null) {
        start();
      }
      const mine = first;
      await mine;
      return first === mine && holders.has(holder);
    },
    drop(holder) {
      if (holders.delete(holder) && holders.size === 0) {
        last();
      }
    },
    close() {
      if (holders.size > 0) {
        last();
      }
    },
  };
}

/** For a page on a phone, which is not the Mac's screen: nothing is told. */
export function noNotes() {
  const holders = new Set();
  return {
    holds: (holder) => holders.has(holder),
    async hold(holder) {
      holders.add(holder);
      return true;
    },
    drop: (holder) => void holders.delete(holder),
    close: () => holders.clear(),
  };
}
