// The home page: one composer and a short list of drafts while a new chat is empty, the card that leads to a model
// while the default one cannot answer, and the way back into the
// bot's conversation once it has one. With Settings › General › Chat › Show the day in a new chat (item 640), one line of
// now over the composer and the Today strip under it. The recent runs live in the sidebar; a run that waits for an
// answer is listed under Waits for you, and its card stays in its own chat (item 434).

import { actorFace, DOT_ID } from "../actors.js";
import { AGENTS_CHANGED_EVENT, api, sharedGet } from "../api.js";
import { onAssistant } from "../assistant.js";
import { messageText, readyToSend } from "../attachments.js";
import { chatStarterList } from "../chatstarters.js";
import { AUTO_MODE, MESSAGE_MODES, optionRow, runChoices } from "../choices.js";
import { composerFrame, composerPill, modeCommands, NEW_CHAT_DRAFT } from "../composer.js";
import { el, modelName } from "../dom.js";
import { serviceWords } from "../errors.js";
import { dotName } from "../face.js";
import { forgetLevel, KEPT_SPEED, ONE_MESSAGE, savedLevel, saveLevel } from "../efforts.js";
import { icon } from "../icons.js";
import { PHONE, touchFirst, trackHeight } from "../layout.js";
import { LOOP_HOW, LOOP_WORD, loopOf } from "../loops.js";
import { anchoredPopover } from "../popover.js";
import { splitQuote } from "../quotebutton.js";
import { readPref, removePref, writePref } from "../prefs.js";
import { HOME_DAY, settingValue } from "../appearance/settings.js";
import { buildAway } from "../away.js";
import { buildDay } from "../presence.js";
import { providerLabel, providerOf } from "../providers.js";
import { KEPT_APPROVALS, KEPT_GOAL_MODE } from "../runmodes.js";
import { messageKeys } from "../sending.js";
import { onCompose } from "../shortcuts.js";
import { setStageGlass } from "../stage.js";
import { getSnapshot, loadModels, onChange } from "../state.js";
import { attempt, toast } from "../ui.js";
import { WORKING_STATES } from "../runstates.js";
import { attemptWithFallback } from "../modelrefused.js";
import { sendToWork } from "../sendwork.js";
import { emptyBoxWords } from "../composershape.js";
import { startFreshWith } from "../fresh.js";
import { t } from "../i18n.js";

const MAX_GOAL_PX = 320;

// The home's choices are this browser's: a reasoning level (per model), fast mode, an approval mode and goal mode are
// kept until changed again. The mode, the model, the agent and a choice for one message are the new chat's own (item
// 397): kept as they are made, with its draft (composer.js), and put away with it once a message goes, so
// that a new chat left for another page shows them again; a new chat starts on Auto (item 495), the daemon's default
// model, Dot and no choice for one message.
const HOME_CHOICES_KEY = "dot.home.choices";
const FRESH_CHOICES = { mode: AUTO_MODE.id, model: "", agent: "", once: null };

/** The new chat's own choices as last kept, or `FRESH_CHOICES` when none are kept or what is kept is not theirs. */
function readHomeChoices() {
  const stored = readPref(HOME_CHOICES_KEY);
  if (stored === null) {
    return FRESH_CHOICES;
  }
  try {
    // A `standing` kept before item 2309 removed campaigns (Keep going) is dropped.
    const { mode: kept, model, agent, once } = JSON.parse(stored);
    // Task was a new chat's mode before Auto (item 495), which settles a task unless the words ask only to look.
    const mode = kept === "task" ? AUTO_MODE.id : kept;
    if (
      MESSAGE_MODES.some((option) => option.id === mode) &&
      typeof model === "string" &&
      typeof agent === "string" &&
      (once === null || ONE_MESSAGE.some((choice) => choice.id === once))
    ) {
      return { mode, model, agent, once };
    }
  } catch (error) {
    console.warn("the new chat's choices could not be read and are dropped", error);
  }
  removePref(HOME_CHOICES_KEY);
  return FRESH_CHOICES;
}

/** Keep the new chat's own choices, or put them away when they are a new chat's first ones. */
function keepHomeChoices(chosen) {
  if (Object.entries(FRESH_CHOICES).every(([name, value]) => chosen[name] === value)) {
    removePref(HOME_CHOICES_KEY);
  } else {
    writePref(HOME_CHOICES_KEY, JSON.stringify(chosen));
  }
}

const HOME_KEPT = {
  level: {
    read: savedLevel,
    write: (info, level) => {
      if (level === null) {
        forgetLevel(info);
      } else {
        saveLevel(info, level);
      }
    },
  },
  speed: KEPT_SPEED,
  approvals: KEPT_APPROVALS,
  goalMode: KEPT_GOAL_MODE,
};

/** The words in the home's empty box, with the name the owner calls Dot by (item 420), as a messaging app's few
 * (item 833); what the at sign and the slash open is the box's tooltip. */
function placeholderFor(name) {
  return emptyBoxWords(name, false);
}

/**
 * Where a message from the home goes: the main chat of the bot the box writes to, Dot's or an agent's (item 2609, the
 * owner's "one chat per bot"), to the run at work there while there is one (items 898 and 1245); a new chat, which
 * becomes its main chat, when it has none (a first message, or after Start fresh). The main chat is the one the daemon
 * keeps for the bot (item 2608), never the chat of the latest activity, which item 1350 found could be any old one; under
 * the box "Open your chat with Dot" says where the message goes and Start fresh leaves it.
 */
function whereTo(summaries, actorId) {
  const home = summaries.find((summary) => summary.record.id === actorId)?.home ?? null;
  if (home === null) {
    return { threadId: null, working: null };
  }
  return { threadId: home.id, working: WORKING_STATES.has(home.latest_status) ? home.latest_run_id : null };
}

function buildComposer(ctx) {
  const start = readHomeChoices();
  const frame = composerFrame({
    label: t("views.runs.chat"),
    boxLabel: t("views.runs.goal"),
    placeholder: placeholderFor(dotName()),
    maxPx: MAX_GOAL_PX,
    commands: modeCommands(MESSAGE_MODES, (id) => choices.setMode(id)),
    send: submit,
    sendLabel: t("views.runs.start"),
    draftKey: NEW_CHAT_DRAFT,
    // A new chat's box has the words over the controls, whatever it holds (item 2733), and rests one line high (item 2857).
    shape: "expanded",
  });
  const { textarea: goal, attachments } = frame;
  // The name the box invites a message to, and the words again when the window crosses the phone's width.
  let called = dotName();
  const rephrase = () => {
    goal.placeholder = placeholderFor(called);
  };
  PHONE.addEventListener("change", rephrase);
  // The mode, the model with its reasoning and the Options (choices.js).
  const choices = runChoices({
    frame,
    modes: MESSAGE_MODES,
    kept: { ...HOME_KEPT, mode: start.mode, model: start.model, once: start.once },
    optionsTitle: t("views.runs.approvals"),
    more: () => [],
    onMode: modePicked,
    // HOME_KEPT keeps what it keeps as it is chosen; the new chat's own choices are kept here.
    onChange: keepChoices,
  });
  // Goal mode has no switch for a chat.
  function modePicked(id) {
    choices.goalMode.setAvailable(id !== "chat");
    paintConversation();
    goal.focus();
  }
  // The agent the run is for (item 86): Dot, or one the owner made, with its still face and name on the pill and the
  // agents with their roles in its menu (item 115); the pill only shows once an agent exists.
  const agentPill = composerPill({ id: "agent", caption: t("views.runs.agent"), value: "Dot", icon: actorFace(DOT_ID, "idle", null) });
  agentPill.element.title = t("views.runs.theAgentThisTaskIs");
  agentPill.element.hidden = true;
  let agents = [];
  let agentId = "";
  // Until the agents are listed (and when they cannot be), the new chat keeps the agent it had: a choice made meanwhile
  // must not forget it.
  let listed = false;
  function chosenAgent() {
    return agents.find((candidate) => candidate.id === agentId) ?? null;
  }
  function paintAgent() {
    const chosen = chosenAgent();
    const name = chosen === null ? "Dot" : chosen.name;
    called = name;
    rephrase();
    agentPill.setValue(chosen === null ? "Dot" : chosen.name, "");
    agentPill.setIcon(chosen === null ? actorFace(DOT_ID, "idle", null) : actorFace(chosen.id, "idle", chosen.look));
    agentMenu.repaint();
    paintConversation();
  }
  function pickAgent(id) {
    agentId = id;
    agentMenu.close();
    paintAgent();
    keepChoices();
    goal.focus();
  }
  function keepChoices() {
    const chosen = choices.value();
    const agent = listed ? agentId : start.agent;
    keepHomeChoices({ mode: chosen.mode, model: chosen.model ?? "", agent, once: choices.armed() });
  }
  const agentMenu = anchoredPopover({
    anchor: agentPill.element,
    frame: frame.element,
    label: t("views.runs.agent"),
    build: () => [
      el(
        "div",
        { role: "listbox", "aria-label": t("views.runs.agent") },
        optionRow({ lead: actorFace(DOT_ID, "idle", null), label: "Dot", hint: "", selected: agentId === "", onPick: () => pickAgent("") }),
        ...agents.map((record) =>
          optionRow({ lead: actorFace(record.id, "idle", record.look), label: record.name, hint: record.role, selected: agentId === record.id, onPick: () => pickAgent(record.id) }),
        ),
      ),
    ],
  });
  // The conversation under the box (item 1245): the way into the main chat of the one the box writes to, which the
  // box goes on in (item 2609), and Start fresh, which leaves it for an empty chat: nothing is deleted, the old chat stays
  // in the list. There is no New chat (items 1279 and 2609): a bot has one chat.
  let summaries = [];
  const conversationLabel = el("span");
  const conversation = el("a", { class: "btn ghost sm agent-conversation", hidden: true }, icon("message"), conversationLabel);
  // Start fresh wears the phone's mark (item 2667: `plus.bubble` on Dot Next, the new chat's own mark on the web, as
  // roadmap/2658.md maps it), the one New chat has, since it stands in New chat's place (item 2609).
  const fresh = el(
    "button",
    { class: "btn ghost sm home-fresh", type: "button", hidden: true, title: t("fresh.startFreshTitle"), onclick: () => void attempt(startFresh) },
    icon("squarePen"),
    t("fresh.startFresh"),
  );
  const conversationRow = el("div", { class: "row home-conversation", hidden: true }, conversation, fresh);
  async function startFresh() {
    await startFreshWith(agentId === "" ? DOT_ID : agentId);
    await readAgents();
    toast("ok", t("fresh.yourNextMessageStartsA", { name: called }));
    goal.focus();
  }
  const starters = chatStarterList(frame, () => {
    const bot = agentId === "" ? DOT_ID : agentId;
    return { bot, empty: listed && whereTo(summaries, bot).threadId === null, light: choices.value().mode === "chat" || choices.value().mode === "research" };
  });
  function paintConversation() {
    starters.paint();
    const actorId = agentId === "" ? DOT_ID : agentId;
    const summary = summaries.find((candidate) => candidate.record.id === actorId) ?? null;
    const home = summary?.home ?? null;
    conversationRow.hidden = home === null;
    conversation.hidden = home === null;
    fresh.hidden = home === null;
    if (home !== null) {
      conversation.setAttribute("href", `#/runs/${home.latest_run_id}`);
      conversation.title = home.title;
      conversationLabel.textContent = t("views.runs.openYourChatWithValue", { value: summary.record.id === DOT_ID ? called : summary.record.name });
    }
  }
  function readAgents() {
    return sharedGet("/agents").then((found) => {
      summaries = found;
      paintConversation();
      // Read: whether the way back into the chat shows is known.
      conversationRow.dataset.state = "read";
      return found;
    });
  }
  window.addEventListener(AGENTS_CHANGED_EVENT, readAgents);
  readAgents()
    .then((found) => {
      agents = found.map((summary) => summary.record).filter((record) => record.id !== "dot");
      listed = true;
      starters.paint();
      agentPill.element.hidden = agents.length === 0;
      // The agent the new chat had, while it is still one of them; its choices then keep the one shown.
      if (start.agent !== "") {
        agentId = agents.some((record) => record.id === start.agent) ? start.agent : "";
        paintAgent();
        keepChoices();
      }
      agentMenu.repaint();
    })
    .catch((error) => {
      console.warn("the agents could not be listed", error);
    });

  // The message whose sending failed and where it went (item 1245), so that sent again it goes there with its key.
  let unsent = null;
  // True from the moment a run is being started until the answer is in: Enter does not look at the disabled button, so
  // a second press must be refused here, or one goal would start two runs.
  let starting = false;
  const keys = messageKeys();
  // The model a message is sent on in place of the box's, when its refusal's button sends it on the default; null otherwise.
  let modelInstead = null;

  async function submit() {
    if (starting) {
      return;
    }
    // A message of files alone goes too (item 445): a pasted text or a picture sent without a word typed.
    const text = messageText(goal.value, attachments);
    if (text === "") {
      goal.focus();
      return;
    }
    // "/loop 30m <message>" (item 400): the message starts the chat, and a schedule of the chat asks it again on that
    // rhythm, as "/loop" in the box of a run makes one (item 281).
    // A command is read from the words typed, not from a quote at the start of the box (item 1972).
    const typed = splitQuote(text).words.trim();
    const loop = loopOf(typed);
    if (loop === null && LOOP_WORD.test(typed)) {
      toast("error", LOOP_HOW);
      goal.focus();
      return;
    }
    if (!readyToSend(attachments)) {
      return;
    }
    starting = true;
    frame.sendButton.disabled = true;
    try {
      await attemptWithFallback(async () => {
        // A kept reasoning level is checked against the model's own, so the models are known first.
        await choices.ready();
        // The conversation as the daemon names it now (item 1245): its run may have ended, or the chat gone, since the
        // home was drawn. Keep going and a loop start work of their own, in a chat of their own.
        // A message sent again after an answer that was lost goes where its first sending went, with its key (item 189).
        const where =
          unsent !== null && unsent.text === text
            ? unsent.where
            : loop !== null
              ? { threadId: null, working: null }
              : whereTo(await api.get("/agents"), agentId === "" ? DOT_ID : agentId);
        unsent = { text, where };
        const owner = { agent_id: agentId === "" ? null : agentId };
        const opening = { ...ctx, steered: (runId) => ctx.navigate(`/runs/${runId}`), queued: (runId) => ctx.navigate(`/runs/${runId}`) };
        if (await sendToWork({ where, text, frame, keys, ctx: opening })) {
          unsent = null;
          removePref(HOME_CHOICES_KEY);
          return;
        }
        const chosen = choices.value();
        const body = {
          goal: loop === null ? text : loop.message,
          mode: chosen.mode,
          model: modelInstead ?? chosen.model,
          effort: chosen.effort,
          speed: chosen.speed,
          once: chosen.once,
          approvals: chosen.approvals,
          goal_mode: chosen.goal_mode,
          thread_id: where.threadId,
          attachments: attachments.ids(),
          ...owner,
          loop: loop === null ? null : loop.every,
          ...frame.picks.body(),
        };
        const created = await api.post("/runs", { ...body, key: keys.of("run", body) });
        keys.sent();
        choices.sent();
        frame.picks.sent();
        frame.clear();
        unsent = null;
        removePref(HOME_CHOICES_KEY);
        ctx.navigate(`/runs/${created.id}`);
      }, async (fallback) => {
        modelInstead = fallback;
        try {
          await submit();
        } finally {
          modelInstead = null;
        }
      });
    } finally {
      starting = false;
      frame.sendButton.disabled = false;
    }
  }

  const { pills } = choices;
  frame.options.append(pills.mode, agentPill.element, pills.model, pills.reasoning, pills.options);
  const stopStatus = onChange(choices.sync);
  return {
    element: el("div", { class: "composer-stack" }, starters.element, frame.element, conversationRow),
    focus: () => goal.focus(),
    rename: (name) => {
      called = name;
      rephrase();
      paintConversation();
    },
    dispose: () => {
      window.removeEventListener(AGENTS_CHANGED_EVENT, readAgents);
      PHONE.removeEventListener("change", rephrase);
      stopStatus();
      choices.dispose();
      agentMenu.dispose();
      starters.dispose();
      frame.dispose();
    },
  };
}

/** Why the default model `main` cannot answer, as the providers' lists say (`loadModels`), or null when its provider
 * lists it. */
function mainProblem(providers, main) {
  const provider = providers.find((candidate) => candidate.provider === providerOf(main));
  if (provider.models.some((model) => model.ref === main)) {
    return null;
  }
  const label = providerLabel(provider.provider);
  if (provider.problem === "no_key") {
    return t("views.runs.noLabelKeyIsSet", { label });
  }
  if (provider.problem === "key_refused") {
    return t("views.runs.labelRefusedTheKey", { label });
  }
  if (provider.error !== null) {
    return provider.error;
  }
  return t("views.runs.labelDoesNotOfferIt", { label });
}

/**
 * The card that leads to a model while the default one cannot answer (item 333): its provider listed no models, or not
 * this one. Its ways are Settings › AI services and `dotx setup`. It reads the list the composer reads,
 * and goes once the default model is one its provider lists; `data-state` says what it found (`ready` or `needed`).
 */
function buildSetup() {
  const what = el("p", null);
  const why = el("p", { class: "hint" });
  // The service's words as it recorded them, when the sentence above left its code and reference out (item 1136), in
  // the card's one fold with the other way to a model.
  const recorded = el("p", { class: "small muted", hidden: true });
  const element = el(
    "section",
    { class: "card home-setup", hidden: true, "aria-labelledby": "home-setup-title" },
    el("div", { class: "card-head" }, icon("alert"), el("span", { id: "home-setup-title", class: "grow" }, t("views.runs.setUpAModel"))),
    el(
      "div",
      { class: "card-pad home-setup-body" },
      what,
      why,
      el(
        "div",
        { class: "row home-setup-ways" },
        el("a", { class: "btn primary", href: "#/settings/keys" }, t("views.runs.addAKey")),
      ),
      el(
        "details",
        { class: "error-details" },
        el("summary", null, t("views.runs.details")),
        recorded,
        el("p", { class: "small muted" }, t("views.runs.anotherWayInTerminalRun"), el("code", null, "dotx setup"), t("views.runs.itChecksThisMacSaves")),
      ),
    ),
  );
  let providers = null;

  function sync(snapshot) {
    if (providers === null || snapshot.status === null) {
      return;
    }
    const main = snapshot.status.models.main;
    const problem = mainProblem(providers, main);
    element.dataset.state = problem === null ? "ready" : "needed";
    element.hidden = problem === null;
    if (problem !== null) {
      what.textContent = t("views.runs.newChatsStartOnModelname", { modelName: modelName(main), providerLabel: providerLabel(providerOf(main)) });
      const said = serviceWords(problem);
      why.textContent = said.text;
      recorded.textContent = said.details;
      recorded.hidden = said.details === "";
    }
  }

  loadModels()
    .then((found) => {
      providers = found;
      sync(getSnapshot());
    })
    .catch((error) => {
      console.warn("the model list is unavailable", error);
    });
  return { element, sync };
}

/** Keep the composer in sight while the owner writes in it and the block over it grows: the setup card and the first
 * conversation arrive after the page, and the block stands in the middle, so what lands over the box pushes it down, off
 * a short window, with the panel the owner has open over it. Returns the function that stops it. */
function keepComposerInSight(start, box) {
  const observer = new ResizeObserver(() => {
    if (box.contains(document.activeElement)) {
      box.scrollIntoView({ block: "nearest" });
    }
  });
  observer.observe(start);
  return () => observer.disconnect();
}

export function mount(root, ctx) {
  // On a phone a new chat's bar is a chat's (item 1123): its way back a pane of glass, and no ground under it.
  setStageGlass();
  // If Settings › General asks for the day: the now line over the composer, and
  // under it what schedules did while the owner was away (item 466) over the Today strip.
  const day = settingValue(HOME_DAY) === "shown" ? buildDay() : null;
  const composer = buildComposer(ctx);
  const setup = buildSetup();
  // The setup card stands over the composer, in the block the page keeps in the middle. What a run waits for is
  // answered in its own chat (item 434): the home lists it under Waits for you, which leads there.
  const start = el("div", { class: "home-start" }, setup.element, day?.now ?? null, composer.element);
  // Not asked for, the card is not built, so it reads nothing.
  const away = day === null ? null : buildAway();
  const home = el(
    "div",
    { class: "home" },
    el("h1", { class: "visually-hidden" }, t("views.runs.chat")),
    start,
    away?.element ?? null,
    day?.strip ?? null,
  );
  root.append(home);
  // The composer stands in the middle of the space under the top bar (item 124): the row above it takes half of what its
  // height leaves of it (app.css), so the page keeps that height as it changes.
  const stopCentring = trackHeight(start, home, "--home-start-h");
  const stopKeeping = keepComposerInSight(start, composer.element);
  const stopSetup = onChange(setup.sync);
  // On a touch screen the caret waits for a tap: a box that takes the focus opens the keyboard over the page (item 293).
  function offerCaret() {
    if (!touchFirst()) {
      composer.focus();
    }
  }
  const stopCompose = onCompose(offerCaret);
  offerCaret();
  const stopNames = onAssistant((names) => composer.rename(names.name));
  return () => {
    stopNames();
    stopCentring();
    stopKeeping();
    stopSetup();
    stopCompose();
    composer.dispose();
    day?.dispose();
    away?.dispose();
  };
}
