"""The shards of the iPhone app's chat UI tests (ios.yml, item 2680): which ``ChatUITests``
each parallel macOS job runs, and the check that every one of them is in exactly one shard.

``ChatUITests`` is a class in ``ChatUITests.swift`` and three extensions that add their scenes'
tests (``ChatUITests+Open.swift``, ``ChatOwnerReportUITests.swift`` and
``FilePreviewUITests.swift``), so the check reads every file of ``ios/Next/UITests`` that declares
the class or an extension of it, rather than a written list: a test added anywhere fails ``check``
until it is dealt to a shard, and a shard's name that no test declares fails it too. The three
shards hold 18, 19 and 18 tests: 12:24, 12:23 and 12:20 of tests, from each test's median passing
time in the 19 chat jobs of 2026-12-03..05 (roadmap/2680.md); item 2752's photo test (about 40 s)
went to ``chat3``, which had the least.

- ``check``: every ``ChatUITests`` test is in exactly one shard, and every name a shard or the
  owner's walk lists is a test that exists.
- ``only SHARD``: prints a shard's ``-only-testing:`` arguments (``chat1``..``chat3``) for
  xcodebuild; ``only owner`` those of the owner's walk (:data:`OWNERS_WALK`).

Stdlib only: the build job runs it before the app is tested.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_ROOT: Path = Path(__file__).resolve().parents[1]
_UITESTS: Path = _ROOT / "ios" / "Next" / "UITests"

# The tests of each shard, dealt longest first to the shard with the least time so far, from the median passing time of
# each test in the 19 chat jobs of 2026-12-03..05 (the failures and the times are in roadmap/2680.md): 744.2s, 743.2s
# and 740.3s of tests. A test is moved only with the times it is dealt by; the shard a test is in is otherwise left
# alone.
SHARDS: dict[str, tuple[str, ...]] = {
    "chat1": (
        "testArrivingAtABlockedTaskShowsItsQuestionWithoutAnotherTap",
        "testWorkingTaskShowsProgressAndControlsInTheChat",
        "testACSVFileIsATable",
        "testAFailedRunIsOnePlainRowAndTheFoldSaysOnlyHowLong",
        "testAFailedRunShowsTheDaemonReason",
        "testAHelperShowsItsStepsAsItsParent",
        "testAJSONFileIsLaidOutAndALogIsText",
        "testALongChatHasTheLoadEarlierPillAboveItsFirstMessage",
        "testASwipeOnAMessageQuotesItAndTheCrossDropsTheQuote",
        "testATablesLongCellsWrapInsideTheirRows",
        "testAnAnswersLinksAndFilesShowInItsWordsAndOpenInPlace",
        "testAnEmptyStateFollowsTheChosenTextSize",
        "testEditingAQueuedMessageKeepsTheLiveDraftForCancel",
        "testTakingBackANotSentMessageUnderAQueueEdit",
        "testPostCardsShowTheirThreadAndUseADraft",
        "testShowStepsOffLeavesTheMessagesAndOneLiveLine",
        "testSlashOpensTheCommandsPanelFilteredAsTheOwnerTypes",
        "testTheRefusalAndTheWaitingNoticeStandAtTheLeftAndPlain",
        "testTheDockShowsEachAskInTurnAndFoldsBackToTheComposer",
        "testTheFirstWordsStandUntilTheRunsOwnWordsTakeTheirPlace",
        "testAChatsHelpersAreReachedFromTheMenuAlone",
        "testAGroupChatHasItsChatsInTheMenu",
        "testAPushedTaskChatHasTheChatsInItsMenu",
        "testAWorkOrdersHandBackIsOneLineAndItsWordsAreMarkdown",
        "testTheTasksSheetSaysWhoWorksOnEachTask",
        "testSplitAndHoldHistoryOpensTheChildChat",
        "testVoiceOverBringsBackTheWatchControlsAndKeepsThem",
        "testAMentionedBotAndTeamWearTheirTags",
        "testYourMessagesSayWhetherTheTaskReadThem",
        "testAnAnswerHeldWhereItsReactionsMeasureAnotherPixelOpensItsMenu",
    ),
    "chat2": (
        "testAFailedRunsPlanSaysWhereItFailed",
        "testALongChatOpenedOnASlowPhoneAtLargeTextShowsItsEnd",
        "testWhileARunWorksTheButtonIsStopOverAnEmptyBoxAndTheSendOnceThereAreWords",
        "testAProductsRowOpensItsSheetAndAsksAboutAProduct",
        "testARoutinesMessageIsOneCompactRowThatUnfoldsItsWords",
        "testASentMessagePutsTheKeyboardAway",
        "testAShownPageStandsAsACardAndOpensFullScreen",
        "testChooseRunSwitchesThePictureAndFitsItAgain",
        "testAWorkingRunIsStoppedByTheComposersButton",
        "testRemoveTakesAQueuedMessageOutAtOnce",
        "testSevenPostsOnXPageInOneCardAndAllowAllCountsThePostsAlone",
        "testTheAsksARunLeftStandInTheDockWithStepsHidden",
        "testTheAsksSceneSettles",
        "testTheBigChatOpensWithItsNewestBlocks",
        "testTheHelpersLiveInTheMenuNotInTheStream",
        "testThePlusMenuAttachesAVideoWithItsDurationAndCanRemoveIt",
        "testThePlusOpensTheSystemMenu",
        "testPartialWordsStayOutOfTheChatUntilTheyAreWhole",
        "testTheQuestionCardGrowsAtAX3InTurkishAndDark",
        "testTheWorkLogGroupsToolsLeavesTheHelpersOutAndSaysWhatItWaitsOn",
        "testThreeQuestionsPageInOneCardWithSingleMultiAndWrittenAnswers",
        "testTheLiveLineReplacesTheTypingBubble",
        "testAfterTheFirstMessageTheHeaderHoldsTheMascot",
        "testWithTheStepsOpenTheThinkingIsSaidOnce",
        "testWithStreamingOffTheOpenStepsKeepOneThinkingLine",
        "testTheApprovedAndWorkingTimeLinesShowWithTheirSwitchesOn",
        "testTheWaitingLineNamesItsCommandAndOpensItInPlace",
        "testCommandsInTheBackgroundStandAsOneLineThatOpensTheirCards",
        "testStepsOpenedFromTheLiveLineFoldBackWhenTheRunEnds",
    ),
    "chat3": (
        "testASentMessageLeavesTheBoxEmptyWhenItsLastWordIsStillCorrected",
        "testACardOfSeveralSecretsTakesEachFieldAndWaitsForTheKeyFile",
        "testAChatLeftScrolledUpOpensAgainAtItsNewestMessage",
        "testAChatTurnedOnItsSideAndBackShowsWhatWasRead",
        "testAPhotoInTheComposerOpensFullScreenAtItsOwnSizeAndCloses",
        "testThePlusMenuAddsASecretThatStandsByItsName",
        "testAPhotoGoesWithTheAnswerToAQuestion",
        "testAMarkdownFileReadsFormattedWithNothingOverIt",
        "testAQueuedMessageThatMayRunOnItsOwnOffersRunSeparately",
        "testTheQueueOffersSteerOnlyWhileTheChatWorksOnline",
        "testASwipeOnAMessageQuotesWhileTheEdgeSwipeStillGoesBack",
        "testAVideoAndASoundPlayAndAnotherKindSaysSoInThePhonesLanguage",
        "testAnAnswerTheFinishSaysAgainStandsOnce",
        "testAnswersBeforeTheLastAreOneLineWhateverTheStepsDo",
        "testChartCardsDrawWhereTheyWereShown",
        "testHoldingAMessageOpensItsReactionsAndMenu",
        "testRecoveredRewindWordsStandInTheComposer",
        "testLargeFilesOpenAndScrollWithoutAHitch",
        "testShowStepsOffShowsNoStepAndNoWorkedForAFailedOneNeither",
        "testTheJumpButtonComesWhenTheOwnerScrollsUpAndLeavesWithATap",
        "testTheLiveLineSaysTheWorkAndATapShowsTheSteps",
        "testThePillShowsTheLastContactWithoutALink",
        "testTheModelWaitShowsItsReasonRetryAndStopWithoutStepsInTurkish",
        "testThePlanAndTheHelpersAreLinesOfTheMenu",
        "testTheQueueSheetOpensAQueuedMessageInTheComposer",
        "testTypingDoesNotDrawTheChatAgain",
        "testTypingSeveralLinesKeepsTheNewestWordsAboveTheComposer",
        "testFoldStepsStartsAFinishedRunsStepsFoldedAndATapOpensThem",
        "testStopTheTaskInTheMenuKeepsTheDraft",
        "testALoadedEmptyChatHasNoSyncingOverItsHero",
        "testEveryChatHasTheSameHeader",
        "testInlineTaskOpensItsOwnNamedFileAndSavesItsOwnPicture",
        "testOnePhotoKeepsItsTileAndTwoOrMoreStandAsAStack",
        "testAStackOpensThePhotoBrowserAndTheFilmstripFollowsASwipe",
        "testAPhotoStackCountIsLocalizedInTurkish",
        "testASignInCardTakesThePasswordAndSaysWhoCouldReadIt",
    ),
}

# The part of ios.yml that runs the owner's walk alone, by hand and on a branch.
OWNER_PART: str = "owner"
# What the owner does on the phone every day (item 4383), a few minutes of tests that the other parts hold too: a build
# goes on their phone only after these passed on its commit. Add a test here only for a screen whose fault the owner
# would meet within the hour, and keep the list green: a red test here holds the phone's update.
OWNERS_WALK: tuple[str, ...] = (
    "HomeUITests/testEachRootStandsWhereItWasLeft",
    "HomeUITests/testATapOnWriteOpensNewChatWithNewBotAtItsTop",
    "ChatUITests/testASentMessagePutsTheKeyboardAway",
    "ChatUITests/testWhileARunWorksTheButtonIsStopOverAnEmptyBoxAndTheSendOnceThereAreWords",
    "ChatUITests/testAWorkingRunIsStoppedByTheComposersButton",
    "ChatUITests/testThePlusOpensTheSystemMenu",
    "ChatUITests/testTheDockShowsEachAskInTurnAndFoldsBackToTheComposer",
    "ChatUITests/testSevenPostsOnXPageInOneCardAndAllowAllCountsThePostsAlone",
    "ChatUITests/testThreeQuestionsPageInOneCardWithSingleMultiAndWrittenAnswers",
    "ChatUITests/testASignInCardTakesThePasswordAndSaysWhoCouldReadIt",
    "ChatUITests/testStepsOpenedFromTheLiveLineFoldBackWhenTheRunEnds",
    "ChatUITests/testAGroupChatHasItsChatsInTheMenu",
    "ChatUITests/testAnAnswersLinksAndFilesShowInItsWordsAndOpenInPlace",
)

# The declaration of the class whose tests these are, or an extension of it, at the start of a line, with the class's
# modifiers and attributes (`@MainActor internal final class ChatUITests`) and an extension's.
_DECLARES: re.Pattern[str] = re.compile(
    r"^\s*(?:(?:@\w+(?:\([^)]*\))?|(?:final|public|open|internal)\b)\s+)*(?:class|extension) ChatUITests\b",
    re.MULTILINE,
)
# A test method of that class or its extensions: any indentation (a method can sit two spaces in), a method modifier
# that keeps it a test (`public`, `internal`, `nonisolated`, `final`, `override`), and an inline attribute such as
# `@MainActor func testX()`, so that a test written any of those ways is never left out of a shard. `private`,
# `fileprivate`, `static` and `class` methods are left out: XCTest does not run them as tests.
_TEST: re.Pattern[str] = re.compile(
    r"^\s*(?:(?:@\w+(?:\([^)]*\))?|(?:public|internal|nonisolated|final|override)\b)\s+)*func (test\w+)\(",
    re.MULTILINE,
)


# A class of the UI tests, or an extension of one, by its name.
_CLASS: re.Pattern[str] = re.compile(r"^\s*(?:(?:@\w+(?:\([^)]*\))?|\w+)\s+)*(?:class|extension) (\w+)\b", re.MULTILINE)


def chat_tests(root: Path = _ROOT) -> set[str]:
    """Every ``ChatUITests`` test the test target declares, from the class and every extension of it."""
    found: set[str] = set()
    for source in sorted((root / "ios" / "Next" / "UITests").glob("*.swift")):
        text: str = source.read_text(encoding="utf-8")
        if _DECLARES.search(text):
            found.update(_TEST.findall(text))
    return found


def undeclared_walk(root: Path = _ROOT) -> list[str]:
    """One line for each test of the owner's walk that no file declares: xcodebuild runs none for such a name, green."""
    sources: list[str] = [
        source.read_text(encoding="utf-8") for source in sorted((root / "ios" / "Next" / "UITests").glob("*.swift"))
    ]
    declared: set[tuple[str, str]] = set()
    for text in sources:
        found: list[re.Match[str]] = list(_CLASS.finditer(text))
        # A test is of the class or extension it stands under.
        ends: list[int] = [one.start() for one in found[1:]] + [len(text)] * bool(found)
        for one, end in zip(found, ends, strict=True):
            declared.update((one.group(1), test) for test in _TEST.findall(text[one.end() : end]))
    return [
        f"scripts/ios_chat_shards.py names {name} in the owner's walk, which no test file declares"
        for name in OWNERS_WALK
        if tuple(name.split("/")) not in declared
    ]


def check(root: Path = _ROOT) -> list[str]:
    """One line for each test no shard holds, each test more than one holds, and each name no test declares."""
    tests: set[str] = chat_tests(root)
    named: list[str] = [test for tests_of_shard in SHARDS.values() for test in tests_of_shard]
    shards_of: dict[str, list[str]] = {}
    for shard, held in SHARDS.items():
        for test in held:
            shards_of.setdefault(test, []).append(shard)
    errors: list[str] = [
        f"ChatUITests.{test} is in no shard: add it to one in scripts/ios_chat_shards.py"
        for test in sorted(tests - set(named))
    ]
    errors.extend(
        f"ChatUITests.{test} is in more than one shard: {', '.join(where)}"
        for test, where in sorted(shards_of.items())
        if len(where) > 1
    )
    errors.extend(
        f"scripts/ios_chat_shards.py names ChatUITests.{test}, which no test file declares"
        for test in sorted(set(named) - tests)
    )
    return errors


def only(shard: str) -> str:
    """The ``-only-testing:`` arguments that run one shard's tests, or the owner's walk, space-separated for
    xcodebuild."""
    if shard == OWNER_PART:
        return " ".join(f"-only-testing:DotNextUITests/{test}" for test in OWNERS_WALK)
    tests: tuple[str, ...] | None = SHARDS.get(shard)
    if tests is None:
        raise SystemExit(f"no chat shard named {shard}: one of {', '.join(SHARDS)}")
    if not tests:
        raise SystemExit(f"the chat shard {shard} has no tests: xcodebuild would run every ChatUITests test")
    return " ".join(f"-only-testing:DotNextUITests/ChatUITests/{test}" for test in tests)


def main(arguments: list[str]) -> int:
    if arguments == ["check"]:
        errors: list[str] = [*check(), *undeclared_walk()]
        if errors:
            print("\n".join(errors), file=sys.stderr)
            return 1
        print(f"the chat shards hold every one of the {len(chat_tests())} ChatUITests tests")
        return 0
    if len(arguments) == 2 and arguments[0] == "only":
        print(only(arguments[1]))
        return 0
    raise SystemExit("usage: ios_chat_shards.py check | only SHARD")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
