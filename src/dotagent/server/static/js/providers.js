// The model providers and the typed judge's service: the daemon and the configuration call them by their ids, the
// page by the names people know.

import { el } from "./dom.js";
import { drawInked } from "./inked.js";
import { t } from "./i18n.js";

const LABELS = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  opencode_go: t("providers.opencodeGo"),
  openrouter: "OpenRouter",
  google: "Google",
  antigravity: t("providers.googleAntigravity"),
  opencode: "OpenCode",
  claude_code: "Claude Code",
  ollama: "Ollama",
};

// The providers with a mark of their own under static/icons/providers (item 108), OpenCode's free models wearing OpenCode
// Go's and the owner's Claude plan Anthropic's (item 1013); the rest wear the generic one.
const MARKED = new Set(["anthropic", "openai", "ollama", "opencode_go", "openrouter", "google", "antigravity", "opencode", "claude_code"]);

// The file each marked provider wears, OpenCode's free models OpenCode Go's, Claude Code Anthropic's, Antigravity's
// Gemini models the Gemini mark.
const FILES = { opencode: "opencode_go", claude_code: "anthropic", antigravity: "google" };

/**
 * The mark of a provider: the provider's SVG (`static/icons/providers/`) drawn inline in the colour of the text around
 * it (item 959, `inked.js`); `data-provider` names the mark. An unknown provider wears the generic mark.
 * @param {string} provider
 */
export function providerMark(provider) {
  const named = MARKED.has(provider) ? provider : "generic";
  const mark = el("span", { class: "provider-mark", "data-provider": named, "aria-hidden": "true" });
  return drawInked(mark, `/icons/providers/${FILES[named] ?? named}.svg`);
}

// The name of a custom provider the owner added (item 1949, `CUSTOM_PROVIDER_NAME` in llm/types.py).
const CUSTOM_NAME = /^[a-z][a-z0-9_-]{0,31}$/;

/** The name of a provider as people know it, for headings and menus: a custom provider is called by the name the
 * owner gave it. */
export function providerLabel(provider) {
  const label = LABELS[provider];
  if (label !== undefined) {
    return label;
  }
  if (CUSTOM_NAME.test(provider)) {
    return provider;
  }
  throw new Error(`unknown provider: ${provider}`);
}

/** The provider of a model reference such as "openai:gpt-5.5" ("" when the reference names none). */
export function providerOf(ref) {
  const at = ref.indexOf(":");
  return at === -1 ? "" : ref.slice(0, at);
}
