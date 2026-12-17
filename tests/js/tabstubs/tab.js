// What a tab under test is given by the test that opened it (`globalThis.dotTabs`, tabs.js).
export function tabState() {
  const name = new URL(import.meta.url).searchParams.get("tab");
  const state = globalThis.dotTabs?.get(name);
  if (state === undefined) {
    throw new Error(`the tab ${name} was not opened by the test`);
  }
  return state;
}
