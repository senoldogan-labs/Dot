// The code of a page loaded on demand (item 3025), kept apart from the entry so that its waits are tested on their own.

/**
 * @typedef {{
 *   online: () => boolean,
 *   place: () => string,
 *   whenOnline: (then: () => void) => void,
 *   reload: () => void,
 * }} Link what loading asks of the browser: whether the phone has a link, where the page stands, a call when the link
 *   comes back (once), and loading Dot again
 */

/** @type {Link} */
const BROWSER = {
  online: () => navigator.onLine,
  place: () => location.hash,
  whenOnline: (then) => window.addEventListener("online", then, { once: true }),
  reload: () => location.reload(),
};

/**
 * The code of a page loaded on demand (`load`). A phone with no link at all cannot fetch it, and the browser keeps that
 * failure for every later import of the same module of this document: the page waits for the link and then loads Dot
 * again, as its reads wait for it (item 1521), instead of covering the screen with an error the link coming back would not
 * take away (a page left in the meantime is not loaded again). A failure with a link is the page's own and is thrown.
 * @template T
 * @param {() => Promise<T>} load
 * @param {Link} [link]
 * @returns {Promise<T>}
 */
export async function loadView(load, link = BROWSER) {
  try {
    return await load();
  } catch (error) {
    if (link.online()) {
      throw error;
    }
    const waiting = link.place();
    link.whenOnline(() => {
      if (link.place() === waiting) {
        link.reload();
      }
    });
    return new Promise(() => undefined);
  }
}
