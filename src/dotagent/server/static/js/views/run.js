// One run as a conversation: the question, what Dot did about it, its answer, and the box to queue a message for after
// the run, steer it or follow up on it.

import { openGallery, revealGalleryOnOpen, saveGalleryBubble, takeGalleryReveal, showGalleryAnchor } from "../gallery.js";
import { actorFace, DOT_ID, dotFace, facesMove, liveFace, liven, setActorState, teamDuo } from "../actors.js";
import { agentList } from "../agentlist.js";
import { developerMode } from "../developer.js";
import { revealFind } from "../chatfind.js";
import { agentPanel } from "../agentpanel.js";
import { automationsPanel } from "../automations.js";
import { macStatsPanel } from "../macstats.js";
import { api, eventNotShown, follow, ONE_SHOT, query, readEventsTail, sharedGet, sse } from "../api.js";
import { historyOf } from "../cacherules.js";
import { dropChat, keepChat, keptChat } from "../datacache.js";
import { noteCopy } from "../linkfacts.js";
import { loadOutbox, viaOutbox } from "../outbox.js";
import { endRewind, rewindChat } from "../rewind.js";
import { createOutboxRows } from "../outboxrows.js";
import { GAP_EVENTS, longGap, TAIL_EVENTS, tailToAdd } from "../retryrules.js";
import { AUTO_COMPUTER, MASCOT, settingValue, WORK_TIME } from "../appearance/settings.js";
import { approvalCard, fromRecord, LEFT_IN_RUN } from "../approvals.js";
import { isChoiceQuestion } from "../choicecard.js";
import { createAsksDock } from "../asksdock.js";
import { messageText, readyToSend } from "../attachments.js";
import { backgroundWork } from "../background.js";
import { watchBotChats } from "../botchats.js";
import { createCapsule } from "../capsule.js";
import { AUTO_MODE, MESSAGE_MODES, runChoices } from "../choices.js";
import { composerButtons } from "../composerbuttons.js";
import { createComputer } from "../computer.js";
import { createMacScreen } from "../macscreen.js";
import { createCostCard } from "../cost.js";
import { createDetails } from "../details.js";
import { createDockBar } from "../dockbar.js";
import { createDockSheets } from "../docksheet.js";
import { CHAT_BOX_PX, composerFrame, keepDraft, modeCommands, moveDraft, NEW_CHAT_DRAFT } from "../composer.js";
import { createContextMeter } from "../contextmeter.js";
import { createContextPanel } from "../contextpanelview.js";
import { goalCheckNote, messageWords } from "../answerwords.js";
import { helperReportFrom } from "../helperreport.js";
import { reportNote } from "../reportnote.js";
import { clip, debounce, duration, el, modelName, OPEN_FILE_EVENT, setText, showFrom } from "../dom.js";
import { levelLabel } from "../efforts.js";
import {
  BACKGROUND_SOURCE,
  HELPER_REPORT_SOURCE,
  RESUME_SOURCE,
  WELCOME_SOURCE,
  WORK_ORDER_SOURCE,
  backgroundNote,
  earlierTurns,
  followsReaction,
  loadHistory,
  workOrderNote,
} from "../history.js";
import { dotName, faceState, faceStateAtEnd } from "../face.js";
import { icon } from "../icons.js";
import { createInspector } from "../inspector.js";
import { LOOP_HOW, LOOP_WORD, loopOf } from "../loops.js";
import { chatTasks } from "../tasks.js";
import { capsuleTasks, routedWords, unreadTasks } from "../taskwords.js";
import { splitQuote } from "../quotebutton.js";
import { createQueue } from "../queue.js";
import { recapSection } from "../recap.js";
import { ROUTINE_SOURCES } from "../routinewords.js";
import { pendingMessage, routineMessage, showDotReaction, showHeardWords, showMessageFiles, showMessagePicks, userMessage } from "../messages.js";
import { messageOutline } from "../outline.js";
import { chatLoading, errorPanel, panelFold, panelSection, switchRowSetting } from "../panels.js";
import { LAST_CHAT_KEY, openingOf, readPref, removePref } from "../prefs.js";
import { PAGE_ANSWER_EVENT } from "../pageframe.js";
import { PRODUCT_ASK_EVENT } from "../products.js";
import { planBubble, planContent, planHeadView, planStep, planTargets } from "../planbubble.js";
import { planAtEnd, planEnd } from "../planwords.js";
import { createReactions, REACTION_EVENTS } from "../reactions.js";
import { approvalLabel, heldChoice } from "../runmodes.js";
import { emptyBoxWords } from "../composershape.js";
import { messageKeys } from "../sending.js";
import { branchKeys, branchTarget, canBranch, originHref } from "../branchrules.js";
import { changesSection } from "../changes.js";
import { runChangesCard } from "../runchanges.js";
import { setupSection } from "../setup.js";
import { setStageCentred, setStageGlass, setStageTitle, setStageTools } from "../stage.js";
import { moreButton as menuButton } from "../menu.js";
import { createTalk } from "../talk.js";
import { createStageSize } from "../stagesize.js";
import { RUN_BACK_EVENT } from "../shell.js";
import { getSnapshot, onChange, onLifecycle, onLiveRead, breakToldAt, readFailed } from "../state.js";
import { createTimeline } from "../timeline.js";
import { waitCounts, waitsOnHelpers } from "../waitcounts.js";
import { createMascotHead, mascotState, typingShown } from "../mascot.js";
import { createWorkStatus } from "../workstatus.js";
import { attempt, choiceDialog, toast } from "../ui.js";
import { attemptWithFallback } from "../modelrefused.js";
import { MODEL_REFUSED, restartLine } from "../restartline.js";
import { t, tCount } from "../i18n.js";
import { stopReading } from "../voice.js";
import { keepChatLook, PAGE_READY_EVENT } from "../waiting.js";
import { applyChatWork, applyStoredWork, narrowOr, PHONE, setChatSteps, stepsShown, touchFirst } from "../layout.js";
import { followsAfterScroll, READER_MS, readerMovesUp } from "../followrules.js";
import { startingMode } from "../startmode.js";
import { isCheckTrouble, isPartial, isUnverified, shownStatus } from "../runoutcome.js";

const TERMINAL = new Set(["done", "failed", "cancelled"]);
// A delegated run's goal in the bar and the words of its pill (item 82).
const CRUMB_CHARS = 56;
const FOOT_WORDS = { done: t("run.footDone"), failed: t("run.footFailed"), cancelled: t("run.footCancelled") };
// The approval modes a delegated run's pill names, but for the default's, which needs none.
const NAMED_APPROVALS = new Set(["supervised", "auto", "yolo"]);
const NEAR_BOTTOM_PX = 140;
// What a pending message's files wait gives when the owner pressed its Cancel upload (item 2109).
const CANCELLED = "cancelled";
// What the reader does to move the conversation (item 2110), and the keys of it that are read.
const READER_EVENTS = ["wheel", "touchstart", "touchmove", "keydown"];
const READER_KEYS = new Set(["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "]);
// "/btw" or "/side" (the phone's same command) followed by the side question; the question may span lines.
const BTW_PATTERN = /^\/(?:btw|side)(?:\s+([\s\S]*))?$/i;
const TITLE_CHARS = 70;
const QUOTE_CHARS = 160;
// What cut a run off (agent/resume.py `CutOff`), as the line that offers to resume it says it (item 299).
/** @type {Record<string, import("../i18n.js").WordKey>} */
const CUT_OFF_LINES = {
  daemon_restarted: "resume.restarted",
  daemon_shutdown: "resume.shutdown",
  process_ended: "resume.processEnded",
  process_died: "resume.processDied",
};
const RESUME_WITHOUT_CUT = "resume.stopped";
// A run that finished with its work but whose end Dot could not confirm (items 2096 and 2249): nothing stopped it.
const RESUME_NOT_VERIFIED = "resume.notVerified";
// A run that ended partly done (item 2581): its answer stands, and what the owner asked for was not all delivered.
const RESUME_PARTIAL = "resume.partial";

/**
 * The words over Continue of a run that was not cut off: it asked the owner, it ended partly done, it ended not
 * verified, or it stopped.
 * @param {boolean} asked whether it ended on what only the owner can give
 * @param {string} status the run's stored status
 * @param {string | null | undefined} endReason why the run ended as the store keeps it
 * @returns {import("../i18n.js").WordKey}
 */
function resumeWordKey(asked, status, endReason) {
  if (asked) {
    return RESUME_WHEN_ASKED;
  }
  if (isPartial(status, endReason)) {
    return RESUME_PARTIAL;
  }
  return isUnverified(status, endReason) ? RESUME_NOT_VERIFIED : RESUME_WITHOUT_CUT;
}
// A run that ended on what only the owner can give (item 1061): what it asked stands above, in "What Dot needs from you".
const RESUME_WHEN_ASKED = "resume.asked";
// Edit from here (item 282): the dialog's line and the owner's two ways of rewinding.
const REWIND_MESSAGE = t("run.rewindMessage");
const REWIND_CHOICES = [
  { value: "revert", label: t("run.rewindRevert"), tone: "danger" },
  { value: "keep", label: t("run.rewindKeep"), tone: "primary" },
];
// Retry (item 1185): the same rewind, and the message sent again at once; the dialog's line and its two ways.
const RETRY_MESSAGE = t("run.retryMessage");
const RETRY_CHOICES = [
  { value: "revert", label: t("run.retryRevert"), tone: "danger" },
  { value: "keep", label: t("run.retryKeep"), tone: "primary" },
];
// A replayed run brings its question events in a burst: one refresh after it is enough.
const QUESTIONS_SETTLE_MS = 120;
// The tools whose results change a file the Changes section lists (item 368), and how long its read waits for more.
const CHANGING_TOOLS = new Set(["write_file", "edit_file"]);
const CHANGES_SETTLE_MS = 400;
// A helper that starts or ends reads the chat's agents again (item 227), once a burst of its events has settled.
const AGENTS_SETTLE_MS = 250;
// The events of a run that start or end it.
const RUN_ENDS = new Set(["run_queued", "run_finished"]);
// The moments of a helper the lifecycle stream tells: the rows of the helpers are read from the store once a burst of
// them has settled, whatever the run's own stream brought (item 285).
const HELPER_MOMENTS = new Set(["run_queued", "run_started", "run_finished"]);
const HELPERS_SETTLE_MS = 1500;
// How often the cost card is read again while the run works (its numbers come from a query over the run's events).
const COST_REFRESH_MS = 10_000;
// The newest runs of a chat read for its newest turn, its delegated runs listed among them (item 451).
const NEWEST_READ = 20;
// How long after a chat's last event the phone keeps it (item 1520): a run that writes for minutes is kept every so often
// and once it pauses, not at every word.
const KEEP_CHAT_AFTER_MS = 1500;

/** What a rewind did (item 282), said in a toast, and the files it left as they are, with why, in one of its own. */
function tellRewound(cut) {
  const back =
    cut.reverted.length === 0 ? t("run.wentBack") : tCount(cut.reverted.length, "run.wentBackFilesOne", "run.wentBackFilesMany");
  toast("ok", back);
  if (cut.left.length > 0) {
    const named = cut.left.map((edit) => `${edit.path} (${edit.reason})`).join("; ");
    toast("error", tCount(cut.left.length, "run.leftAsTheyAreOne", "run.leftAsTheyAreMany", { named }));
  }
}

function backLink() {
  return el("a", { class: "back", href: "#/runs" }, icon("arrowLeft"), t("run.backToChat"));
}

/**
 * Leave the page of the task `runId`, which a read of its page did not find: a chat that is gone (Dot started with an
 * empty store, the chat was deleted here, on another page or on the phone) is forgotten as the chat to open at, and New
 * chat opens in its place with a short toast (items 810 and 2183), where the page stood at "Task not found" with
 * nothing to do but go back. The toast says which: the chat Dot opened at (`opening`, `openingOf`), or another.
 */
function leaveGone(runId, opening) {
  const path = `/runs/${runId}`;
  if (readPref(LAST_CHAT_KEY) === path) {
    removePref(LAST_CHAT_KEY);
  }
  toast("info", opening.gone() ? t("run.lastGone") : t("run.gone"));
  location.replace(`${location.pathname}${location.search}#/runs`);
}

/**
 * Build the page of a loaded run and start following it. `history` is `loadHistory`'s `{ earlier, read }`, the runs of
 * the conversation before this one; `historyProblem` is the error that kept them from loading, or null. `readNow` says
 * that `detail` was read from the daemon by this open, not kept from an earlier one. Returns the function that stops
 * everything the page started.
 */
// The runs opened last, kept while the page lives (`{ detail, history, messages }`, the stream's messages so far), so
// that coming back to one (from a delegated run's page, say) draws it at once as it stood and follows its stream on
// from there, instead of an empty page that fills again as the whole stream is read once more. The kept `detail` is the
// run as it was loaded, brought up to its end when the run ends on the page (`onRunStatus`), so that a run that is over
// comes back at rest; one that was still at work has its state read again before it is drawn (item 446).
const KEPT_RUNS = 6;
const keptRuns = new Map();

function keepRun(runId, kept) {
  keptRuns.delete(runId);
  keptRuns.set(runId, kept);
  while (keptRuns.size > KEPT_RUNS) {
    keptRuns.delete(keptRuns.keys().next().value);
  }
}

// The sections of the panel only developer mode shows (item 3020): off, the panel, its list of sections and the ways
// that open them leave them out.
const DEVELOPER_SECTIONS = new Set(["lineage", "automations", "more", "macStats"]);

function showRun({ root, ctx, signal, detail, readNow, history, historyProblem, reload, kept }) {
  // The dock and the branch link need the same chat at opening. Read those parts together; the run's
  // own events are still read by its history/stream, and each panel can read by itself on an older daemon.
  const threadPath = `/threads/${encodeURIComponent(detail.run.thread_id)}`;
  const openingChat = readNow ? api.get(`${threadPath}/view?dock=true`, { signal }).catch(() => null) : null;
  const runId = detail.run.id;
  const developer = developerMode();
  let run = detail.run;
  ctx.onRunThread?.(runId, run.thread_id);
  let status = run.status;
  // Dot's face on Dot's own run; a delegated run wears the face of its own hue (item 83); a run of an agent wears the
  // agent's (item 86); a chat with a team wears the faces of its agents (item 610).
  const agent = detail.agent;
  const team = detail.team ?? null;
  const face =
    agent !== null
      ? actorFace(agent.id, faceState(status), agent.look)
      : run.parent_run_id !== null
        ? actorFace(run.id, faceState(status), null)
        : team !== null
          ? teamDuo(team, faceState(status))
          : dotFace(faceState(status));
  let model = run.model;
  // A run that a dotx command drives (`elsewhere`) works here too: its page follows it and its Stop asks that
  // command to stop it, but it takes no steer, and its browser is not shown or taken over from here.
  const elsewhere = detail.elsewhere;
  let active = detail.active || elsewhere;
  // The owner holds the run with a ✋ (item 586): it waits for what they write next, which is then sent to it at once, not
  // queued behind a run that waits for it.
  let holding = detail.holding === true;
  // The run was cut off (by the daemon, or by the end of its dotx command) and a new run can go on from where it
  // stopped; `cutOff` is how.
  let resumable = detail.resumable;
  let cutOff = detail.cut_off;
  // Whether the run's end said what it needs from the owner (its `run_finished` event's `needs`, item 1061).
  let asked = false;
  let finishedAt = run.finished_at;
  // The end of the run as the page read it when it opened, if it was over then (item 646): the end its stored events
  // replay is that one (a run's end event is never after its record's end), and the record, the bill and the changes
  // read at the open stand for it; an end that comes later, of a run that went on again, reads them anew.
  const endAtOpen = !active && TERMINAL.has(run.status) ? run.finished_at : null;
  // A chat opens at its newest message, whatever message it was left on (item 440; the owner's report of 2026-12-07,
  // item 2748, which ended item 2576's reading place).
  let following = true;
  let ticker = null;
  let costTicker = null;
  let scrollQueued = false;
  let answerNode = null;
  // From the answer's coming until the frame that lands the page on it, the way down is not offered: the page is about
  // to move there (item 274).
  let landing = false;
  // A run that is over when the page opens starts at the chat's foot, where its newest message stands (item 440).
  const openedFinished = !active;
  const seen = { steps: 0, input: 0, output: 0, calls: 0, failed: 0, compactions: 0, flagged: 0 };

  ctx.setTitle(clip(run.goal, TITLE_CHARS));

  // ---------------------------------------------------------------------------------------------- header
  // The run is stopped from the composer's send while the box is empty (item 120; item 2950 moved it to the live status
  // line, item 2982 brought it back), or from a delegated run's pill.
  function stopRun() {
    attempt(async () => {
      // The Stop of a chat with several tasks stops every one of them (item 2013, the owner's word of 2026-11-27); each
      // task's row has its own Stop.
      const many = tasksNow !== null && tasksNow.tasks.length > 0;
      const path = many ? `/threads/${tasksNow.chat_id}/stop` : `/runs/${runId}/cancel`;
      // With no link the Stop is kept and sent when the link is back, in order with what else was done (item 1523).
      const stopped = await viaOutbox({ kind: "stop", chat: run.thread_id, method: "POST", path, body: null }, () => api.post(path, null));
      tasks.refresh();
      if (stopped !== null && typeof stopped === "object" && "kept" in stopped) {
        return;
      }
      // The line and the bar over the composer say it stops until it has; the box keeps the focus for what comes next,
      // on a keyboard's device: on a touch screen a focus would bring the keyboard up over the conversation.
      workStatus.stopping();
      capsule.stopping();
      halting = true;
      paintDock();
      paintSend();
      if (!touchFirst()) {
        input.focus();
      }
    });
  }
  const resumeButton = el(
    "button",
    {
      class: "btn primary sm",
      type: "button",
      title: t("resume.hint"),
      onclick: () =>
        attempt(async () => {
          const next = await api.post(`/runs/${runId}/resume`, null);
          toast("ok", t("resume.continuing"));
          goOnAtNewest(next.id);
        }),
    },
    icon("arrowRight"),
    el("span", { class: "label" }, t("resume.continue")),
  );
  // Continue, for a run that was cut off, is a line above the composer (item 120) with the bolt of a restart and what
  // cut the run off (item 299).
  const resumeWords = el("span", { class: "grow" });
  const resumeLine = el("div", { class: "note resume-line restart-note", hidden: true }, icon("bolt"), resumeWords, resumeButton);
  // Restart on…, for a run whose model declined its task (item 1889): the owner picks the model; Dot moves to none.
  const refusedLine = restartLine({ onStarted: (next) => goOnAtNewest(next.id) });
  // A delegated run (item 82) names its parent in the bar as a breadcrumb, the parent's goal a link before its own, and
  // has a pill where the composer would be: the model, how long it took, whether its parent still works, the way back.
  // The pill is in the dock, so it stays at the window's foot as the conversation scrolls (item 244).
  const parentId = run.parent_run_id;
  // A phone's way back from a chat's page is the sidebar in place, never a page of chats to walk through; from a
  // delegated run it is the run that started it (item 401). The shell draws the button, the page says where it leads.
  window.dispatchEvent(new CustomEvent(RUN_BACK_EVENT, { detail: { to: parentId === null ? null : `#/runs/${parentId}` } }));
  const crumb = parentId === null ? null : el("a", { class: "stage-crumb", href: `#/runs/${parentId}` }, t("run.mainTask"));
  const crumbSep = parentId === null ? null : el("span", { class: "stage-sep", "aria-hidden": "true" }, "/");
  // Whose chat it is, named in the bar: the agent, the team (item 610) or Dot.
  const chatWith = agent !== null ? agent.name : team !== null ? team.name : dotName();
  // An agent's name opens its page (item 1234), where its role, schedules and what it learned are, as a messaging
  // app's name over a chat opens the chat's details.
  const stageName =
    parentId === null && agent !== null
      ? el("a", { class: "stage-name stage-name-link", href: `#/agents/${agent.id}`, title: t("run.agentDetails", { name: agent.name }) }, chatWith)
      : el("span", { class: "stage-name" }, parentId !== null ? clip(run.goal, CRUMB_CHARS) : chatWith);
  const footTime = el("span", null);
  const footParent = el("span", null, t("run.partOfAnother"));
  const footStop = el(
    "button",
    { class: "child-stop", type: "button", title: t("run.stopThis"), hidden: true, onclick: stopRun },
    icon("stop"),
    el("span", null, t("run.stop")),
  );
  const foot =
    parentId === null
      ? null
      : el(
          "div",
          { class: "child-foot-row" },
          el(
            "div",
            { class: "child-foot meta-facts" },
            el("span", null, run.effort === null ? modelName(run.model) : `${modelName(run.model)} ${levelLabel(run.effort)}`),
            NAMED_APPROVALS.has(run.approvals) ? el("span", null, approvalLabel(run.approvals)) : null,
            footTime,
            footParent,
            el("a", { href: `#/runs/${parentId}` }, t("run.openParent")),
            footStop,
          ),
        );

  /** The pill's time: how long the run has worked, or took, as it stands now. */
  function paintFoot() {
    if (foot === null) {
      return;
    }
    const seconds = Math.max((finishedAt ?? Date.now() / 1000) - run.created_at, 0);
    footTime.textContent = `${FOOT_WORDS[status] ?? t("run.footWorking")} ${duration(seconds)}`;
  }

  if (parentId !== null) {
    api
      .get(`/runs/${parentId}`)
      .then((parent) => {
        if (signal.aborted) {
          return;
        }
        crumb.textContent = clip(parent.run.goal, CRUMB_CHARS);
        crumb.title = parent.run.goal;
        footParent.textContent = parent.active ? t("run.parentWorking") : t("run.onItsOwn");
      })
      .catch((error) => console.warn("the parent run could not be loaded", error));
  }
  // A break that mends at once, as when the page comes back into view, says nothing (items 286 and 328); one that lasts
  // is told in the capsule over the composer, on every width, as DotNext's capsule tells it (items 1383 and 2024): no
  // note over the conversation. `showFrom` only sets and reads `hidden`, which here is whether the stream is told lost.
  let reconnecting = false;
  const showReconnecting = showFrom(
    {
      get hidden() {
        return !reconnecting;
      },
      set hidden(value) {
        reconnecting = !value;
        paintCapsule();
      },
    },
    breakToldAt,
  );
  // The stream of this run lost while Dot itself answers: the daemon's own outage is the line under the bar's (item 2043).
  let runStreamLost = false;
  function paintRunConnection(nextSnapshot) {
    showReconnecting(runStreamLost && nextSnapshot.stream === "live");
  }
  const stopRunConnection = onChange(paintRunConnection);
  signal.addEventListener("abort", stopRunConnection, { once: true });

  // ------------------------------------------------------------------------------------ details and plan
  // The recap heads the side panel (item 536): what the run did, does and waits for, in a few lines.
  // A turn that has no recap of its own yet shows the one of the chat's turn before it (item 650), so a new message
  // does not leave the panel empty.
  const recap = recapSection({ runId, earlierRunId: run.parent_run_id === null ? (history.earlier.at(-1)?.id ?? null) : null, signal });
  // What the run is made of (item 539), under the recap: the skills and MCP servers it can use, the files its chat
  // wrote, the pages and searches it read and the notes it saved. A row of Artifacts opens the Changes section, which the
  // inspector holds after the panel.
  let showChanges = () => undefined;
  // Whether the side panel is made (item 2173): the reads of a section of it ask it whether the section is shown.
  let panelReady = false;
  const context = createContextPanel({ onOpenChanges: () => showChanges() });
  // What this chat shows of the work, the first section of its panel as of DotNext's This chat sheet (item 1915): its own
  // "Show steps" over the choice of Settings › Appearance, kept by the chat; the page shows it while the chat is open.
  applyChatWork(run.thread_id);
  const showSteps = switchRowSetting({
    label: t("run.showSteps"),
    hint: t("run.showStepsHint"),
    read: () => stepsShown(run.thread_id),
    write: (shown) => setChatSteps(run.thread_id, shown),
    onToggled: () => showSteps.paint(),
  });
  showSteps.paint();
  const messagesSection = panelSection({ id: "run-messages", title: t("run.messages"), actions: null, body: showSteps.element });
  // What the chat's turns before this one used, read and remembered (item 650): the panel holds the whole chat's
  // context, from its start, under this run's own.
  if (run.parent_run_id === null && history.earlier.length > 0) {
    api
      .get(`/runs/${runId}/chat-context`)
      .then((view) => {
        if (!signal.aborted) {
          context.onEarlier(view.steps);
        }
      })
      .catch((error) => console.warn("the context of the chat's earlier turns could not be read", error));
  }
  const details = createDetails(run, parentId === null ? detail.title : null, agent, detail.keep_going, team);
  const planBody = el("div", { class: "plan-list" });
  const plan = panelSection({ id: "run-plan", title: t("run.plan"), actions: null, body: planBody });
  plan.element.hidden = true;

  // The plan as it stands, with how many of its steps are done: the Plan section, the capsule's part over the composer and
  // its popover (item 644) draw it.
  let planNow = { steps: [], targets: "", done: 0 };
  /** @type {ReturnType<typeof planBubble> | null} */
  let bubble = null;

  // The Plan section's head says how far the plan has come (item 203).
  function paintPlan(steps, targets) {
    const done = steps.filter((step) => step.status === "done").length;
    planNow = { steps, targets, done };
    paintCapsule();
    bubble?.paint(steps, targets, status);
    plan.setSummary(steps.length === 0 ? null : `${done}/${steps.length}`);
    // A run without a plan has no Plan section in the panel (item 2173).
    plan.element.hidden = steps.length === 0;
    if (steps.length === 0) {
      planBody.replaceChildren();
      return;
    }
    // The steps as the run left them (a step in progress when it failed or was stopped says so, item 2049). The native
    // replaceChildren writes a null as the text "null", so a plan without targets passes nothing for them.
    const end = planEnd(status);
    const shown = planAtEnd(steps, end);
    planBody.replaceChildren(
      planHeadView(shown, end),
      ...(targets === "" ? [] : [planTargets(targets)]),
      el("div", { class: "plan-timeline" }, ...shown.map(planStep)),
    );
  }

  function paintStats() {
    paintFoot();
    // The tick of a run that just ended stays for its moment; every other state follows the status.
    if (face.getAttribute("data-state") !== "done") {
      setActorState(face, faceState(status));
    }
    // The face lives while the run works (the owner's ask of 2026-11-27) and rests when it ends, waits on the owner or fails.
    liven(face, faceState(status) === "working", agent?.id ?? team?.id ?? run.id);
    details.paint({
      status,
      model,
      steps: Math.max(run.steps, seen.steps),
      calls: seen.calls,
      failed: seen.failed,
      compactions: seen.compactions,
      flagged: seen.flagged,
      input: Math.max(run.input_tokens, seen.input),
      output: Math.max(run.output_tokens, seen.output),
      finishedAt,
    });
  }

  // ----------------------------------------------------------------------------------------------- set up
  // How the run was set up (item 365): its notes and skills, its context budget, its tool groups, the model a step
  // went to. The conversation keeps none of these lines; the side panel lists them.
  const setup = setupSection();
  // The files the chat's runs wrote or created (item 368), in a tab of their own that counts them; read on arrival,
  // after each write or edit a run reports, and once the run ends.
  // What the run changed and its Undo (item 597) head the tab (item 841): a chat is a conversation, not an editor's
  // list under each answer. Its Review would open the tab it stands in, so it has none.
  const undoLine = runChangesCard({ runId, onReview: null, onUndone: () => refreshChanges() });
  const changes = changesSection({
    runId,
    onFiles: (files) => context.onFiles(files),
    head: undoLine.element,
  });
  const refreshChanges = debounce(() => attempt(changes.refresh), CHANGES_SETTLE_MS);
  const codingWorkBody = el("div", { class: "panel-records" });
  const codingWork = panelSection({ id: "coding-work", title: t("views.run.codingWorktree"), actions: null, body: codingWorkBody });
  codingWork.element.hidden = true;
  async function refreshCodingWork() {
    // Read only while the Changes section is in the panel (item 2173); read again as it comes back.
    if (!panelReady || !inspector.isShown("changes")) {
      return;
    }
    let work;
    try {
      work = await sharedGet(`/runs/${encodeURIComponent(runId)}/coding-work`, signal);
    } catch (error) {
      // A run deleted meanwhile (its chat deleted on another page or on the phone) says nothing here: the page's own
      // read of the run opens New chat in its place (item 2183), and a toast of the 404 stood over the page the reader went to.
      if (error.status === 404) {
        return;
      }
      throw error;
    }
    if (signal.aborted || work === null) {
      return;
    }
    const state = work.pr_state === "unverified" ? t("views.run.statusUnverified") : work.pr_state;
    codingWorkBody.replaceChildren(
      el("p", { class: "small" }, work.branch, " · ", work.head.slice(0, 12)),
      el("p", { class: "small muted" }, work.worktree),
      work.pr_url === null
        ? null
        : el("p", { class: "small" },
            el("a", { href: work.pr_url, target: "_blank", rel: "noopener noreferrer" }, t("views.run.pullRequest")), " · ", state,
            " · ", el("a", { href: `${work.pr_url}/files`, target: "_blank", rel: "noopener noreferrer" }, t("views.run.filesChanged"))),
      el(
        "details",
        null,
        el("summary", { class: "small" }, t("views.run.committedChangesFrom"), work.base.slice(0, 12)),
        el("pre", { class: "coding-work-stat" }, work.diff_stat || t("views.run.noCommittedChanges")),
      ),
      el("p", { class: "small muted" }, t("views.run.captured"), new Date(work.captured_at * 1000).toLocaleString()),
    );
    codingWork.element.hidden = false;
  }

  // ------------------------------------------------------------------------------------------------ cost
  // What the run cost and where (see cost.js): read on arrival, every COST_REFRESH_MS while it works, once at its end.
  const cost = createCostCard();

  // ------------------------------------------------------------------------------------------------ more
  // The side panel holds what a glance needs: the recap and what the run used, wrote, read and remembered (items 536 and
  // 539). The facts of the run (its model, its approvals, its work, its time, its mode and its id), how it was set up
  // and where its time went fold away under More, closed the first time (items 452 and 544); a line of the set-up that
  // warns is counted beside its title.
  // What the goal check made of the run's end (item 2130): the run's own business, here under More, never in its answer.
  const goalCheckWords = el("p", { class: "small muted" });
  const goalCheck = el("div", { class: "run-goal-check", hidden: true }, el("h4", { class: "small" }, t("run.goalCheck")), goalCheckWords);
  function paintGoalCheck(result) {
    const note = goalCheckNote(result);
    goalCheck.hidden = note === "";
    setText(goalCheckWords, note);
  }
  paintGoalCheck(run.result ?? "");
  const more = panelFold({
    id: "run-more",
    title: t("panel.more"),
    actions: null,
    body: el("div", { class: "run-more" }, details.element, goalCheck, setup.element, cost.element),
    openAtFirst: false,
  });

  function paintMore() {
    const warnings = setup.warnings();
    more.setSummary(warnings === 0 ? null : el("span", { class: "run-more-warning" }, icon("alert"), tCount(warnings, "run.warningOne", "run.warningMany")));
  }

  async function paintCost() {
    // A panel whose More the viewer hid reads no cost (item 2173); it is read again as More comes back.
    if (!panelReady || !inspector.isShown("more")) {
      return;
    }
    try {
      const costs = await api.get(`/runs/${runId}/stats`);
      if (!signal.aborted) {
        cost.paint(costs);
      }
    } catch (error) {
      console.warn("the cost of the run could not be read", error);
    }
  }

  // ------------------------------------------------------------------------------------------ questions
  // The questions the run left for you and went on without, while they are open; an answer carries the work on in
  // this conversation: into this run while it works, else into a new run on the thread, which the page opens once no
  // other question of this run is open here. A skip, or a decision the daemon refused, refreshes the page; once the
  // last question open here has closed, the page goes on at the chat's newer run if one started meanwhile (item 451).
  // What Dot asks of the owner stands at the composer's place (item 973): the cards of the conversation that wait for
  // an answer and the questions the run left. While the panel is open it takes the composer's place.
  const asks = createAsksDock();
  const questionCards = new Map();

  async function questionDecided(decided) {
    const lastAnswered = decided !== null && decided.status === "approved" && questionCards.size === 1;
    if (lastAnswered && !active) {
      const [newest] = await api.get(`/runs?thread_id=${encodeURIComponent(run.thread_id)}&limit=1`);
      if (newest !== undefined && newest.id !== runId) {
        goOnAtNewest(newest.id);
        return;
      }
    }
    await reconcile();
  }

  /** A choice card of the conversation answered here (item 2457): as the panel's last answer does, an answer given once
   * the run has ended carries the work on in a new run, which the page goes on at. */
  async function choiceAnswered(decided) {
    if (decided.status !== "approved" || active || questionCards.size > 0) {
      return;
    }
    const [newest] = await api.get(`/runs?thread_id=${encodeURIComponent(run.thread_id)}&limit=1`);
    if (newest !== undefined && newest.id !== runId) {
      goOnAtNewest(newest.id);
    }
  }

  /** `questions` are the stored questions the run left that are still open; a card that is there already stays as it is. */
  function paintQuestions(stored) {
    // A choice question asked while the run worked stands in the conversation as its choice card (item 2457).
    const questions = stored.filter((question) => !isChoiceQuestion(fromRecord(question)));
    const wereOpen = questionCards.size;
    const open = new Set(questions.map((question) => question.id));
    for (const [id, node] of questionCards) {
      if (!open.has(id)) {
        asks.drop(node);
        questionCards.delete(id);
      }
    }
    for (const question of questions) {
      if (!questionCards.has(question.id)) {
        const card = approvalCard({
          approval: fromRecord(question),
          heading: null,
          onSettled: (decided) => attempt(() => questionDecided(decided)),
          leftNote: LEFT_IN_RUN,
          onUseHere: null,
          actor: chatWith,
          chat: detail.run.thread_id,
        });
        questionCards.set(question.id, card.node);
        asks.add(card.node);
      }
    }
    // The last question open here closed, answered here or on another screen or skipped: the page goes on at the
    // chat's newer run if one started meanwhile (item 451), which it did not while a question stood.
    if (wereOpen > 0 && questionCards.size === 0) {
      catchUp();
    }
  }

  // ------------------------------------------------------------------------------------------------ dock
  // The shared frame (composer.js): Enter or ⌘Enter sends, as Settings › General chooses (never plain Return on a touch screen); "/", "@" and "#"
  // open the pickers the phone has (slash.js); what is typed and not sent is kept for this run.
  const frame = composerFrame({
    label: t("run.message"),
    boxLabel: t("run.messageFor", { name: agent !== null ? agent.name : dotName() }),
    placeholder: "",
    maxPx: CHAT_BOX_PX,
    // The dock shows no mode on Auto (item 495): a mode is named for the chat's next messages by its command.
    commands: modeCommands(MESSAGE_MODES, (id) => choices.setMode(id)),
    send: () => submit(),
    sendLabel: t("composer.followUp"),
    draftKey: runId,
    threadId: run.thread_id,
    filesRun: runId,
  });
  const { textarea: input, attachments, sendButton: send } = frame;
  // Dot's own chat (item 3009): not an agent's, a team's or a helper's, which wear their own faces.
  const withDot = agent === null && team === null && parentId === null;
  let lineNow = active ? "typing" : "over";
  // Dot's mascot in the middle of the bar, with its name and what it does now (item 3009, the owner's word of
  // 2026-12-09), unless Settings › General › Chat › Show Dot in chats turned it off.
  const showsMascot = withDot && settingValue(MASCOT) === "shown";
  const mascotHead =
    showsMascot
      ? createMascotHead(dotName(), mascotState(lineNow, input.value.trim() !== "", status), lineNow, facesMove())
      : null;
  // Three dots in Dot's bubble while the mascot is on and Dot is at its own work (item 3009); the live line stays.
  const typingBubble = withDot
    ? el("div", { class: "typing-bubble", "data-testid": "typing-bubble", "aria-hidden": "true", hidden: true }, el("span", { class: "typing-dots" }, el("span"), el("span"), el("span")))
    : null;
  /** The mascot and the typing bubble as the run, its end and the composer's words stand. */
  function paintMascot() {
    mascotHead?.show(mascotState(lineNow, input.value.trim() !== "", status), lineNow);
    const typing = typingShown(lineNow, showsMascot);
    if (typingBubble !== null && typingBubble.hidden === typing) {
      typingBubble.hidden = !typing;
    }
  }
  paintMascot();
  input.addEventListener("input", () => paintMascot());
  // How much of its context budget the run's last step filled (item 222), beside the send.
  const meter = createContextMeter({ frame: frame.element });
  send.before(meter.element);
  // The chat's queue (item 148), right above the composer: what cannot steer the run at work waits there (a message for
  // a run a Terminal command drives, one that waits for a free task, one that reached the run too late, item 2737) and
  // starts as the chat's next run once this one has ended done; the page follows it there. A message sent while the run
  // works steers it (item 2772).
  // What the queue and the commands at work say to a phone's capsule (item 1383), which draws them in place of the panes
  // over the composer.
  let queueNow = { count: 0, held: false, problem: false, sending: false };
  let runningNow = { count: 0, problem: false };
  const queue = createQueue({
    threadId: run.thread_id,
    initial: openingChat,
    frame,
    onSteered: (text) => holdMessage(text),
    onStarted: (startedRunId, afterRunId) => {
      if (afterRunId === runId) {
        goOnAtNewest(startedRunId);
      }
    },
    onEdit: () => {
      // The edit is made in the composer, which the queue's sheet covers on a phone.
      if (queue.editing() !== null) {
        sheets.close("queue", false);
      }
      syncControls();
    },
    onChange: (summary) => {
      queueNow = summary;
      paintCapsule();
    },
    onRouted: (routed) => tellRouted(routed),
  });
  // ⌘⇧Enter with the box empty sends the queue's next message into the run at work. Escape ends the edit of a queued
  // message. A key the box already took (a pick of the slash menu, or of an input method's composition) is left to it.
  input.addEventListener("keydown", (event) => {
    if (event.defaultPrevented || event.isComposing || event.keyCode === 229) {
      return;
    }
    if (event.key === "Enter" && event.shiftKey && (event.metaKey || event.ctrlKey) && active && queue.editing() === null) {
      event.preventDefault();
      if (input.value.trim() === "") {
        queue.steerFirst();
      }
    } else if (event.key === "Escape" && queue.editing() !== null) {
      event.preventDefault();
      queue.cancelEdit();
    }
  });
  // ------------------------------------------------------------------------- what a send does while the task works
  // A message to a task at work always steers it (item 2772, the owner's decision of 2026-12-07): the box shows no choice
  // of its own. Only a run a Terminal command drives takes no steer, so a message for it waits in the chat's queue, and
  // the placeholder and the send's name say so.
  // What a send that adds to the task leaves for the next task, said before it is sent: the choice for one message
  // (Ultrathink, Ultracode) and the picks (plugins, skills, Plan first) go with a message that starts a task. They are
  // not dropped: they wait in the box for the next message.
  const intentNoteWords = el("span", { class: "grow" }, t("intent.inapplicable"));
  const intentNote = el("div", { class: "note intent-note", hidden: true }, icon("info"), intentNoteWords);
  // A polite status region that stays in place, so that the note is said once as it comes.
  const intentStatus = el("div", { role: "status", class: "intent-status" }, intentNote);
  frame.head.append(intentStatus);

  // The note is painted once the run's choices it reads are made (their construction already tells of changes).
  let intentLive = false;

  function paintIntent() {
    if (!intentLive) {
      return;
    }
    const editing = queue.editing() !== null;
    const leftForNext = choices.value().once !== null || frame.picks.count() > 0;
    intentNote.hidden = !(active && !editing && run.parent_run_id === null && steers() && leftForNext);
    frame.head.hidden = intentNote.hidden;
  }

  /** Whether the box has words or files, as the phone's `hasContent` reads it: a message of files alone goes too. */
  function hasContent() {
    return input.value.trim() !== "" || attachments.count() > 0;
  }

  /** The way a message goes now: it steers the run at work, but for a run another process drives, which only queues. */
  function sendingWay() {
    return elsewhere ? "queue" : "steer";
  }

  /** The composer's one button (item 2664): Dot Next's rules decide its glyph and words, and the phone's way a message
   * goes is the way the page sends it. */
  function paintSend() {
    const buttons = composerButtons({
      hasContent: hasContent(),
      runActive: active && run.parent_run_id === null && !halting,
      followUp: sendingWay(),
      editing: queue.editing() !== null,
    });
    frame.setAction(buttons.primary);
    return buttons;
  }

  // The choices of the next follow-up (item 133): the mode, the model with its reasoning,
  // approvals and goal mode of the chat (item 199), which the daemon keeps as its first run started and as they are
  // chosen here, so that a reload, another browser or a run moved to a standby model leaves them as they are; a chat
  // from before has the open run's. The agent stays the chat's.
  const start = detail.choices ?? { mode: AUTO_MODE.id, model: run.model, effort: run.effort, speed: run.speed, approvals: run.approvals, goal_mode: run.goal_mode };
  // A level chosen while the chat follows the daemon's default model is that model's.
  const snapshot = getSnapshot();
  const levelModel = start.model ?? (snapshot.status === null ? "" : snapshot.status.models.main);
  const levels = new Map(start.effort === null ? [] : [[levelModel, start.effort]]);
  // Each choice made here is kept for the chat once the one before it was, as the choices are then: the last one made
  // is the one kept. The level is checked against the model's own, so the models are known first.
  let keeping = Promise.resolve();
  function keepChoices() {
    keeping = keeping.then(() =>
      attempt(async () => {
        await choices.ready();
        await api.patch(`/threads/${run.thread_id}`, { choices: choices.kept() });
      }),
    );
  }
  const choices = runChoices({
    frame,
    modes: MESSAGE_MODES,
    kept: {
      // A chat starts on Auto (item 2881): the mode of its run is no pick of the owner's, a Task kept before Auto (item
      // 495) reads as Auto, and a stored Share run is history, not a mode available to the next message.
      mode: startingMode(detail.choices),
      model: start.model ?? "",
      level: {
        // A level the model does not offer is not given: the daemon refuses it (item 116).
        read: (info) => {
          const level = levels.get(info.ref) ?? null;
          return level !== null && info.efforts.includes(level) ? level : null;
        },
        write: (info, level) => {
          if (level === null) {
            levels.delete(info.ref);
          } else {
            levels.set(info.ref, level);
          }
        },
      },
      speed: heldChoice(start.speed),
      approvals: heldChoice(start.approvals),
      goalMode: heldChoice(start.goal_mode),
      once: null,
    },
    optionsTitle: t("run.approvals"),
    more: () => [],
    onMode: () => input.focus(),
    onChange: () => {
      keepChoices();
      paintIntent();
    },
  });
  frame.options.append(choices.pills.mode, choices.pills.model, choices.pills.reasoning, choices.pills.options);
  // A change of the text or of the picks may arm what a send that adds to the task leaves for the next one.
  intentLive = true;
  const stopIntentWatch = frame.watchText(() => {
    paintIntent();
    paintSend();
  });
  const stopStatus = onChange(choices.sync);
  // The chat's commands at work (item 229), between the queue and the composer.
  const background = backgroundWork({
    threadId: run.thread_id,
    onChange: (summary) => {
      runningNow = summary;
      paintCapsule();
    },
  });
  // The tasks of a chat with several (item 2013): their rows over the composer and a capsule's segment on a phone.
  /** @type {import("../taskwords.js").ChatTasks | null} */
  let tasksNow = null;
  // The conversation, once drawn: a task's page hides New chat from here in it (item 2862), as the daemon refuses it there.
  /** @type {HTMLElement | null} */
  let drawnThread = null;
  // The chat's ⋯ menu (item 2744), made with the stage's tools below: a task's page has **Send to the chat** in it.
  /** @type {HTMLElement | null} */
  let chatMore = null;
  /** @type {(() => void) | null} */
  let paintChatMore = null;
  const tasks = chatTasks({
    threadId: run.thread_id,
    initial: openingChat,
    onChange: (info) => {
      tasksNow = info;
      drawnThread?.toggleAttribute("data-task", isTask());
      paintCapsule();
      paintChatMore?.();
    },
  });

  /** Whether this page is a task of another chat (a lane, item 1984), whose result **Send to the chat** sends there. */
  function isTask() {
    return tasksNow !== null && tasksNow.chat_id !== run.thread_id;
  }

  /** Send this task's newest result to the chat it is a task of (item 2759), and say whether it went or had gone before. */
  function sendResultToChat() {
    attempt(async () => {
      const sent = await api.post(`/threads/${run.thread_id}/send-result`, null);
      toast("ok", t(sent.status === "sent" ? "tasks.resultSent" : "tasks.resultAlreadySent", { chat: sent.chat_title }));
    });
  }

  // The chats of the bot (or the team) this chat is with (item 2722): a segment of the phone's capsule and the sheet it opens,
  // each chat a row with the bot's face, in place.
  const botChats = watchBotChats({
    threadId: run.thread_id,
    name: chatWith,
    face: () => (agent !== null ? actorFace(agent.id, "idle", agent.look) : team !== null ? teamDuo(team, "idle") : dotFace("idle")),
    onChange: () => {
      paintDock();
    },
  });

  /** Say where a message sent to a chat with several tasks went, with the way to it and Move (item 2013). */
  async function tellRouted(routed) {
    await tasks.refresh();
    const chatId = tasksNow?.chat_id ?? run.thread_id;
    const words = routedWords(routed, run.thread_id, chatId, tasks.titleOf(routed.thread_id));
    if (words === null) {
      return;
    }
    const open = () => {
      const task = tasksNow?.tasks.find((each) => each.thread_id === routed.thread_id);
      const target = routed.run_id ?? task?.run_id;
      if (target !== undefined) {
        goOn(`/runs/${target}`);
      }
    };
    toast("ok", words.text, words.move ? { label: t("tasks.move"), run: () => moveRouted(routed) } : words.open ? { label: t("tasks.open"), run: open } : null);
  }

  /** Move a message the router sent to the wrong task: to another task of the chat, or to a new one. */
  async function moveRouted(routed) {
    const others = (tasksNow?.tasks ?? []).filter((task) => task.thread_id !== routed.thread_id);
    const targetChoices = others.map((task) => ({ value: task.thread_id, label: tasks.titleOf(task.thread_id), tone: "plain" }));
    // A new task is no place for what started one already.
    if (routed.kind !== "new") {
      targetChoices.push({ value: "", label: t("tasks.newTask"), tone: "primary" });
    }
    const chosen = await choiceDialog({ title: t("tasks.moveTo"), message: "", choices: targetChoices });
    if (chosen === null) {
      return;
    }
    const body = { to_thread_id: chosen === "" ? null : chosen };
    await attempt(async () => {
      const moved = routed.message_id !== null ? await api.post(`/queue/${routed.message_id}/move`, body) : await api.post(`/runs/${routed.run_id}/move`, body);
      await tellRouted(moved);
    });
  }

  // The bar over the composer (items 297, 352, 360 and 401): the run's time, its helpers and the messages queued at its
  // left, and the way down at its right end, all in one pane of glass.
  const capsule = createCapsule({
    onWork: () => inspector.openSection("outcome"),
    // The helpers' part opens the Lineage, which only developer mode shows (item 3020); off, the part only tells.
    onHelpers: developer ? () => inspector.openSection("lineage") : null,
    onQueued: () => {
      queue.expand();
      queue.element.scrollIntoView({ block: "nearest" });
    },
  });
  const statusBar = el("div", { class: "status-bar", hidden: true }, capsule.element);
  // On a phone the line, the bar, the queue and the commands at work are not stacked over the composer (item
  // 1383): they are one capsule, `dockBar`, whose segments open the detail each pane showed in a sheet, one at a time. What
  // Dot asks stays its own card over the capsule. A computer's window keeps the panes.
  const sheets = createDockSheets();
  const dockBar = createDockBar({ onWork: () => inspector.openSection("outcome"), onEnd: () => goDown(), sheets });
  const dock = el("div", { class: "dock" }, statusBar, resumeLine, refusedLine.element, tasks.element, queue.element, background.element, asks.element, dockBar.element, frame.element, foot);
  sheets.add("queue", { anchor: dockBar.segment("queue"), title: () => t("dock.queueTitle"), adopt: queue.element, onOpen: () => queue.expand() });
  sheets.add("tasks", {
    anchor: dockBar.segment("tasks"),
    title: () => t("tasks.title"),
    adopt: tasks.element,
    onOpen: () => tasks.present(true),
    onClose: () => tasks.present(false),
  });
  sheets.add("running", { anchor: dockBar.segment("running"), title: () => t("dock.runningTitle"), adopt: background.element });
  sheets.add("helpers", { anchor: dockBar.segment("helpers"), title: () => t("run.helpers"), build: helpersSheet });
  sheets.add("chats", { anchor: dockBar.segment("chats"), title: () => t("dock.chats"), build: botChats.content });
  sheets.add("plan", {
    anchor: dockBar.segment("plan"),
    title: () => t("planbubble.plan"),
    build: () =>
      planContent({
        steps: planNow.steps,
        targets: planNow.targets,
        status,
        openTab: () => {
          sheets.close("plan");
          inspector.openSection("plan");
        },
      }),
  });
  // The plan over the composer (item 644): its part in the capsule opens it as a bubble above the dock.
  bubble = planBubble({ anchor: capsule.plan, frame: dock, onOpenTab: () => inspector.openSection("plan") });
  bubble.paint(planNow.steps, planNow.targets, status);

  // Steer messages that are sent but not read yet; each one leaves when the run reports reading it, at once while its
  // model is at a step, after the tool at work otherwise (item 509).
  const waitingMessages = [];
  const waitingList = el("div", { class: "stack tight", hidden: true });
  // A message on its way to start the chat's next run (`pendingMessage`), until the page of that run is open.
  const pendingPlace = el("div", { class: "pending-place" });

  function holdMessage(text) {
    const label = el("span", null, t("run.sending", { text: clip(text, QUOTE_CHARS) }));
    const node = el("div", { class: "note" }, icon("clock"), label);
    const entry = { text, node, label };
    waitingMessages.push(entry);
    waitingList.append(node);
    waitingList.hidden = false;
    return entry;
  }

  function releaseMessage(entry) {
    const at = waitingMessages.indexOf(entry);
    if (at !== -1) {
      waitingMessages.splice(at, 1);
    }
    entry.node.remove();
    waitingList.hidden = waitingList.childElementCount === 0;
  }

  function messageRead(text) {
    const entry = waitingMessages.find((candidate) => candidate.text === text);
    if (entry !== undefined) {
      releaseMessage(entry);
    }
  }

  function messagesMissed() {
    for (const entry of waitingMessages.splice(0)) {
      entry.node.className = "note warn";
      entry.label.textContent = t("run.endedBeforeRead", { text: clip(entry.text, QUOTE_CHARS) });
    }
  }

  // Side questions on their way; the answer itself arrives on the run's stream.
  function holdAside(question) {
    const node = el("div", { class: "note" }, icon("clock"), el("span", null, t("run.askingSide", { text: clip(question, QUOTE_CHARS) })));
    waitingList.append(node);
    waitingList.hidden = false;
    return () => {
      node.remove();
      waitingList.hidden = waitingList.childElementCount === 0;
    };
  }

  // "/btw <question>" asks on the side: the run keeps working and never sees the question. Several can be in flight.
  // The tokens of the answer count in the run's totals, read again once it is in (a finished run streams nothing more).
  function askAside(question) {
    input.value = "";
    input.dispatchEvent(new Event("input"));
    frame.autosize();
    const done = holdAside(question);
    attempt(() => api.post(`/runs/${runId}/btw`, { text: question })).finally(() => {
      done();
      reconcile();
    });
  }

  // True from the moment a message is on its way until the answer is in: Enter does not look at the disabled button,
  // so a second press must be refused here, or a follow-up would start two runs on one thread.
  let sending = false;
  const keys = messageKeys();
  // The model a message is sent on in place of the box's, when its refusal's button sends it on the default; null otherwise.
  let modelInstead = null;

  async function submit() {
    if (sending) {
      return;
    }
    // A message of files alone goes too (item 445): a pasted text or a picture sent without a word typed.
    const text = messageText(input.value, attachments);
    if (text === "") {
      input.focus();
      return;
    }
    if (queue.editing() !== null) {
      // The edit's files go as a new message's do: once uploaded, and none that failed (item 376).
      if (!readyToSend(attachments)) {
        return;
      }
      sending = true;
      send.disabled = true;
      try {
        await attempt(() => queue.saveEdit(text));
      } finally {
        sending = false;
        send.disabled = false;
      }
      return;
    }
    // A command is read from the words typed, not from a quote at the start of the box (item 1972).
    const typed = splitQuote(text).words.trim();
    const aside = BTW_PATTERN.exec(typed);
    if (aside !== null) {
      const question = (aside[1] ?? "").trim();
      if (question === "") {
        input.focus();
        return;
      }
      askAside(question);
      return;
    }
    if (LOOP_WORD.test(typed)) {
      await startLoop(typed);
      return;
    }
    // A message that starts the chat's next run goes while its files still upload (item 2109): they leave the box for its
    // bubble at once, and it goes the moment they are there. A steer and a queued message wait for them, as before.
    if (active && !readyToSend(attachments)) {
      return;
    }
    if (!active && attachments.failed()) {
      toast("error", t("attachments.removeTheFilesThatFailed"));
      return;
    }
    const heldAttachments = active ? null : attachments.setAside();
    sending = true;
    send.disabled = true;
    // A message sent by touch puts the keyboard away (item 2133), so the answer has the screen; a tap on the box brings
    // it back. With a pointer the box keeps the caret for the next message.
    if (touchFirst()) {
      input.blur();
    }
    // A message that starts the chat's next run is in the chat at once (item 1999): its bubble, "Pending" and the
    // agent's "Starting…", its words out of the box; a steer and a queued message have notes of their own.
    // Cancel upload stops the wait for the files: the message does not go, and its words and files are the box's again.
    let cancelUpload = () => {};
    const cancelled = new Promise((resolve) => {
      cancelUpload = () => resolve(CANCELLED);
    });
    const uploading = heldAttachments?.some((entry) => entry.state === "uploading") === true;
    const pending =
      heldAttachments === null
        ? null
        : { node: pendingMessage(text, attachments.sentTiles(heldAttachments), uploading ? () => cancelUpload() : null), words: frame.takeWords() };
    let went = false;
    if (pending !== null) {
      pendingPlace.append(pending.node);
      toEnd("smooth");
    }
    try {
      await attemptWithFallback(
        async () => {
          const files = heldAttachments === null ? attachments.ids() : await Promise.race([attachments.landed(heldAttachments), cancelled]);
          if (files === CANCELLED) {
            return;
          }
          pending?.node.querySelector(".pending-cancel")?.remove();
          if (files === null) {
            // A file did not go up: its chip, back in the box, says why.
            throw new Error(t("attachments.removeTheFilesThatFailed"));
          }
          const next = await deliver(text, files);
          went = true;
          if (heldAttachments !== null) {
            attachments.release(heldAttachments);
          }
          frame.clear();
          if (next !== null) {
            goOnAtNewest(next);
          } else {
            pending?.node.remove();
          }
        },
        async (fallback) => {
          modelInstead = fallback;
          try {
            await submit();
          } finally {
            modelInstead = null;
          }
        },
      );
    } finally {
      sending = false;
      send.disabled = false;
      // A send that did not go: its bubble goes, and its words and files are the box's again.
      if (pending !== null && !went) {
        pending.node.remove();
        frame.giveBack(pending.words);
        if (heldAttachments !== null) {
          attachments.putBack(heldAttachments);
        }
      }
    }
  }

  // "/loop 30m <message>" (item 281): the chat asks the message again on that rhythm, from a schedule of its own, until
  // it is stopped or a run of it ends it; the message itself goes now, as any message does.
  async function startLoop(text) {
    const loop = loopOf(text);
    if (loop === null) {
      toast("error", LOOP_HOW);
      input.focus();
      return;
    }
    if (!readyToSend(attachments)) {
      return;
    }
    const message = loop.message;
    const files = attachments.ids();
    sending = true;
    send.disabled = true;
    try {
      await attempt(async () => {
        await api.post(`/runs/${runId}/loop`, { every: loop.every, text: message });
        automations.refresh();
        const next = await deliver(message, files);
        frame.clear();
        if (next !== null) {
          goOnAtNewest(next);
        }
      });
    } finally {
      sending = false;
      send.disabled = false;
    }
  }

  // Whether a message sent while the run works goes to it at once rather than into the queue (item 2772): a run that a
  // dotx command drives takes no steer, every other does.
  function steers() {
    return !elsewhere;
  }

  // What a steer leaves for the next message, said: the run under way keeps its level and its tools, so an armed choice
  // for one message and the picks (item 318) wait, as the note over the box said before the send. The model picked in
  // the box is not the one the run works on: a steer cannot change it, and says so.
  function tellSteerKeeps() {
    const picked = choices.value().model;
    if (picked !== null && picked !== run.model) {
      toast("ok", t("intent.keepsModel", { model: modelName(run.model), picked: modelName(picked) }));
    }
  }

  // Send `text` with the files `files` (their ids) as the composer's send does: to the run under way while it works, or
  // into the queue where it takes no steer (`steers`), otherwise as the chat's next run, whose id is returned (null for
  // the others).
  async function deliver(text, files) {
    // A chat that may hold several tasks (item 2013), an agent's too (item 2131), sends every message through its queue,
    // which sends it where it belongs, as the phone does: a message that starts the chat's next run then starts there.
    const routes = !active && tasksNow !== null && tasksNow.cap > 1 && run.parent_run_id === null;
    if ((active && !steers()) || routes) {
      // The level is checked against the model's own, so the models are known first.
      await choices.ready();
      const chosen = choices.value();
      const body = {
        text,
        mode: chosen.mode,
        model: modelInstead ?? chosen.model,
        effort: chosen.effort,
        speed: chosen.speed,
        once: chosen.once,
        approvals: chosen.approvals,
        goal_mode: chosen.goal_mode,
        agent_id: run.agent_id,
        attachments: files,
        ...frame.picks.body(),
      };
      // With no link the message is kept under its key and sent once when the link is back (item 1523).
      const queued = { ...body, key: keys.of("queue", run.thread_id, body) };
      await viaOutbox(
        { id: queued.key, kind: "message", chat: run.thread_id, method: "POST", path: `/threads/${run.thread_id}/queue`, body: queued, text },
        () => queue.add(queued),
      );
      keys.sent();
      choices.sent();
      frame.picks.sent();
      return null;
    }
    // Steer goes through the router too (item 2441), as a queued message does: a message the router keeps here goes into
    // the run at work, and an unrelated one starts a task of its own, said as a routed message is. A queue held for the
    // owner and a delegated run take the steer straight to their run, as before.
    if (active && !holding && run.parent_run_id === null) {
      await choices.ready();
      const chosen = choices.value();
      const body = {
        text,
        mode: chosen.mode,
        model: modelInstead ?? chosen.model,
        effort: chosen.effort,
        speed: chosen.speed,
        approvals: chosen.approvals,
        goal_mode: chosen.goal_mode,
        agent_id: run.agent_id,
        attachments: files,
        steer: true,
      };
      const entry = holdMessage(text);
      const queued = { ...body, key: keys.of("queue", run.thread_id, body) };
      let view;
      try {
        view = await viaOutbox(
          { id: queued.key, kind: "message", chat: run.thread_id, method: "POST", path: `/threads/${run.thread_id}/queue`, body: queued, text },
          () => queue.add(queued),
        );
      } catch (error) {
        releaseMessage(entry);
        throw error;
      }
      keys.sent();
      const steered = view !== null && typeof view === "object" && typeof view.steered_run_id === "string";
      if (!steered) {
        // Kept for the link, routed elsewhere or queued: no word of it is on its way into this run. An armed choice for
        // one message and the picks were not sent with it, so they still wait for the next message.
        releaseMessage(entry);
        return null;
      }
      tellSteerKeeps();
      return null;
    }
    if (active) {
      // A steer joins the run under way, which keeps its level and its tools: an armed choice for one message and the
      // picks (item 318) wait for a message that starts a run, as the note over the box said before the send.
      tellSteerKeeps();
      const entry = holdMessage(text);
      const body = { text, attachments: files };
      const steered = { ...body, key: keys.of("steer", runId, body) };
      try {
        const sent = await viaOutbox(
          { id: steered.key, kind: "message", chat: run.thread_id, method: "POST", path: `/runs/${runId}/steer`, body: steered, text },
          () => api.post(`/runs/${runId}/steer`, steered),
        );
        // Kept for the link: the message is the outbox's row, not one sent to the run.
        if (sent !== null && typeof sent === "object" && "kept" in sent) {
          releaseMessage(entry);
        }
      } catch (error) {
        releaseMessage(entry);
        throw error;
      }
      keys.sent();
      return null;
    }
    // The level is checked against the model's own, so the models are known first.
    await choices.ready();
    const chosen = choices.value();
    const body = {
      goal: text,
      mode: chosen.mode,
      model: modelInstead ?? chosen.model,
      effort: chosen.effort,
      speed: chosen.speed,
      once: chosen.once,
      approvals: chosen.approvals,
      goal_mode: chosen.goal_mode,
      thread_id: run.thread_id,
      agent_id: run.agent_id,
      attachments: files,
      ...frame.picks.body(),
    };
    const started = { ...body, key: keys.of("run", body) };
    const next = await viaOutbox(
      { id: started.key, kind: "message", chat: run.thread_id, method: "POST", path: "/runs", body: started, text },
      () => api.post("/runs", started),
    );
    keys.sent();
    choices.sent();
    frame.picks.sent();
    // Kept for the link: the chat goes on at its next run once it is sent, whichever page learns of it first (`catchUp`).
    return next !== null && typeof next === "object" && "kept" in next ? null : next.id;
  }

  // Edit from here (item 282): the chat goes back to before the message of the run `past`, and the message
  // with its files goes to the composer of the run the chat ends with now, or of a new chat when none is left; the files
  // the runs taken out changed are taken back too when the owner chooses so.
  async function editFromHere(past) {
    const files = await choiceDialog({ title: t("run.editFromHere"), message: REWIND_MESSAGE, choices: REWIND_CHOICES });
    if (files === null) {
      return;
    }
    await attempt(async () => {
      const cut = await rewindChat(past.id, files);
      // In a box for good: the note of the rewind, kept in case the answer did not come, is no longer needed.
      keepDraft(cut.back_to ?? NEW_CHAT_DRAFT, { text: cut.text, files: cut.files });
      endRewind(past.id);
      tellRewound(cut);
      // A chat the rewind emptied leaves for a new one; one that keeps a run goes on at it.
      if (cut.back_to === null) {
        ctx.navigate("/runs");
      } else {
        goOn(`/runs/${cut.back_to}`);
      }
    });
  }

  // New chat from here (item 2862): a chat of its own made of this one up to the finished answer of the run `past`, opened at
  // once; this chat stays as it is. The call keeps the answer's key until it went through, so that a press sent again after a
  // failure makes one chat.
  const branching = branchKeys();
  async function newChatFrom(past) {
    if (isTask()) {
      return;
    }
    await attempt(async () => {
      const made = await api.post(`/threads/${encodeURIComponent(run.thread_id)}/branch`, { run_id: past.id, key: branching.of(past.id) });
      branching.done(past.id);
      ctx.navigate(branchTarget(made));
    });
  }

  // Retry (item 1185): the chat goes back to before the message of the run `past`, as Edit from here does (the files
  // the runs taken out changed taken back when the owner chooses so), and the message goes again with its files, with
  // the choices the composer holds, as the chat's next run or a new chat's first when no run is left.
  async function retry(past) {
    const files = await choiceDialog({ title: t("run.retryTitle"), message: RETRY_MESSAGE, choices: RETRY_CHOICES });
    if (files === null) {
      return;
    }
    await attempt(async () => {
      // The choices are read before the chat goes back (their read may reach the daemon for the models): a failure
      // there leaves the chat as it was.
      await choices.ready();
      const chosen = choices.value();
      const cut = await rewindChat(past.id, files);
      // From here the message is out of the chat: if anything fails before it is sent again, it waits in the box of
      // the run the chat ends with now, or a new chat's, as after Edit from here, and the failure is told. The note of the
      // rewind stays until the daemon has taken the message again (item 3073): a page put away or killed in between brings
      // it back to that box when it is next opened (`recoverRewinds`).
      try {
        tellRewound(cut);
        const body = {
          goal: cut.text,
          mode: chosen.mode,
          model: chosen.model,
          effort: chosen.effort,
          speed: chosen.speed,
          once: chosen.once,
          approvals: chosen.approvals,
          goal_mode: chosen.goal_mode,
          thread_id: cut.back_to === null ? null : cut.thread_id,
          agent_id: past.agent_id,
          attachments: cut.files.map((file) => file.id),
          // The run this message is sent again for, which the daily numbers count as a retry (item 2303).
          retry_of: past.id,
        };
        const next = await api.post("/runs", { ...body, key: keys.of("run", body) });
        keys.sent();
        choices.sent();
        endRewind(past.id);
        goOnAtNewest(next.id);
      } catch (error) {
        keepDraft(cut.back_to ?? NEW_CHAT_DRAFT, { text: cut.text, files: cut.files });
        endRewind(past.id);
        if (cut.back_to === null) {
          ctx.navigate("/runs");
        } else {
          goOn(`/runs/${cut.back_to}`);
        }
        throw error;
      }
    });
  }

  function syncControls() {
    // A run whose model declined its task is restarted on a model the owner picks, not continued on the one that
    // declined it (item 1889).
    // Nor is one that ended only for the goal check's own trouble (item 2981): its answer stands as a finished one.
    resumeLine.hidden = active || !resumable || run.end_reason === MODEL_REFUSED || isCheckTrouble(run.status, run.end_reason);
    refusedLine.paint(active ? { ...run, finished_at: null } : run);
    resumeWords.textContent =
      cutOff !== null
        ? t(CUT_OFF_LINES[cutOff])
        : !resumable
          ? ""
          : t(resumeWordKey(asked, run.status, run.end_reason));
    // A delegated run is not steered: its dock keeps the arrow down (item 96) and its pill, whose Stop stops it.
    const delegated = run.parent_run_id !== null;
    frame.element.hidden = delegated;
    dock.classList.toggle("dock-bare", delegated);
    // While a queued message is edited, the send saves it, and `/stop` stops nothing.
    const editing = queue.editing() !== null;
    frame.setStop(active && !delegated && !editing ? stopRun : null);
    // The button says what a press does, as the phone's does: Stop over an empty box, else the way the words go.
    paintSend();
    // A message that waits in the queue has the pills' choices as the next follow-up; the run under way keeps its own.
    choices.setWaiting(active);
    // The word in the box arms a choice for one message only where the send can carry it (item 259).
    choices.setWords(!editing && !(active && steers()));
    footStop.hidden = !active;
    // A run at work keeps its composer, and the Stop in it, under the panel of what it asks (items 973 and 2982; app.css).
    dock.classList.toggle("at-work", active);
    // Short enough for one line of a phone's composer, which holds about thirty characters (items 111 and 437). A run that
    // works keeps the box's own words, a messaging app's few words (items 833 and 2950): a message to it steers it. Only a
    // run on hold, or one another process drives, which only queues the message, says so.
    const working = holding
      ? narrowOr(t("intent.heldShort"), t("intent.held"))
      : steers()
        ? null
        : narrowOr(t("intent.queuePlaceholderShort"), t("intent.queuePlaceholder"));
    // What the at sign and the slash open is the box's tooltip.
    input.placeholder = active && working !== null ? working : emptyBoxWords(agent !== null ? agent.name : dotName(), agent !== null);
    keepLook();
    paintIntent();
    queue.setActive(active && !elsewhere);
    queue.setForeign(active && elsewhere);
    if (active && ticker === null) {
      // The run's figures, and the time of every delegated run that works (in the conversation and in the Lineage),
      // count on every second.
      ticker = setInterval(() => {
        paintStats();
        timeline.tick(Date.now() / 1000);
        agents.tick(Date.now() / 1000);
        paintCapsule();
      }, 1000);
      costTicker = setInterval(paintCost, COST_REFRESH_MS);
    } else if (!active && ticker !== null) {
      clearInterval(ticker);
      clearInterval(costTicker);
      ticker = null;
      costTicker = null;
    }
    paintCapsule();
  }

  function paintCapsule() {
    const { steps, done } = planNow;
    capsule.paint({
      status: active ? status : null,
      plan: steps.length === 0 ? null : { done, total: steps.length },
      helpers: timeline.helperStatuses(),
      released: timeline.helperReleased(),
      team: team !== null,
      waits: waitsOnHelpers(timeline.rootOpenCalls()),
      queued: queue.count(),
      reconnecting,
    });
    // The plan's bubble goes with its part: once the run no longer works, it is not left open over nothing (item 644).
    if (capsule.plan.hidden) {
      bubble?.close();
    }
    paintDock();
    paintBar();
  }

  // Stop was pressed and the run has not ended yet: the phone's capsule says it stops until it has.
  let halting = false;

  /** The phone's capsule over the composer (item 1383): the run's status, its helpers, and what the queue and the
   * commands at work told of themselves. */
  function paintDock() {
    if (!active) {
      halting = false;
    }
    const { steps, done } = planNow;
    dockBar.paint({
      status: active ? status : null,
      stopping: halting,
      reconnecting,
      plan: steps.length === 0 ? null : { done, total: steps.length },
      helpers: waitCounts(timeline.helperStatuses(), timeline.helperReleased()),
      team: team !== null,
      waits: waitsOnHelpers(timeline.rootOpenCalls()),
      queue: queueNow,
      running: runningNow,
      tasks: { open: tasksNow === null ? 0 : capsuleTasks(tasksNow.tasks), unread: tasksNow === null ? 0 : unreadTasks(tasksNow.tasks) },
      chats: { total: botChats.total(), attention: botChats.attention() },
    });
    sheets.repaint("helpers");
    sheets.repaint("chats");
    sheets.repaint("plan");
  }

  /** What the helpers' sheet holds: that the run waits on its subagents (or that they work on in the background), what
   * each does now, and the way to the Lineage and the Stop that the line over the composer had. */
  function helpersSheet() {
    const { waitedFor, letGo } = waitCounts(timeline.helperStatuses(), timeline.helperReleased());
    const lead =
      waitedFor > 0
        ? tCount(waitedFor, "capsule.waitOne", "capsule.waitMany")
        : team !== null
          ? tCount(letGo, "capsule.membersOne", "capsule.membersMany")
          : tCount(letGo, "capsule.backgroundOne", "capsule.backgroundMany");
    // Each by who works on it (item 2760): the face and the name, then the job and what it does now.
    const rows = timeline.helperNow().map((helper) =>
      el(
        "li",
        { class: "dock-helper" },
        el("span", { class: "child-face dock-helper-face" }, actorFace(helper.actor, "working", null)),
        el(
          "span",
          { class: "dock-helper-main" },
          el("span", { class: "dock-helper-title" }, helper.name),
          el("span", { class: "dock-helper-job" }, helper.job),
          el("span", { class: "dock-helper-now" }, helper.words),
        ),
      ),
    );
    return [
      el("p", { class: "dock-helpers-lead" }, lead),
      el("ul", { class: "dock-helpers" }, ...rows),
      el(
        "div",
        { class: "dock-helpers-actions" },
        developer
          ? el(
              "button",
              {
                class: "btn",
                type: "button",
                onclick: () => {
                  sheets.close("helpers");
                  inspector.openSection("lineage");
                },
              },
              t("capsule.details"),
            )
          : null,
        el(
          "button",
          {
            class: "btn danger",
            type: "button",
            onclick: () => {
              sheets.close("helpers");
              stopRun();
            },
          },
          t("capsule.stop"),
        ),
      ),
    ];
  }

  // The bar stands while one of its parts has something to say or the way down is offered in it (item 401).
  let jumpVisible = false;

  function paintBar() {
    statusBar.hidden = capsule.element.hidden && !jumpVisible;
  }

  // ------------------------------------------------------------------------------------------------ scroll
  // The way down (item 96): an arrow at the right end of the bar over the composer while the end, or the answer, is
  // below the window (item 401).
  const jump = el(
    "button",
    {
      class: "btn icon-only jump",
      type: "button",
      hidden: true,
      title: t("run.jump"),
      "aria-label": t("run.jump"),
      onclick: () => goDown(),
    },
    icon("arrowDown"),
  );
  statusBar.append(jump);

  /** The way down: to the answer once there is one, else to the end of the conversation. A computer's arrow in the bar and
   * a phone's round one beside the capsule do the same. */
  function goDown() {
    jumpVisible = false;
    jump.hidden = true;
    dockBar.setEnd(false, jump.title);
    paintBar();
    if (answerBelow()) {
      answerNode.scrollIntoView({ block: "start", behavior: "smooth" });
      return;
    }
    following = true;
    toEnd("smooth");
  }

  // What scrolls the conversation (item 352): on a phone the conversation itself, between the top bar and the composer,
  // which stay put (`html.chat-shell`, run.css); on a wider window the window, as before. The conversation's box is
  // known once it is built.
  let threadBox = null;
  // What holds the foot while a chat that opened settles (below, `settling`), and the end of that hold: the reader's own
  // wheel, finger, key or press, or the steps they open, moves the conversation from then on.
  let settling = null;
  function endHold() {
    settling?.disconnect();
  }
  // The button last pressed in the conversation (an answer's Show the steps, or the line of what the run does).
  let lastPressed = null;

  function scroller() {
    return PHONE.matches && threadBox !== null ? threadBox : document.scrollingElement;
  }

  /** Where what shows of the conversation ends, in the window's coordinates. */
  function seenEnd() {
    return PHONE.matches && threadBox !== null ? threadBox.getBoundingClientRect().bottom : window.innerHeight;
  }

  function toEnd(behavior) {
    const box = scroller();
    box.scrollTo({ top: box.scrollHeight, behavior });
  }

  function nearBottom() {
    const box = scroller();
    return box.clientHeight + box.scrollTop >= box.scrollHeight - NEAR_BOTTOM_PX;
  }

  /** Whether the answer's start is still below the window. */
  function answerBelow() {
    return answerNode !== null && answerNode.getBoundingClientRect().top > seenEnd();
  }

  /**
   * The button leads to the answer while its start is below the window, else to the end of the conversation. It shows
   * whenever the end is away from the window (item 1991, as on the phone): a reader who scrolled up in a chat that is over,
   * or past the start of a long answer, is offered the way back too; a live run's is the follow the reader left.
   */
  function paintJump() {
    const belowAnswer = answerBelow();
    const below = answerNode === null && active ? !following : belowAnswer || !nearBottom();
    // The arrow shows while the end, or the answer, is below the window and the answer is not on its way into view.
    const show = below && !landing;
    jumpVisible = show;
    jump.hidden = !show;
    const words = belowAnswer ? t("run.jumpAnswer") : t("run.jumpLatest");
    jump.title = words;
    jump.setAttribute("aria-label", words);
    dockBar.setEnd(show, words);
    paintBar();
  }

  // The reader leaves the end by scrolling up, not because the end moved on while a scroll of the page's own was on its
  // way: a scroll event that comes after the conversation grew reads as far from the end without the reader having
  // moved (item 274). Their own move up stops the follow at once, even a wheel's step from the end, and only the end
  // starts it again (item 2110, followrules.js): 140 px of "near the end" pulled a reader who scrolled up back down at
  // the next word.
  let lastScrollY = scroller().scrollTop;
  // When the reader's wheel, finger or key last moved the conversation, and where their finger last was.
  let readerAt = Number.NEGATIVE_INFINITY;
  let fingerY = 0;

  function distanceToEnd() {
    const box = scroller();
    return box.scrollHeight - box.clientHeight - box.scrollTop;
  }

  function onScroll() {
    const y = scroller().scrollTop;
    following = followsAfterScroll({
      following,
      distance: distanceToEnd(),
      movedUp: y < lastScrollY,
      byReader: performance.now() - readerAt < READER_MS,
    });
    lastScrollY = y;
    paintJump();
  }

  /** The reader's wheel, finger or key on the conversation: a move up stops the follow before the page has moved. */
  function onReader(/** @type {Event} */ event) {
    if (event.type === "touchstart" && event instanceof TouchEvent) {
      fingerY = event.touches[0]?.clientY ?? fingerY;
      return;
    }
    if (event.type === "keydown" && event instanceof KeyboardEvent && !READER_KEYS.has(event.key)) {
      return;
    }
    if (event.type !== "keydown" && !(event.target instanceof Node && main.contains(event.target))) {
      return;
    }
    readerAt = performance.now();
    endHold();
    let up = false;
    if (event instanceof WheelEvent) {
      up = readerMovesUp({ type: "wheel", deltaY: event.deltaY });
    } else if (event instanceof TouchEvent) {
      const y = event.touches[0]?.clientY ?? fingerY;
      up = readerMovesUp({ type: "touchmove", fingerDown: y - fingerY });
      fingerY = y;
    } else if (event instanceof KeyboardEvent) {
      const field = event.target instanceof Element && event.target.closest("input, textarea, select, [contenteditable]") !== null;
      up = readerMovesUp({ type: "keydown", key: event.key, inField: field });
    }
    if (up && following) {
      following = false;
      paintJump();
    }
  }

  function onGrow() {
    if (!following) {
      paintJump();
      return;
    }
    if (scrollQueued) {
      return;
    }
    scrollQueued = true;
    requestAnimationFrame(() => {
      scrollQueued = false;
      // The reader may have moved up since the frame was asked for (item 2110).
      if (!signal.aborted && following) {
        toEnd("auto");
      }
    });
  }

  function onAnswer(node, endRecord) {
    answerNode = node;
    // An end that carries no result keeps the note the record gave the panel.
    if (typeof endRecord.result === "string") {
      paintGoalCheck(endRecord.result);
    }
    context.onAnswer(node, endRecord);
    // An end under the reader's eyes is said once to a screen reader, as the line said the states before it.
    if (!openedFinished) {
      workStatus.announcer.textContent = t(endRecord.status === "done" ? "work.answered" : "work.ended");
    }
    // What the run changed on this Mac, with the way back (item 597), read as the answer comes, in the Changes section.
    undoLine.load();
    // The way to the steps is in the answer's foot, where the pointer rests (item 842), not a line of its own under it.
    // It starts from whether the steps are shown: the line may have shown them while the run worked (the review).
    const showingSteps = workStatus.shown();
    // Retry (item 1185) under the answer of a message of yours that the chat can go back to before; not under one that
    // waits on you (item 2130): its questions carry the work on, and Retry would ask again what it asked.
    if (retriable && endRecord.status !== "waiting") {
      node.querySelector(".answer-foot .answer-facts")?.before(
        el(
          "button",
          { class: "btn ghost sm icon-only answer-retry", type: "button", title: t("run.retry"), "aria-label": t("run.retry"), onclick: () => retry(run) },
          icon("refresh"),
        ),
      );
    }
    const facts = node.querySelector(".answer-foot .answer-facts");
    if (facts !== null) {
      facts.before(
        el(
          "button",
          { class: "btn ghost sm answer-steps", type: "button", "aria-pressed": String(showingSteps), onclick: () => workStatus.toggle() },
          showingSteps ? t("work.hideSteps") : t("work.showSteps"),
        ),
      );
      // The timeline the answer stands in says it offers its steps (run.css `data-answer-steps`), rather than run.css
      // asking with a `:has()` over the conversation, which cost every change of the page a style pass (item 2202).
      node.closest(".timeline")?.setAttribute("data-answer-steps", "");
    }
    if (openedFinished) {
      // A chat that is over when it opens starts at its foot, on the newest message (item 440).
      following = true;
      landing = true;
      requestAnimationFrame(() => {
        landing = false;
        if (!signal.aborted) {
          toEnd("auto");
          paintJump();
        }
      });
      return;
    }
    if (following) {
      following = false;
      landing = true;
      requestAnimationFrame(() => {
        landing = false;
        if (!signal.aborted) {
          node.scrollIntoView({ block: "start" });
          paintJump();
        }
      });
    }
  }

  // Only the newest refresh paints: events come in bursts, and an older answer that arrives last would put back what
  // changed since.
  let refreshes = 0;

  async function reconcile() {
    refreshes += 1;
    const mine = refreshes;
    try {
      const fresh = await api.get(`/runs/${runId}`, { signal });
      if (signal.aborted || mine !== refreshes) {
        return;
      }
      drawRecord(fresh);
      // Dot just said how the run stands: the copy kept for a return to this page, and the one the phone keeps, say so too.
      kept.detail = fresh;
      kept.verifiedAt = Date.now();
      keepChatSoon();
      paintCost();
    } catch (error) {
      // A page left while the read was on its way says nothing of it (item 1036): its 404, a chat deleted meanwhile,
      // stood as a toast over the page the reader had gone to.
      if (signal.aborted) {
        return;
      }
      // A run deleted since it was kept (its chat deleted on another page or on the phone) is not drawn as it stood:
      // the page is opened again, and opens New chat in its place (item 2183).
      if (error.status === 404) {
        keptRuns.delete(runId);
        dropChat(runId);
        reload();
        return;
      }
      readFailed("readFailed.task", error);
    }
  }

  /** Draw the run's record as read: its state, its questions and the rows of its helpers. */
  function drawRecord(fresh) {
    run = fresh.run;
    resumable = fresh.resumable;
    cutOff = fresh.cut_off;
    // A chat renamed since the page opened shows its new title in the Details (item 1101), and in the heading the
    // loading curtain is drawn from.
    if (parentId === null) {
      headingTitle.textContent = clip(fresh.title, TITLE_CHARS);
      details.retitle(fresh.title);
    }
    status = run.status;
    model = run.model;
    finishedAt = run.finished_at;
    paintStats();
    paintWorking();
    syncControls();
    paintQuestions(fresh.questions);
    // The rows of the delegated runs follow the store where the run's events did not bring them (item 285).
    timeline.settle(fresh.children, Date.now() / 1000);
  }

  // ----------------------------------------------------------------------------------------------- goes on
  // The chat goes on at another of its runs once, whichever way learns of it first (item 451): a message sent here, the
  // queue's next one, an answer, Continue, a rewind, or a run started in the chat from another screen.
  function goOn(target) {
    if (signal.aborted || location.hash === `#${target}`) {
      return;
    }
    // A call that is on is the chat's, not this run's: the next run's page takes it over (talk.js).
    talk?.carryOn();
    ctx.goOnAt(target);
  }

  // The chat goes on at a run of its own it just started, which is its newest: the next page is told so (`shownKey`),
  // so that a run the queue starts after it before that page has read the chat (a run that ends in a second) moves it
  // on as well, instead of leaving it on a run that looks opened from the sidebar.
  function goOnAtNewest(nextRunId) {
    if (!signal.aborted) {
      sessionStorage.setItem(shownKey, nextRunId);
    }
    goOn(`/runs/${nextRunId}`);
  }

  // A message sent to this chat from another screen (a phone, another window) starts its next run there, which this
  // page did not know of until it was opened again (item 451). A page that shows the chat's newest run goes on at the
  // newer one, as the screen it was sent from does: when a run of the chat is queued, and once the lifecycle stream is
  // back after a break (it replays nothing: a phone put away). What was typed here and not sent goes with it, as the
  // newer run's draft. A page whose run was not the chat's newest when it first read the chat stays where it is: an
  // earlier run opened from the sidebar's Activity (a question it left), from a link or by its
  // address, or a delegated run; and a page with a question its run left open stays until none is (the last one closed,
  // by an answer here or on another screen or a skip, it looks again). `newestKnown` is the chat's newest run as the
  // page last read it, null until then; `shownKey` keeps, in this tab, the run the page showed as the chat's newest
  // until it leaves it, so that a page the browser loads again (a phone's, put away) goes on from where it stood.
  const shownKey = `dot.chatShown.${run.thread_id}`;
  let newestKnown = sessionStorage.getItem(shownKey) === runId ? runId : null;

  async function catchUp() {
    if (run.parent_run_id !== null || sending || (newestKnown !== null && newestKnown !== runId)) {
      return;
    }
    let runs;
    try {
      runs = await api.get(`/runs?thread_id=${encodeURIComponent(run.thread_id)}&limit=${NEWEST_READ}`, { signal });
    } catch (error) {
      if (!signal.aborted) {
        readFailed("readFailed.chat", error);
      }
      return;
    }
    const newest = runs.find((each) => each.parent_run_id === null);
    if (signal.aborted || sending || newest === undefined) {
      return;
    }
    if (newestKnown === runId && newest.id !== runId) {
      // A question this run left stays answerable here while it is open: the answer to one starts the chat's next run,
      // and the page opens it once no other question of the run is open (questionDecided).
      if (questionCards.size > 0) {
        return;
      }
      moveDraft(runId, newest.id);
      goOnAtNewest(newest.id);
      return;
    }
    newestKnown = newest.id;
    if (newestKnown === runId) {
      sessionStorage.setItem(shownKey, runId);
    }
  }

  function onRunStatus(update) {
    const terminal = TERMINAL.has(update.status);
    if (!active && !terminal) {
      return;
    }
    status = update.status;
    // The plan follows the run's end: a step in progress when it failed or was stopped says so (item 2049).
    if (planNow.steps.length > 0) {
      paintPlan(planNow.steps, planNow.targets);
    }
    if (update.model !== null) {
      model = update.model;
    }
    if (terminal) {
      // The replayed end of a run that was over at the open: the record read then stands for it, its end among it.
      const replayed = endAtOpen !== null && update.endedAt !== null && update.endedAt <= endAtOpen;
      const endedAt = replayed ? endAtOpen : update.endedAt;
      // The tick is for an end that happens under the reader's eyes; a replayed end of a run opened later rests.
      if (active) {
        // The tick of a run only the goal check's own trouble failed is the tick of a finished one (item 2981).
        setActorState(face, faceStateAtEnd(shownStatus(update.status, update.endReason)));
      }
      liven(face, false, run.id);
      active = false;
      // The snapshot kept for a return to this page is of a run that is over: it draws at rest, and its replayed end
      // gives no tick.
      kept.detail = { ...kept.detail, active: false, elsewhere: false, run: { ...kept.detail.run, status: update.status, finished_at: endedAt } };
      computer.setActive(false);
      workStatus.setActive(false);
      messagesMissed();
      finishedAt = endedAt;
      paintWorking();
      syncControls();
      agents.repaint();
      if (!replayed) {
        reconcile();
        refreshChanges();
      }
    }
    paintStats();
    paintHeading();
    paintCapsule();
  }

  /** Under the heading's title: the agent, or Helper on a helper's page, and the model the run uses now. A phone's bar
   * shows it on a helper's page; a chat's names whom it is with instead (item 1101). */
  function paintHeading() {
    headingSub.textContent = `${parentId === null ? chatWith : t("run.helper")} · ${modelName(model)}`;
    keepLook();
  }

  // What a chat's own page shows in its bar and its composer, for the curtain of a phone that opens Dot on it again (item
  // 328); a helper's page has no composer.
  function keepLook() {
    if (ownsMessages) {
      keepChatLook(runId, stageName.textContent, headingTitle.textContent, headingSub.textContent, input.placeholder, mascotHead !== null);
    }
  }

  // The feet of the run's own messages (their time, a copy, a send again) wait for its answer (item 205).
  function paintWorking() {
    thread.classList.toggle("run-working", !TERMINAL.has(status));
    paintMascot();
  }

  // ------------------------------------------------------------------------------------------ assemble
  const layout = el("div", { class: "run-layout" });
  // A delegated run's page sends nothing: the run that delegated it wrote its goal, and its composer is hidden (item 96).
  const ownsMessages = run.parent_run_id === null;
  // A resumed run's goal is the one of the run above it; its timeline opens with how it resumed that run. The goal of a
  // run that tells of a command in the background is Dot's note (item 229). A run that follows up a reaction of yours
  // has no message of yours: the reaction's chip on the message reacted to says it (item 844).
  const noMessage = followsReaction(run) || run.source === RESUME_SOURCE || run.source === WELCOME_SOURCE;
  // A message of yours that the chat can go back to before: its answer has Retry (item 1185) as it has Edit from here.
  const retriable =
    ownsMessages &&
    run.rewindable &&
    !noMessage &&
    run.source !== BACKGROUND_SOURCE &&
    run.source !== WORK_ORDER_SOURCE &&
    run.source !== HELPER_REPORT_SOURCE;
  const goalMessage = noMessage
      ? null
      : run.source === BACKGROUND_SOURCE
        ? backgroundNote(run.goal)
        : run.source === HELPER_REPORT_SOURCE
          ? reportNote(helperReportFrom({}, run.goal))
          : run.source === WORK_ORDER_SOURCE
            ? workOrderNote(run.goal)
            : ROUTINE_SOURCES.has(run.source)
              ? routineMessage({ goal: run.goal, threadId: run.thread_id })
              : userMessage({
                  text: messageWords(run.goal),
                  sentAt: run.created_at,
                  files: [],
                  editFromHere: ownsMessages && run.rewindable ? () => editFromHere(run) : null,
                  id: `u:${run.id}`,
                });
  const actorName = agent !== null ? agent.name : dotName();
  // The width of the panel (item 109): chosen on Dot's computer or dragged on the handle beside the panel.
  const stage = createStageSize({ layout });
  const computer = createComputer({
    runId,
    active: detail.active,
    elsewhere,
    held: detail.held,
    name: actorName,
    sizes: stage.chooser,
    onPreviewStart: () => {
      if (active && !elsewhere && settingValue(AUTO_COMPUTER) === "shown") {
        inspector.peekSection("computer");
      }
    },
    onPreviewEnd: () => inspector.endPeek(),
  });
  // The agents of the chat: the runs its runs handed work to (item 227), under who the chat is with and how it is set
  // (item 846), Dot or one of your agents, as a messaging app's panel shows the contact.
  // The Lineage (item 1332): the task that leads and its subagents that work, with the fold of the ones that ended.
  const agents = agentList({
    threadId: run.thread_id,
    helper: (id) => timeline.helper(id),
    lead: { id: run.id, goal: run.goal, actor: agent !== null ? agent.id : run.parent_run_id === null ? "dot" : run.id, since: run.created_at, state: () => status },
    onOpenAgents: () => inspector.openSection("lineage"),
  });
  // The schedules and loops of this chat (item 1334), read while their section is in the panel.
  const automations = automationsPanel({ threadId: run.thread_id });
  const macStats = macStatsPanel();
  const lineage = agents.lineage({ compact: false });
  const withAgent = agentPanel({ agent });
  const withSection = panelSection({ id: "run-agent", title: t("run.agent"), actions: null, body: withAgent.element });
  // Dot's computer stands in the panel once it works (item 401); the Mac's screen, live whenever its section is in
  // sight (item 1322), is a section the viewer turns on.
  const macScreen = createMacScreen();
  let screenContent = detail.held;
  function paintScreen() {
    computer.element.hidden = !screenContent;
  }
  // The side panel (item 84) as one card of sections (item 2173), each one the viewer may hide or move: what came of
  // the task first (its answer's files, how it ended), then the recap, the plan, the Lineage and the Automations, the
  // changes and what the run made, read and remembered, who the chat is with, Dot's computer and the Mac's screen, the
  // facts and cost under More. The run's state is the top bar's face; no card at the
  // head of the conversation (item 113). The conversation's files open from their chips and paths in it.
  // The file beside the conversation stays as the chat goes on at its next run (a message sent, an answer that came;
  // item 406): the browser's tab keeps it by the thread, and the next run's page shows it again as it opens.
  const fileKey = `dot.panelFile.${run.thread_id}`;
  const [results, outcome] = context.head;
  const [reading, made, skills, memory] = context.rest;
  const allSections = [
      { id: "messages", label: t("run.messages"), shownAtFirst: true, nodes: [messagesSection.element] },
      { id: "outcome", label: t("panelSections.outcome"), shownAtFirst: true, nodes: [results, outcome] },
      { id: "recap", label: t("panel.recap"), shownAtFirst: true, nodes: [recap.element] },
      { id: "plan", label: t("run.plan"), shownAtFirst: true, nodes: [plan.element] },
      { id: "lineage", label: t("lineage.title"), shownAtFirst: true, nodes: [lineage.element] },
      { id: "automations", label: t("automations.title"), shownAtFirst: true, nodes: [automations.element] },
      { id: "changes", label: t("tabs.changes"), shownAtFirst: true, nodes: [codingWork.element, changes.element] },
      { id: "sources", label: t("panel.sources"), shownAtFirst: true, nodes: [reading] },
      { id: "made", label: t("panel.changed"), shownAtFirst: true, nodes: [made] },
      { id: "skills", label: t("panel.skills"), shownAtFirst: true, nodes: [skills] },
      { id: "memory", label: t("panel.memory"), shownAtFirst: true, nodes: [memory] },
      { id: "agent", label: t("run.agent"), shownAtFirst: true, nodes: [withSection.element] },
      { id: "computer", label: t("computer.dotSComputer"), shownAtFirst: true, nodes: [computer.element] },
      { id: "macScreen", label: t("screen.mac"), shownAtFirst: false, nodes: [macScreen.element] },
      { id: "more", label: t("panelSections.more"), shownAtFirst: true, nodes: [more.element] },
      { id: "macStats", label: t("macStats.title"), shownAtFirst: true, nodes: [macStats.element] },
  ];
  const inspector = createInspector({
    layout,
    sections: allSections.filter((section) => developer || !DEVELOPER_SECTIONS.has(section.id)),
    // The sections developer mode hides keep their saved place and choice (item 3020).
    leftOut: allSections.filter((section) => !developer && DEVELOPER_SECTIONS.has(section.id)),
    screensIn: "computer",
    onFile: (source) => {
      if (source === null) {
        sessionStorage.removeItem(fileKey);
      } else {
        sessionStorage.setItem(fileKey, JSON.stringify(source));
      }
    },
    // A section hidden from the panel reads nothing: the Automations stop their reads, the cost and the coding work
    // are read again as they come back.
    onShown: (id, shown) => {
      if (id === "automations") {
        if (shown) {
          automations.start();
        } else {
          automations.stop();
        }
      } else if (shown && id === "more" && panelReady) {
        paintCost();
      } else if (shown && id === "changes" && panelReady) {
        attempt(refreshCodingWork);
      }
    },
  });
  panelReady = true;
  showChanges = () => inspector.openSection("changes");
  // The status of a phone's capsule opens the panel: it says whether it is open.
  const panelWatch = new MutationObserver(() => dockBar.setWorkOpen(inspector.element.dataset.open === "true"));
  panelWatch.observe(inspector.element, { attributes: true, attributeFilter: ["data-open"] });
  paintScreen();

  /** Read the chat's agents again; their tab counts them, and so does a phone's bar. */
  async function paintAgents() {
    try {
      const count = await agents.refresh();
      if (!signal.aborted) {
        // The button opens the Lineage, which only developer mode shows (item 3020).
        helpersButton.hidden = count === 0 || !developer;
        setText(helpersCount, String(count));
      }
    } catch (error) {
      if (!signal.aborted) {
        agents.fail(t("run.agentsFailed", { problem: error.message }));
      }
    }
  }

  // A helper that starts or ends changes the list; the events of one moment are read as one.
  const agentsChanged = debounce(() => paintAgents(), AGENTS_SETTLE_MS);
  // A file a message carries, or one the conversation names, takes the panel (item 195).
  layout.addEventListener(OPEN_FILE_EVENT, (event) => {
    event.stopPropagation();
    inspector.showFile(event.detail, event.target);
  });
  // The reactions of the chat on Dot's messages (item 586): read once the page stands, and again when the daemon tells that
  // one was put or taken back, here or on another screen.
  const reactions = createReactions({ threadId: run.thread_id, signal, initial: openingChat });
  const questionsChanged = debounce(() => reconcile(), QUESTIONS_SETTLE_MS);
  const timeline = createTimeline({
    // What is answered here with no link is kept under this chat, in order with what else is done in it (item 1523).
    chat: run.thread_id,
    rootRunId: runId,
    actorId: agent !== null ? agent.id : run.parent_run_id === null ? "dot" : run.id,
    startedAt: run.created_at,
    // A run that was at work when the page opened ends under the reader's eyes; one that had ended is read again.
    revealing: () => active,
    onGrow,
    onPlan: paintPlan,
    onStats: ({ step, input: inputTokens, output: outputTokens }) => {
      seen.steps = Math.max(seen.steps, step);
      seen.input += inputTokens;
      seen.output += outputTokens;
      paintStats();
      if (step > 0) {
        meter.setUsed(inputTokens);
      }
    },
    onScaffold: (scaffold) => meter.setBudget(scaffold),
    onSetup: (line) => {
      setup.add(line);
      paintMore();
    },
    onCalls: ({ calls, failed }) => {
      seen.calls = calls;
      seen.failed = failed;
      paintStats();
    },
    onTool: (call) => context.onTool(call),
    onMemory: (change) => context.onMemory(change),
    onCompacted: ({ count, flagged }) => {
      seen.compactions = count;
      seen.flagged = flagged;
      paintStats();
    },
    onRunStatus,
    onAnswer,
    onImage: (name) => {
      screenContent = true;
      paintScreen();
      inspector.addImage(name);
    },
    onQuestionLeft: questionsChanged,
    // A hand-off of a browser step offers to use the page from this screen (item 475).
    onUseHere: () => computer.useHere(),
    actor: chatWith,
    onAsk: (node) => asks.hold(node),
    onAnswered: (node) => asks.release(node),
    onHeld: (held) => {
      computer.setHeld(held);
      if (held) {
        screenContent = true;
        paintScreen();
      }
    },
    onBrowserStep: () => {
      screenContent = true;
      paintScreen();
      computer.notePage();
      screenButton.hidden = false;
    },
    onGoalFiles: goalMessage === null ? null : (files) => showMessageFiles(goalMessage, files),
    onGoalPicks: goalMessage === null ? null : (picks) => showMessagePicks(goalMessage, picks),
    // Dot's reaction stands on the latest message of yours to the run as the event comes (item 664): its own or one you
    // sent it since; a run that follows up a reaction of yours has none of its own (item 844), and the turns before keep
    // theirs as they were, as they do once the page is read again.
    onDotReaction: (reaction) => {
      const sent = threadBox?.querySelectorAll(".run-thread > .timeline .user-message") ?? [];
      const mine = sent.length > 0 ? sent[sent.length - 1] : goalMessage?.classList.contains("user-message") ? goalMessage : null;
      if (mine !== null) {
        showDotReaction(mine, reaction);
      }
    },
    reactions,
    onReactionHold: (held) => {
      holding = held;
      syncControls();
    },
    branchOf: (answerId) => (run.parent_run_id === null ? () => newChatFrom({ id: answerId }) : null),
  });
  // The line of what the run does now, for a reader who chose it over the steps (item 663; run.css shows it then).
  const workStatus = createWorkStatus({
    rootRunId: runId,
    active,
    queued: status === "queued",
    face: actorFace(agent !== null ? agent.id : run.parent_run_id === null ? "dot" : run.id, "working", null),
    startedAt: run.created_at,
    showTime: () => settingValue(WORK_TIME) === "shown",
    onActivity: (activity) => {
      lineNow = activity;
      paintMascot();
    },
    // "Messages only" shows no step (item 2128): the line opens the chat's panel, whose Show steps shows them.
    onOpen: () => inspector.openSection("messages"),
    // The waiting line's Details (item 1909, as the phone's WaitingLine opens the run's own): the panel's Outcome.
    onDetails: () => inspector.openSection("outcome"),
    onToggle: (shown) => {
      // The steps open or fold above what was pressed: it stays where the reader's finger is, and the conversation
      // moves around it (the owner's word: Show the steps threw the chat up). The press is the line or an answer's
      // button; iOS gives neither the focus, so the last one pressed in the conversation is read.
      // The browser's own scroll anchoring (Chrome's; Safari has none) is put off for the move, which would count it
      // twice.
      endHold();
      const anchor = lastPressed?.isConnected ? lastPressed : workStatus.element;
      const box = scroller();
      const anchoring = box.style.overflowAnchor;
      box.style.overflowAnchor = "none";
      const before = anchor.getBoundingClientRect().top;
      threadBox?.classList.toggle("steps-shown", shown);
      const moved = anchor.getBoundingClientRect().top - before;
      if (moved !== 0) {
        box.scrollTop += moved;
      }
      requestAnimationFrame(() => {
        box.style.overflowAnchor = anchoring;
      });
      for (const button of threadBox?.querySelectorAll(".answer-steps") ?? []) {
        setText(button, shown ? t("work.hideSteps") : t("work.showSteps"));
        button.setAttribute("aria-pressed", String(shown));
      }
    },
  });
  const problem =
    historyProblem === null
      ? null
      : el("div", { class: "note warn" }, icon("alert"), el("span", null, t("run.historyFailed", { problem: historyProblem.message })));
  // Dot's face and name, or a delegated run's breadcrumb, name the page in the top bar (item 78), and the side panel's
  // switch is the bar's one tool (item 120): the run's state, start, agent, model, and approvals are in the Details of
  // the panel. The goal, the first message, is the page's heading for a reader of the structure.
  // On a phone the bar names whom the chat is with in its middle, as a wider one does at its left (item 1101; from item
  // 295 to it, the chat's title over the agent and the model). The heading stays hidden on a chat's page, kept with the
  // loading curtain's look; the Details name the title. On a helper's page a phone's bar shows the heading: its goal,
  // and that it is a helper.
  const headingTitle = el("span", { class: "stage-heading-title" }, clip(parentId === null ? detail.title : run.goal, TITLE_CHARS));
  const headingSub = el("span", { class: "stage-heading-sub" });
  const heading = el("span", { class: "stage-heading" }, headingTitle, headingSub);
  paintHeading();
  if (mascotHead === null) {
    setStageTitle(face, crumb, crumbSep, stageName, heading);
  } else {
    // Dot's chat with its mascot: the bar's middle is Dot as a contact, centred; the chat's title is in its Details.
    setStageTitle(mascotHead.element);
    setStageCentred();
  }
  setStageGlass();
  // A phone's bar holds its tools in one pill (item 295): Dot's computer once the run has had a page, which then opens
  // over the whole page (item 298), the chat's helpers once it has some, and the panel's switch; a wider bar shows the
  // switch alone (app.css).
  const screenButton = el(
    "button",
    { class: "icon-btn stage-quick", type: "button", title: t("run.computer"), "aria-label": t("run.showComputer"), hidden: !detail.held, onclick: () => computer.openFull() },
    icon("monitor"),
  );
  const helpersCount = el("span", { class: "stage-quick-count" });
  const helpersButton = el(
    "button",
    { class: "icon-btn stage-quick stage-helpers", type: "button", title: t("run.helpers"), "aria-label": t("run.showHelpers"), hidden: true, onclick: () => inspector.openSection("lineage") },
    icon("users"),
    helpersCount,
  );
  // Talk to Dot (item 2652) is the ⋯ menu's call (item 2744): "Call <name>" opens the call screen over the page. A
  // helper's page has none, as it has no chat of its own to talk in.
  const talk =
    parentId === null
      ? createTalk(run.thread_id, {
          name: chatWith,
          face: () => liveFace(agent?.id ?? team?.agents[0] ?? DOT_ID, "idle", agent?.look ?? null, 132),
        })
      : null;
  // A task's page adds **Send to the chat** (item 2759); the button shows while the menu has a choice.
  chatMore =
    parentId === null
      ? menuButton({
          name: chatWith,
          items: () => [
            ...(talk === null ? [] : [talk.entry()]),
            { label: t("gallery.title"), icon: "image", run: () => openGallery({ thread: run.thread_id, signal, reveal: showGalleryItem }) },
            ...(isTask() ? [{ label: t("tasks.sendResult"), icon: "layers", run: () => sendResultToChat() }] : []),
          ],
        })
      : null;
  // A tool of the bar, as the panel's switch beside it is.
  chatMore?.setAttribute("class", "icon-btn stage-more");
  chatMore?.setAttribute("data-testid", "chat-more");
  paintChatMore = () => {
    if (chatMore !== null) {
      chatMore.hidden = false;
    }
  };
  paintChatMore();
  setStageTools(el("div", { class: "stage-pill" }, screenButton, helpersButton, inspector.toggle, chatMore));

  // The conversation grows into the room a short one leaves, so the dock under it stands at the window's foot from the
  // first message (item 129).
  const earlier = earlierTurns(history, (past) => (past.rewindable ? () => editFromHere(past) : null), signal, reactions, (past) => (canBranch(past) ? () => newChatFrom(past) : null));
  // What was done in this chat with no link and has not gone yet shows under its conversation, with Retry now and Edit
  // (item 1523); a message taken back to be edited goes to the box, ahead of what was typed there.
  loadOutbox();
  const outboxRows = createOutboxRows({
    chat: run.thread_id,
    onEdit: (words) => {
      input.value = input.value.trim() === "" ? words : `${words}\n\n${input.value}`;
      input.dispatchEvent(new Event("input"));
      frame.autosize();
      if (!touchFirst()) {
        input.focus();
      }
    },
  });
  function showGalleryItem(item) {
    endHold();
    following = false;
    if (showGalleryAnchor(root, item)) {
      return;
    }
    revealGalleryOnOpen(item);
    location.hash = `#/runs/${encodeURIComponent(item.run_id)}`;
  }

  // The chat's head (item 2997, the owner's ask of 2026-12-09): the face of whom the chat is with, round and centred, its
  // name under it. A group chat has none (its faces stand beside its messages) and a helper's page none (its bar
  // names it).
  const hero =
    parentId === null && team === null
      ? el(
          "div",
          { class: "chat-hero" },
          el("span", { class: "chat-hero-face", "aria-hidden": "true" }, actorFace(agent?.id ?? DOT_ID, "idle", agent?.look ?? null)),
          el("span", { class: "chat-hero-name" }, chatWith),
        )
      : null;
  // Turns before those shown are still to load: the head waits for the top of the conversation, as Dot Next's does.
  if (hero !== null && earlier !== null) {
    const paintHero = () => {
      hero.hidden = earlier.querySelector(".load-earlier") !== null;
    };
    paintHero();
    const earlierWatch = new MutationObserver(paintHero);
    earlierWatch.observe(earlier, { childList: true });
    signal.addEventListener("abort", () => earlierWatch.disconnect(), { once: true });
  }
  const thread = el(
    "div",
    { class: "run-thread", dataset: { galleryRun: runId } },
    el("h1", { class: "visually-hidden" }, run.goal),
    hero,
    problem,
    earlier,
    goalMessage,
    timeline.element,
    typingBubble,
    workStatus.element,
    workStatus.waiting,
    workStatus.announcer,
    waitingList,
    outboxRows.element,
    pendingPlace,
  );
  paintWorking();
  drawnThread = thread;
  thread.toggleAttribute("data-task", isTask());
  // A group chat wears a small face at the start of each speaker's words; a chat with one speaker none (app.css).
  thread.toggleAttribute("data-team", team !== null);
  // A chat started from an answer says where it came from, a link at its top that opens the source (item 2862); a chat that
  // was not has no line. A read that fails is logged and leaves the line out (the page itself stands); leaving the page
  // cancels it.
  Promise.resolve(openingChat)
    .then((view) => view === null ? api.get(`${threadPath}/branched-from`, { signal }) : view.branched_from)
    .then((origin) => {
      if (origin !== null && !signal.aborted) {
        thread.prepend(el("a", { class: "branch-origin", href: originHref(origin) }, icon("branch"), el("span", null, t("messages.fromChat", { title: origin.title }))));
      }
    })
    .catch((error) => {
      if (!signal.aborted) {
        console.warn("where the chat was started from could not be read", error);
      }
    });
  const main = el("div", { class: "run-main" }, thread, dock);
  // On a phone the dock floats over the conversation's foot (item 374), a pane of glass with the messages going by
  // under it: its height is kept on the column that holds them both, where the conversation's padding reads it. The
  // dock is measured once it stands in the page and whenever it changes (its first height, the bar over the composer, a
  // queued message, a draft of several lines), and a reader at the end stays there as the foot moves with it (item 446).
  threadBox = thread;
  thread.addEventListener("click", (event) => saveGalleryBubble(run.thread_id, event));
  thread.addEventListener(
    "pointerdown",
    (event) => {
      lastPressed = event.target instanceof Element ? event.target.closest("button") : null;
      endHold();
    },
    true,
  );
  const dockWatch = new ResizeObserver(() => {
    main.style.setProperty("--dock-h", `${dock.offsetHeight}px`);
    if (following) {
      toEnd("auto");
    }
  });
  dockWatch.observe(dock);
  // The marks of the conversation's messages stand at the layout's left edge (item 201).
  const outline = messageOutline({ layout, main, thread, dock });
  layout.append(outline.element, main, stage.handle, inspector.element, inspector.scrim);
  root.replaceChildren(layout);
  stage.paint();
  inspector.arrange();
  const keptFile = storedFile(fileKey);
  if (keptFile !== null) {
    inspector.restoreFile(keptFile);
  }
  paintStats();
  paintCost();
  syncControls();
  // The words in the box are read again when the window crosses the phone's width.
  PHONE.addEventListener("change", syncControls);
  // The chat opens at its end (items 403 and 440).
  toEnd("auto");
  // What is above the foot settles after the page opens, and some of it late (a picture on a slow link, a table's
  // width, a folded group's height, the work of the earlier turns read in): the foot is held, a live run's as a finished
  // one's, for as long as it takes, until the reader's own wheel, finger, key or press moves it (items 440, 446 and the
  // second cause of item 2748: a timer of 2.5 s ended the hold before a slow picture came, and Safari, which has no
  // scroll anchoring, left the chat in its middle). Every row of the conversation is watched, not the timeline alone.
  settling = new ResizeObserver(() => {
    if (following) {
      toEnd("auto");
    }
  });
  for (const row of thread.children) {
    settling.observe(row);
  }
  timeline.element.addEventListener("choiceanswered", (event) => attempt(() => choiceAnswered(/** @type {CustomEvent} */ (event).detail)));
  reactions.start();
  attempt(changes.refresh);
  attempt(refreshCodingWork);
  paintQuestions(detail.questions);
  paintAgents();
  window.addEventListener("scroll", onScroll, { passive: true });
  for (const type of READER_EVENTS) {
    window.addEventListener(type, onReader, { capture: true, passive: true });
  }
  // A choice tapped in a page or a card of the conversation (items 658 and 1967) is written into the box, for the user to
  // send: what a run wrote never goes out as the owner's word on a tap.
  // A delegated run has no box (syncControls): the page is told so rather than filling one nobody sees.
  const onPageAnswer = (/** @type {Event} */ event) => {
    if (frame.element.hidden) {
      return;
    }
    const { text, preserveDraft } = /** @type {CustomEvent<{ text: string, preserveDraft?: boolean }>} */ (event).detail;
    if (preserveDraft === true && input.value.trim() !== "") {
      toast("error", t("cards.finishMessage"));
    } else {
      frame.fill(text);
    }
    event.preventDefault();
  };
  window.addEventListener(PAGE_ANSWER_EVENT, onPageAnswer);
  // A question asked in a product's sheet (item 2124) is a message of this chat, sent as the box sends one; a message
  // half written in the box, or a queued one being edited, is never sent with it or lost: the sheet is told to wait.
  const onProductAsk = (/** @type {Event} */ event) => {
    if (frame.element.hidden) {
      return;
    }
    event.preventDefault();
    if (messageText(input.value, attachments) !== "" || queue.editing() !== null) {
      toast("error", t("cards.finishMessage"));
      return;
    }
    // A message still on its way: `submit` would not send this one, so the sheet stays open with its words.
    if (sending) {
      toast("error", t("products.wait"));
      return;
    }
    const productAsk = /** @type {CustomEvent<import("../products.js").ProductAsk>} */ (event).detail;
    productAsk.taken = true;
    input.value = productAsk.text;
    attempt(() => submit());
  };
  window.addEventListener(PRODUCT_ASK_EVENT, onProductAsk);
  thread.addEventListener("scroll", onScroll, { passive: true });
  // On a phone the chat is one screen while the page is open (item 352, run.css); the frame stays while the chat goes on
  // at its next run, and goes with the page (main.js).
  document.documentElement.classList.add("chat-shell");
  // A question may be answered or skipped in another tab, as a draft may be sent or discarded on another screen
  // (item 314). A helper that starts or ends is read from the store too.
  const helpersChanged = debounce(() => reconcile(), HELPERS_SETTLE_MS);
  const stopLifecycle = onLifecycle((event) => {
    if (event.kind === "draft_decided") {
      timeline.draft(event.data);
    } else if (event.kind === "approval_decided" && event.run_id === runId) {
      reconcile();
    } else if (HELPER_MOMENTS.has(event.kind) && event.run_id !== runId && (event.data.parent_run_id === runId || timeline.knows(event.run_id))) {
      helpersChanged();
    } else if (REACTION_EVENTS.has(event.kind) && event.data.thread_id === run.thread_id) {
      reactions.refresh();
    } else if (event.kind === "run_queued" && event.data.parent_run_id === null && event.run_id !== runId) {
      catchUp();
    }
  });
  // The run as it stands, its questions among it, each time the stream is live — the first time too,
  // since one that changed while this page was connecting sent no event it saw — and whether the chat went on meanwhile
  // (item 451).
  const stopLive = onLiveRead(() => {
    attempt(refreshCodingWork);
    reconcile();
    catchUp();
    reactions.refresh();
  });
  catchUp();

  // While the events read before the page was drawn are put in (`kept`): the changes the open read stand for theirs.
  let replaying = false;
  // The stored assistant event replaces the pieces of its reply. Keep only the pieces of each unfinished reply
  // so switching away mid-sentence can still restore it without replaying every token of the completed steps.
  kept.liveReplies ??= new Map();
  const liveReplies = kept.liveReplies;
  function rememberMessage(message) {
    const { run_id: id, kind, data } = message.data;
    if (message.id > 0) {
      // When a run stops mid-reply, the terminal event renders the words it managed to stream.
      if (kind === "run_finished") {
        for (const piece of liveReplies.get(id) ?? []) {
          kept.messages.push(piece);
        }
      }
      kept.messages.push(message);
      if (kind === "assistant" || kind === "run_finished") {
        liveReplies.delete(id);
      }
    } else if (kind === "delta") {
      if (data.kind === "reset") {
        liveReplies.delete(id);
        return;
      }
      let pieces = liveReplies.get(id);
      if (pieces === undefined) {
        pieces = [];
        liveReplies.set(id, pieces);
      }
      const last = pieces.at(-1);
      if (last?.data.data.kind === data.kind && last.data.data.step === data.step && last.data.data.says === data.says) {
        last.data.data.text += data.text;
      } else {
        pieces.push({ ...message, data: { ...message.data, data: { ...data } } });
      }
    }
  }
  const take = (message) => {
    // The owner's words in a call, as they are heard (item 2887): the message of the run reads the line so far.
    if (message.data.kind === "heard" && message.data.run_id === runId && goalMessage?.classList.contains("user-message")) {
      showHeardWords(goalMessage, String(message.data.data.text ?? ""));
    }
    if (message.data.kind === "steer" && message.data.run_id === runId) {
      // A queued follow-up of a reaction sent on with Steer (item 586) was read when the note around its words was.
      messageRead(message.data.data.owner_text ?? message.data.data.text);
    }
    timeline.push(message.data);
    workStatus.push(message.data);
    recap.onEvent(message.data);
    if (!replaying && message.data.kind === "coding_work_captured" && message.data.run_id === runId) {
      attempt(refreshCodingWork);
    }
    if (!replaying && message.data.kind === "tool_result" && CHANGING_TOOLS.has(message.data.data.tool)) {
      refreshChanges();
    }
    if (message.data.kind === "run_finished" && message.data.run_id === runId) {
      const needs = message.data.data.needs;
      asked = typeof needs === "string" && needs.trim() !== "";
      syncControls();
    }
    if (message.data.run_id !== runId && RUN_ENDS.has(message.data.kind)) {
      agentsChanged();
      paintCapsule();
    }
    // A delegated run's row says how long it has worked as soon as its events are in, not at the next second.
    if (active) {
      timeline.tick(Date.now() / 1000);
    }
  };
  // What was read of the stream (before the page left, or whole up to now when it opened, item 734) goes in at once; the
  // stream goes on after its last message. An event the page fails to show is told, as on the stream, and the next one
  // goes in.
  // A copy that was cut (the phone keeps the newest events of a long chat) says that the first steps are not shown, as a
  // chat that was away through a long run does (item 1521), instead of leaving them out without a word.
  if (kept.copy === true && kept.eventsCut === true) {
    timeline.element.append(el("div", { class: "note steps-not-shown", role: "note" }, icon("info"), el("span", null, t("run.stepsNotKept"))));
  }
  replaying = true;
  for (const messages of [kept.messages, ...liveReplies.values()]) {
    for (const message of messages) {
      try {
        take(message);
      } catch (error) {
        eventNotShown(`/runs/${runId}/stream`, message, error);
      }
    }
  }
  replaying = false;
  keepRun(runId, kept);
  // A chat drawn from the copy the phone kept shows the queue kept with it until the daemon's own answer comes (item
  // 1520), now that the page that draws it stands.
  queue.seed(kept.queue ?? null);
  // The phone keeps the chat as it stands (item 1520), so that Dot opens with it drawn on a link that is bad or gone: a
  // moment after its last event, when the page is put away, and when it is left. `kept.verifiedAt` is when Dot last said
  // that this is how the chat stands: a copy drawn and not heard of since keeps its own date.
  const keepChatNow = () => {
    keepChat({
      id: runId,
      detail: kept.detail,
      history: kept.history,
      messages: kept.messages,
      queue: queue.view() ?? kept.queue ?? null,
      eventsCut: kept.eventsCut === true,
      verifiedAt: kept.verifiedAt,
    });
  };
  const keepChatSoon = debounce(keepChatNow, KEEP_CHAT_AFTER_MS);
  const keepWhenAway = () => {
    if (document.visibilityState === "hidden") {
      keepChatNow();
    }
  };
  const keepOnHide = () => {
    keepChatNow();
  };
  document.addEventListener("visibilitychange", keepWhenAway);
  window.addEventListener("pagehide", keepOnHide);
  keepChatSoon();
  if (kept.messages.length > 0) {
    if (readNow) {
      // What the replay drew of the run's state gives way to its record, which this open read just now (item 646: it
      // was read a second time, with its bill), once the rest of the page is set up.
      queueMicrotask(() => {
        if (!signal.aborted) {
          drawRecord(detail);
        }
      });
    } else {
      // A run drawn as it was kept, over when it was kept: its questions and its title are read again.
      attempt(reconcile);
    }
  }
  const finished = (message) => message.data.kind === "run_finished" && message.data.run_id === runId;
  const ended = kept.messages.some(finished);
  /**
   * The id the stream goes on after (item 1521). A chat drawn from a copy that was at work when it was kept may have been
   * away through a long run: when the run stored `GAP_EVENTS` events or more since the last one the copy holds, the
   * stream would replay all of them, one round trip after the other on a bad link, to draw steps nobody is waiting for. The
   * newest `TAIL_EVENTS` are read instead (`GET /runs/{id}/events?tail=`, item 1370), the chat says that some steps are not
   * shown, and the stream goes on after the last of them. An older daemon answers `tail` with the first events of the run,
   * no end of it: it is ignored, and the stream replays what was missed as before. A read that fails leaves the stream to
   * replay, as it did before.
   */
  async function afterTheGap(lastId) {
    if (kept.copy !== true || lastId === 0 || !(kept.detail.active || kept.detail.elsewhere)) {
      return lastId;
    }
    try {
      const page = await api.get(`/runs/${runId}/events${query({ after: lastId, limit: GAP_EVENTS })}`, { signal });
      if (!longGap(page.length)) {
        return lastId;
      }
      const { events, tailed } = await readEventsTail(runId, TAIL_EVENTS, signal);
      const added = tailToAdd(events, tailed, lastId);
      if (added === null || added.length === 0) {
        return lastId;
      }
      timeline.element.append(
        el("div", { class: "note steps-not-shown", role: "note" }, icon("info"), el("span", null, t("run.stepsNotShown", { count: added.length }))),
      );
      replaying = true;
      for (const event of added) {
        const message = { id: event.id, event: event.kind, data: event };
        rememberMessage(message);
        try {
          take(message);
        } catch (error) {
          eventNotShown(`/runs/${runId}/events`, message, error);
        }
      }
      replaying = false;
      kept.verifiedAt = Date.now();
      keepChatSoon();
      return Math.max(lastId, added[added.length - 1].id);
    } catch (error) {
      replaying = false;
      if (!signal.aborted) {
        console.warn("the end of a long run could not be read; the stream replays what was missed", error);
      }
      return lastId;
    }
  }
  // The stream goes on after the last stored event read (item 568). A live piece, of a thought or of a message being
  // written, has no id (0): taken for the last event, it made the stream start again from the first, and a chat left
  // and come back to while its run worked drew every message again, once more at each return.
  const lastStored = kept.messages.reduce((highest, message) => Math.max(highest, message.id), 0);
  (ended ? Promise.resolve() : afterTheGap(lastStored).then((after) => follow({
    path: `/runs/${runId}/stream`,
    after,
    signal,
    isFinished: finished,
    onState: (state) => {
      runStreamLost = state === "reconnecting";
      paintRunConnection(getSnapshot());
      if (state === "live") {
        // The stream took the page from the last event it read: no gap is left, the chat stands as Dot says.
        kept.verifiedAt = Date.now();
        keepChatSoon();
      }
    },
    onMessage: (message) => {
      rememberMessage(message);
      kept.verifiedAt = Date.now();
      take(message);
      keepChatSoon();
    },
  }))).catch((error) => {
    if (signal.aborted) {
      return;
    }
    console.error("the run stream ended", error);
    if (error.status === 404) {
      leaveGone(runId, { gone: () => false });
      return;
    }
    toast("error", t("run.liveStoppedReload"), null, error.message);
    root.prepend(
      el(
        "div",
        { class: "note bad" },
        icon("alert"),
        el("span", null, t("run.liveStopped")),
        el("button", { class: "btn sm", type: "button", onclick: reload }, t("run.reload")),
      ),
    );
  });

  return () => {
    keepChatSoon.cancel();
    keepChatNow();
    refreshChanges.cancel();
    agentsChanged.cancel();
    helpersChanged.cancel();
    questionsChanged.cancel();
    liven(face, false, run.id);
    showReconnecting(false);
    // The chat's own choice of what it shows of the work goes with its page.
    applyStoredWork();
    outboxRows.dispose();
    document.removeEventListener("visibilitychange", keepWhenAway);
    window.removeEventListener("pagehide", keepOnHide);
    if (sessionStorage.getItem(shownKey) === runId) {
      sessionStorage.removeItem(shownKey);
    }
    window.removeEventListener("scroll", onScroll);
    for (const type of READER_EVENTS) {
      window.removeEventListener(type, onReader, { capture: true });
    }
    window.removeEventListener(PAGE_ANSWER_EVENT, onPageAnswer);
    window.removeEventListener(PRODUCT_ASK_EVENT, onProductAsk);
    thread.removeEventListener("scroll", onScroll);
    endHold();
    dockWatch.disconnect();
    PHONE.removeEventListener("change", syncControls);
    outline.dispose();
    stopLifecycle();
    stopLive();
    computer.dispose();
    refusedLine.dispose();
    macScreen.dispose();
    withAgent.dispose();
    reactions.dispose();
    timeline.dispose();
    inspector.dispose();
    stage.dispose();
    stopStatus();
    choices.dispose();
    stopIntentWatch();
    queue.dispose();
    background.dispose();
    tasks.dispose();
    botChats.dispose();
    panelWatch.disconnect();
    dockBar.dispose();
    sheets.dispose();
    automations.dispose();
    macStats.dispose();
    meter.dispose();
    bubble.dispose();
    frame.dispose();
    talk?.dispose();
    // An answer being read aloud is not read on over the page the reader went to: the speaker that stops it is on this
    // page, and goes with it (item 612).
    stopReading();
    if (ticker !== null) {
      clearInterval(ticker);
      clearInterval(costTicker);
      ticker = null;
      costTicker = null;
    }
  };
}


/** The file a page of the chat kept under `key` as the chat went on (item 406): `{ path }` or `{ attachment, name }`, as
 * `fileSource` makes it; null when there is none, or what is kept is not one. */
function storedFile(key) {
  const kept = sessionStorage.getItem(key);
  if (kept === null) {
    return null;
  }
  /** @type {unknown} */
  let parsed;
  try {
    parsed = JSON.parse(kept);
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null) {
    return null;
  }
  if ("path" in parsed && typeof parsed.path === "string") {
    return { path: parsed.path };
  }
  if ("attachment" in parsed && typeof parsed.attachment === "string" && "name" in parsed && typeof parsed.name === "string") {
    return { attachment: parsed.attachment, name: parsed.name };
  }
  return null;
}

export function mount(root, ctx) {
  const runId = ctx.params[0];
  // The chat's bar is glass from the page's first frame (item 1123): its curtain, its error and a follow-up's next run,
  // drawn over the chat that stays, keep it while their reads go on.
  setStageGlass();
  // Whether this page is the chat the page opened at (item 810), until a read finds it.
  const opening = openingOf(`/runs/${runId}`);
  const controller = new AbortController();
  let stopRun = () => undefined;

  async function open(again = false) {
    stopRun();
    stopRun = () => undefined;
    const kept = again ? undefined : keptRuns.get(runId);
    if (kept !== undefined && !kept.detail.active && !kept.detail.elsewhere) {
      // A run that was over when it was kept is drawn at once as it stood; its questions are read again below.
      opening.found();
      stopRun = showRun({ root, ctx, signal: controller.signal, detail: kept.detail, readNow: false, history: kept.history, historyProblem: null, reload: () => attempt(() => open(true)), kept });
      shown(kept.detail.run.parent_run_id === null);
      return;
    }
    if (kept === undefined) {
      keptRuns.delete(runId);
    }
    // The chat as the phone kept it is drawn at once (item 1520), before any read of Dot: what changed since is asked for
    // once it is drawn, as for a chat the page kept while it lived.
    if (kept === undefined && !again && (await drawFromCopy())) {
      return;
    }
    // What stands here (the chat that goes on here from another of its runs, main.js's `goOn`; this page read again, or
    // the error it failed with) stays until this one is drawn over it, only to be seen: a word typed into it or a click
    // on it would reach a page that is gone.
    if (root.firstChild === null) {
      root.replaceChildren(chatLoading());
    }
    for (const child of root.children) {
      child.inert = true;
    }
    let detail;
    let messages = [];
    try {
      // Shared with the side menu, which looks up the run's chat as it opens (item 1169).
      detail = await sharedGet(`/runs/${runId}`, controller.signal);
      // Found: a later read that finds nothing (a Reload after it was deleted) is no longer the opening's (item 810).
      opening.found();
      // A run is read whole before it is drawn (item 454), not filled in as its stream comes; one at work up to now
      // (item 734), so that its record, put over what was read, has the last word: a chat opened again while its
      // helpers worked drew their rows from thousands of earlier events as they came, steps behind and a helper that
      // had ended still at work, and nothing set them right.
      if (kept === undefined) {
        messages = await storedMessages();
      }
    } catch (error) {
      if (controller.signal.aborted) {
        return;
      }
      if (error.status === 404) {
        // Dot no longer has the run: nothing of it stays on the phone, and New chat opens in its place.
        dropChat(runId);
        leaveGone(runId, opening);
        shown();
        return;
      }
      root.replaceChildren(backLink(), errorPanel(error, () => attempt(open)));
      shown();
      return;
    }
    if (kept !== undefined) {
      if (controller.signal.aborted) {
        return;
      }
      // A run that was at work when it was kept may have ended since: drawn from what was read of its stream, with its
      // state read again. The chat opens at its foot with the answer drawn at once (item 446).
      stopRun = showRun({ root, ctx, signal: controller.signal, detail, readNow: true, history: kept.history, historyProblem: null, reload: () => attempt(() => open(true)), kept: { ...kept, detail } });
      shown(detail.run.parent_run_id === null);
      return;
    }
    let history = { earlier: [], read: new Map(), cut: false };
    let historyProblem = null;
    try {
      history = await loadHistory(detail.run, controller.signal);
    } catch (error) {
      console.warn("the conversation of this run could not be listed", error);
      historyProblem = error;
    }
    if (controller.signal.aborted) {
      return;
    }
    const fresh = { detail, history, messages, verifiedAt: Date.now() };
    // The phone starts keeping the chat as it draws it (item 3086): the write is under way while the page paints, so the
    // copy is there when the owner goes at once (a locked screen, another app). It is started once the copy store answers
    // (keepChat's own wait), so it lands a moment after the drawing, not with it. A reload, or a follow-up's next run,
    // keeps what it opened with instead (the debounce below): the queue this opening has not read yet is not written
    // over the one the chat kept.
    if (!again) {
      keepChat({ id: runId, detail, history, messages, queue: null, eventsCut: false, verifiedAt: fresh.verifiedAt });
    }
    stopRun = showRun({ root, ctx, signal: controller.signal, detail, readNow: true, history, historyProblem, reload: () => attempt(() => open(true)), kept: fresh });
    shown(detail.run.parent_run_id === null);
  }

  /**
   * Draw the chat of `runId` from the copy the phone kept of it (item 1520), at once: whether there was one. Its events
   * go in as the stream's would, the stream goes on after the last of them, and the run's record and its
   * questions are read again once it is drawn (`showRun`, as for a chat the page kept while it lived). A copy that cannot
   * be drawn is dropped and the chat is read from Dot, as it was before the cache.
   */
  async function drawFromCopy() {
    const saved = await keptChat(runId);
    if (controller.signal.aborted) {
      return true;
    }
    if (saved === null) {
      return false;
    }
    const copy = {
      detail: saved.detail,
      history: historyOf(saved),
      messages: saved.messages,
      queue: saved.queue,
      eventsCut: saved.eventsCut === true,
      verifiedAt: saved.savedAt,
      copy: true,
    };
    if (controller.signal.aborted) {
      return true;
    }
    try {
      stopRun = showRun({
        root,
        ctx,
        signal: controller.signal,
        detail: saved.detail,
        readNow: false,
        history: copy.history,
        historyProblem: null,
        reload: () => attempt(() => open(true)),
        kept: copy,
      });
    } catch (error) {
      console.warn("the copy kept of this chat could not be drawn; it is read from Dot", error);
      keptRuns.delete(runId);
      dropChat(runId);
      return false;
    }
    opening.found();
    noteCopy(saved.savedAt);
    shown(saved.detail.run.parent_run_id === null);
    return true;
  }

  /** The stored events of the run and of the runs it delegated to: read whole before the chat is drawn, so a chat opens
   * as it stands instead of filling in as its stream is read (the stream ends after them, item 734). */
  async function storedMessages() {
    const read = [];
    // Read once, with no retry: a short trip away does not cut it (item 1152), only a silence does.
    for await (const message of sse(`/runs/${runId}/stream${query({ after: 0, stored: true })}`, controller.signal, () => undefined, Infinity, ONE_SHOT)) {
      read.push(message);
    }
    return read;
  }

  // The page shows its chat, scrolled where it opens, or why it cannot (item 328): sent once the frame that scrolls it
  // has run.
  function shown(topLevel = false) {
    requestAnimationFrame(() => {
      root.dispatchEvent(new CustomEvent(PAGE_READY_EVENT, { bubbles: true, detail: { runId, topLevel } }));
      // Opened from a find of the chat search: at the message it found, once the chat stands where it opens.
      requestAnimationFrame(() => {
        revealFind(root, runId);
        const item = takeGalleryReveal(runId);
        if (item !== null) {
          showGalleryAnchor(root, item) || toast("error", t("gallery.messageUnavailable"));
        }
      });
    });
  }

  attempt(open);
  return () => {
    controller.abort();
    stopRun();
  };
}
