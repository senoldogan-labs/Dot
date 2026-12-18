"""Whether a script run in a page only reads it (item 2275): read from its text by a list of what reads, so that every
way of acting, the ones nobody listed among them, is held to act. No page is opened."""

import pytest

from dotagent.agent import page_script
from dotagent.agent.page_script import Token, Unreadable, acts, reads, script_tokens

_READS: tuple[str, ...] = (
    "document.title",
    "return [...document.querySelectorAll('a')].map(a => ({text: a.innerText.trim(), href: a.href}))",
    "(() => { const out = []; for (const r of document.querySelectorAll('i')) out.push(r.innerText); return out })()",
    "(async () => { const r = await fetch('/api/jobs'); const j = await r.json(); return j.items.map(x => x.name) })()",
    "const seen = new Set(); document.querySelectorAll('li').forEach(li => seen.add(li.textContent)); return [...seen]",
    "await new Promise(r => setTimeout(r, 500)); return document.body.innerText.slice(0, 2000)",
    "const m = location.href.match(/id=(\\d+)/); return m ? m[1] : null",
    "let n = 0; for (let i = 0; i < 3; i++) { n += i } return n",
    "let a = 1, b = 2; b = a + b; return b",
    "const out = {}; out.title = document.title; out['n'] = 1; return JSON.stringify(out)",
    "return `${document.title} - ${location.pathname.replace('/', '')}`",
    "const r = await fetch(`/s?q=${encodeURIComponent('a')}`, {credentials: 'include', headers: {'A': 'b'}}); return r",
    "const r = await fetch('/x', {method: 'GET'}); return await r.text()",
    "window.scrollBy(0, 800); await new Promise(r => setTimeout(r, 300)); return document.querySelectorAll('i').length",
    "function pick(el) { return el.innerText } return [...document.querySelectorAll('h2')].map(pick)",
    "return [...document.querySelectorAll('[role=dialog]')].pop()?.innerText ?? ''",
    "return location.pathname.split('/').filter(Boolean).pop()",
    "return jobs.map(j => ({title: j.title, location: j.location?.city, history: j.history}))",
    "return document.title.length / 2",
    "const out = []; for (const a of document.links) out.push(a.href); for (const k in out) { out[k] = 1 } return out",
    "let last; for (last of [1, 2, 3]) {} for (let i = 0; i < 3; i++) {} return last",
    "return [...document.querySelectorAll('h2')].map(h => h.innerText).sort().reverse()",
    "const {title: heading} = document; return Object.keys({heading}).sort()",
    # What a text, a comment or a pattern says is no code.
    "return document.querySelector('.select-box .click-me, a[href*=\"x(y)\"]').textContent  // el.click()",
    "/* el.remove() */ return 'el.value = 1; location.assign(u)'",
    "return /el\\.click\\(\\)/.test(document.body.innerHTML)",
)

_ACTS: tuple[str, ...] = (
    "document.querySelector('button').click()",
    "document.forms[0].submit()",
    "form.requestSubmit()",
    "el.focus()",
    "el.remove()",
    "el.setAttribute('value', 'x')",
    "el.classList.add('open')",
    "el.dispatchEvent(new Event('input'))",
    "document.execCommand('copy')",
    "document.write('x')",
    "form.reset()",
    "alert('x')",
    "doSearch()",
    "window.app.save()",
    "window.__stash()",
    "navigator.clipboard.writeText('x')",
    "navigator.sendBeacon('/x', 'y')",
    # A library's ways of clicking, typing and sending.
    "$(el).trigger('click')",
    "$(el).val('x')",
    "$.post(url, data)",
    "axios.post(url)",
    "$.ajax({type: 'POST'})",
    # A field, the page's content, its storage and its address set.
    "el.value = 'x'",
    "el['value'] = 'x'",
    "el.value += 'x'",
    "el.checked = true",
    "el.innerHTML = ''",
    "el.scrollTop++",
    "Object.assign(el, {value: 'x'})",
    "els.forEach(el => { el.value = 'x' })",
    "document.cookie = 'a=b'",
    "localStorage.setItem('a', 'b')",
    "localStorage.a = 'b'",
    "sessionStorage['a'] = 'b'",
    "window.seen = 1",
    "name = 'x'",
    "a = b = 3",
    "delete window.foo",
    "location = 'https://x'",
    "location.href = 'https://x'",
    "location.assign('https://x')",
    "location.replace('https://x')",
    "const l = location; l.replace('https://x')",
    "window.location.reload()",
    "history.back()",
    "history.pushState({}, '', '/x')",
    "window.open('https://x')",
    # What a loop writes each time round, and a key of a pattern, which names no variable of the script's.
    "for (el.value of ['two']) {}",
    "for (el.value in obj) {}",
    "for (document.body.dataset.x of ['1']) {}",
    "for ({checked: el.checked} of boxes) {}",
    "for (name of ['x']) {}",
    "for await (el.value of stream) {}",
    "const {value: v} = el; value = 'x'",
    "window.list.sort()",
    "app.rows.reverse()",
    # A request that writes, however its method is given.
    "fetch(url, {method: 'POST', body: '{}'})",
    "fetch(url, {'method': 'DELETE'})",
    "fetch(url, {method: verb})",
    "fetch(url, opts)",
    "fetch(url, {...opts})",
    "fetch(url, {['met' + 'hod']: 'POST'})",
    "fetch(new Request(url, {method: 'POST'}))",
    "const f = fetch; f(url, {method: 'POST'})",
    "new XMLHttpRequest()",
    "new WebSocket('wss://x')",
    "new Image().src = 'https://x'",
    # A call that is not written as a plain call.
    "el['click']()",
    "el[name]()",
    "(0, el.click)()",
    "el.click.call(el)",
    "Reflect.apply(el.click, el, [])",
    "el.click?.()",
    "el?.click()",
    "void el.click()",
    "handlers.find(h => h.name === 'save')()",
    "const c = el.classList; c.add('open')",
    "const go = window.open; go('https://x')",
    "window.dataLayer.push({event: 'buy'})",
    "tag`el.click()`",
    "`${el.click()}`",
    "(function () { el.click() })()",
    "(() => el.click())()",
    # Code given as text.
    "eval('el.click()')",
    "new Function('el.click()')()",
    "setTimeout('el.click()', 0)",
    "setTimeout(`el.click()`, 0)",
    "setTimeout(code, 0)",
    "setTimeout(alert)",
    "import('https://x/y.js')",
    # A text, a comment or a pattern beside the act does not hide it.
    "el.click()  // just reading",
    "/* read */ el.click()",
    "const s = 'safe'; el.click()",
    'if (ok) /"/.test(s) && el.click(); x = "a"',
    "const out = []; out.el = document.body; out.el.remove()",
)


@pytest.mark.parametrize("script", _READS)
def test_a_script_that_only_reads_is_read_as_one(script: str) -> None:
    assert acts(script) is None, acts(script)
    assert reads(script)


@pytest.mark.parametrize("script", _ACTS)
def test_a_script_that_acts_is_held_to_act_however_it_is_written(script: str) -> None:
    assert acts(script) is not None
    assert not reads(script)


def test_what_cannot_be_read_is_held_to_act_and_an_empty_script_reads_nothing() -> None:
    for script in ("return 'unterminated", "return `a ${b", "return (a", "return a ]", "/* no end", "a # b \\ c"):
        why: str | None = acts(script)
        assert why is not None and why.startswith("unreadable"), script
    assert not reads("") and not reads("   ")


def test_a_texts_words_are_not_tokens_and_a_template_gives_its_code() -> None:
    """The contents of a text are kept only when they are one plain word (a member reached by its name, a request's
    method); the code a template holds is read as code."""
    assert script_tokens("a['click']") == [
        Token(kind="id", text="a"),
        Token(kind="p", text="["),
        Token(kind="str", text="click"),
        Token(kind="p", text="]"),
    ]
    assert [token.text for token in script_tokens("'el.click()' + /x(y)/g")] == ["", "+", ""]
    assert "click" in [token.text for token in script_tokens("`n: ${el.click()}`")]
    with pytest.raises(Unreadable):
        script_tokens("'no end")


def test_why_a_script_is_held_to_act_names_what_it_did() -> None:
    assert acts("el.click()") == "call: click"
    assert acts("el.value = 'x'") == "assign: a member of el"
    assert acts("fetch(u, {method: 'POST'})") == "fetch: method"
    assert acts("location.replace(u)") == "call: replace with one argument"


def test_declared_functions_own_callees_and_timer_callbacks_keep_their_rules() -> None:
    assert acts("function* items(xs) { yield xs } return [...items([1])]") is None
    assert acts("function pick(el) { return el.innerText } return pick(document.body)") is None
    assert acts("const run = fn => fn(1); return run") is None
    assert acts("step => { setTimeout(() => {}, 0); requestAnimationFrame(step) }") is None
    assert acts("step => setTimeout(step.bind(el), 0)") == "setTimeout: no function of the script's own"
    assert acts("'click'()") == "call of a text"


def test_template_braces_dot_numbers_and_ambiguous_slashes_scan_cleanly() -> None:
    assert reads("return `v: ${{a: .5}.a}` // end")
    assert [token.kind for token in script_tokens(".5 + a.b")] == ["num", "p", "id", "p", "id"]
    with pytest.raises(Unreadable, match="slash"):
        script_tokens("a / 'x' / b")


def test_own_names_reads_declarations_functions_catches_and_arrows() -> None:
    declared = page_script.read_script("let empty, n = 1; const pick = x => x, box = new Map(), {a: v} = box; let;")
    assert page_script.own_names(declared) == page_script.Names(
        variables=frozenset({"empty", "n", "pick", "box", "v"}),
        parameters=frozenset({"x"}),
        functions=frozenset({"pick"}),
        made=frozenset({"box"}),
    )
    routine = page_script.read_script("function* items(step = 1) { try { items(step) } catch ({message: err}) {} }")
    assert page_script.own_names(routine) == page_script.Names(
        variables=frozenset({"err"}),
        parameters=frozenset({"step"}),
        functions=frozenset({"items"}),
        made=frozenset(),
    )
    assert page_script._declared_entry(page_script.read_script("const return"), "const", 1) is None
    assert page_script._arrow_parameters(page_script.read_script("1 => 2"), 1) == frozenset()
    assert reads("const pick = el => el.innerText; return [...document.querySelectorAll('h2')].map(pick)")
