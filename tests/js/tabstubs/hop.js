import { tabState } from "./tab.js";

/** @param {string} route */
export function goTo(route) {
  tabState().went.push(route);
}
