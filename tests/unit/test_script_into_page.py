"""A script never gets into a web page past the payment question (item 4051): JavaScript sent into a browser's page
by Apple events is refused, in every mode, with the way on named. The verb is read, not the application's name, so
every browser's spelling of it counts and a script that only talks about JavaScript does not.
"""

import time
from pathlib import Path

import pytest

from dotagent.policy.engine import decide
from dotagent.policy.script_press import gives_a_javascript_address, puts_javascript_into_a_page
from dotagent.policy.shell import assess_applescript
from dotagent.policy.types import ActionInfo, Decision

PAY: str = "document.forms[0].requestSubmit()"

INTO_A_PAGE: tuple[tuple[str, str], ...] = (
    # Safari's verb, as a tell, in a block, by bundle id, and with the terms taken from the application.
    (f'tell application "Safari" to do JavaScript "{PAY}" in document 1', "AppleScript"),
    (f'tell application "Safari"\n\tdo JavaScript "{PAY}" in current tab of window 1\nend tell', "AppleScript"),
    (f'tell application id "com.apple.Safari" to do JavaScript "{PAY}" in document 1', "AppleScript"),
    (
        f'using terms from application "Safari"\n\ttell application "Safari" to do JavaScript "{PAY}"'
        " in document 1\nend using terms from",
        "AppleScript",
    ),
    # A line continuation and a comment inside the verb.
    (f'tell application "Safari" to do ¬\n\tJavaScript "{PAY}" in document 1', "AppleScript"),
    (f'tell application "Safari" to do (* the page\'s own *) JavaScript "{PAY}" in document 1', "AppleScript"),
    # Chrome's verb: the tab stands between the verb and its JavaScript, in either order.
    (f'tell application "Google Chrome" to execute active tab of window 1 javascript "{PAY}"', "AppleScript"),
    (f'tell application "Google Chrome" to execute javascript "{PAY}" in active tab of window 1', "AppleScript"),
    (f'tell application id "com.google.Chrome" to execute tab 1 of window 1 javascript "{PAY}"', "AppleScript"),
    # The tab in brackets, or held in a variable first, and its script held in one too.
    (f'tell application "Google Chrome" to execute (active tab of front window) javascript "{PAY}"', "AppleScript"),
    (
        'tell application "Google Chrome"\n\tset t to active tab of window 1\n'
        f'\texecute t javascript "{PAY}"\nend tell',
        "AppleScript",
    ),
    ('tell application "Brave Browser" to tell active tab of window 1 to execute javascript js', "AppleScript"),
    ('tell application "Google Chrome" to execute tab 2 of window 1 javascript (read f)', "AppleScript"),
    # The verb by its raw Apple event, and run as text the script holds.
    (f'tell application "Comet" to «event CrSuExJa» (tab 1 of window 1) given «class JvSc»:"{PAY}"', "AppleScript"),
    (f'tell application "Safari" to «event sfridojs» "{PAY}" in document 1', "AppleScript"),
    (f'run script "tell application \\"Safari\\" to do JavaScript \\"{PAY}\\" in document 1"', "AppleScript"),
    ('set s to "do Java" & "Script \\"x\\" in document 1"\nrun script s', "AppleScript"),
    # JXA: Safari's method, Chrome's, a quoted or built name, and a built key.
    (f'Application("Safari").documents[0].doJavaScript("{PAY}")', "JavaScript"),
    (f'Application("Google Chrome").windows[0].activeTab().execute({{javascript: "{PAY}"}})', "JavaScript"),
    (f'Application("Google Chrome").windows[0].activeTab().execute({{"javascript": "{PAY}"}})', "JavaScript"),
    (f'doc["do" + "JavaScript"]("{PAY}")', "JavaScript"),
    (f'tab["exe" + "cute"]({{javascript: "{PAY}"}})', "JavaScript"),
    (f'tab.execute({{["java" + "script"]: "{PAY}"}})', "JavaScript"),
    (f'tab.execute({{url: "https://example.com", javascript: "{PAY}"}})', "JavaScript"),
    (f'const args = {{javascript: "{PAY}"}}; tab.execute(args)', "JavaScript"),
    (f'const javascript = "{PAY}"; tab.execute({{javascript}})', "JavaScript"),
    (f'const f = Application("Safari").documents[0].doJavaScript; f("{PAY}")', "JavaScript"),
    (f'doc.doJavaScript /* the page */ ("{PAY}")', "JavaScript"),
    # The tab as the call's first argument, and the object made or filled before the call.
    (
        f'const c = Application("Google Chrome"); c.execute(c.windows[0].activeTab, {{javascript: "{PAY}"}})',
        "JavaScript",
    ),
    (f'const o = {{}}; o.javascript = "{PAY}"; tab.execute(o)', "JavaScript"),
    (f'chrome.windows[0].activeTab.execute({{\n  javascript: "{PAY}"\n}});', "JavaScript"),
    (
        f'chrome.execute(\n  chrome.windows[0].tabs().find(t => t.active()),\n  {{ javascript: "{PAY}" }}\n)',
        "JavaScript",
    ),
    # Text put together from parts before it is run.
    ('set s to "tell app id 1"\nset s to s & " to do JavaScript js in document 1"\nrun script s', "AppleScript"),
    ('run script "tell application " & quote & "Safari" & quote & " to do JavaScript js in document 1"', "AppleScript"),
    ('let s = "tell app id 1"; s += " to do JavaScript js in document 1"; app.runScript(s)', "JavaScript"),
    (f'const f = doc["doJavaScript"]; f("{PAY}")', "JavaScript"),
    # Text run as a script, in lines, in the other language and from the other language.
    ('run script "tell application \\"Safari\\"\\ndo JavaScript \\"x\\" in document 1\\nend tell"', "AppleScript"),
    (
        'run script "tell application id 1" & return & "do JavaScript js in document 1" & linefeed & "end"',
        "AppleScript",
    ),
    ('copy "do JavaScript js in document 1" to s\nrun script s', "AppleScript"),
    ("run script \"Application('Safari').documents[0].doJavaScript('x')\" in \"JavaScript\"", "AppleScript"),
    ('app.runScript(\'tell application "Safari" to do JavaScript "x" in document 1\')', "JavaScript"),
    # A letter of the verb written with an escape, as JavaScript reads it.
    (f'doc["do\\x4aavaScript"]("{PAY}")', "JavaScript"),
    # A javascript: address given to a tab runs in the page as the verb does.
    (f'tell application "Safari" to set URL of current tab of window 1 to "javascript:{PAY}"', "AppleScript"),
    (f'tell application "Google Chrome" to open location "JavaScript:{PAY}"', "AppleScript"),
    (f'tab.url = "javascript:{PAY}"', "JavaScript"),
    (f'const t = chrome.windows[0].activeTab; t.url = "javascript:{PAY}"', "JavaScript"),
    (f'set t to active tab of window 1\nset URL of t to "javascript:{PAY}"', "AppleScript"),
    ('tab.url = "java" + "script:alert(1)"', "JavaScript"),
    ('tell active tab of window 1 to set URL to "javascript:pay()"', "AppleScript"),
    ('tell front document\n\tset URL to "javascript:pay()"\nend tell', "AppleScript"),
    ('set js to "javascript:pay()"\nset URL of document 1 to js', "AppleScript"),
    ('set u to "javascript:pay()"\ntell tab 1 of window 1 to set URL to u', "AppleScript"),
    (
        'tell application "Adobe Photoshop 2025" to activate\ntell app "Safari" to do JavaScript js in document 1',
        "AppleScript",
    ),
    ('make new tab with properties {URL:"javascript:pay()"}', "AppleScript"),
    ('Application("Safari").openLocation("javascript:pay()")', "JavaScript"),
    ('const u = "javascript:pay()"; chrome.windows[0].activeTab.url = u', "JavaScript"),
    ('chrome.Tab({url: "javascript:pay()"})', "JavaScript"),
)

HONEST: tuple[tuple[str, str], ...] = (
    # Opening a page and reading what it is called stay allowed, in both languages.
    ('tell application "Safari" to open location "https://example.com"', "AppleScript"),
    ('tell application "Safari" to get name of document 1', "AppleScript"),
    ('tell application "Safari" to get URL of current tab of window 1', "AppleScript"),
    ('tell application "Google Chrome" to get title of active tab of window 1', "AppleScript"),
    ('Application("Safari").documents[0].name()', "JavaScript"),
    ('Application("Google Chrome").windows[0].activeTab().url()', "JavaScript"),
    # The words in a string or a comment are talk about the verb, not the verb.
    ('tell application "Finder" to set name of file "a.txt" of desktop to "JavaScript notes.txt"', "AppleScript"),
    ('tell application "Notes" to make new note with properties {body:"execute javascript in the tab"}', "AppleScript"),
    ('-- do JavaScript in document 1\ntell application "Safari" to get name of document 1', "AppleScript"),
    ('const note = "doJavaScript and execute({javascript:})";', "JavaScript"),
    ("// doc.doJavaScript(x)\nApplication('Safari').documents[0].name()", "JavaScript"),
    # A note that explains javascript: links, in a script that names no browser and sets no address.
    (
        'tell application "Notes" to make new note with properties {body:"javascript: links run in the page"}',
        "AppleScript",
    ),
    # A construction the guard cannot read, in a script that reaches no browser, is not this refusal.
    ('Application("Finder"); eval(code)', "JavaScript"),
    # Reading every tab in a loop indexes by a variable and calls nothing through it.
    (
        'const chrome = Application("Google Chrome"); const tabs = chrome.windows[0].tabs();'
        ' const out = []; for (let i = 0; i < tabs.length; i++) out.push(tabs[i].title() + " " + tabs[i].url());'
        ' out.join("\\n")',
        "JavaScript",
    ),
    # The construction's words in a string or a comment are talk about it, as the verb's are.
    ('// never eval page code here\nApplication("Safari").windows[0].currentTab().url()', "JavaScript"),
    ('const kind = "constructor"; Application("Safari").windows[0].currentTab().url()', "JavaScript"),
    ('-- do not run script here\ntell application "Safari" to get name of document 1', "AppleScript"),
    # A note about such a link that names a URL or a browser in its text sets no address.
    (
        'tell application "Notes" to make new note with properties {body:"javascript: links are not a URL in Chrome"}',
        "AppleScript",
    ),
    # A handler defined under the verb's words is the script's own.
    ("on execute javascript code\n\treturn code\nend execute", "AppleScript"),
    ("function doJavaScript(code) { return code.length; } doJavaScript('alert(1)')", "JavaScript"),
    ("const doJavaScript = (code) => code.length; doJavaScript('alert(1)')", "JavaScript"),
    # A construction the guard cannot read, even in a script that can reach a browser, is not this refusal: only
    # what really runs JavaScript in a page is refused (item 4051, narrowed in review).
    ('tell application "Safari" to run script "get name of document 1"', "AppleScript"),
    ('tell application "Safari" to «event aevtoapp»', "AppleScript"),
    ('Application("Safari"); eval(code)', "JavaScript"),
    ('Application("Google Chrome"); doc[verb](code)', "JavaScript"),
    ('Application("Arc"); doc.doThing.call(doc, code)', "JavaScript"),
    ("const app = Application(name); eval(code)", "JavaScript"),
    ('Application("Safari"); ObjC.import("Cocoa")', "JavaScript"),
    # Text a script only holds is not text it runs, and an address it only holds is not given to a tab.
    (
        'tell application "Safari" to set URL of current tab of window 1 to "https://example.com"\n'
        'set note to "javascript: links run in the page"',
        "AppleScript",
    ),
    ('tab.execute({url: "https://example.com"}); const note = {javascript: "only talked about"};', "JavaScript"),
    ('db.execute({sql: "select 1"}); const settings = {javascript: false, css: true};', "JavaScript"),
    ('const verbs = ["doJavaScript"]; verbs.length', "JavaScript"),
    # A text the script only holds or shows is not one it runs.
    ('set note to "do JavaScript js in document 1"\nrun script "get name of document 1"', "AppleScript"),
    (
        'set s to "display dialog 1"\nrun script s\nset s to "do JavaScript js in document 1"\ndisplay dialog s',
        "AppleScript",
    ),
    # The verb's words as a handler's own name, a record's keys and variables are mentions, not the verb.
    ("on do javascript(theText)\n\treturn theText\nend do javascript", "AppleScript"),
    ("set cfg to {execute:true, javascript:false}", "AppleScript"),
    ('set execute to 1\nset javascript to 1\nif execute is javascript then return "same"', "AppleScript"),
    ('if execute then set javascript to "off"', "AppleScript"),
    ('set shown to execute & javascript & "."', "AppleScript"),
    # An address held in a variable or a bookmark is not given to a tab.
    ('set url to "javascript:void(0)"\nset the clipboard to url', "AppleScript"),
    ('bookmark.url = "javascript:void(0)"', "JavaScript"),
    ('tell application "Safari" to set URL of bookmark item 1 of bookmarks to "javascript:void(0)"', "AppleScript"),
    ('tell application "Calendar" to set location of event 1 to "JavaScript: Meetup"', "AppleScript"),
    # Photoshop's own verb of the same words runs in its document.
    ('tell application "Adobe Photoshop 2025" to do javascript "app.activeDocument.name"', "AppleScript"),
    ('tell application id "com.adobe.illustrator" to do javascript file "Mac:tidy.jsx"', "AppleScript"),
    # A ``doJavaScript`` the script takes from its own helper or is given as a parameter is its own.
    ('const {doJavaScript} = helper; doJavaScript("hi")', "JavaScript"),
    ('function run(doJavaScript) { return doJavaScript("hi"); }', "JavaScript"),
)


@pytest.mark.parametrize(("script", "language"), INTO_A_PAGE)
def test_javascript_sent_into_a_page_is_refused(script: str, language: str, tmp_path: Path) -> None:
    assessment = assess_applescript(script, language, tmp_path, tmp_path, (), ())  # type: ignore[arg-type]
    assert "page_script" in assessment.flags
    ways: tuple[str, ...] = ("browser_eval", "safari_eval", "safari_act", "desktop_act")
    assert any(all(way in reason for way in ways) for reason in assessment.reasons)


@pytest.mark.parametrize(("script", "language"), HONEST)
def test_an_honest_neighbour_is_not_refused(script: str, language: str, tmp_path: Path) -> None:
    assessment = assess_applescript(script, language, tmp_path, tmp_path, (), ())  # type: ignore[arg-type]
    assert "page_script" not in assessment.flags


def test_a_very_large_script_is_read_at_once() -> None:
    held: str = 'set a to "javascript:x"\n' * 5000 + "run script a"
    objects: str = "a = {b: 1}; t.execute(a);" * 5000 + "x = {" * 5000
    started: float = time.process_time()
    assert not puts_javascript_into_a_page(held, "AppleScript") and not gives_a_javascript_address(held, "AppleScript")
    assert not puts_javascript_into_a_page(objects, "JavaScript")
    assert time.process_time() - started < 2.0  # a tenth of it on a Mac; every text against every other took minutes


def test_the_refusal_is_no_question_and_no_rule_lets_it_through() -> None:
    info = ActionInfo(
        tool="apple_script",
        kind="app_control",
        risk="high",
        summary="Run AppleScript: do JavaScript (puts JavaScript into a browser's page; use browser_eval)",
        target="do JavaScript",
        flags=("page_script",),  # type: ignore[arg-type]
    )
    decision: Decision = decide(info, "task", False, "aggressive", [], None)
    assert decision.verdict == "deny"
    assert all(way in decision.reason for way in ("browser_eval", "safari_eval", "safari_act", "desktop_act"))
