// Providers: the model providers Dot signs in with (item 373): the providers down the left side, each with its mark,
// its name and the state of its key; the one chosen on the right, with the key it takes and the models it brings. The
// typed judge asks with the Google key and has no row or switch here (item 3191; its switch is on the phone). The page
// never receives a key back from the daemon: only where the one in use comes from and its last four characters.

import { experimentalBadge } from "../experimental.js";
import { api } from "../api.js";
import { el, modelName } from "../dom.js";
import { icon } from "../icons.js";
import { PHONE } from "../layout.js";
import { errorPanel, loadingPanel } from "../panels.js";
import { providerLabel, providerMark, providerOf } from "../providers.js";
import { forgetModels, getSnapshot, loadModels, onChange, refresh } from "../state.js";
import { attempt, confirmDialog, detailsFold, formDialog, toast } from "../ui.js";
import { openProviderForm, PROTOCOLS } from "./customProvider.js";
import { t } from "../i18n.js";
import { onModelsChanged, pullBlock } from "../ollamapull.js";

// What the key of each provider is for and where it is made. `needed`: the models of the provider work only with a key
// (Ollama's run through the app on this Mac and need none).
const PROVIDERS = {
  openai: {
    use: t("views.keys.theGptModels"),
    page: "https://platform.openai.com/api-keys",
    site: "platform.openai.com",
    needed: true,
  },
  anthropic: {
    use: t("views.keys.theClaudeModels"),
    page: "https://platform.claude.com/settings/keys",
    site: "platform.claude.com",
    needed: true,
  },
  opencode_go: {
    use: t("views.keys.theOpenModelsOfAn"),
    page: "https://opencode.ai/auth",
    site: "opencode.ai",
    needed: true,
  },
  openrouter: {
    use: t("views.keys.theModelsOfManyLabs"),
    page: "https://openrouter.ai/settings/keys",
    site: "openrouter.ai",
    needed: true,
  },
  google: {
    use: t("views.keys.theGeminiModelsOfA"),
    page: "https://aistudio.google.com/api-keys",
    site: "aistudio.google.com",
    needed: true,
  },
  ollama: {
    use: t("views.keys.optionalTheOnlineWebSearch"),
    page: "https://ollama.com/settings/keys",
    site: "ollama.com",
    needed: false,
  },
};
const SOURCES = {
  environment: t("views.keys.setWhenDotWasStarted"),
  env_file: t("views.keys.savedInDot"),
  keychain: t("views.keys.fromTheKeychain"),
};
const ROLES = [
  { id: "main", label: t("views.keys.mainModel") },
];
// Why a service lists no models, in words (item 625); the service's own message stands under Details.
const MODELS_PROBLEM = {
  no_key: t("views.keys.noKeyYetSoIts"),
  key_refused: t("views.keys.theServiceRefusedTheKey"),
  access_refused: t("views.keys.theServiceDoesNotLet"),
  not_installed: t("views.keys.itIsNotInstalledOn"),
};
// The models a provider's page lists before Show all.
const MODELS_SHOWN = 8;
// A key as the daemon takes one: printable characters without spaces.
const KEY_PATTERN = /^[!-~]+$/;
const KEY_CHARS = 1000;
// The models of every provider as the daemon last listed them (item 373), read with the keys and again after a key is
// saved or removed: a provider without a key answers with its error instead. `modelsProblem` is why the list could not
// be read, null once it was.
let models = [];
let modelsProblem = null;
// The custom providers the daemon serves (item 1949), `{ name, config, key_set }` each, read with the keys.
let custom = [];

/** Reads the models of every provider again; a list that cannot be read is said on each provider's page. */
async function readModels() {
  try {
    models = await loadModels();
    modelsProblem = null;
  } catch (error) {
    modelsProblem = error.message;
  }
}

function aboutProvider(provider) {
  const about = PROVIDERS[provider];
  if (about !== undefined) {
    return { ...about, label: providerLabel(provider), custom: null };
  }
  const own = custom.find((entry) => entry.name === provider);
  if (own === undefined) {
    throw new Error(`unknown provider: ${provider}`);
  }
  // A custom provider (item 1949): its protocol and its host are what it is; where its key is made, its own docs say.
  const host = new URL(own.config.base_url).host;
  return { use: `${PROTOCOLS[own.config.protocol]} at ${host}.`, page: null, site: host, needed: own.config.api_key_env !== "", label: provider, custom: own };
}

/** The mark of a provider on its tile: its own logo drawn inline (item 959), the generic one for a service that has
 * none. */
function providerTile(provider, size) {
  return el("span", { class: size === "large" ? "provider-tile provider-tile-lg" : "provider-tile", "aria-hidden": "true" }, providerMark(provider));
}

/** What a provider's models are, as the line under its name says it when its key is set: the words without their full stop. */
function shortUse(use) {
  const words = use.replace(/\.$/, "");
  return words.charAt(0).toLowerCase() + words.slice(1);
}

/** The roles of the configured models that run on `provider`, read from the daemon status (none before it arrives). */
function rolesOn(provider) {
  const status = getSnapshot().status;
  if (status === null) {
    return [];
  }
  return ROLES.filter((role) => providerOf(status.models[role.id] ?? "") === provider);
}

/**
 * The field a key is pasted into, for the dialog that holds it (item 615), hidden like a password until it is shown.
 * Returns the element, `submit(save)`, which hands the trimmed key to `save(value)` and resolves to `false` when there is
 * none (the field takes the focus), and throws when the key has a space or a line break inside or `save` fails, and
 * `clear()`, which empties the field, so that a key does not stay in the page.
 */
function buildKeyFields(label) {
  const input = el("input", {
    class: "input mono",
    type: "password",
    maxlength: String(KEY_CHARS),
    autocomplete: "off",
    autocapitalize: "off",
    spellcheck: "false",
    placeholder: t("views.keys.pasteTheKey"),
    "aria-label": t("views.keys.keyOfLabel", { label }),
  });
  const reveal = el("button", { class: "btn ghost sm icon-only key-reveal", type: "button" });
  const element = el("div", { class: "key-entry" }, el("div", { class: "key-field" }, input, reveal));

  function paintReveal(shown) {
    const text = shown ? t("views.keys.hideTheKey") : t("views.keys.showTheKey");
    input.type = shown ? "text" : "password";
    reveal.setAttribute("aria-pressed", String(shown));
    reveal.setAttribute("aria-label", text);
    reveal.title = text;
    reveal.replaceChildren(icon(shown ? "eyeOff" : "eye"));
  }

  reveal.addEventListener("click", () => paintReveal(input.type === "password"));
  paintReveal(false);
  return {
    element,
    async submit(save) {
      const value = input.value.trim();
      if (value === "") {
        input.focus();
        return false;
      }
      if (!KEY_PATTERN.test(value)) {
        throw new Error("A key has no spaces or line breaks in it. Copy it again from the page of the service.");
      }
      await save(value);
      return true;
    },
    clear() {
      input.value = "";
      paintReveal(false);
    },
  };
}

/** The models a provider answered with and how many there are; the error it answered with when it has none. */
function modelsOf(provider) {
  return models.find((each) => each.provider === provider) ?? null;
}

// The word under a provider's name in the list: where its key stands, in the few words a row has room for. The last
// characters of a key are set in the mono face, and words in the face of the page (item 576).
function keyLine(view) {
  // A custom provider of a server on this Mac takes no key at all (item 1949).
  if (view.name === "") {
    return t("views.keys.noKeyNeeded");
  }
  // A key in use may be the daemon's own (its environment or the Keychain): `source` says so while `saved` is false.
  if (view.source === null) {
    return aboutProvider(view.provider).needed ? t("views.keys.noKeyYet") : t("views.keys.optionalNoKey");
  }
  return view.tail === "" ? (SOURCES[view.source] ?? view.source) : el("span", { class: "mono" }, `••••${view.tail}`);
}

/**
 * One provider: the row that stands for it in the list and the panel that opens beside it. `paint()` shows the state
 * again, without touching a form that is open or a check that is shown.
 */
/** What a custom provider is (item 1949): its address, its protocol and the models it names, and the buttons that
 * change and remove it. */
function customSection(own, host) {
  const facts = el(
    "dl",
    { class: "custom-facts" },
    el("dt", null, t("views.customProvider.baseUrl")),
    el("dd", { class: "mono" }, own.config.base_url),
    el("dt", null, t("views.customProvider.protocol")),
    el("dd", null, PROTOCOLS[own.config.protocol]),
    el("dt", null, t("views.customProvider.models")),
    el("dd", null, t(own.config.list_models ? "views.keys.modelsNamedAndListed" : "views.keys.modelsNamed", { count: own.config.models.length })),
  );
  const change = el("button", { class: "btn", type: "button", "aria-haspopup": "dialog" }, icon("pencil"), t("views.keys.changeProvider"));
  change.addEventListener("click", () => openProviderForm({ existing: own, returnFocus: change, done: () => host.reload(own.name) }));
  const remove = el("button", { class: "btn ghost", type: "button", onclick: () => attempt(() => host.remove(own)) }, icon("trash"), t("views.keys.removeProvider"));
  return el(
    "section",
    { class: "provider-section" },
    el("div", { class: "provider-section-head" }, el("h3", { class: "provider-section-title" }, t("views.keys.providerSection"))),
    el("p", { class: "provider-use" }, t("views.keys.customUse")),
    facts,
    el("div", { class: "provider-actions" }, change, remove),
  );
}

function buildProvider(initial, isDisposed, host) {
  let view = initial;
  const about = aboutProvider(view.provider);

  // ---- the row down the left side
  const dot = el("span", { class: "provider-dot" });
  const line = el("span", { class: "provider-line" });
  // A button among buttons, the open one marked as current (item 559): the list is no listbox, which the arrow keys
  // would be expected to move through.
  const element = el(
    "button",
    {
      class: "provider-item",
      type: "button",
      onclick: () => host.choose(view.provider),
    },
    providerTile(view.provider),
    el("span", { class: "provider-text" }, el("span", { class: "provider-name" }, about.label, about.custom === null ? null : [" ", experimentalBadge()]), line),
    dot,
  );

  // ---- the panel beside it
  const stateLine = el("p", { class: "provider-state" });
  const back = el(
    "button",
    { class: "provider-back", type: "button", "aria-label": t("views.keys.backToTheAiServices"), onclick: () => host.back() },
    icon("chevronLeft"),
  );
  const check = el(
    "button",
    {
      class: "btn ghost sm icon-only provider-check",
      type: "button",
      "aria-label": t("views.keys.checkTheLabelKey", { label: about.label }),
      title: t("views.keys.askLabelWhetherTheKey", { label: about.label }),
      onclick: () => attempt(runCheck),
    },
    icon("refresh"),
  );
  const head = el(
    "header",
    { class: "provider-head" },
    back,
    providerTile(view.provider, "large"),
    el("div", { class: "provider-ident" }, el("h2", { class: "provider-title" }, about.label, about.custom === null ? null : [" ", experimentalBadge()]), stateLine),
    check,
  );

  // The key in use: its name in the environment, its last characters and where it comes from.
  const facts = el("div", { class: "provider-facts" });
  const shadow = el("div", { class: "note warn", hidden: true }, icon("alert"), el("span"));
  const outcome = el("div", { class: "note", hidden: true, role: "status" });

  // Add key and Replace key open the form that takes the key in a dialog (item 615).
  const edit = el("button", { class: "btn primary", type: "button", "aria-haspopup": "dialog" }, icon("plus"));
  const remove = el(
    "button",
    {
      class: "btn ghost",
      type: "button",
      "aria-label": t("views.keys.removeTheLabelKeySaved", { label: about.label }),
      onclick: () => attempt(removeKey),
    },
    icon("trash"),
    t("views.keys.remove"),
  );
  remove.classList.add("provider-remove");
  const actions = el("div", { class: "provider-actions" }, edit, remove);

  const auth = el(
    "section",
    { class: "provider-section" },
    el(
      "div",
      { class: "provider-section-head" },
      el("h3", { class: "provider-section-title" }, t("views.keys.key")),
      about.page === null
        ? null
        : el("a", { class: "provider-docs", href: about.page, target: "_blank", rel: "noopener noreferrer" }, t("views.keys.getAKeyAtSite", { site: about.site }), icon("external")),
    ),
    // What a provider whose key is needed brings is the line under its name; an optional one has more to say.
    about.needed ? null : el("p", { class: "provider-use" }, about.use),
    facts,
    actions,
    shadow,
    outcome,
  );

  // The models this provider brings, named as the pickers name them, with what each one takes.
  const modelCount = el("span", { class: "provider-count" });
  const modelBox = el("div", { class: "provider-models" });
  const filter = el("input", {
    class: "input sm provider-filter",
    type: "search",
    placeholder: t("views.keys.filterModels"),
    "aria-label": t("views.keys.filterTheModelsOfLabel", { label: about.label }),
    autocomplete: "off",
    spellcheck: "false",
    hidden: true,
  });
  const showAll = el("button", { class: "provider-show-all", type: "button", hidden: true });
  let expanded = false;
  const modelsSection = el(
    "section",
    { class: "provider-section" },
    el("div", { class: "provider-section-head" }, el("h3", { class: "provider-section-title" }, t("views.keys.models"), modelCount), filter),
    modelBox,
  );

  /** The rows the filter lets through, the first few of them unless Show all was pressed or something is typed. */
  function filterModels() {
    const needle = filter.value.trim().toLowerCase();
    const rows = [...modelBox.querySelectorAll(".provider-model")];
    let shown = 0;
    for (const row of rows) {
      const matched = needle === "" || row.dataset.model.toLowerCase().includes(needle);
      row.hidden = !(matched && (needle !== "" || expanded || shown < MODELS_SHOWN));
      shown += row.hidden ? 0 : 1;
    }
    showAll.hidden = needle !== "" || expanded || rows.length <= MODELS_SHOWN;
    showAll.textContent = t("views.keys.showAllLength", { length: rows.length });
    filter.hidden = rows.length === 0;
  }
  showAll.addEventListener("click", () => {
    expanded = true;
    filterModels();
  });
  filter.addEventListener("input", filterModels);


  auth.hidden = view.name === "";
  const ownSection = about.custom === null ? null : customSection(about.custom, host);
  const panel = el("div", { class: "provider-panel" }, head, ownSection, auth, modelsSection);
  // A model pulled into the Ollama on this Mac (item 2203) is listed at once.
  onModelsChanged(panel, () => void readModels().then(paint));

  function show(ok, detail) {
    outcome.className = ok ? "note ok" : "note bad";
    outcome.replaceChildren(
      icon(ok ? "check" : "alert"),
      el("span", null, el("strong", null, ok ? t("views.keys.theKeyWorks") : t("views.keys.theCheckFailed")), ` — ${detail}`),
    );
    outcome.hidden = false;
  }

  let modelsShown = "";

  function paintModels() {
    const entry = modelsOf(view.provider);
    // Drawn again only when something it shows changed: the models, why they could not be read, and the models of the
    // roles their chips name. A stream event that changes none of them leaves the rows as they are.
    const roles = ROLES.map((role) => getSnapshot().status?.models[role.id] ?? null);
    const shown = JSON.stringify([entry, modelsProblem, roles]);
    if (shown === modelsShown) {
      return;
    }
    modelsShown = shown;
    if (entry === null) {
      modelCount.textContent = "";
      modelBox.replaceChildren(
        modelsProblem === null
          ? el("div", { class: "small muted" }, t("views.keys.readingTheModels"))
          : el("div", { class: "note bad" }, icon("alert"), el("span", null, t("views.keys.theModelsCouldNotBe", { modelsProblem }))),
      );
      filterModels();
      return;
    }
    modelCount.textContent = String(entry.models.length);
    // The Ollama on this Mac (item 2203): the models the configuration names that it lacks, and a Pull.
    const pull = entry.pull === true ? pullBlock({ missing: entry.missing ?? [] }) : null;
    if (entry.models.length === 0) {
      const empty = entry.pull === true ? t("ollamapull.noChatModel") : t("views.keys.thisServiceNamedNoModels");
      modelBox.replaceChildren(
        el(
          "div",
          { class: "note" },
          icon("info"),
          el("span", null, MODELS_PROBLEM[entry.problem] ?? entry.error ?? empty, MODELS_PROBLEM[entry.problem] === undefined ? null : detailsFold(entry.error ?? "")),
        ),
        pull,
      );
      filterModels();
      return;
    }
    const main = getSnapshot().status?.models.main ?? "";
    const roleOf = (ref) => ROLES.find((role) => getSnapshot().status?.models[role.id] === ref);
    modelBox.replaceChildren(
      // A list that failed in part says so over the models it has (items 3759 and 3761).
      ...(entry.error === null ? [] : [el("div", { class: "note" }, icon("info"), el("span", null, entry.error))]),
      ...entry.models.map((model) => {
        const chips = [
          roleOf(model.ref) === undefined ? null : el("span", { class: "chip b-accent" }, roleOf(model.ref).label),
          model.vision ? el("span", { class: "chip" }, t("views.keys.vision")) : null,
          model.tools ? null : el("span", { class: "chip" }, t("views.keys.noActions")),
          model.free ? el("span", { class: "chip" }, t("views.keys.free")) : null,
          model.ref === main ? el("span", { class: "chip" }, t("views.keys.chosen")) : null,
        ].filter((chip) => chip !== null);
        return el(
          "div",
          { class: "provider-model", dataset: { model: model.ref } },
          el("span", { class: "provider-model-name mono" }, modelName(model.ref)),
          el("span", { class: "provider-model-chips" }, chips),
        );
      }),
      showAll,
      pull,
    );
    filterModels();
  }

  function paint() {
    const set = view.source !== null;
    const using = about.needed ? rolesOn(view.provider) : [];
    element.dataset.state = set ? "set" : "unset";
    // Drawn again only when its words change: a repaint that says the same keeps the nodes a reader may hold.
    const said = keyLine(view);
    if (line.textContent !== (typeof said === "string" ? said : said.textContent)) {
      line.replaceChildren(said);
    }
    stateLine.dataset.tone = set ? "ok" : "off";
    stateLine.replaceChildren(
      ...(set ? [icon("check"), about.needed ? t("views.keys.connectedUse", { use: shortUse(about.use) }) : t("views.keys.connectedOptional")] : [about.needed ? t("views.keys.noKeyYet") : t("views.keys.optional")]),
    );
    dot.dataset.tone = set ? "ok" : using.length > 0 ? "bad" : "off";
    facts.replaceChildren(
      el("code", { class: "mono provider-var" }, view.name),
      ...(set
        ? [
            el("span", { class: "key-secret mono", title: t("views.keys.theLastCharactersOfThe") }, `••••${view.tail}`),
            el("span", { class: "provider-source" }, SOURCES[view.source]),
          ]
        : [el("span", { class: "provider-source" }, t("views.keys.notSet"))]),
      ...using.map((role) =>
        el("span", { class: "chip", title: t("views.keys.yourLabelRunsOnLabel2", { label: role.label, label2: about.label }) }, role.label),
      ),
    );
    shadow.hidden = view.source !== "environment";
    shadow.lastChild.textContent = view.saved
      ? t("views.keys.dotWasStartedWithName", { name: view.name })
      : t("views.keys.dotWasStartedWithName2", { name: view.name });
    check.hidden = !set;
    edit.className = set ? "btn" : "btn primary";
    edit.replaceChildren(icon(set ? "pencil" : "plus"), set ? t("views.keys.replaceKey") : t("views.keys.addKey"));
    remove.hidden = !view.saved;
    paintModels();
  }

  async function runCheck() {
    check.disabled = true;
    outcome.className = "note";
    outcome.replaceChildren(el("span", { class: "spinner" }), el("span", null, t("views.keys.askingLabel", { label: about.label })));
    outcome.hidden = false;
    let result;
    try {
      result = await api.post(`/keys/${view.name}/check`, null);
    } catch (error) {
      if (!isDisposed()) {
        show(false, error.message);
      }
      return;
    } finally {
      check.disabled = false;
    }
    if (!isDisposed()) {
      show(result.ok, result.detail);
    }
  }

  async function saveKey(value) {
    const saved = await api.post(`/keys/${view.name}`, { value });
    forgetModels();
    if (isDisposed()) {
      return;
    }
    view = saved;
    paint();
    toast("ok", t("views.keys.labelKeySaved", { label: about.label }));
    void readModels().then(paint);
  }

  async function removeKey() {
    const confirmed = await confirmDialog({
      title: t("views.keys.removeTheLabelKey", { label: about.label }),
      message: t("views.keys.dotDeletesTheSavedKey", { site: about.site }),
      confirmLabel: t("views.keys.remove"),
      danger: true,
      focusCancel: true,
    });
    if (!confirmed) {
      return;
    }
    const removed = await api.del(`/keys/${view.name}`);
    forgetModels();
    if (isDisposed()) {
      return;
    }
    view = removed;
    outcome.hidden = true;
    paint();
    toast("ok", t("views.keys.labelKeyRemoved", { label: about.label }));
    void readModels().then(paint);
  }

  /** The form that takes the key, in a dialog (item 615). The key is saved and the dialog closed at once; Check, which
   * asks the provider whether it takes the key, runs on the page after. The field is emptied as the dialog closes. */
  function openKeyForm() {
    outcome.hidden = true;
    const set = view.source !== null;
    const form = buildKeyFields(about.label);
    const opened = formDialog({
      title: t("views.keys.valueTheLabelKey", { value: set ? t("views.keys.replace") : t("views.keys.add"), label: about.label }),
      description: t("views.keys.dotKeepsItOnThis"),
      body: form.element,
      submitLabel: t("views.keys.save"),
      size: "narrow",
      submitOnEnter: true,
      returnFocus: edit,
      onSubmit: async () => {
        if ((await form.submit(saveKey)) === false) {
          return false;
        }
        void attempt(runCheck);
        return true;
      },
    });
    void opened.closed.then(form.clear);
  }

  edit.addEventListener("click", openKeyForm);
  paint();
  return { id: view.provider, element, panel, paint };
}

/** The key of each provider, the form that saves one, and where the keys are kept. */
export function mount(root, ctx) {
  let disposed = false;
  let entries = [];
  let chosen = null;
  const holder = el("div", null, loadingPanel());
  const kept = el("span");
  const list = el("div", { class: "providers-list", role: "group", "aria-label": t("views.keys.aiServices") });
  const detail = el("div", { class: "providers-detail" });
  const layout = el("div", { class: "providers-layout" }, list, detail);
  layout.dataset.open = "false";

  function choose(id) {
    chosen = id;
    layout.dataset.open = "true";
    for (const entry of entries) {
      if (entry.id === id) {
        entry.element.setAttribute("aria-current", "true");
      } else {
        entry.element.removeAttribute("aria-current");
      }
    }
    const entry = entries.find((each) => each.id === id);
    if (entry !== undefined) {
      detail.replaceChildren(entry.panel);
      entry.paint();
    }
  }

  // Back on a phone gives the focus to the provider that was open (item 559), where the reader left the list.
  function back() {
    const was = entries.find((entry) => entry.id === chosen) ?? entries[0];
    chosen = null;
    layout.dataset.open = "false";
    for (const entry of entries) {
      entry.element.removeAttribute("aria-current");
    }
    was?.element.focus();
  }

  async function load() {
    let found;
    let own;
    try {
      [found, own] = await Promise.all([api.get("/keys"), api.get("/providers/custom")]);
    } catch (error) {
      if (!disposed) {
        holder.replaceChildren(errorPanel(error, () => attempt(retry)));
      }
      return;
    }
    if (disposed) {
      return;
    }
    custom = own.providers;
    // A custom provider that takes no key has no row among the keys: it gets one of its own, with no key to show.
    const keyless = custom
      .filter((entry) => entry.config.api_key_env === "")
      .map((entry) => ({ provider: entry.name, name: "", source: null, saved: false, tail: "" }));
    entries = [...found.keys, ...keyless].map((view) => buildProvider(view, () => disposed, { choose, back, reload, remove: removeProvider }));
    list.replaceChildren(...entries.map((entry) => entry.element), addProvider);
    kept.replaceChildren(t("views.keys.keysSavedHereAreKept"), el("code", { class: "mono" }, found.env_file), t("views.keys.whichOnlyYouCanRead"));
    holder.replaceChildren(layout);
    if (!PHONE.matches && entries.length > 0) {
      choose(entries[0].id);
    }
    // The models of every provider are read after the page stands: one provider that answers slowly does not hold the
    // list and the keys back.
    void readModels().then(() => {
      for (const entry of entries) {
        entry.paint();
      }
    });
  }

  async function retry() {
    holder.replaceChildren(loadingPanel());
    await load();
  }

  /** Read the keys and the providers again, and open `name` (item 1949). */
  async function reload(name) {
    forgetModels();
    await load();
    if (name !== null && entries.some((entry) => entry.id === name)) {
      choose(name);
    }
  }

  async function removeProvider(own) {
    const confirmed = await confirmDialog({
      title: t("views.keys.removeCustomTitle", { name: own.name }),
      message: t("views.keys.removeCustomMessage"),
      confirmLabel: t("views.keys.removeConfirm"),
      danger: true,
      focusCancel: true,
    });
    if (!confirmed) {
      return;
    }
    await api.del(`/providers/custom/${encodeURIComponent(own.name)}`);
    toast("ok", t("views.keys.customRemoved", { name: own.name }));
    chosen = null;
    await reload(null);
  }

  // Add a service (item 1949): one that speaks the OpenAI or Anthropic API, at the foot of the list, said in plain words.
  const addProvider = el("button", { class: "provider-item provider-add", type: "button", "aria-haspopup": "dialog" }, el("span", { class: "provider-tile", "aria-hidden": "true" }, icon("plus")), el("span", { class: "provider-text" }, el("span", { class: "provider-name" }, t("views.keys.addProvider"), " ", experimentalBadge()), el("span", { class: "provider-line" }, t("views.keys.addProviderLine"))));
  addProvider.addEventListener("click", () => openProviderForm({ existing: null, returnFocus: addProvider, done: (saved) => reload(saved.name) }));

  ctx.head.setLead(t("views.keys.whereYouAddTheKeys"));
  root.append(
    holder,
    el(
      "div",
      { class: "stack tight" },
      el("div", { class: "note" }, icon("lock"), kept),
      el(
        "div",
        { class: "note" },
        icon("info"),
        el(
          "span",
          null,
          t("views.keys.aNewKeyIsUsed"),
          el("details", { class: "error-details" }, el("summary", null, t("views.keys.details")), el("p", { class: "small muted" }, t("views.keys.inTerminal"), el("code", { class: "mono" }, "dotx service restart"), ".")),
        ),
      ),
    ),
  );
  const stop = onChange(() => {
    for (const entry of entries) {
      entry.paint();
    }
  });
  attempt(refresh);
  attempt(load);
  return () => {
    disposed = true;
    stop();
  };
}
