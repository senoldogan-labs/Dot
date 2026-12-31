"""Text helpers: truncation, secret redaction and blob stripping for logs and errors, the fences around text that is
data, and times of day."""

import codecs
import re
import unicodedata
from bisect import bisect_left
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import datetime
from operator import itemgetter

from pydantic import JsonValue

from dotagent.core.secret_fields import FOLDER_NAME, SECRET_NAME, SHORT_NAMES, secret_field
from dotagent.core.secret_forms import (
    PRIVATE_KEY_BEGIN,
    PRIVATE_KEY_END,
    Shown,
    cut_piece,
    values_masked,
    words_masked,
)

# What a pattern matches is masked; one with two groups keeps them (a URL up to the colon before its password, the
# name of a secret and what stands between it and its value, or a header up to its credentials) and masks the rest.
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # A private key in PEM or OpenPGP's armour, to its end or to the end of the text.
    re.compile(rf"{PRIVATE_KEY_BEGIN}[\s\S]*?(?:{PRIVATE_KEY_END}|\Z)"),
    # The password of a URL: scheme://user:password@host.
    re.compile(r"(?i)\b([a-z][a-z0-9+.\-]{0,30}://[^\s/@:]+)(:)[^\s/]+(?=@[^\s/@]+)"),
    # Keys and tokens by the forms their services give them, each where a word starts and not after a hyphen (so the
    # end of "task-management" or "risk-free-returns" is no key, review Y4): OpenAI's and Anthropic's; GitHub's, an AWS
    # access key id, a Google API key, Slack's and a JSON web token; Stripe's secret and restricted keys and its webhook
    # secrets, GitLab's tokens, npm's, Hugging Face's, a Twilio API key and SendGrid's.
    re.compile(r"(?<![\w-])sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(
        r"(?<![\w-])(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,}|(?:AKIA|ASIA)[0-9A-Z]{16}\b"
        r"|AIza[0-9A-Za-z_\-]{35}|xox[abprs]-[0-9A-Za-z\-]{10,}"
        r"|eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})"
    ),
    re.compile(
        r"(?<![\w-])(?:[rs]k_(?:live|test)_[0-9A-Za-z]{10,}|whsec_[0-9A-Za-z+/=]{20,}|gl(?:pat|dt|rt)-[0-9A-Za-z_\-]{20,}"
        r"|npm_[0-9A-Za-z]{36}\b|hf_[0-9A-Za-z]{30,}|SK[0-9a-fA-F]{32}\b|SG\.[0-9A-Za-z_\-]{16,}\.[0-9A-Za-z_\-]{16,})"
    ),
    # The credentials of an Authorization header: Basic ones, a bearer token, and those of any other scheme or of none.
    re.compile(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?basic)(\s+)[A-Za-z0-9+/=]{4,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?)((?:[a-z][a-z0-9\-]*\s+)?)[A-Za-z0-9._~+/=\-]{16,}"),
    # The cookies of a Cookie or Set-Cookie header, with the attributes among them.
    re.compile(
        r"(?i)\b((?:set-)?cookie)([\"']?\s*:\s*[\"']?)[^\s=;\"']+=[^\s;\"']*(?:;\s*[^\s=;\"']+(?:=[^\s;\"']*)?)*"
    ),
)
# The value given to a key that names a secret (``SECRET_NAME``): quoted (spaces and all), or a run of characters, after
# an authentication scheme that is kept (``Authorization: Token x``).
_SECRET_VALUE: str = (
    r"(?P<value>\"(?:[^\"\\\n]|\\.)*\"|'[^'\n]*'"
    r"|(?P<scheme>(?:basic|bearer|token|digest|apikey|api-key|negotiate|ntlm|oauth|key|sso-key|dpop)\s+)?"
    r"(?P<bare>[^\s\"',}]+))"
)
# What stands before the quote of bytes (``b'…'``) or of another string in Python.
_PREFIX: str = r"(?:(?:r[bf]?|[bf]r?|u)(?=[\"']))?"
# A secret given by its key's name: ``key=value``, ``KEY='value'``, ``key: value``, ``"key": "value"`` and
# ``--key=value``; and ``--key value``, an option and its value (one that is not another option).
_SECRET_FIELDS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"(?i)(?<![\w.\-])(?P<name>{SECRET_NAME})(?P<between>[\"']?\s*[:=]\s*{_PREFIX}){_SECRET_VALUE}"),
    re.compile(rf"(?i)(?<![\w.\-])(?P<name>--?{SECRET_NAME})(?P<between>\s+)(?!-){_SECRET_VALUE}"),
)
# A string of a program, where a bracket closes nothing.
_STRING: str = r"(?:\"(?:[^\"\\\n]|\\.)*+\"|'(?:[^'\\\n]|\\.)*+')"
# How a value of a program that is no string begins: a call, a list, a tuple or an object (``bytearray(b'…')``), and one
# in angle brackets (``<Kind.KEY: '…'>``), which is read to its end at once.
_OPENS: re.Pattern[str] = re.compile(r"[\w.]*+[(\[{]")
_ANGLED: re.Pattern[str] = re.compile(rf"<[\w.]++:(?:(?:[^\"'<>\n]++|{_STRING})*+>|[^\n]*+)")
# The next piece of what stands in brackets: words, a string, or one sign.
_PIECE: re.Pattern[str] = re.compile(rf"[^\"'()\[\]{{}}\n]++|{_STRING}|[\s\S]")
# How far a call or a list is followed over the lines after its own.
OVER_LINES_CHARS: int = 2_000
# How far before its value the name of a field is looked for (:func:`settled_end`).
_NAME_CHARS: int = 400
# A string of one word long enough for a key.
_QUOTED_WORD: re.Pattern[str] = re.compile(r"""(?P<quote>["'])(?P<word>[A-Za-z0-9_+/=.\-]{8,}+)(?P=quote)""")
# A string that looks like a key wherever it stands: letters and digits run together, and no path.
_KEY_SHAPED: re.Pattern[str] = re.compile(r"(?=[^\d]*\d)(?=[^A-Za-z]*[A-Za-z])[A-Za-z0-9_+=.\-][A-Za-z0-9_+/=.\-]{7,}")
# How far into a call or a list a key is looked for: a line of many open brackets is not read to its end at each.
_KEY_LOOK_CHARS: int = 2_000
# Shell-shaped words for display redaction. Quoted and escaped pieces can be adjacent in the same word.
_WORD: str = r"""(?:'[^'\n]*+'|"(?:[^"\\\n]++|\\[^\n])*+"|\\[^\n]|[^\s'"\\|;&]++)++"""
_COMMAND_PART: re.Pattern[str] = re.compile(rf"""(?:{_WORD}|[^\S\n]++|['"\\])++""")
_WORD_TOKEN: re.Pattern[str] = re.compile(_WORD)
_LONG_USER_OPTION: re.Pattern[str] = re.compile(rf"(?i)((?<![\w-])--(?:proxy-)?user(?:\s+|=))({_WORD})")
_CURL: re.Pattern[str] = re.compile(r"(?i)\bcurl\b")
_CURL_USER_OPTION: re.Pattern[str] = re.compile(rf"(\s-[A-Za-z]{{0,8}}[uU](?:\s+|=)?)((?!-){_WORD})")
# Each: the tool's name, the word that must follow it (or None), and its password option after them.
_COMMAND_PASSWORDS: tuple[tuple[re.Pattern[str], re.Pattern[str] | None, re.Pattern[str]], ...] = (
    (
        re.compile(r"(?i)\b(?:docker|podman|nerdctl|buildah|helm)\b"),
        re.compile(r"(?i)\blogin\b"),
        re.compile(rf"(\s-p)(=|\s*){_WORD}"),
    ),
    (
        # ``aws configure set <name> <value>`` of a secret, the options of aws anywhere before.
        re.compile(r"(?i)\baws\b"),
        re.compile(r"(?i)\bconfigure\b"),
        re.compile(rf"(?i)(\bset\s+(?:-\S+\s+\S+\s+)?\S{{0,60}}?(?:secret|token|password)\S{{0,60}})(\s+){_WORD}"),
    ),
    (
        re.compile(r"(?i)\b(?:mysql|mysqldump|mysqladmin|mysqlimport|mysqlshow|mysqlcheck|mariadb(?:-dump|-admin)?)\b"),
        None,
        re.compile(rf"(\s-p)()(?!-){_WORD}"),
    ),
)
_HTPASSWD: re.Pattern[str] = re.compile(r"(?i)\bhtpasswd\b")
# The options of ``htpasswd`` that take a value (a cost, rounds), which is no file, user nor password.
_HTPASSWD_VALUES: str = "Cr"
_COMMAND_WORDS: tuple[str, ...] = (
    "curl",
    "login",
    "sshpass",
    "configure",
    "mysql",
    "mariadb",
    "htpasswd",
    "--user",
    "--proxy-user",
)


def _mask_user_password(match: re.Match[str]) -> str:
    """Keep the option and username, masking the rest of the same word after the colon."""
    word: str = match[2]
    user, separator, password = word.partition(":")
    if not user or not separator or not password:
        return match.group()
    quote: str = user[0] if user[0] in ("'", '"') and user[0] not in user[1:] else ""
    return f"{match[1]}{user}:***{quote}"


def _mask_command_part(match: re.Match[str]) -> str:
    part: str = _LONG_USER_OPTION.sub(_mask_user_password, match.group())
    curl: re.Match[str] | None = _CURL.search(part)
    if curl is not None:
        part = part[: curl.end()] + _CURL_USER_OPTION.sub(_mask_user_password, part[curl.end() :])
    for tool, needed, option in _COMMAND_PASSWORDS:
        found: re.Match[str] | None = tool.search(part)
        if found is None:
            continue
        start: int = found.end()
        if needed is not None:
            after: re.Match[str] | None = needed.search(part, start)
            if after is None:
                continue
            start = after.end()
        part = part[:start] + option.sub(_mask_match, part[start:])
    return _mask_sshpass(_mask_htpasswd(part))


def _mask_command_passwords(text: str) -> str:
    """Mask shell-shaped password fields without evaluating the text or splitting quoted punctuation."""
    lowered: str = text.lower()
    if not any(word in lowered for word in _COMMAND_WORDS):
        return text
    return _COMMAND_PART.sub(_mask_command_part, text)


_SSHPASS: re.Pattern[str] = re.compile(r"(?i)\bsshpass\b")
# The options of ``sshpass`` that take a value that is no password (a file, a descriptor, a prompt).
_SSHPASS_VALUES: frozenset[str] = frozenset({"-f", "-d", "-P"})


def _mask_sshpass(part: str) -> str:
    """``part`` with the password ``sshpass -p`` is given masked (``-p pw`` or ``-ppw``), read among sshpass's own
    options alone: they end at the command it runs, whose ``-p`` (``ssh -p 2222``) is that command's."""
    named: re.Match[str] | None = _SSHPASS.search(part)
    if named is None:
        return part
    tokens: list[re.Match[str]] = []
    for token in _WORD_TOKEN.finditer(part, named.end()):
        tokens.append(token)
        if len(tokens) > 12:
            break
    index: int = 0
    while index < len(tokens):
        word: str = tokens[index].group()
        if word == "-p" and index + 1 < len(tokens):
            secret: re.Match[str] = tokens[index + 1]
            return f"{part[: secret.start()]}***{part[secret.end() :]}"
        if word.startswith("-p") and len(word) > 2:
            return f"{part[: tokens[index].start() + 2]}***{part[tokens[index].end() :]}"
        if not word.startswith("-"):
            return part
        index += 2 if word in _SSHPASS_VALUES else 1
    return part


def _mask_htpasswd(part: str) -> str:
    """``part`` with the password ``htpasswd -b`` is given masked: its third word after the options (file, user,
    password), its second with ``-n`` (no file), the value of ``-C`` and ``-r`` left out of the count."""
    named: re.Match[str] | None = _HTPASSWD.search(part)
    if named is None:
        return part
    letters: str = ""
    positional: list[re.Match[str]] = []
    skip: bool = False
    for token in _WORD_TOKEN.finditer(part, named.end()):
        word: str = token.group()
        if skip:
            skip = False
        elif word.startswith("-") and len(word) > 1 and not positional:
            letters += word[1:]
            skip = word[-1] in _HTPASSWD_VALUES
        else:
            positional.append(token)
    at: int = 1 if "n" in letters else 2
    if "b" not in letters or len(positional) <= at:
        return part
    secret: re.Match[str] = positional[at]
    return f"{part[: secret.start()]}***{part[secret.end() :]}"


# What a key that names a secret may be given that is no secret (item 690): nothing more than a mask or a run of dots,
# an environment variable's name (``$TOKEN``, ``${TOKEN}``, ``%TOKEN%``: upper case, digits and underscores, so that
# ``$Tr0ngPass1`` is a password), a hint in angle brackets (``<your key>``: words, no digit, so that ``<abc12345>`` is a
# value), a template (``{{ token }}``, ``${{ secrets.TOKEN }}``), a run of ``x`` or a word for none. An unquoted value
# stops at a space or a brace, so the start of a hint or a template is enough.
_PLACEHOLDER: re.Pattern[str] = re.compile(
    r"[*.…]*|<[A-Za-z _\-]*>?|\$\{[A-Z0-9_]*\}?|\$[A-Z_][A-Z0-9_]*|\$?\{\{.*|%[A-Z0-9_]+%"
    r"|(?i:none|null|nil|true|false|undefined|redacted|hidden|x+)"
)
_PASSWORD_NAME: re.Pattern[str] = re.compile(r"(?i)passw(?:or)?d")
# A name that is a short name alone: one with a prefix (``DB_PASS``, ``SMTP_PASS``) names a password after ``: `` too,
# as YAML writes it (the review of the fifth push).
_SHORT_NAME: re.Pattern[str] = re.compile(rf"(?i)^-*{SHORT_NAMES}$")
# A value after ``key: `` stands where prose stands too (``Authorization: required for every request``): it is a secret
# when it is long, or has a digit, a capital beside small letters or a sign in it.
_LONG_VALUE_CHARS: int = 12
_SHORT_VALUE_CHARS: int = 8
_SECRET_SIGNS: re.Pattern[str] = re.compile(r"\d|[_\-./+=~]|[a-z].*[A-Z]|[A-Z].*[a-z]")
# A value is masked from this many characters on (a password's from one).
_MIN_VALUE_CHARS: int = 4
# The values known to be secrets (:func:`redact_known`) are masked wherever they stand from this many characters on: a
# shorter one, masked so, would cut words of every text it is in.
KNOWN_SECRET_MIN_CHARS: int = 8
# The shortest value a card holds as a secret (item 3782): shorter values are refused with the reason shown on the card,
# and a held value from this length on is masked by its exact value where commands print it and the chat shows it. It
# is the shortest value filled into a page that is masked too (item 3776), as a word of its own: four digits are a PIN,
# and three characters would stand for too many ordinary words and numbers.
HELD_SECRET_MIN_CHARS: int = 4
# What a known secret (:func:`mask_held`) is masked with, wherever it is masked: the executor's pass over a tool's
# result and the browser's own pass over its lines share it, so a value masked by one reads the same as by the other
# (item 3988).
SECRET_MASK: str = "***"

# The marks of Markdown a plain line leaves out (``plain_line``): a fence's line whole; a heading's, a quote's and a
# list item's mark at the start of a line; bold, strike and code marks anywhere. A link or an image keeps its words.
_FENCE_LINE: re.Pattern[str] = re.compile(r"^[ \t]*(?:```|~~~).*$", re.MULTILINE)
_LINE_MARK: re.Pattern[str] = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+(?:\[[ xX]\][ \t]+)?|\d{1,3}[.)][ \t]+)", re.MULTILINE
)
_INLINE_MARK: re.Pattern[str] = re.compile(r"\*\*|__|~~|`")
_LINK: re.Pattern[str] = re.compile(r"!?\[([^\]]*)\]\([^)\s]*\)")
_SPACES: re.Pattern[str] = re.compile(r"\s+")

# The escape sequences of a terminal.
_ANSI: re.Pattern[str] = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")

_BLOB_THRESHOLD: int = 400
_WINDOW_SLACK: float = 0.8  # a window ends at a line or word break found in its last fifth
# A cheap overestimate of how many characters one token holds, for budgets estimated before a provider counts.
CHARS_PER_TOKEN: float = 3.2


def bom_encoding(head: bytes) -> str:
    """The encoding of a text by its byte order mark, else UTF-8."""
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    return "utf-8"


def fold_search(text: str) -> str:
    """Case, accents and the Turkish dotted/dotless i do not matter when looking for a name."""
    decomposed: str = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char)).replace("ı", "i").strip()


def fold_menu_title(title: str) -> str:
    """A menu title as it is compared, by the lookup that presses a menu entry and by the review that judges the path
    (item 2529): without a trailing ellipsis, and whatever the width, the case, the accents and the Turkish dotted or
    dotless i ("Görünüm" is "gorunum", "İçe Aktar…" is "ice aktar", "Apple…" is "apple")."""
    return fold_search(unicodedata.normalize("NFKC", title).strip().removesuffix("…").removesuffix("..."))


def _omitted_mark(count: int) -> str:
    return f"\n...[{count} chars omitted]...\n"


def truncate_middle(text: str, max_chars: int) -> str:
    """Keep the head and tail of ``text`` and mark how many characters were dropped, the mark within ``max_chars``: a
    text shortened again to the same size stays as it is, so the old tool output of a run is shortened once and the
    provider's cache keeps it (item 237). A size under the mark's own gives the mark alone."""
    if len(text) <= max_chars:
        return text
    return truncate_middle_from_ends(text, text, len(text), max_chars)


def with_short_texts(value: JsonValue, max_chars: int) -> JsonValue:
    """``value`` with every text in it kept to ``max_chars`` (:func:`truncate_middle`); keys and the rest stay."""
    if isinstance(value, str):
        return truncate_middle(value, max_chars)
    if isinstance(value, list):
        return [with_short_texts(item, max_chars) for item in value]
    if isinstance(value, dict):
        return {key: with_short_texts(item, max_chars) for key, item in value.items()}
    return value


def truncate_middle_from_ends(prefix: str, suffix: str, length: int, max_chars: int) -> str:
    """Shorten text already known to be too long, with up to ``max_chars`` characters retained at each end."""
    # The count has at most as many digits as the length of the text, so a mark sized for that one fits.
    room: int = max(0, max_chars - len(_omitted_mark(length)))
    head: int = room * 2 // 3
    tail: int = room - head
    return f"{prefix[:head]}{_omitted_mark(length - head - tail)}{suffix[len(suffix) - tail :]}"


# How an address in a result says that a part of it was left out (item 4455): no address of the web holds it.
_LEFT_OUT: str = "[shortened: "
# A value of an address up to this long is shown whole. A signature has some 340 characters and the answer of a signed
# sign-in thousands; an id, a search or the way back after a sign-in is shorter.
_ADDRESS_VALUE_CHARS: int = 200
_LONG_ADDRESS_VALUE: re.Pattern[str] = re.compile(
    rf"(?<==)[^&#]{{{_ADDRESS_VALUE_CHARS + 1},}}|(?<=[?#&])[^&#=]{{{_ADDRESS_VALUE_CHARS + 1},}}"
)
_PART_AT_THE_END: re.Pattern[str] = re.compile(r"[^/?&#=]*\Z")


def short_address(url: str, most: int) -> str:
    """``url`` as a result shows it (item 4455): each long value of its query or its fragment is left out and told by
    its length, while its host, its path, the names and the short values stay. None of a long value stays, since no
    mask finds a part of a secret. An address still longer than ``most`` ends after its last whole part before that."""
    at: int = min((url.find(mark) for mark in "?#" if mark in url), default=len(url))
    shown: str = url[:at] + _LONG_ADDRESS_VALUE.sub(lambda value: _left_out(value[0]), url[at:])
    return shown if len(shown) <= most else _PART_AT_THE_END.sub("", shown[:most], count=1) + _left_out(url)


def _left_out(text: str) -> str:
    return f"{_LEFT_OUT}{len(text)} characters]"


def is_shortened(url: str) -> bool:
    """Whether ``url`` is what :func:`short_address` made of an address, which opens nothing."""
    return _LEFT_OUT in url


def with_addresses(entries: Sequence[tuple[str, str]], most: int) -> tuple[str, ...]:
    """Each line of a listing with the address that ends it, shortened (:func:`short_address`); a line that stands alone
    has it whole, for a run that wants to open or to quote it."""
    if len(entries) == 1:
        return ("".join(entries[0]),)
    return tuple(f"{line}{short_address(url, most)}" for line, url in entries)


def text_window(text: str, start: int, budget: int) -> tuple[str, int]:
    """The part of ``text`` that starts at ``start`` and fits ``budget`` characters, ended at a line or word break when
    one is close; returns the part and the offset where the next part starts."""
    limit: int = min(start + budget, len(text))
    if limit < len(text):
        floor: int = start + int(budget * _WINDOW_SLACK)
        for separator in ("\n", " "):
            found: int = text.rfind(separator, floor, limit)
            if found != -1:
                limit = found + 1
                break
    return text[start:limit], limit


def truncate_tail(text: str, max_chars: int) -> str:
    """Keep the start of ``text`` and mark how many characters were dropped."""
    if len(text) <= max_chars:
        return text
    return f"{text[:max_chars]}\n...[{len(text) - max_chars} more chars]"


def plain_line(text: str, max_chars: int) -> str:
    """``text`` as one line of plain words for a list (item 277): the marks of Markdown left out, its lines and spaces
    run together, at most ``max_chars`` characters."""
    unmarked: str = _LINE_MARK.sub("", _LINK.sub(r"\1", _FENCE_LINE.sub("", text)))
    return _SPACES.sub(" ", _INLINE_MARK.sub("", unmarked)).strip()[:max_chars]


def plain_text(raw: str) -> str:
    """What a terminal shows of ``raw``, without a terminal: escape sequences removed, every line end a ``\\n``."""
    return _ANSI.sub("", raw).replace("\r\n", "\n").replace("\r", "")


def unclosing(body: str, tag: str) -> str:
    """``body`` with every closing tag of ``tag`` in it broken (``<\\/tag``), whatever its case, so that only the end of
    the fence it goes in closes that fence."""
    return re.sub(rf"</(?={re.escape(tag)})", r"<\\/", body, flags=re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """Mask secrets (items 214 and 241, review Y3): keys and tokens by their known forms, private keys, the credentials
    of an Authorization header of any scheme, the cookies of a Cookie or Set-Cookie header, the password of a URL, and
    the value given to a key that names a secret (:func:`secret_value`), whose key is kept."""
    masked: str = text
    for pattern in _SECRET_PATTERNS:
        masked = pattern.sub(_mask_match, masked)
    masked = _mask_command_passwords(masked)
    for fields in _SECRET_FIELDS:
        masked = _mask_fields(masked, fields)
    return masked


def _mask_fields(text: str, fields: re.Pattern[str]) -> str:
    """``text`` with the value of each of ``fields`` that is a secret masked, a call's or a list's to its end (item
    3917), and one that holds what looks like a key whatever its first word is (item 3920)."""
    parts: list[str] = []
    start: int = 0
    keys: list[tuple[int, str]] | None = None
    found: re.Match[str] | None = fields.search(text)
    while found is not None:
        shown: str = _mask_field(found)
        parts += (text[start : found.start()], shown)
        start = found.end()
        if shown == found.group() and found["bare"] is not None:
            keys = _key_shaped_strings(text) if keys is None else keys
            if _holds_key(found, keys):
                shown = f"{found['name']}{found['between']}***"
                parts[-1] = shown
        if found["bare"] is not None and shown != found.group():
            start = max(start, _value_end(text, found.start("bare")))
        found = fields.search(text, start)
    return "".join((*parts, text[start:]))


def _value_end(text: str, start: int) -> int:
    """Where the value of a program at ``start`` of ``text`` ends when it is no string: past the bracket that closes it,
    however many stand in it, and of a call or a list over the lines after its own too (item 3927); at the end of its
    line where nothing closes it. ``start`` when no such value begins there. An object over several lines names its
    fields, each of which is judged by its own name."""
    angled: re.Match[str] | None = _ANGLED.match(text, start)
    if angled is not None:
        return angled.end()
    opened: re.Match[str] | None = _OPENS.match(text, start)
    if opened is None:
        return start
    newline: int = text.find("\n", start)
    line_end: int = len(text) if newline == -1 else newline
    limit: int = line_end if opened.group().endswith("{") else max(line_end, start + OVER_LINES_CHARS)
    closed: int | None = _closed_at(text, opened.end(), limit)
    return line_end if closed is None else closed


def _closed_at(text: str, start: int, limit: int) -> int | None:
    """Where the bracket that opened right before ``start`` is closed, before ``limit``; ``None`` where it is not."""
    depth: int = 1
    piece: re.Match[str] | None = _PIECE.match(text, start, limit)
    while piece is not None:
        if piece.group() in ("(", "[", "{"):
            depth += 1
        elif piece.group() in (")", "]", "}"):
            depth -= 1
        if depth == 0:
            return piece.end()
        piece = _PIECE.match(text, piece.end(), limit)
    return None


def settled_end(text: str) -> int:
    """How much of ``text``, the start of one still being written, :func:`redact_secrets` judges as it will judge the
    whole (item 4021): up to a key that names a secret and is given a call or a list that has not closed yet, whose
    next lines may bring its value. A private key without its end is masked to the end of the text as it is."""
    recent: int = max(0, len(text) - OVER_LINES_CHARS)
    end: int = len(text)
    for fields in _SECRET_FIELDS:
        for found in fields.finditer(text, max(0, recent - _NAME_CHARS)):
            start: int = found.start("bare")
            opened: re.Match[str] | None = _OPENS.match(text, start) if start >= recent else None
            if opened is not None and _closed_at(text, opened.end(), len(text)) is None:
                end = min(end, found.start())
                break
    return end


def _key_shaped_strings(text: str) -> list[tuple[int, str]]:
    """Where each string of ``text`` that has the shape of a key ends, and what it holds, in their order."""
    return [
        (quoted.end(), quoted["word"])
        for quoted in _QUOTED_WORD.finditer(text)
        if _KEY_SHAPED.fullmatch(quoted["word"]) is not None
    ]


def _holds_key(field: re.Match[str], keys: list[tuple[int, str]]) -> bool:
    """Whether the value of ``field`` is a call, a list or an object with one of ``keys`` (the strings of its text that
    look like one, :func:`_key_shaped_strings`) in it, over the lines after its own too. Where the value ends is read
    only for a field with one near it: a long line of brackets would ask for it once a field."""
    start: int = field.start("bare")
    for at in range(bisect_left(keys, start, key=itemgetter(0)), len(keys)):
        end, word = keys[at]
        if end > start + _KEY_LOOK_CHARS:
            return False
        if secret_value(field["name"], word, True):
            return end <= _value_end(field.string, start)
    return False


def mask_known(text: str, known: Sequence[str]) -> str:
    """``text`` with every value of ``known`` (secrets Dot holds, :func:`dotagent.secrets.known_secrets`) masked where
    it stands, the longest first, and nothing else: as it is and in each form a tool, a page or a log writes it back
    (:func:`dotagent.core.secret_forms.forms_of`: JSON-escaped, URL-encoded, form-encoded, HTML-escaped, base64). A
    value from :data:`HELD_SECRET_MIN_CHARS` characters up to :data:`KNOWN_SECRET_MIN_CHARS` (a code, a PIN or a short
    password filled into a page, item 3776) is masked only where it is a word of its own, a shorter one not at all."""
    return mask_held(text, known, ())


def redact_known(text: str, known: Sequence[str]) -> str:
    """``text`` with every value of ``known`` (secrets Dot holds, :func:`dotagent.secrets.known_secrets`) masked where
    it stands (:func:`mask_known`), then :func:`redact_secrets`."""
    return redact_secrets(mask_known(text, known))


def mask_held(text: str, known: Sequence[str], held: Sequence[str]) -> str:
    """:func:`mask_known`, with the values the chats' cards hold (``held``, item 3782) masked wherever they stand from
    :data:`HELD_SECRET_MIN_CHARS` characters on: a command that prints one may glue it to other words. The long values
    of both go in one pass, the longest first, so that a value inside another is masked with it."""
    return _held_masked(Shown(text, ()), known, held).text


def _held_masked(shown: Shown, known: Sequence[str], held: Sequence[str]) -> Shown:
    """:func:`mask_held` for a text whose characters are followed."""
    if not known and not held:
        return shown
    exact: tuple[str, ...] = (*(value for value in known if len(value) >= KNOWN_SECRET_MIN_CHARS), *held)
    short: tuple[str, ...] = tuple(value for value in known if len(value) < KNOWN_SECRET_MIN_CHARS)
    masked: Shown = values_masked(shown, exact, SECRET_MASK, HELD_SECRET_MIN_CHARS)
    return words_masked(masked, short, SECRET_MASK, HELD_SECRET_MIN_CHARS)


def redact_held(text: str, known: Sequence[str], held: Sequence[str]) -> str:
    """:func:`mask_held`, then :func:`redact_secrets`."""
    return redact_secrets(mask_held(text, known, held))


# How often a text that was cut goes under the masks on its way: where it is cut, as every result of a tool, and in the
# chat. A word beside a mask can be a secret that the mask before did not see.
_MASKED_TIMES: int = 3
# What decoding leaves of a letter that is cut in the middle, as a Turkish one of two bytes can be.
_CUT_LETTER: str = "\N{REPLACEMENT CHARACTER}"


def _edge_masked(shown: Shown, secrets: Sequence[str], at_start: bool) -> tuple[Shown, bool]:
    """``shown`` with the piece of one of ``secrets`` at its cut edge masked, and whether there was one: the start of a
    secret at its end, or with ``at_start`` the end of one at its start. It is looked for however the whole would be
    found (:func:`dotagent.core.secret_forms.cut_piece`, item 4219). The shortest piece masked for is what a held value
    is masked from (:data:`HELD_SECRET_MIN_CHARS`): a shorter one at an edge is not told from ordinary text. What is
    left of a letter the cut went through stands beside it, and goes."""
    size: int = len(shown.text)
    kept: str = shown.text.lstrip(_CUT_LETTER) if at_start else shown.text.rstrip(_CUT_LETTER)
    piece: int = cut_piece(kept, secrets, HELD_SECRET_MIN_CHARS, at_start)
    gone: int = size - len(kept) + piece
    if not gone:
        return shown, False
    mask: str = SECRET_MASK if piece else ""
    return shown.under([(0, gone, mask) if at_start else (size - gone, size, mask)]), piece > 0


def mask_held_at_cut(text: str, known: Sequence[str], held: Sequence[str], at_start: bool) -> str:
    """:func:`mask_held` for a text that was cut off at its end, or with ``at_start`` at its start: a piece of a secret
    that the cut divided stands there, which no mask of the whole sees, and would be written and shown as it is (item
    4112). Which is masked first matters where secrets share characters: one masked whole breaks the piece of another,
    and the piece masked first breaks what stands whole beside it, and the rest is found by no mask (item 4235). So both
    orders are taken, each to its end, the masks that come after this one included (:data:`_MASKED_TIMES`), and only
    what both show is shown."""
    secrets: tuple[str, ...] = (*known, *held)
    whole: Shown = Shown(text, range(len(text)))
    masked, late = _edge_masked(_held_masked(whole, known, held), secrets, at_start)
    pieced, soon = _edge_masked(whole, secrets, at_start)
    if not late and not soon:
        return masked.text
    for _ in range(_MASKED_TIMES - 1):
        masked = _held_masked(masked, known, held)
    for _ in range(_MASKED_TIMES):
        pieced = _held_masked(pieced, known, held)
    both: set[int] = {*masked.came_from} & {*pieced.came_from}
    parts: list[str] = []
    for at in range(len(text)):
        if at in both:
            parts.append(text[at])
        elif at == 0 or at - 1 in both:
            parts.append(SECRET_MASK)
    return "".join(parts)


def secret_value(name: str, value: str, prose: bool) -> bool:
    """Whether ``value``, given to the key ``name`` that names a secret, is one to mask: not a placeholder nor a mask
    already (:data:`_PLACEHOLDER`); a password's whatever it is, another's from :data:`_MIN_VALUE_CHARS` characters
    on. ``prose``: the value stands where prose does (``key: value``, unquoted), so it is a secret only when it is
    long or has a digit, a capital beside small letters or a sign in it."""
    if "***" in value or _PLACEHOLDER.fullmatch(value) is not None:
        return False
    if FOLDER_NAME.search(name) is not None and value.startswith(("/", "~")):
        return False
    if _PASSWORD_NAME.search(name) is not None:
        return True
    if prose:
        return len(value) >= _LONG_VALUE_CHARS or (
            len(value) >= _SHORT_VALUE_CHARS and _SECRET_SIGNS.search(value) is not None
        )
    return len(value) >= _MIN_VALUE_CHARS


def _mask_match(match: re.Match[str]) -> str:
    groups: tuple[str | None, ...] = match.groups()
    if len(groups) >= 2 and groups[0] is not None and groups[1] is not None:
        return f"{groups[0]}{groups[1]}***"
    return "***"


def _mask_field(match: re.Match[str]) -> str:
    """A key that names a secret and its value (:data:`_SECRET_FIELDS`), the value masked when it is a secret."""
    name: str = match.group("name")
    between: str = match.group("between")
    value: str = match.group("value")
    if value[:1] in ("'", '"'):
        quoted: bool = secret_value(name, value[1:-1], False)
        return f"{name}{between}{value[0]}***{value[0]}" if quoted else match.group(0)
    scheme: str | None = match.group("scheme")
    bare: str = match.group("bare")
    prose: bool = scheme is None and ":" in between and between[-1:].isspace()
    if prose and _SHORT_NAME.search(name) is not None:
        # ``pass: …`` is a sentence's (``All tests pass: …``, Go's ``--- PASS: TestX``): a short name is a password's
        # given with ``=`` or in quotes alone (the pre-push review of the third push).
        return match.group(0)
    if not secret_value(name, bare, prose):
        return match.group(0)
    return f"{name}{between}{scheme or ''}***"


def duration_text(seconds: float) -> str:
    """How long ``seconds`` lasted, in the words of a person: 45 s, 12 min, 9 h 41 min."""
    whole: int = max(0, round(seconds))
    if whole < 60:
        return f"{whole} s"
    minutes: int = whole // 60
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min"


def until_text(until: float, now: float) -> str:
    """A moment in local time: the time of day when it is today (``now``), else with its date."""
    end: datetime = datetime.fromtimestamp(until).astimezone()
    today: bool = end.date() == datetime.fromtimestamp(now).astimezone().date()
    return end.strftime("%H:%M" if today else "%Y-%m-%d %H:%M")


def _is_blob(text: str) -> bool:
    """Whether a long string is a blob (a base64 picture, a data URL), not words: it holds next to no white space."""
    return sum(char.isspace() for char in text) * 50 < len(text)


def strip_blobs(value: JsonValue) -> JsonValue:
    """Replace long strings (base64 images, huge prompts) by their size, so payloads stay readable in logs."""
    if isinstance(value, str):
        return f"<{len(value)} chars>" if len(value) > _BLOB_THRESHOLD else value
    if isinstance(value, list):
        return [strip_blobs(item) for item in value]
    if isinstance(value, dict):
        return {key: strip_blobs(item) for key, item in value.items()}
    return value


def strip_blobs_keep_text(value: JsonValue, text_chars: int) -> JsonValue:
    """Replace only a blob (a picture's base64) by its size; a long text (a command, a script) stays, cut in the middle
    where it passes ``text_chars``, since a reader of the call wants to see what it ran. Mask secrets before this: a cut
    in the middle of a key leaves halves no pattern knows (item 431)."""
    if isinstance(value, str):
        if len(value) > _BLOB_THRESHOLD and _is_blob(value):
            return f"<{len(value)} chars>"
        return truncate_middle(value, text_chars)
    if isinstance(value, list):
        return [strip_blobs_keep_text(item, text_chars) for item in value]
    if isinstance(value, dict):
        return {key: strip_blobs_keep_text(item, text_chars) for key, item in value.items()}
    return value


def redact_json(value: JsonValue, known: Sequence[str] = ()) -> JsonValue:
    """Mask secrets inside every string of a JSON value, ``known`` (the secrets Dot holds) word for word too
    (:func:`redact_known`), and the whole value of a field whose name names a secret (``{"password": "hunter2"}``,
    ``{"pin_token": 1234}``), however it looks."""
    return redact_json_by(value, lambda text: redact_known(text, known))


def redact_json_by(value: JsonValue, mask: Callable[[str], str]) -> JsonValue:
    """:func:`redact_json` with each string masked by ``mask`` in place of :func:`redact_known`: a caller that masks the
    same strings again and again (a run's loop state, item 2320) gives one that recalls what it masked. The whole value
    of a field whose name names a secret is masked as :func:`redact_json` masks it."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        return [redact_json_by(item, mask) for item in value]
    if isinstance(value, dict):
        return {
            key: _mask_whole(item) if secret_field(key, item) else redact_json_by(item, mask)
            for key, item in value.items()
        }
    return value


def _mask_whole(value: JsonValue) -> JsonValue:
    """``value``, the value of a field that names a secret, with every string, number and flag in it masked, however
    deep a list or an object holds it (``{"token": ["abcdef123456"]}``); an empty string and ``None`` stay."""
    if isinstance(value, list):
        return [_mask_whole(item) for item in value]
    if isinstance(value, dict):
        return {key: _mask_whole(item) for key, item in value.items()}
    return value if value is None or value == "" else "***"


def estimate_text_tokens(text: str) -> int:
    """A cheap overestimate of the tokens of ``text`` (:data:`CHARS_PER_TOKEN`)."""
    return round(len(text) / CHARS_PER_TOKEN)


# A report's Verification section (items 802 and 1065): a line that names it, as a heading, in bold or plain, and what
# follows it.
_VERIFICATION = re.compile(
    r"(?im)^[ \t]*(?:#{1,4}[ \t]*)?(?:\*\*|__)?verification\b(?:\*\*|__)?[ \t]*:?(?:\*\*|__)?(.*)$"
)
# The least a Verification section says besides its name: a word or two is no check and what it showed.
_VERIFIED_CHARS: int = 12


def has_verification(report: str) -> bool:
    """Whether ``report`` has a Verification section with something in it: the line that names it and what follows,
    up to the next heading, holding at least a few characters. A claim of "done" with no such section, or one that
    says only "none", is no evidence (item 1065)."""
    found: re.Match[str] | None = _VERIFICATION.search(report)
    if found is None:
        return False
    rest: str = found.group(1) + report[found.end() :]
    section: str = re.split(r"(?m)^[ \t]*#{1,4}[ \t]", rest, maxsplit=1)[0]
    return len("".join(section.split()).strip("*_:-")) >= _VERIFIED_CHARS


def without_trailing_blanks(text: str) -> str:
    """``text`` with the spaces and tabs at the end of each line taken off, in time that grows with its length: the
    pattern ``[ \t]+\n`` this replaces went back over a long run of blanks that no line break ends from each of its
    places, so a page of 40,000 tabs took 3 s and one of a megabyte half an hour, with the daemon held all that while
    (the code review of 2026-11-19, item 1242)."""
    return "\n".join(line.rstrip(" \t") for line in text.split("\n"))


_LINE_END: re.Pattern[str] = re.compile(r"\r\n|\r|\n")


async def framed_lines(chunks: AsyncIterator[str]) -> AsyncIterator[tuple[str, bool]]:
    """The lines of a stream of text as a line feed, a carriage return or both end them, and nothing else: httpx's
    ``aiter_lines`` and ``str.splitlines`` also end a line at U+0085, U+2028 and U+2029, which a JSON encoder leaves raw
    in a string, so an event whose text held one was cut in two and the stream broke (the code review of 2026-11-19,
    item 1243). A carriage return at the end of a piece waits for the next, which may begin with its line feed."""
    pieces: list[str] = []
    async for chunk in chunks:
        if "\n" not in chunk and "\r" not in chunk:
            pieces.append(chunk)
            continue
        pieces.append(chunk)
        text: str = "".join(pieces)
        held: str = "\r" if text.endswith("\r") else ""
        parts: list[str] = _LINE_END.split(text.removesuffix(held))
        pieces = [parts.pop() + held]
        for part in parts:
            yield part, True
    rest: list[str] = _LINE_END.split("".join(pieces))
    for part in rest[:-1]:
        yield part, True
    if rest[-1]:
        yield rest[-1], False


async def stream_lines(chunks: AsyncIterator[str]) -> AsyncIterator[str]:
    """The lines, including a final fragment, when the caller does not need to tell them apart."""
    async for line, _terminated in framed_lines(chunks):
        yield line
