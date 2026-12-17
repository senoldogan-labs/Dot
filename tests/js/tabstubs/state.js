import { tabState } from "./tab.js";

export function onLive(listener) {
  tabState().lives.add(listener);
  return () => tabState().lives.delete(listener);
}
