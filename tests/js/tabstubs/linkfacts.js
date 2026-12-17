import { tabState } from "./tab.js";

export function phoneScreen() {
  return true;
}

export function noteWaiting(count) {
  tabState().waiting = count;
}
