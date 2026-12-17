// The drafts of the boxes, which the tabs of one browser share (the browser's storage): the test's `Browser` holds them.
export const NEW_CHAT_DRAFT = "home";

/** @param {string} key */
export function readDraft(key) {
  return globalThis.dotDrafts.get(key) ?? null;
}

/** @param {string} key @param {{ text: string, files: unknown[] }} draft */
export function keepDraft(key, draft) {
  globalThis.dotDrafts.set(key, draft);
}
