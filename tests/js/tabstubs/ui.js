import { tabState } from "./tab.js";

/** @param {string} kind @param {string} words */
export function toast(kind, words) {
  tabState().toasts.push({ kind, words });
}
