// Developer mode (item 3020): one setting of the daemon (`[assistant] developer_mode`, GET and PUT /api/assistant), off
// by default, which the web and Dot Next both read. Off, the page leaves out the technical controls: Settings' Problems,
// Diagnostics and Speed and the System page's health and version details, the run panel's Lineage, Automations,
// Facts and cost and Mac at a glance, and the chat's Mode, Goal mode, Plan first, Reasoning and Fast mode. On, every one
// shows as before the switch. assistant.js tells this module what the daemon said; this browser keeps a copy for a page
// that opens on its copies while the daemon cannot be reached (item 1520).

import { readPref, writePref } from "./prefs.js";

const KEY = "dot.developerMode";

const listeners = new Set();

/** Whether developer mode is on, as the daemon last said it to this browser. */
export function developerMode() {
  return readPref(KEY) === "on";
}

/** Keep what the daemon said of developer mode, and tell the listeners when it changed. */
export function keepDeveloperMode(on) {
  const changed = on !== developerMode();
  writePref(KEY, on ? "on" : "off");
  if (changed) {
    for (const listener of listeners) {
      listener(on);
    }
  }
}

/** Call `listener(on)` each time developer mode changes; returns what stops it. */
export function onDeveloperMode(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
