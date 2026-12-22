"""Which field of a JSON object holds a secret, by its name (item 3868). It imports nothing of Dot's, so that
:mod:`dotagent.core.text` can use it."""

import re
import unicodedata
from functools import lru_cache
from typing import Literal

from pydantic import JsonValue

# What a field's name says of its value.
_Kind = Literal["secret", "code", "other"]
# How many names are remembered: an answer repeats the same few.
_NAMES_KEPT: int = 4096
# The short names of a password (item 726), which prose uses too (``All tests pass: …``): one names a password given
# with ``=`` or in quotes alone (``_mask_field`` of :mod:`dotagent.core.text`).
SHORT_NAMES: str = r"(?:pass|pwd?)"
# A key that names a secret (review Y3): one of these words after any prefix (``DB_PASSWORD``, ``apiKey``,
# ``x-auth-token``, ``client_secret``), then at most two words that say what of the secret the value is
# (``SECRET_KEY``, ``token_value``, ``private_key_id``, ``secret_key_base``); ``max_tokens``, ``token_count`` and
# ``token_type`` name none.
SECRET_NAME: str = (
    r"[\w.\-]{0,40}?(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|account[_-]?key|private[_-]?key"
    rf"|credentials?|authorization|bearer|cookie|passphrase|session[_\-.]?id|(?<![a-z]){SHORT_NAMES})"
    r"(?:[_\-.]?(?:key|value|id|hash|base|string|str|data|hex|b64|header|plain|raw|enc)){0,2}"
)
# The name of the working folder (``PWD=/Users/x``, ``pwd=~/project``) is a password's short name too: a path given to
# it is the folder (item 726).
FOLDER_NAME: re.Pattern[str] = re.compile(r"(?i)^-*(?:old)?pwd$")
# The whole name of a field, or its last words (``API token``), as a line's name is read.
_LINE_NAME: re.Pattern[str] = re.compile(rf"(?i)(?<![\w.\-])-*{SECRET_NAME}\Z")
# More names of a secret, read of a field's words (:func:`_words`). In a line they would hide ordinary words, so only a
# field is read by them. ``tokens`` alone, ``max_tokens`` and the other counts name none, nor does ``secrets``, which
# lists their names as a rule. ``auth`` alone says as often which kind of sign-in it is, ``cert`` is public and
# ``keystore`` a path. ``parola`` and ``şifre`` are the owner's own words for a password.
_FIELD_NAME: re.Pattern[str] = re.compile(
    r"(?:\A|_)(?:pass_?words?|passwds|passphrases|cookies"
    r"|(?:api|private|access|account|secret|signing|encryption|decryption|master|ssh|hmac|auth|recovery)_?keys?"
    r"|(?:access|api|auth|bearer|refresh|id)_?tokens"
    r"|passcodes?|mnemonics?|(?:seed|recovery|backup)_?phrases?|(?:recovery|backup|auth|oauth|authorization)_?codes?|parola(?:lar)?|sifre(?:ler)?)\Z"
)
# The names of a short code, which name other things too (``pin`` a message, the pin of a board): a secret's only when
# the value is digits, as such a code is.
_CODE_NAME: re.Pattern[str] = re.compile(
    r"(?:\A|_)(?:(?:pin|t?otp|cvv2?|cvc2?)(?:_?code)?|(?:verification|security|one_?time|sms|mfa|2_?fa|login)_?code)\Z"
)
_CODE: re.Pattern[str] = re.compile(r"[0-9](?:[ -]?[0-9]){2,11}")
# What may stand after a name without changing it: its number (``password2``, ``api_key_v2``) and how it is written.
_AFTER: re.Pattern[str] = re.compile(r"(?:_?v?[0-9]{1,3}|_(?:pem|der|jwk|base64|text|encoded))\Z")
_HUMP: re.Pattern[str] = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
# Turkish letters as they are written without their marks.
_PLAIN: dict[int, int] = str.maketrans("şŞıİğĞçÇöÖüÜ", "sSiIgGcCoOuU")
_NO_WORD: re.Pattern[str] = re.compile(r"[^a-z0-9]+")


def _words(name: str) -> str:
    """The words of ``name`` in small letters, joined by ``_``: a look-alike letter as the plain one it stands for, and
    no invisible character, which would part a word."""
    plain: str = unicodedata.normalize("NFKC", name).translate(_PLAIN)
    seen: str = "".join(char for char in plain if unicodedata.category(char) != "Cf")
    return _NO_WORD.sub("_", _HUMP.sub("_", seen).lower()).strip("_")


@lru_cache(maxsize=_NAMES_KEPT)
def _kind(name: str) -> _Kind:
    if _LINE_NAME.search(name) is not None:
        return "secret"
    words: str = _words(name)
    for spelled in (words, _AFTER.sub("", words)):
        if _LINE_NAME.search(spelled) is not None or _FIELD_NAME.search(spelled) is not None:
            return "secret"
    return "code" if _CODE_NAME.search(words) is not None else "other"


def secret_field(name: str, value: JsonValue) -> bool:
    """Whether the field ``name`` holds a secret whatever ``value`` looks like: its name names one, but for the working
    folder's (``PWD``) given a path, and a short code's (``pin``) given anything but digits."""
    kind: _Kind = _kind(name)
    if kind == "code":
        return isinstance(value, (str, int)) and _CODE.fullmatch(str(value)) is not None
    if kind == "other":
        return False
    return not (isinstance(value, str) and FOLDER_NAME.search(name) is not None and value.startswith(("/", "~")))
