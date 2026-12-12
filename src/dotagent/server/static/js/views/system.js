// The system page: how the daemon is doing, the emergency stop, and the health checks.

import { DOT_ID, dotFace, lookOf, rememberLook } from "../actors.js";
import { api, clearToken } from "../api.js";
import {
  AUTO_COMPUTER,
  AUTO_LINES,
  HOME_DAY,
  MASCOT,
  READ_ALOUD,
  SEND_KEY,
  VOICE_LANGUAGE,
  VOICE_LANGUAGES,
  WORK_TIME,
  setValue,
  settingValue,
} from "../appearance/settings.js";
import {
  notificationsAvailable,
  notificationsBlocked,
  notificationsOn,
  homeScreenNeeded,
  setNotifications,
  setTellEvenWhenLooking,
  tellEvenWhenLooking,
} from "../attention.js";
import { copyText, dateTimeFull, duration, el } from "../dom.js";
import { experimentalBadge } from "../experimental.js";
import { engageFailsafe, releaseFailsafe } from "../failsafe.js";
import { saveAssistant } from "../assistant.js";
import { developerMode } from "../developer.js";
import { levelLabel } from "../efforts.js";
import { dotName, NAME_CHARS } from "../face.js";
import { OWNER_CHARS, ownerName, shownOwner } from "../presence.js";
import { icon } from "../icons.js";
import { lookPicker } from "../lookpicker.js";
import {
  choiceRowSetting,
  advancedFold,
  choiceSetting,
  field,
  foldCard,
  foldGroup,
  inlineError,
  inlineLoading,
  segmented,
  setCard,
  setRow,
  setSection,
  switchRowSetting,
  switchSetting,
} from "../panels.js";
import { voiceLanguage } from "../readaloud.js";
import { approvalLabel } from "../runmodes.js";
import { statusWord } from "../statuswords.js";
import { t, UI_LANGUAGE_KEY, UI_LANGUAGES, uiLanguage, tCount } from "../i18n.js";
import { removePref, writePref } from "../prefs.js";
import { getSnapshot, onChange, refresh } from "../state.js";
import { attempt, confirmDialog, formDialog, settingFold, toast, toastError } from "../ui.js";
import { canRecord } from "../capture.js";
import { macVoice, onMacVoice } from "../macvoice.js";
import { appleTouch, canListen, canSpeak, listeningWay, macOffer, sayOnce, stopReading } from "../voice.js";

const NOT_SET = "—";

function section(title, actions, body) {
  return el("section", { class: "card" }, el("div", { class: "card-head" }, el("span", { class: "grow" }, title), actions), body);
}

function entry(label, value) {
  return el("div", null, el("dt", null, label), el("dd", null, value));
}

/** An entry that takes a whole row of the grid, for a value too long for one cell, such as a path. */
function wideEntry(label, value) {
  return el("div", { class: "kv-wide" }, el("dt", null, label), el("dd", null, value));
}

function desktopText(status) {
  if (status.failsafe_engaged) {
    return t("views.system.blockedByTheEmergencyStop");
  }
  return status.desktop_enabled ? "enabled" : "disabled";
}

/** Item 1310: a restart of Dot that waits for it to be idle, in one short line of the status; empty when none waits. */
function restartRows(status) {
  const pending = status.restart_pending;
  if (pending === null || pending === undefined) {
    return [];
  }
  const asked = t("views.system.askedDatetimefull", { dateTimeFull: dateTimeFull(pending.since) });
  if (pending.gave_up) {
    return [entry(t("views.system.restart"), t("views.system.waitsForDotToBe", { asked }))];
  }
  const holder = pending.waiting_for === "" ? t("views.system.theNightSWorkTo") : t("views.system.aTaskToEnd");
  return [entry(t("views.system.restart"), t("views.system.waitsForHolderAsked", { holder, asked }))];
}

/** Item 153: the MCP servers that could not start with the daemon, one line each with the reason; Dot runs without their tools. */
function leftOutServers(failures) {
  return [
    ...failures.map((failure) => el("div", null, el("span", { class: "badge b-warn" }, failure.server), ` ${failure.error}`)),
    el("div", { class: "muted" }, t("views.system.inTerminalDotxMcpList")),
  ];
}

/** The daemon's facts in four groups: what this Dot is, how it acts, what it works with, and its models. Each is the
 * group's name over a box of rows, a label at the left and its value at the right, as the settings list groups its tabs
 * (item 330), rather than one wide grid where a model name and an uptime shared a line by accident. */
function statusGroups(status) {
  return [
    {
      title: t("views.system.thisDot"),
      rows: [
        entry(t("views.system.version"), status.version),
        entry(t("views.system.processId"), String(status.pid)),
        entry(t("views.system.uptime"), duration(Math.max(0, Date.now() / 1000 - status.started_at))),
        entry(t("views.system.started"), dateTimeFull(status.started_at)),
        entry(t("views.system.address"), `${status.host}:${status.port}`),
        entry(t("views.system.home"), el("span", { class: "mono" }, status.home)),
        ...restartRows(status),
      ],
    },
    {
      title: t("views.system.howItActs"),
      rows: [
        entry(t("views.system.safetyLevel"), status.preset),
        entry(t("views.system.approvals"), approvalLabel(status.approvals)),
        entry(t("views.system.goalMode"), status.goal_mode ? "on" : "off"),
      ],
    },
    {
      title: t("views.system.whatItWorksWith"),
      rows: [
        entry(t("views.system.scheduler"), status.scheduler_running ? statusWord("running") : "stopped"),
        entry(
          t("views.system.phoneNotifications"),
          status.notifications === "down" ? "stopped" : status.notifications === "ok" ? "watching" : "off",
        ),
        entry(t("views.system.desktopControl"), desktopText(status)),
        entry(t("views.system.actionsFromConnectedApps"), String(status.mcp_tools)),
        entry(t("views.system.tasksWorking"), String(status.active_runs.length)),
        entry(t("views.system.waitingForYou"), tCount(status.pending_approvals, "views.system.countApproval", "views.system.countApprovals")),
      ],
    },
    {
      title: t("views.system.models"),
      rows: [
        entry(t("views.system.mainModel"), status.models.main),
        entry(t("views.system.reasoningEffort"), status.models.effort === null || status.models.effort === "" ? NOT_SET : levelLabel(status.models.effort)),
      ],
    },
  ];
}

/** The daemon's facts as they are drawn: the groups, and under them the MCP servers left out, if any, a whole row too
 * long for a group's. */
function statusFacts(status) {
  const groups = el(
    "div",
    { class: "kv-groups" },
    statusGroups(status).map((group) =>
      el("section", { class: "kv-group" }, el("h2", { class: "settings-group-title" }, group.title), el("dl", { class: "kv kv-rows" }, group.rows)),
    ),
  );
  if (status.mcp_failures.length === 0) {
    return [groups];
  }
  return [groups, el("dl", { class: "kv kv-wide-rows" }, wideEntry(t("views.system.connectedAppsLeftOut"), leftOutServers(status.mcp_failures)))];
}

/** Whether the page runs as an iPhone's or an iPad's Home Screen app. */
function phoneHomeScreen() {
  const agent = navigator.userAgent;
  const apple = /iPhone|iPad|iPod/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1);
  return apple && window.matchMedia("(display-mode: standalone)").matches;
}

/** Notifications, on the desktop and on the phone: the one setting that also depends on what the browser allows.
 * Returns the card and the function that stops what it listens to. */
function buildNotifications() {
  const setting = switchSetting({
    label: t("views.system.notifications"),
    hint: "",
    read: notificationsOn,
    write: setNotifications,
    onToggled: paint,
  });

  // Item 75: a run on the page you are looking at stays quiet unless you ask otherwise.
  const always = switchSetting({
    label: t("views.system.tellMeEvenWhenI"),
    hint: t("views.system.otherwiseATaskThatEnds"),
    read: tellEvenWhenLooking,
    write: async (on) => setTellEvenWhenLooking(on),
    onToggled: paint,
  });

  function paint() {
    setting.paint();
    always.paint();
    const available = notificationsAvailable();
    const blocked = notificationsBlocked();
    setting.toggle.disabled = !available || blocked;
    always.toggle.disabled = !notificationsOn();
    if (!available && homeScreenNeeded()) {
      setting.note.textContent =
        t("views.system.onAnIphoneOrAn");
    } else if (!available) {
      setting.note.textContent = t("views.system.thisBrowserCannotShowNotifications");
    } else if (blocked && phoneHomeScreen()) {
      // Item 1079: a Home Screen app has no site settings and no reload; what the owner allows in the iPhone's
      // Settings is read again when they come back to Dot.
      setting.note.textContent =
        t("views.system.notificationsForDotAreOff");
    } else if (blocked) {
      setting.note.textContent = t("views.system.theBrowserBlocksNotificationsFor");
    } else {
      setting.note.textContent =
        t("views.system.tellMeWhenDotNeeds");
    }
  }

  paint();
  // What the owner allowed meanwhile, in the browser's site settings or the iPhone's Settings, shows once they are back
  // (item 1079): before, the switch stayed as the page was first drawn until it was loaded again, which a Home Screen
  // app cannot be.
  // The listeners go with the page (`dispose`): a page left while the window kept its focus held them, and the whole
  // card through them, until the next focus or tab switch.
  const listening = new AbortController();
  const again = () => {
    if (document.visibilityState === "visible") {
      paint();
    }
  };
  document.addEventListener("visibilitychange", again, { signal: listening.signal });
  window.addEventListener("focus", again, { signal: listening.signal });
  const element = el("div", { class: "card-pad stack" }, setting.element, always.element);
  return { element: section(t("views.system.notifications"), null, element), dispose: () => listening.abort() };
}

/** The desktop app (Dot.app, `[desktop_app]`): whether it opens at login, in the menu bar with its window hidden. The
 * shell reads the config file each second and writes or removes its login item; the phone app has no such card. */
function buildDesktopAppCard() {
  let settings = null;
  const body = el("div", { class: "card-pad stack" }, inlineLoading());
  const atLogin = switchSetting({
    label: t("views.system.openDotAppAtLogin"),
    hint: t("views.system.openDotAppAtLoginHint"),
    read: () => settings !== null && settings.start_at_login === true,
    write: async (on) => {
      settings = await api.put("/desktop-app", { start_at_login: on });
    },
    onToggled: () => atLogin.paint(),
  });

  async function load() {
    try {
      settings = await api.get("/desktop-app");
    } catch (error) {
      body.replaceChildren(
        inlineError(error, () => {
          body.replaceChildren(inlineLoading());
          load();
        }),
      );
      return;
    }
    body.replaceChildren(atLogin.element);
    atLogin.paint();
  }

  load();
  return section(t("views.system.desktopApp"), null, body);
}

/** The composer's keys (item 230), kept in this browser: the key that sends, and what a message to a run at work
 * does. */
function buildComposerCard() {
  const sendKey = choiceSetting({
    label: t("views.system.sendWith"),
    hint: t("views.system.enterSendsAndShiftEnter"),
    options: [
      { id: "enter", label: "Enter", hint: t("views.system.enterSendsShiftEnterBreaks") },
      { id: "mod-enter", label: "⌘Enter", hint: t("views.system.enterOrCtrlEnterSends") },
    ],
    selected: settingValue(SEND_KEY),
    onSelect: (id) => setValue(SEND_KEY, id),
  });
  // The interface's own language (i18n.js), kept in this browser; English until another is chosen. The page is drawn
  // again in it, so that no screen mixes the two.
  const language = choiceSetting({
    label: t("settings.language"),
    hint: t("settings.languageHint"),
    options: UI_LANGUAGES.map((choice) => ({ id: choice.id, label: choice.label, hint: "" })),
    selected: uiLanguage(),
    onSelect: (id) => {
      if (id === "en") {
        removePref(UI_LANGUAGE_KEY);
      } else {
        writePref(UI_LANGUAGE_KEY, id);
      }
      location.reload();
    },
  });
  return section(t("views.system.messages"), null, el("div", { class: "card-pad stack" }, language.element, sendKey.element));
}

/** What the Voice card says of how the microphone listens and where the voice goes (items 574 and 626), for the way the
 * page listens now and what the Mac said: the sentences, each a hint. */
function voiceListeningFacts() {
  const mac = macVoice();
  const way = listeningWay({
    recognition: canListen(),
    recording: canRecord(),
    mac: mac.transcribe,
  });
  // What the Mac still needs before it can write down what is said, as the daemon says it, and that it could not be asked.
  const macNeeds = macOffer(mac) === "" ? [] : [macOffer(mac)];
  const unasked =
    mac.failed === null ? [] : [t("views.system.theMacCouldNotBe", { failed: mac.failed })];
  if (way === "recording") {
    return [
      t("views.system.theMicrophoneRecordsYourVoice"),
    ];
  }
  if (way === "recognition") {
    return [
      t("views.system.theBrowserDoesTheListening"),
      ...(appleTouch(navigator.userAgent, navigator.maxTouchPoints)
        ? [t("views.system.safariOnAnIphoneOr")]
        : []),
      ...macNeeds,
      ...unasked,
    ];
  }
  return [t("views.system.thisBrowserHasNoSpeech"), ...macNeeds, ...unasked];
}

/** The voice (item 574), kept in this browser: the language the microphone listens in and an answer is read aloud in, and whether
 * an answer that comes in is read aloud. Where the browser has no speech recognition or no voice, the card says so. Returns
 * the card and `dispose()`: the card is made again as the Mac's answer comes in, when it comes after the card was made. */
function buildVoiceCard() {
  const language = el(
    "select",
    { class: "select voice-language", "aria-label": t("views.system.languageOfTheVoice") },
    VOICE_LANGUAGES.map((choice) => el("option", { value: choice.id }, choice.label)),
  );
  language.value = settingValue(VOICE_LANGUAGE);
  language.addEventListener("change", () => setValue(VOICE_LANGUAGE, language.value));
  const aloud = switchSetting({
    label: t("views.system.readAnswersAloud"),
    hint: t("views.system.offUntilYouTurnIt"),
    read: () => settingValue(READ_ALOUD) === "on",
    write: async (on) => {
      setValue(READ_ALOUD, on ? "on" : "off");
      if (on) {
        // Said at the press, so that a browser that speaks only after a touch speaks later, and the owner hears the voice.
        sayOnce(t("views.system.dotReadsAnswersAloudNow"), voiceLanguage());
      } else {
        stopReading();
      }
    },
    onToggled: () => aloud.paint(),
  });
  aloud.paint();
  const speech = canSpeak()
    ? t("views.system.anAnswerIsReadWith")
    : t("views.system.thisBrowserCannotSpeakSo");
  if (!canSpeak()) {
    aloud.toggle.disabled = true;
  }
  // Talk to Dot (item 2652), the owner's switch on the daemon: off until they turn it on, its hint saying what then
  // leaves the Mac. Hidden until the daemon answers, and where Talk cannot run (an Intel Mac).
  let talk = null;
  const talkSwitch = switchSetting({
    label: t("views.system.talkToDot"),
    hint: t("views.system.talkToDotHint"),
    read: () => talk !== null && talk.live,
    write: async (on) => {
      talk = await api.put("/voice/talk", { live: on });
    },
    onToggled: () => talkSwitch.paint(),
  });
  talkSwitch.element.hidden = true;
  // Talk to Dot is unproven (item 3049, issue #1959 finding F13): its switch wears the Experimental badge.
  talkSwitch.note.append(" ", experimentalBadge());
  api
    .get("/voice/talk")
    .then((state) => {
      talk = state;
      talkSwitch.element.hidden = state.refusal === "unavailable";
      talkSwitch.paint();
    })
    .catch(toastError);
  // The facts stand in a box of their own, so that they are written again when the Mac's answer comes in.
  const facts = el("div", { class: "stack" });
  const paintFacts = () => facts.replaceChildren(...[speech, ...voiceListeningFacts()].map((fact) => el("div", { class: "hint" }, fact)));
  paintFacts();
  const element = section(
    t("views.system.voice"),
    null,
    el(
      "div",
      { class: "card-pad stack" },
      el(
        "div",
        { class: "setting" },
        el("div", { class: "row" }, el("span", { class: "grow" }, t("views.system.language")), language),
        el("div", { class: "hint" }, t("views.system.whatTheMicrophoneListensFor")),
      ),
      aloud.element,
      talkSwitch.element,
      facts,
    ),
  );
  return { element, dispose: onMacVoice(paintFacts) };
}

// What each reaction on one of Dot's messages does while its run works, for the six that have a setting for what they do
// once it ended (item 586, `[reactions]` in the config file); a pin has none: it always keeps the message as a note.
const REACTION_SETTINGS = [
  { key: "good", symbol: "👍", label: t("views.system.good"), works: t("views.system.whileATaskWorksIt") },
  { key: "love", symbol: "❤️", label: t("views.system.loveIt"), works: t("views.system.whileATaskWorksIt") },
  { key: "wrong", symbol: "👎", label: t("views.system.notRight"), works: t("views.system.whileATaskWorksIt2") },
  { key: "again", symbol: "🔁", label: t("views.system.doItAgain"), works: t("views.system.whileATaskWorksIt3") },
  { key: "explain", symbol: "❓", label: t("views.system.explain"), works: t("views.system.whileATaskWorksIt4") },
  { key: "hold", symbol: "✋", label: t("views.system.holdOn"), works: t("views.system.whileATaskWorksIt5") },
];
const AFTER_RUN = [
  { id: "follow_up", label: t("views.system.startAFollowUpTask") },
  { id: "feedback", label: t("views.system.onlyFeedback") },
];

/**
 * The reactions on Dot's messages (item 586), kept by the daemon in the config file and changed from here at once: the
 * switch that lets a reaction start a run at all, and for each of six reactions what it does once the run it is on has
 * ended, a follow-up run in the same chat or only feedback.
 */
function buildReactionsCard() {
  let settings = null;
  const body = el("div", { class: "card-pad stack" }, inlineLoading());
  // The card folds (its seven rows are long for a page read for its other cards), shut until it is opened, and stays as
  // the reader left it, in this browser; its head says what a reaction on a task that ended does.
  const card = foldCard({ id: "general-reactions", title: t("views.system.reactions"), actions: null, body, openByDefault: false });

  async function change(key, value) {
    settings = await api.post("/reactions/settings", { key, value });
  }

  const follow = switchSetting({
    label: t("views.system.startATaskForA"),
    hint: t("views.system.onAReactionOnA"),
    read: () => settings !== null && settings.follow_ups === true,
    write: (on) => change("follow_ups", on),
    onToggled: () => paint(),
  });
  const rows = REACTION_SETTINGS.map((row) => {
    const select = el(
      "select",
      { class: "select reaction-after", "aria-label": t("views.system.labelAfterTheTaskHas", { label: row.label }) },
      AFTER_RUN.map((choice) => el("option", { value: choice.id }, choice.label)),
    );
    select.addEventListener("change", () =>
      attempt(async () => {
        try {
          await change(row.key, select.value);
        } finally {
          paint();
        }
      }),
    );
    const element = el(
      "div",
      { class: "setting" },
      el("div", { class: "row" }, el("span", { class: "grow" }, `${row.symbol} ${row.label}`), select),
      el("div", { class: "hint" }, row.works),
    );
    return { key: row.key, select, element };
  });

  function paint() {
    if (settings === null) {
      return;
    }
    follow.paint();
    for (const row of rows) {
      row.select.value = String(settings[row.key]);
      row.select.disabled = settings.follow_ups !== true;
    }
    card.setSummary(settings.follow_ups === true ? t("views.system.followUpTasksOn") : t("views.system.onlyFeedback"));
  }

  async function load() {
    try {
      settings = await api.get("/reactions/settings");
    } catch (error) {
      body.replaceChildren(
        inlineError(error, () => {
          body.replaceChildren(inlineLoading());
          load();
        }),
      );
      return;
    }
    body.replaceChildren(
      follow.element,
      ...rows.map((row) => row.element),
      el("div", { class: "hint" }, t("views.system.rememberThisHasNoSetting")),
    );
    paint();
  }

  load();
  return card.element;
}

/** What a chat shows of the actions the review model approved (items 346 and 362), kept in this browser. */
function buildChatCard() {
  const lines = switchSetting({
    label: t("views.system.showWhatRanWithoutAsking"),
    hint: t("views.system.aLineUnderAStep"),
    read: () => settingValue(AUTO_LINES) === "shown",
    write: async (on) => setValue(AUTO_LINES, on ? "shown" : "hidden"),
    onToggled: () => lines.paint(),
  });
  lines.paint();
  const day = switchSetting({
    label: t("views.system.showTheDayInA"),
    hint: t("views.system.overTheComposerOfA"),
    read: () => settingValue(HOME_DAY) === "shown",
    write: async (on) => setValue(HOME_DAY, on ? "shown" : "hidden"),
    onToggled: () => day.paint(),
  });
  day.paint();
  const time = switchSetting({
    label: t("views.system.showWorkingTime"),
    hint: t("views.system.theLineWorkedFor2m"),
    read: () => settingValue(WORK_TIME) === "shown",
    write: async (on) => setValue(WORK_TIME, on ? "shown" : "hidden"),
    onToggled: () => time.paint(),
  });
  time.paint();
  // Dot's mascot in the bar of a chat with Dot (item 3009): shown until turned off.
  const mascot = switchSetting({
    label: t("views.system.showDotInChats"),
    hint: t("views.system.showDotInChatsHint"),
    read: () => settingValue(MASCOT) === "shown",
    write: async (on) => setValue(MASCOT, on ? "shown" : "hidden"),
    onToggled: () => mascot.paint(),
  });
  mascot.paint();
  return section(t("views.system.chat"), null, el("div", { class: "card-pad stack" }, lines.element, day.element, time.element, mascot.element));
}

/** Developer mode (item 3020): one switch, kept by the daemon, that shows the technical controls on the web and the
 * phone too. */
function buildDeveloperCard() {
  const developer = switchSetting({
    label: t("views.system.developerMode"),
    hint: t("views.system.developerModeHint"),
    read: () => developerMode(),
    write: async (on) => {
      await saveAssistant({ developer_mode: on });
    },
    onToggled: () => developer.paint(),
  });
  developer.paint();
  return section(t("views.system.advanced"), null, el("div", { class: "card-pad stack" }, developer.element));
}

/** The ways to Diagnostics (item 370; developer mode's, item 3020) and Open source licences (item 371), pages of their
 * own. */
function buildAbout() {
  const row = (href, title, text) =>
    el("a", { class: "list-row about-row", href }, el("div", { class: "row-main" }, el("div", { class: "row-title" }, title), el("div", { class: "row-text small muted" }, text)), icon("chevron"));
  return foldCard({
    id: "system-about",
    title: t("views.system.aboutThisDot"),
    actions: null,
    body: el(
      "div",
      { class: "list" },
      developerMode() ? row("#/settings/diagnostics", t("views.system.diagnostics"), t("views.system.whichProgramsDotRunsHow")) : null,
      row("#/settings/licences", t("views.system.openSourceLicences"), t("views.system.theNoticesOfTheOpen")),
    ),
    openByDefault: true,
  }).element;
}

function buildDaemon() {
  const body = el("div", null, inlineLoading());
  // Item 231: whether the daemon's next start resumes on its own the runs it cut off, kept in the config file.
  let resume = null;
  const goOn = switchSetting({
    label: t("views.system.goOnAfterARestart"),
    hint: "",
    read: () => resume !== null && resume.resume === "safe",
    write: async (on) => {
      resume = await api.put("/agent/resume", { resume: on ? "safe" : "off" });
      toast("ok", on ? t("views.system.theNextTimeDotStarts") : t("views.system.theNextTimeDotStarts2"));
      await refresh();
    },
    onToggled: () => paintResume(),
  });
  goOn.element.hidden = true;

  function paintResume() {
    goOn.paint();
    if (resume !== null) {
      const minutes = Math.round(resume.resume_within_s / 60);
      goOn.note.replaceChildren(t("views.system.whenDotStartsAgainA", { minutes }), settingFold("[agent] resume"));
    }
  }

  // Each section of the page folds (item 411), and stays as the reader left it, in this browser.
  const card = foldCard({
    id: "system-daemon",
    title: t("views.system.details"),
    actions: null,
    // Off, developer mode (item 3020) leaves the daemon's facts out; going on after a restart stays.
    body: el("div", null, developerMode() ? body : null, el("div", { class: "card-pad daemon-resume" }, goOn.element)),
    openByDefault: false,
  });
  return {
    element: card.element,
    paint(snapshot) {
      if (snapshot.status !== null) {
        card.setSummary(el("span", { class: "muted" }, t("views.system.runningForDuration", { duration: duration(Math.max(0, Date.now() / 1000 - snapshot.status.started_at)) })));
        body.replaceChildren(...statusFacts(snapshot.status));
        resume = snapshot.status.resume;
        goOn.element.hidden = false;
        paintResume();
      }
    },
  };
}

// How long "Restart now?" stands before the button is the quiet "Restart Dot" again (item 409).
const RESTART_ARMED_MS = 6000;

/** The desktop's permissions (item 409): what macOS granted the program that runs Dot, a button that makes macOS ask
 * (and puts the program in the panes' lists), one that opens the pane of each permission missing, and, when the daemon
 * is the service's, one that starts Dot again, since a running process keeps what it had when it started. */
function buildPermissions(onView) {
  let view = null;
  let armed = false;
  let disarm = null;
  const body = el("div", { class: "card-pad stack" }, inlineLoading());

  function arm(on) {
    armed = on;
    if (disarm !== null) {
      clearTimeout(disarm);
      disarm = null;
    }
    if (on) {
      disarm = setTimeout(() => arm(false), RESTART_ARMED_MS);
    }
    paint();
  }

  async function load() {
    try {
      view = await api.get("/desktop/permissions");
    } catch (error) {
      // The tile at the head of the page says so too, rather than Reading for ever (item 564).
      onView(null);
      body.replaceChildren(inlineError(error, () => attempt(load)));
      throw error;
    }
    paint();
  }

  async function ask() {
    view = await api.post("/desktop/permissions", null);
    paint();
    toast("ok", view.panes.length === 0 ? t("views.system.macosGrantedEverythingTheDesktop") : t("views.system.macosAskedSwitchDotOn"));
  }

  async function open(pane) {
    view = await api.post("/desktop/permissions/open", { pane });
    paint();
  }

  async function restart() {
    if (!armed) {
      arm(true);
      return;
    }
    arm(false);
    await api.post("/system/restart", null);
    toast("ok", t("views.system.dotIsClosingAndWill"));
  }

  function row(label, granted) {
    return entry(label, el("span", { class: `badge ${granted ? "b-ok" : "b-warn"}` }, granted ? t("views.system.granted") : t("views.system.missing")));
  }

  function paint() {
    if (view === null) {
      return;
    }
    const missing = view.panes.length > 0;
    const steps = missing
      ? t("views.system.turnDotOnInThe", { value: view.service ? t("views.system.thenPressRestartDot") : t("views.system.thenStartDotAgain") })
      : t("views.system.macosGrantedEverythingTheDesktop");
    const serviceNote = view.service_problem === null ? null : el("p", { class: "hint" }, icon("alert"), t("views.system.macosCouldNotBeAsked", { service_problem: view.service_problem }));
    const askButton = el("button", { class: "btn sm", type: "button", onclick: () => attempt(ask) }, icon("hand"), t("views.system.askMacos"));
    const panes = view.panes.map((pane) =>
      el("button", { class: "btn sm", type: "button", onclick: () => attempt(() => open(pane)) }, icon("external"), t("views.system.openValue", { value: view.titles[pane] ?? pane })),
    );
    const restartButton = el(
      "button",
      { class: `btn sm ${armed ? "danger solid" : ""}`, type: "button", hidden: !view.service, onclick: () => attempt(restart) },
      icon("power"),
      armed ? t("views.system.restartNow") : t("views.system.restartDot"),
    );
    // A part with nothing to say is left out: replaceChildren writes a null as the word "null" (item 411).
    body.replaceChildren(
      ...[
        el("dl", { class: "kv kv-rows" }, row(t("views.system.accessibility"), view.accessibility), row(t("views.system.inputEvents"), view.input_events), row(t("views.system.screenRecording"), view.screen_recording), wideEntry(t("views.system.program"), el("span", { class: "mono" }, view.program))),
        el("p", { class: "hint" }, steps),
        serviceNote,
        el("div", { class: "cluster" }, askButton, ...panes, restartButton),
      ].filter((node) => node !== null),
    );
    const lacking = [
      view.accessibility ? null : t("views.system.accessibility2"),
      view.input_events ? null : t("views.system.inputEvents2"),
      view.screen_recording ? null : t("views.system.screenRecording2"),
    ].filter((name) => name !== null);
    card.setSummary(
      el("span", { class: `badge ${lacking.length === 0 ? "b-ok" : "b-warn"}` }, lacking.length === 0 ? t("views.system.allGranted") : t("views.system.missingJoin", { join: lacking.join(", ") })),
    );
    onView(lacking);
  }

  const refreshButton = el("button", { class: "btn ghost sm", type: "button", title: t("views.system.readThePermissionsAgain"), "aria-label": t("views.system.readThePermissionsAgain"), onclick: () => attempt(load) }, icon("refresh"));
  async function loadQuiet() {
    arm(false);
    await load();
  }

  const card = foldCard({ id: "system-permissions", title: t("views.system.permissions"), actions: refreshButton, body, openByDefault: true });
  return { element: card.element, load: loadQuiet };
}

/** The emergency stop (item 564): a card with its mark, its state and the button that stops everything, or, engaged,
 * the one that releases it. */
function buildFailsafe() {
  const state = el("span", { class: "badge b-muted" }, t("views.system.standby"));
  const text = el("div", { class: "set-row-lead" });
  const engage = el(
    "button",
    { class: "btn danger", type: "button", onclick: () => attempt(engageFailsafe) },
    icon("stop"),
    t("views.system.stopEverything"),
  );
  const release = el("button", { class: "btn", type: "button", onclick: () => attempt(releaseFailsafe) }, t("views.system.release"));
  const element = el(
    "section",
    { class: "failsafe", "aria-label": t("views.system.emergencyStop") },
    el("span", { class: "failsafe-mark", "aria-hidden": "true" }, icon("power")),
    el("div", { class: "failsafe-text" }, el("div", { class: "set-row-title failsafe-title" }, t("views.system.emergencyStop"), state), text),
    el("div", { class: "failsafe-actions" }, engage, release),
  );
  return {
    element,
    paint(snapshot) {
      const engaged = snapshot.status?.failsafe_engaged === true;
      state.className = engaged ? "badge b-bad" : "badge b-muted";
      state.textContent = engaged ? t("views.system.engaged") : t("views.system.standby");
      text.textContent = engaged
        ? t("views.system.theEmergencyStopIsOn")
        : t("views.system.cancelsEveryRunningTaskAnd");
      element.dataset.engaged = String(engaged);
      engage.hidden = engaged;
      release.hidden = !engaged;
    },
  };
}

// The groups the health checks are drawn in (item 564), by the names the doctor gives them; a check none of them takes
// stands in the last group. A group is open at first when the design draws it so.
const HEALTH_GROUPS = [
  { key: "setup", title: t("views.system.setup"), takes: /^(home directory|env file|ripgrep|google chrome|chrome|xcode tools|backups)\b/, open: true },
  { key: "desktop", title: t("views.system.desktopControl"), takes: /^desktop\b/, open: true },
  { key: "models", title: t("views.system.aiServicesAndModels"), takes: /( api| key$| login$|^ollama|^web search|^judge|^model\b)/, open: false },
  { key: "browser", title: t("views.system.browser"), takes: /^browser\b/, open: false },
  { key: "tools", title: t("views.system.memorySkillsAndPlugins"), takes: /^(memory|mcp|skills|plugins|office apps|one-time codes|onedrive)\b/, open: false },
  { key: "other", title: t("views.system.other"), takes: /./, open: false },
];

/** A check that needs a look: it failed. A required one is failing, any other optional. */
function needsLook(check) {
  return !check.ok;
}

// A check's finding longer than this shows its first two lines, the rest a button away (item 576): the skills check
// names every skill, more than a hundred of them, and filled the page.
const DETAIL_SHOWN = 180;

/** What a check found, its first lines alone when it says much, with the button that shows the rest. */
function healthDetail(text) {
  // The one finding the daemon words as a bare status of a permission ("granted"): the catalogue has its words.
  const detail = el("span", { class: "health-detail" }, text === "granted" ? t("views.system.granted") : text);
  if (text.length <= DETAIL_SHOWN) {
    return detail;
  }
  detail.classList.add("clipped");
  const more = el("button", { class: "btn ghost sm health-more", type: "button", "aria-expanded": "false" }, t("views.system.showAll"));
  more.addEventListener("click", () => {
    const open = detail.classList.toggle("clipped") === false;
    more.textContent = open ? t("views.system.showLess") : t("views.system.showAll");
    more.setAttribute("aria-expanded", String(open));
  });
  return el("span", { class: "health-detail-box" }, detail, more);
}

function healthRow(check) {
  let result = el("span", { class: "health-ok" }, icon("check"), "ok");
  if (!check.ok) {
    result = check.required ? el("span", { class: "badge b-bad" }, t("views.system.failing")) : el("span", { class: "badge b-warn" }, t("views.system.optional"));
  }
  return el(
    "div",
    { class: "set-row health-row", dataset: { check: check.name } },
    el("span", { class: "health-name" }, check.name),
    healthDetail(check.detail),
    result,
  );
}

/** What the Health tile says of the checks: how many passed, and what is left to look at. */
function doctorSummary(checks) {
  const failing = checks.filter((check) => !check.ok && check.required).length;
  const optional = checks.filter((check) => !check.ok && !check.required).length;
  const passed = checks.filter((check) => check.ok).length;
  const line =
    failing > 0
      ? t("views.system.partFailing", { part: tCount(failing, "views.system.countCheck", "views.system.countChecks") })
      : optional > 0
        ? t("views.system.partToLookAt", { part: tCount(optional, "views.system.countOptionalCheck", "views.system.countOptionalChecks") })
        : t("views.system.everyCheckPassed");
  return { tone: failing > 0 ? "bad" : optional > 0 ? "warn" : "ok", word: `${passed} of ${checks.length} ok`, line };
}

/** The Health checks (item 564): what needs a look first, then the checks that passed in their groups; the filter keeps the
 * first alone. They fold as the cards under them do (item 576), their head saying how they stand. `onChecks(checks)`
 * says what the checks found once they ran, or gets null when they could not run. */
function buildDoctor(isDisposed, onChecks) {
  const card = el("div", { class: "health" }, inlineLoading());
  const filterHolder = el("div", { class: "set-filter" });
  const again = el(
    "button",
    { class: "btn", type: "button", title: t("views.system.runTheHealthChecksAgain"), "aria-label": t("views.system.runAgain"), onclick: () => attempt(run) },
    icon("refresh"),
    el("span", { class: "label" }, t("views.system.runAgain")),
  );
  const fold = foldCard({
    id: "system-health",
    title: t("views.system.healthChecks"),
    actions: el("div", { class: "set-actions" }, filterHolder, again),
    body: card,
    openByDefault: false,
  });
  const element = fold.element;
  let checks = null;
  let only = "all";

  function paint() {
    const looks = checks.filter(needsLook);
    const rows = [];
    if (looks.length > 0) {
      rows.push(el("div", { class: "health-looks", role: "group", "aria-label": t("views.system.needsALook") }, el("h3", { class: "health-group-title warn" }, t("views.system.needsALook")), looks.map(healthRow)));
    }
    if (only === "all") {
      for (const group of HEALTH_GROUPS) {
        const passed = checks.filter((check) => check.ok && HEALTH_GROUPS.find((one) => one.takes.test(check.name)) === group);
        const lacking = checks.filter((check) => !check.ok && HEALTH_GROUPS.find((one) => one.takes.test(check.name)) === group).length;
        // A group's fold holds the checks that passed; one whose checks all need a look stands only above.
        if (passed.length === 0) {
          continue;
        }
        rows.push(
          foldGroup({
            id: `system-health-${group.key}`,
            head: el(
              "span",
              { class: "row grow" },
              el("span", { class: "health-group-title" }, group.title),
              lacking > 0
                ? el("span", { class: "fold-count warn" }, t("views.system.lackingToLookAt", { lacking }))
                : el("span", { class: "fold-count ok" }, icon("check"), t("views.system.allOk")),
            ),
            body: el("div", { class: "health-passed" }, passed.map(healthRow)),
            openByDefault: group.open,
          }),
        );
      }
    }
    if (rows.length === 0) {
      rows.push(el("div", { class: "set-row hint" }, t("views.system.nothingNeedsALook")));
    }
    card.replaceChildren(...rows);
  }

  function paintFilter() {
    const looking = checks.filter(needsLook).length;
    const filter = segmented(
      [
        { id: "all", label: t("views.system.allLength", { length: checks.length }), hint: t("views.system.everyCheckTheOnesThat") },
        { id: "look", label: t("views.system.needsALookLooking", { looking }), hint: t("views.system.onlyTheChecksThatNeed") },
      ],
      only,
      (id) => {
        only = id;
        paint();
      },
    );
    filter.element.setAttribute("aria-label", t("views.system.showTheChecks"));
    filterHolder.replaceChildren(filter.element);
  }

  async function run() {
    card.replaceChildren(inlineLoading());
    filterHolder.replaceChildren();
    // The head of the fold says what the checks found this time: never the count of an earlier run, which a folded card
    // would show over a failure it hides (item 576).
    fold.setSummary(el("span", { class: "muted" }, t("views.system.checking")));
    try {
      checks = await api.get("/doctor");
      if (isDisposed()) {
        return;
      }
      onChecks(checks);
      fold.setSummary(el("span", { class: "muted" }, doctorSummary(checks).word));
      paintFilter();
      paint();
    } catch (error) {
      if (!isDisposed()) {
        console.error("the health checks failed", error);
        onChecks(null);
        fold.setSummary(el("span", { class: "badge b-bad" }, t("views.system.couldNotRun")));
        card.replaceChildren(inlineError(error, () => attempt(run)));
      }
    }
  }

  return { element, run };
}

// How often Import from Chrome looks again whether your Chrome was quit (item 917).
const IMPORT_LOOK_MS = 3000;

function buildTokenCard() {
  async function forgetToken() {
    const confirmed = await confirmDialog({
      title: t("views.system.signThisBrowserOut"),
      message: t("views.system.thisBrowserWillBeSigned"),
      confirmLabel: t("views.system.signOut"),
      danger: true,
      focusCancel: false,
    });
    if (confirmed) {
      clearToken();
      location.reload();
    }
  }

  return el(
    "section",
    { class: "card card-pad row" },
    el("div", { class: "grow" }, t("views.system.thisBrowserIsSignedIn")),
    el("button", { class: "btn", type: "button", onclick: () => attempt(forgetToken) }, t("views.system.signOutOfThisBrowser")),
  );
}

const BROWSER_MODES = [
  { id: "own", label: t("views.system.ownChrome"), hint: t("views.system.aChromeProfileOfDot") },
  { id: "attach", label: t("views.system.myChrome"), hint: t("views.system.yourChromeWithYourProfiles") },
];
// The sizes a page of Dot's own Chrome may have (item 354): its window's, or a screen's.
const PAGE_SIZES = [
  { id: "window", label: t("views.system.itsWindow"), fit: true, width: 0, height: 0 },
  { id: "1280x860", label: "1280 × 860", fit: false, width: 1280, height: 860 },
  { id: "1440x900", label: "1440 × 900", fit: false, width: 1440, height: 900 },
  { id: "1024x768", label: "1024 × 768", fit: false, width: 1024, height: 768 },
  { id: "820x1180", label: t("views.system.8201180ATabletS"), fit: false, width: 820, height: 1180 },
  { id: "390x844", label: t("views.system.390844APhoneS"), fit: false, width: 390, height: 844 },
];
// The names of the two profiles every Dot has (item 355); an added one is called by its own name.
const PROFILE_KINDS = { default: t("views.system.default"), incognito: t("views.system.incognito") };
// The colour scheme pages are told to prefer (item 354).
const APPEARANCES = [
  { id: "system", label: t("views.system.system"), hint: t("views.system.theMacS") },
  { id: "light", label: t("views.system.light"), hint: t("views.system.lightWhateverTheMacShows") },
  { id: "dark", label: t("views.system.dark"), hint: t("views.system.darkWhateverTheMacShows") },
];
// The zoom Dot's own Chrome draws pages at (item 358), in percent, as Chrome's own settings offer it.
const ZOOMS = [50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200];

/**
 * Which Chrome the agent browses with. Switching to "My Chrome" needs Chrome to allow remote debugging, which only the
 * user can switch on; the card shows what Chrome allows right now and how to change it. A Chrome that is closed is
 * opened by the switch (item 261), and while the switch is under way the card says what it waits for. The DevTools
 * port (item 265) has Dot's own Chrome take connections from a run's scripts too. With Dot's own Chrome the card opens
 * its profile in a plain Chrome window, where the owner signs in to sites (item 344).
 */
// How often the browser card reads again how the Chrome of the user stands, while it is open (item 341).
const BROWSER_POLL_MS = 3000;

/** How Dot stands with the Chrome of the user (item 341): what the card's connection says, and the one line that says
 * what to do, with its tone; null in Dot's own Chrome. */
function attachStanding(view) {
  if (view.mode !== "attach") {
    return null;
  }
  if (view.connected) {
    return { word: "connected", line: t("views.system.dotIsConnectedToYour"), tone: "ok" };
  }
  if (view.waiting_allow) {
    return { word: t("views.system.waitingForAllow"), line: t("views.system.chromeAsksWhetherDotMay"), tone: "warn" };
  }
  if (!view.chrome_running) {
    return { word: t("views.system.notConnected"), line: t("views.system.chromeIsClosedOpenIt"), tone: "warn" };
  }
  if (!view.remote_debugging) {
    return { word: t("views.system.notConnected"), line: t("views.system.remoteDebuggingIsOffIn", { inspect_page: view.inspect_page }), tone: "warn" };
  }
  if (view.lost) {
    return { word: t("views.system.chromeRestarted"), line: t("views.system.chromeWasClosedOrRestarted"), tone: "warn" };
  }
  return { word: t("views.system.notConnected"), line: t("views.system.dotConnectsOnTheNext"), tone: "" };
}

function buildBrowser(isDisposed, head) {
  let view = null;
  let polling = null;
  // Whether the card last saw the sign-in window open, so that its closing is told once.
  let signing = false;
  const facts = el("dl", { class: "kv kv-pairs" }, inlineLoading());
  const standing = el("div", { class: "note attach-standing", "aria-live": "polite", hidden: true }, icon("plug"), el("span"));
  const problem = el("div", { class: "note bad", hidden: true }, icon("alert"), el("span"));
  const waiting = el(
    "div",
    { class: "note", role: "status", hidden: true },
    icon("clock"),
    el("span", null, t("views.system.connectingToYourChromeDot")),
  );
  const steps = el("ol", { class: "browser-steps" });
  const modes = segmented(BROWSER_MODES, BROWSER_MODES[0].id, (id) => attempt(() => choose(id)));
  const raise = switchRowSetting({
    label: t("views.system.bringChromeToTheFront"),
    hint:
      t("views.system.offDotSChromeStays"),
    read: () => view?.raise_window === true,
    // The words follow the change once it is made (item 559): a switch that failed says so alone.
    write: async (on) => {
      view = await api.post("/browser/raise", { raise_window: on });
      toast("ok", view.raise_window ? t("views.system.chromeComesToTheFront") : t("views.system.chromeStaysInTheBackground"));
    },
    onToggled: () => {
      if (!isDisposed()) {
        raise.paint();
      }
    },
  });
  // Whether the owner may use the page of a run they hold from the screen that shows it, a phone's too (item 470).
  const screenInput = switchRowSetting({
    label: t("views.system.useThePageFromThe"),
    hint: t("views.system.onATaskYouTook"),
    read: () => view?.remote_input === true,
    write: async (on) => {
      view = await api.post("/browser/remote-input", { remote_input: on });
      toast("ok", view.remote_input ? t("views.system.aTaskYouHoldCan") : t("views.system.aTaskYouHoldIs"));
    },
    onToggled: () => {
      if (!isDisposed()) {
        screenInput.paint();
      }
    },
  });
  // Settings › Browser (item 354): whether runs may use the browser, how its pages look, and whether a run's page shows
  // by itself.
  const enabled = switchRowSetting({
    label: t("views.system.tasksMayUseTheBrowser"),
    hint: t("views.system.offNoTaskIsOffered"),
    read: () => view?.enabled === true,
    write: async (on) => {
      view = await api.post("/browser/enabled", { enabled: on });
      toast("ok", view.enabled ? t("views.system.tasksMayUseTheBrowser2") : t("views.system.tasksDoNotUseThe"));
    },
    onToggled: () => {
      if (!isDisposed()) {
        enabled.paint();
      }
    },
  });
  const sizes = el("select", { class: "select sm", "aria-label": t("views.system.sizeOfAPage") });
  sizes.addEventListener("change", () => attempt(() => chooseSize(sizes.value)));
  const sizeSetting = setRow({
    title: t("views.system.sizeOfAPage"),
    lead: t("views.system.thePageATaskSees"),
    control: sizes,
  });
  const appearance = choiceRowSetting({
    label: t("views.system.appearanceOfPages"),
    hint: t("views.system.theColourSchemePagesAre"),
    options: APPEARANCES,
    selected: "system",
    onSelect: (id) => attempt(() => chooseLook({ ...view.look, appearance: id })),
  });
  const zooms = el("select", { class: "select sm", "aria-label": t("views.system.zoomOfPages") });
  zooms.addEventListener("change", () => attempt(() => chooseLook({ ...view.look, zoom: Number(zooms.value) })));
  const zoomSetting = setRow({
    title: t("views.system.zoomOfPages"),
    lead: t("views.system.howLargeDotSOwn"),
    control: zooms,
  });
  const browseWith = setRow({
    title: t("views.system.browseWith"),
    lead: t("views.system.ownChromeIsAProfile"),
    control: modes.element,
  });
  const autoComputer = switchRowSetting({
    label: t("views.system.showDotSComputerWhen"),
    hint: t("views.system.onAWideWindowThe"),
    read: () => settingValue(AUTO_COMPUTER) === "shown",
    write: async (on) => setValue(AUTO_COMPUTER, on ? "shown" : "hidden"),
    onToggled: () => autoComputer.paint(),
  });
  // The profiles of Dot's own Chrome (item 355): Default, Incognito and the ones added; runs work on
  // the one in use.
  const profileList = el("div", { class: "profile-list", role: "list", "aria-label": t("views.system.profiles") });
  // Add profile asks for the new profile's name in a dialog (item 615).
  const addButton = el(
    "button",
    {
      class: "set-link",
      type: "button",
      title: t("views.system.addAProfileOfDot"),
      "aria-label": t("views.system.addProfile"),
      "aria-haspopup": "dialog",
      onclick: () => openAddProfile(),
    },
    icon("plus"),
    el("span", { class: "label" }, t("views.system.addProfile")),
  );
  // Import from Chrome (item 917): the sign-ins of a profile of your Chrome copied into one of Dot's, in a dialog.
  const importButton = el(
    "button",
    {
      class: "set-link",
      type: "button",
      title: t("views.system.copyTheSignInsOf"),
      "aria-label": t("views.system.importFromChrome"),
      "aria-haspopup": "dialog",
      onclick: () => attempt(openImportChrome),
    },
    icon("download"),
    el("span", { class: "label" }, t("views.system.importFromChrome")),
  );
  const profileSetting = setSection({
    title: t("views.system.profiles"),
    lead: t("views.system.eachProfileOfDotS"),
    actions: el("div", { class: "profile-actions" }, importButton, addButton),
    body: setCard(profileList),
  });
  profileSetting.hidden = true;
  const port = el("input", {
    class: "input port-input mono",
    type: "text",
    inputmode: "numeric",
    maxlength: "5",
    autocomplete: "off",
    spellcheck: "false",
    placeholder: "0",
    disabled: true,
    "aria-label": t("views.system.devtoolsPort"),
  });
  port.addEventListener("change", () => attempt(() => choosePort(port.value)));
  port.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      port.blur();
    }
  });
  const portHint = el("span");
  const portSetting = setRow({ title: t("views.system.devtoolsPortOfDotS"), lead: portHint, control: port });
  const signIn = el(
    "button",
    {
      class: "btn",
      type: "button",
      title: t("views.system.signInToSitesIn"),
      "aria-label": t("views.system.signIn"),
      onclick: () => attempt(openSignIn),
    },
    icon("key"),
    el("span", { class: "label" }, t("views.system.signIn")),
  );
  const signInSetting = setRow({
    title: t("views.system.signInToSitesIn"),
    lead: t("views.system.opensDotSOwnProfile"),
    control: signIn,
  });
  signInSetting.hidden = true;
  const signingIn = el(
    "div",
    { class: "note signing-in", "aria-live": "polite", hidden: true },
    icon("key"),
    el("span", null, t("views.system.chromeIsOpenOnDot")),
  );
  const reload = el(
    "button",
    { class: "btn", type: "button", title: t("views.system.lookAtChromeAgain"), "aria-label": t("views.system.lookAgain"), onclick: () => attempt(load) },
    icon("refresh"),
    el("span", { class: "label" }, t("views.system.lookAgain")),
  );
  head.setActions(reload);

  function complain(message) {
    problem.lastChild.textContent = message;
    problem.hidden = false;
  }

  function copyStep() {
    return el(
      "li",
      null,
      t("views.system.openThisAddressInChrome"),
      el(
        "div",
        { class: "browser-copy" },
        el("code", { class: "code-line" }, view.inspect_page),
        el(
          "button",
          {
            class: "btn sm",
            type: "button",
            onclick: () =>
              attempt(async () => {
                await copyText(view.inspect_page);
                toast("ok", t("views.system.addressCopied"));
              }),
          },
          icon("copy"),
          t("views.system.copy"),
        ),
      ),
    );
  }

  // The port as the daemon has it, and where a run's scripts reach Dot's Chrome, or why they do not.
  function paintPort() {
    port.value = String(view.debug_port);
    port.disabled = false;
    if (view.devtools_address !== null) {
      portHint.replaceChildren(
        t("views.system.aTaskSScriptsDrive"),
        el("code", { class: "mono" }, view.devtools_address),
        t("views.system.withTheChromeDevtoolsProtocol"),
      );
    } else if (view.debug_port !== 0) {
      portHint.textContent =
        t("views.system.tasksThatWorkInDot");
    } else {
      portHint.textContent =
        t("views.system.aPortOfThisMac");
    }
  }

  async function choosePort(text) {
    if (view === null) {
      return;
    }
    const wanted = text.trim() === "" ? 0 : Number(text.trim());
    if (!Number.isInteger(wanted) || (wanted !== 0 && (wanted < 1024 || wanted > 65535))) {
      paintPort();
      toast("error", t("views.system.aPortIsAWhole"));
      return;
    }
    if (wanted === view.debug_port) {
      paintPort();
      return;
    }
    port.disabled = true;
    let changed;
    try {
      changed = await api.post("/browser/debug-port", { debug_port: wanted });
    } catch (error) {
      if (!isDisposed()) {
        paintPort();
      }
      throw error;
    }
    if (isDisposed()) {
      return;
    }
    view = changed;
    paint();
    toast("ok", wanted === 0 ? t("views.system.dotSChromeTakesNo") : t("views.system.dotSChromeTakesDevtools", { wanted }));
  }

  function profileLabel(profile) {
    return PROFILE_KINDS[profile.kind] ?? profile.name;
  }

  function profileAction(label, name, onclick, solid = false) {
    return el("button", { class: solid ? "btn sm" : "btn ghost sm", type: "button", "aria-label": name, onclick: () => attempt(onclick) }, label);
  }

  function paintProfiles() {
    profileSetting.hidden = view.mode !== "own";
    profileList.replaceChildren(
      ...view.profiles.map((profile) => {
        const label = profileLabel(profile);
        const inUse = profile.name === view.profile;
        return el(
          "div",
          { class: "set-row profile-row", role: "listitem", "data-profile": profile.name },
          el("span", { class: inUse ? "profile-dot on" : "profile-dot", "aria-hidden": "true" }),
          el(
            "span",
            { class: "grow profile-name" },
            el("span", { class: "profile-title" }, label),
            inUse ? el("span", { class: "badge b-accent" }, t("views.system.inUse")) : null,
            profile.kind === "incognito" ? el("span", { class: "profile-note" }, t("views.system.keepsNothingOnceDotS")) : null,
          ),
          inUse ? null : profileAction(t("views.system.use"), t("views.system.useLabelForTasks", { label }), () => changeProfiles(api.post("/browser/profile", { name: profile.name }), t("views.system.tasksUseLabelFromChrome", { label })), true),
          profile.kind === "incognito" ? null : profileAction(t("views.system.clear"), t("views.system.clearTheSignInsAnd", { label }), () => clearProfile(profile, label)),
          profile.kind !== "added" || inUse ? null : profileAction(t("views.system.delete"), t("views.system.deleteLabel", { label }), () => deleteProfile(profile, label)),
        );
      }),
    );
  }

  // A change of the profiles, answered with how the card stands; refused while a run works or a Chrome window holds the
  // profile, when the card shows again what holds.
  async function changeProfiles(request, done) {
    let changed = null;
    try {
      changed = await request;
    } finally {
      if (!isDisposed()) {
        view = changed ?? view;
        paint();
      }
    }
    if (!isDisposed()) {
      toast("ok", done);
    }
  }

  /** The name of a new profile, asked for in a dialog; the card shows the profile once the daemon made it. */
  function openAddProfile() {
    const name = el("input", {
      class: "input",
      type: "text",
      maxlength: "48",
      autocomplete: "off",
      spellcheck: "false",
      placeholder: t("views.system.work"),
      "aria-label": t("views.system.nameOfTheNewProfile"),
    });
    formDialog({
      title: t("views.system.addAProfile"),
      description: t("views.system.eachProfileOfDotS"),
      body: field(t("views.system.name"), name, ""),
      submitLabel: t("views.system.add"),
      size: "narrow",
      submitOnEnter: true,
      returnFocus: addButton,
      onSubmit: async () => {
        const typed = name.value.trim();
        if (typed === "") {
          name.focus();
          return false;
        }
        await changeProfiles(api.post("/browser/profiles", { name: typed }), t("views.system.typedIsAddedUseMakes", { typed }));
        return true;
      },
    });
  }

  /**
   * Import from Chrome (item 917): the profiles of your Chrome that hold cookies on the left, the profile of Dot's to
   * fill on the right (a new one named after it, or one there is, whose sign-ins are replaced), then the copy and the
   * check that Chrome reads it. While your Chrome is open the dialog says to quit it and looks again every few seconds.
   */
  async function openImportChrome() {
    let options = await api.get("/browser/chrome-import");
    if (isDisposed()) {
      return;
    }
    const uid = `import-${Date.now()}`;
    const sources = el("div", { class: "import-choices", role: "radiogroup", "aria-label": t("views.system.from") });
    const targets = el("div", { class: "import-choices", role: "radiogroup", "aria-label": t("views.system.into") });
    const quit = el("div", { class: "note warn import-quit", role: "status", hidden: true }, icon("alert"), el("span", null, t("views.system.yourChromeIsOpenQuit")));
    const none = el("p", { class: "hint", hidden: true }, t("views.system.noProfileOfYourChrome"));
    const use = el("input", { type: "checkbox", checked: true });
    const useRow = el("label", { class: "import-use" }, use, el("span", null, t("views.system.tasksUseItFromChrome")));
    const replaced = el("p", { class: "hint import-replaced", hidden: true }, t("views.system.itsSignInsAreReplaced"));

    const picked = (group) => group.querySelector("input:checked")?.value ?? null;

    function choice(group, value, title, sub, checked) {
      const input = el("input", { class: "visually-hidden import-radio", type: "radio", name: `${uid}-${group}`, value, checked });
      return el(
        "label",
        { class: "import-choice" },
        input,
        el("span", { class: "import-choice-text" }, el("span", { class: "import-choice-title" }, title), el("span", { class: "import-choice-sub" }, sub)),
        el("span", { class: "import-check", "aria-hidden": "true" }, icon("check")),
      );
    }

    function cookiesOf(source) {
      if (source.uncounted !== null) {
        return t("views.system.itsCookiesCouldNotBe");
      }
      return source.cookies === null ? t("views.system.chromeIsOpen") : tCount(source.cookies, "views.system.countCookie", "views.system.countCookies");
    }

    function paintSources() {
      const was = picked(sources) ?? options.sources[0]?.folder ?? null;
      sources.replaceChildren(...options.sources.map((source) => choice("from", source.folder, source.name, cookiesOf(source), source.folder === was)));
      none.hidden = options.sources.length > 0;
      quit.hidden = !options.chrome_open || options.sources.length === 0;
    }

    function paintTargets() {
      const was = picked(targets) ?? "";
      const source = options.sources.find((one) => one.folder === picked(sources));
      const fresh = choice("into", "", t("views.system.newProfile"), source === undefined ? t("views.system.madeForTheseSignIns") : t("views.system.namedNewName", { new_name: source.new_name }), was === "");
      targets.replaceChildren(
        fresh,
        ...options.targets.map((target) =>
          choice("into", target.name, profileLabel(target), target.signed_in ? t("views.system.holdsSignIns") : t("views.system.empty"), target.name === was),
        ),
      );
      const into = options.targets.find((target) => target.name === picked(targets));
      replaced.hidden = into === undefined || !into.signed_in;
      // A profile in use is used already.
      useRow.hidden = into !== undefined && into.name === options.in_use;
    }

    sources.addEventListener("change", paintTargets);
    targets.addEventListener("change", paintTargets);
    paintSources();
    paintTargets();
    const body = el(
      "div",
      { class: "import-chrome" },
      el("div", { class: "import-side" }, el("div", { class: "import-label" }, t("views.system.from")), sources, none),
      el("span", { class: "import-arrow", "aria-hidden": "true" }, icon("arrowRight")),
      el("div", { class: "import-side" }, el("div", { class: "import-label" }, t("views.system.into")), targets, replaced, useRow),
    );
    let watching = 0;
    const dialog = formDialog({
      title: t("views.system.importFromChrome"),
      size: "wide",
      description: t("views.system.copyTheSignInsOf2"),
      body: [quit, body],
      submitLabel: t("views.system.import"),
      valid: () => !options.chrome_open && picked(sources) !== null,
      returnFocus: importButton,
      onSubmit: async () => {
        const into = picked(targets);
        const target = options.targets.find((one) => one.name === into);
        const result = await api.post("/browser/chrome-import", {
          source: picked(sources),
          into: into === "" ? null : into,
          replace: target?.signed_in === true,
          use: !useRow.hidden && use.checked,
        });
        view = result.browser;
        if (!isDisposed()) {
          paint();
        }
        const label = profileLabel(view.profiles.find((one) => one.name === result.profile) ?? { name: result.profile, kind: "added" });
        toast("ok", t("views.system.copiedPartIntoLabelChecking", { part: tCount(result.cookies, "views.system.countCookie", "views.system.countCookies"), label }));
        // The check runs once the dialog is closed (the pre-push review of item 917): the import is made, and one that
        // Chrome cannot read is imported again from a dialog opened anew, which lists the profile and replaces it.
        attempt(async () => {
          const check = await api.post(`/browser/profiles/${encodeURIComponent(result.profile)}/check`, {});
          toast("ok", t("views.system.chromeReadsPartInLabel", { part: tCount(check.readable, "views.system.countCookie", "views.system.countCookies"), label }));
        });
        return true;
      },
    });
    // While your Chrome is open, the list is read again every few seconds, until it is quit or the dialog closes.
    watching = window.setInterval(() => {
      if (!options.chrome_open) {
        return;
      }
      api.get("/browser/chrome-import").then(
        (fresh) => {
          dialog.fail(null);
          options = fresh;
          paintSources();
          paintTargets();
          dialog.revalidate();
        },
        (error) => dialog.fail(error),
      );
    }, IMPORT_LOOK_MS);
    dialog.closed.then(() => window.clearInterval(watching));
  }

  async function clearProfile(profile, label) {
    const sure = await confirmDialog({
      title: t("views.system.clearLabel", { label }),
      message: t("views.system.itsSignInsTheData"),
      confirmLabel: t("views.system.clear"),
      danger: true,
      focusCancel: true,
    });
    if (sure) {
      await changeProfiles(api.post(`/browser/profiles/${encodeURIComponent(profile.name)}/clear`, {}), t("views.system.labelIsCleared", { label }));
    }
  }

  async function deleteProfile(profile, label) {
    const sure = await confirmDialog({
      title: t("views.system.deleteLabel2", { label }),
      message: t("views.system.theProfileGoesWithIts"),
      confirmLabel: t("views.system.delete"),
      danger: true,
      focusCancel: true,
    });
    if (sure) {
      await changeProfiles(api.del(`/browser/profiles/${encodeURIComponent(profile.name)}`), t("views.system.labelIsDeleted", { label }));
    }
  }

  function paintSizes() {
    const look = view.look;
    const chosen = look.fit_window ? "window" : `${look.viewport_width}x${look.viewport_height}`;
    // A size set by hand in the config file is shown as it is, among the others.
    const known = PAGE_SIZES.some((size) => size.id === chosen);
    const options = known ? PAGE_SIZES : [...PAGE_SIZES, { id: chosen, label: `${look.viewport_width} × ${look.viewport_height}` }];
    sizes.replaceChildren(...options.map((size) => el("option", { value: size.id }, size.label)));
    sizes.value = chosen;
    sizes.disabled = view.mode !== "own";
  }

  function paintZooms() {
    const chosen = view.look.zoom;
    // A zoom set by hand in the config file is shown as it is, among the others.
    const options = ZOOMS.includes(chosen) ? ZOOMS : [...ZOOMS, chosen].sort((a, b) => a - b);
    zooms.replaceChildren(...options.map((zoom) => el("option", { value: String(zoom) }, `${zoom}%`)));
    zooms.value = String(chosen);
    zooms.disabled = view.mode !== "own";
  }

  async function chooseSize(id) {
    const size = PAGE_SIZES.find((candidate) => candidate.id === id);
    if (size === undefined) {
      paintSizes();
      return;
    }
    await chooseLook(size.fit ? { ...view.look, fit_window: true } : { ...view.look, fit_window: false, viewport_width: size.width, viewport_height: size.height });
  }

  // How pages look is kept by the daemon, which lets go of Chrome so that it starts again with it; refused while a run
  // works, when the controls show again what holds.
  async function chooseLook(look) {
    let changed = null;
    try {
      changed = await api.post("/browser/look", look);
    } finally {
      if (!isDisposed()) {
        view = changed ?? view;
        paint();
      }
    }
    if (!isDisposed()) {
      toast("ok", t("views.system.savedForChromeSNext"));
    }
  }

  function paint() {
    modes.set(view.mode);
    enabled.paint();
    paintProfiles();
    paintSizes();
    appearance.choice.set(view.look.appearance);
    paintZooms();
    autoComputer.paint();
    raise.paint();
    screenInput.paint();
    paintPort();
    signInSetting.hidden = view.mode !== "own";
    signIn.disabled = view.signing_in;
    signingIn.hidden = !view.signing_in;
    if (signing && !view.signing_in) {
      toast("ok", t("views.system.chromeClosedTheSignIns"));
    }
    signing = view.signing_in;
    const portLabel = view.port === null ? "" : t("views.system.portPort", { port: view.port });
    const stands = attachStanding(view);
    facts.replaceChildren(
      entry("Chrome", view.chrome_running ? statusWord("running") : t("views.system.notRunning")),
      entry(t("views.system.remoteDebugging"), view.remote_debugging ? `on${portLabel}` : "off"),
      entry(t("views.system.dotSConnection"), stands === null ? (view.connected ? "connected" : t("views.system.notConnected")) : stands.word),
      entry(t("views.system.connectTimeout"), `${view.attach_timeout_s} s`),
    );
    standing.hidden = stands === null;
    if (stands !== null) {
      standing.className = stands.tone === "" ? "note attach-standing" : `note attach-standing ${stands.tone}`;
      standing.lastChild.textContent = stands.line;
    }
    steps.replaceChildren(
      copyStep(),
      el("li", null, t("views.system.chromeAsksOnceWhetherDot")),
      el(
        "li",
        null,
        t("views.system.chooseMyChromeAboveDot"),
        el(
          "details",
          { class: "error-details" },
          el("summary", null, t("views.system.anotherWay")),
          el("p", { class: "small muted" }, t("views.system.withChromeOpenRun"), el("code", { class: "mono" }, "dotx browser attach"), t("views.system.inTerminal")),
        ),
      ),
    );
  }

  // Read how Chrome stands now and paint it; false when the card is gone or the read failed, whose error it shows.
  async function read() {
    try {
      const found = await api.get("/browser");
      if (isDisposed()) {
        return false;
      }
      view = found;
    } catch (error) {
      if (!isDisposed()) {
        facts.replaceChildren(inlineError(error, () => attempt(load)));
      }
      return false;
    }
    paint();
    return true;
  }

  async function load() {
    if (await read()) {
      problem.hidden = true;
    }
    keepReading();
  }

  // With My Chrome the card reads again how Chrome stands while it is open, so a restart of Chrome, its Allow and the
  // connection show as they happen; so it does while the sign-in window is open, which the owner quits.
  function keepReading() {
    clearTimeout(polling);
    polling = setTimeout(async () => {
      if (isDisposed()) {
        return;
      }
      if (view !== null && (view.mode === "attach" || view.signing_in)) {
        await read();
      }
      keepReading();
    }, BROWSER_POLL_MS);
  }

  // Dot's own Chrome closes for the window the owner signs in in; when it is open the owner is asked first.
  async function openSignIn() {
    if (view === null || view.signing_in) {
      return;
    }
    if (view.connected) {
      const sure = await confirmDialog({
        title: t("views.system.closeDotSChrome"),
        message:
          t("views.system.dotSChromeIsOpen"),
        confirmLabel: t("views.system.closeAndOpen"),
      });
      if (!sure || isDisposed()) {
        return;
      }
    }
    signIn.disabled = true;
    let changed;
    try {
      changed = await api.post("/browser/sign-in", {});
    } catch (error) {
      if (!isDisposed()) {
        signIn.disabled = false;
      }
      throw error;
    }
    if (isDisposed()) {
      return;
    }
    view = changed;
    paint();
    keepReading();
  }

  async function choose(id) {
    if (view === null || id === view.mode) {
      return;
    }
    problem.hidden = true;
    waiting.hidden = id !== "attach";
    let changed;
    try {
      changed = await api.post("/browser/mode", { mode: id });
    } catch (error) {
      if (!isDisposed()) {
        waiting.hidden = true;
        modes.set(view.mode);
        complain(error.message);
        // The switch may have opened Chrome meanwhile: the facts say how it stands now.
        await read();
      }
      return;
    }
    if (isDisposed()) {
      return;
    }
    waiting.hidden = true;
    view = changed;
    paint();
    toast("ok", t("views.system.browsingWithLabel", { label: BROWSER_MODES.find((mode) => mode.id === view.mode).label }));
  }

  // What Dot says of the moment (the connection of your Chrome, the sign-in window, the wait for Allow, a refusal) stands
  // over the sections while it holds.
  const element = el(
    "div",
    { class: "set-sections" },
    el("div", { class: "set-notices" }, standing, signingIn, waiting, problem),
    setSection({ title: t("views.system.whereItBrowses"), body: setCard(enabled.element, browseWith, signInSetting) }),
    profileSetting,
    setSection({ title: t("views.system.howPagesLook"), body: setCard(sizeSetting, appearance.element, zoomSetting) }),
    setSection({ title: t("views.system.whileATaskWorks"), body: setCard(raise.element, autoComputer.element, screenInput.element) }),
    setSection({ title: t("views.system.letDotJoinYourChrome"), body: el("div", { class: "set-card card-pad" }, steps) }),
    advancedFold({
      title: t("views.system.advanced"),
      lead: t("views.system.forTroubleshootingHowChromeStands"),
      body: [el("div", { class: "card-pad" }, facts), portSetting],
    }),
  );
  return { element, load };
}

/** What Dot is called in the greeting of a new chat and at the head of a run, and what it calls you (item 72): both
 * preferences of this browser. */
function buildNameCard() {
  const owner = el("input", {
    class: "input name-input",
    type: "text",
    maxlength: String(OWNER_CHARS),
    autocomplete: "off",
    placeholder: shownOwner() || t("views.system.yourName"),
    value: ownerName(),
    "aria-label": t("views.system.yourName"),
  });
  owner.addEventListener("change", () =>
    attempt(async () => {
      const saved = await saveAssistant({ owner: owner.value.trim().slice(0, OWNER_CHARS) });
      owner.value = saved.owner;
      toast("ok", saved.owner === "" ? t("views.system.dotCallsYouByYour") : t("views.system.dotCallsYouOwner", { owner: saved.owner }));
    }),
  );
  owner.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      owner.blur();
    }
  });
  const input = el("input", {
    class: "input name-input",
    type: "text",
    maxlength: String(NAME_CHARS),
    autocomplete: "off",
    placeholder: "Dot",
    value: dotName(),
    "aria-label": t("views.system.name"),
  });
  input.addEventListener("change", () =>
    attempt(async () => {
      const typed = input.value.trim().slice(0, NAME_CHARS);
      const saved = await saveAssistant({ name: typed === "" ? "Dot" : typed });
      input.value = saved.name;
      toast("ok", t("views.system.dotAnswersToName", { name: saved.name }));
    }),
  );
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      input.blur();
    }
  });
  return section(
    t("views.system.name"),
    null,
    el(
      "div",
      { class: "card-pad stack" },
      el(
        "div",
        { class: "setting" },
        el("div", { class: "row" }, el("span", { class: "grow" }, t("views.system.whatDotIsCalled")), input),
        el("div", { class: "hint" }, t("views.system.usedInTheGreetingAnd")),
      ),
      el(
        "div",
        { class: "setting" },
        el("div", { class: "row" }, el("span", { class: "grow" }, t("views.system.whatDotCallsYou")), owner),
        el("div", { class: "hint" }, t("views.system.usedInTheGreetingGood")),
      ),
    ),
  );
}

/** Dot's own face (item 102), kept by the daemon for every browser: the face it wears and Change (item 1136), which
 * opens the picker and Save; the picker is made the first time it opens. */
function buildDotLookCard() {
  let picker = null;
  const face = el("span", { class: "dot-look-face" }, dotFace("idle"));
  const pickerSlot = el("div", { class: "card-pad stack", hidden: true });
  const change = el("button", { class: "btn sm", type: "button", "aria-expanded": "false" }, t("views.system.change"));
  const save = el("button", { class: "btn primary", type: "button" }, icon("check"), t("views.system.saveTheLook"));
  change.addEventListener("click", () => {
    const opening = pickerSlot.hidden;
    if (opening && picker === null) {
      picker = lookPicker({ look: lookOf(DOT_ID, null), uid: "dot" });
      pickerSlot.replaceChildren(picker.element, el("div", { class: "cluster end" }, save));
    }
    pickerSlot.hidden = !opening;
    change.textContent = opening ? t("views.system.close") : t("views.system.change");
    change.setAttribute("aria-expanded", String(opening));
  });
  save.addEventListener("click", () =>
    attempt(async () => {
      save.disabled = true;
      try {
        const record = await api.put(`/agents/${DOT_ID}/look`, picker.value());
        rememberLook(DOT_ID, record.look);
        face.replaceChildren(dotFace("idle"));
        toast("ok", t("views.system.dotSLookSaved"));
      } finally {
        save.disabled = false;
      }
    }),
  );
  const element = el(
    "section",
    { class: "card", "aria-label": t("views.system.dotSLook") },
    el("div", { class: "card-pad row dot-look-row" }, face, el("span", { class: "grow" }, t("views.system.dotSLook")), change),
    pickerSlot,
  );
  return { element, dispose: () => picker?.dispose() };
}

export function mountGeneral(root, ctx) {
  const look = buildDotLookCard();
  const voice = buildVoiceCard();
  const notifications = buildNotifications();
  ctx.head.setLead(t("views.system.whatDotIsCalledAnd"));
  root.append(
    buildNameCard(),
    look.element,
    notifications.element,
    buildDesktopAppCard(),
    buildComposerCard(),
    voice.element,
    buildChatCard(),
    buildReactionsCard(),
    buildDeveloperCard(),
    buildTokenCard(),
  );
  return () => {
    look.dispose();
    voice.dispose();
    notifications.dispose();
  };
}

/** Which Chrome the agent browses with. */
export function mountBrowser(root, ctx) {
  let disposed = false;
  const browser = buildBrowser(() => disposed, ctx.head);
  ctx.head.setLead(t("views.system.whichChromeDotUsesTo"));
  root.append(browser.element);
  attempt(browser.load);
  return () => {
    disposed = true;
  };
}

/** One of the three tiles at the head of System (item 564): what it is, a dot and a word that say how it stands, and a line
 * under them. `action` is a button at the right of its name. */
function systemTile(label, action) {
  const dot = el("span", { class: "set-dot", "aria-hidden": "true" });
  const word = el("strong", { class: "set-tile-word" });
  const line = el("div", { class: "set-tile-line" });
  const element = el(
    "div",
    { class: "set-tile", role: "group", "aria-label": label },
    el("div", { class: "set-tile-head" }, el("span", null, label), action),
    el("div", { class: "set-tile-value" }, dot, word),
    line,
  );
  return {
    element,
    /** `tone` is ok, warn or bad (anything else is grey); the word and the line say how it stands. */
    set(tone, text, under) {
      dot.dataset.tone = tone;
      word.textContent = text;
      line.textContent = under;
    },
  };
}

/** The daemon, its permissions, its emergency stop and its health checks. */
export function mountSystem(root, ctx) {
  let disposed = false;
  const refreshButton = el(
    "button",
    { class: "icon-btn set-tile-action", type: "button", title: t("views.system.readDotSStateAgain"), "aria-label": t("views.system.readDotSStateAgain"), onclick: () => attempt(refresh) },
    icon("refresh"),
  );
  const tiles = { daemon: systemTile("Dot", refreshButton), permissions: systemTile(t("views.system.permissions"), null), health: systemTile(t("views.system.health"), null) };
  tiles.daemon.set("", "Reading", "");
  tiles.permissions.set("", "Reading", "");
  tiles.health.set("", "Checking", "");
  const daemon = buildDaemon();
  const permissions = buildPermissions((lacking) => {
    if (lacking === null) {
      tiles.permissions.set("bad", "Could not read", "Read them again below");
      return;
    }
    tiles.permissions.set(lacking.length === 0 ? "ok" : "warn", lacking.length === 0 ? "All granted" : "Missing", lacking.length === 0 ? "Accessibility, input, screen capture" : lacking.join(", "));
  });
  const failsafe = buildFailsafe();
  const doctor = buildDoctor(
    () => disposed,
    (checks) => {
      if (checks === null) {
        tiles.health.set("bad", "Could not run", "Run them again below");
        return;
      }
      const summary = doctorSummary(checks);
      tiles.health.set(summary.tone, summary.word, summary.line);
    },
  );

  function paint(snapshot) {
    daemon.paint(snapshot);
    failsafe.paint(snapshot);
    const status = snapshot.status;
    if (status === null || snapshot.stream !== "live") {
      tiles.daemon.set("warn", snapshot.stream === "live" ? "Reading" : "Not answering", "");
    } else {
      tiles.daemon.set("ok", t("timeline.rowRunning"), `For ${duration(Math.max(0, Date.now() / 1000 - status.started_at))}`);
    }
  }

  ctx.head.setLead(t("views.system.whetherDotIsRunningWell"));
  // Off, developer mode (item 3020) leaves out the health and version details: the tiles, the health checks (which
  // then do not run) and the daemon's facts. The emergency stop, the permissions and going on after a restart stay.
  const developer = developerMode();
  root.append(
    el(
      "div",
      { class: "set-sections" },
      developer ? el("div", { class: "set-tiles" }, tiles.daemon.element, tiles.permissions.element, tiles.health.element) : null,
      failsafe.element,
      developer ? doctor.element : null,
      daemon.element,
      permissions.element,
      buildAbout(),
    ),
  );
  const stop = onChange(paint);
  paint(getSnapshot());
  attempt(refresh);
  attempt(permissions.load);
  if (developer) {
    attempt(doctor.run);
  }
  return () => {
    disposed = true;
    stop();
  };
}
