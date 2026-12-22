"""Which field of a JSON object holds a secret, by its name (item 3868)."""

import pytest
from pydantic import JsonValue

from dotagent.core.secret_fields import secret_field
from dotagent.core.text import redact_json


@pytest.mark.parametrize(
    "name",
    [
        *("password", "DB_PASSWORD", "apiKey", "API token", "token_value", "private_key_id"),
        *("passwords", "api_keys", "apiKeys", "access_tokens", "refreshTokens", "cookies"),
        *("password2", "api_key_v2", "token_1", "private_key_pem", "secret_key_base64"),
        *("signing_key", "encryptionKey", "master-key", "ssh_key", "recovery_codes", "seed phrase", "mnemonic"),
        *("passcode", "api key", "secret key", "pass word", "password ", "API token ", "password\t"),
        *("auth_code", "oauthCode", "authorization_code", "parola", "şifre", "yeniŞifre", "SİFRE", "db_sifre"),
        *("\uff50assword", "pass\u200bword", "pass\u00adword"),
    ],
)
def test_a_name_that_says_a_secret_hides_its_value(name: str) -> None:
    assert redact_json({name: ["first-sample", 12]}) == {name: ["***", "***"]}


@pytest.mark.parametrize(
    "name",
    [
        *("tokens", "max_tokens", "input_tokens", "token_count", "token_type", "session_tokens", "session_key"),
        *("key", "keys", "keyboard", "primary_key", "sort_key", "key_id", "public_key", "secrets", "allowed_secrets"),
        *("compass", "passage", "bypass_count", "pinned", "spin", "pins", "code", "codes", "phrase", "monkey"),
        *("auth", "cert", "keystore", "error_code", "status_code", "country_code", "şifreleme"),
    ],
)
def test_a_name_that_says_none_keeps_its_value(name: str) -> None:
    assert redact_json({name: ["first-sample", 12]}) == {name: ["first-sample", 12]}


@pytest.mark.parametrize(
    ("value", "hidden"),
    [("1234", True), (483920, True), ("123 456", True), (True, False), (13, False), ("top of the chat", False)],
)
def test_a_short_codes_name_hides_digits_alone(value: JsonValue, hidden: bool) -> None:
    for name in (
        "pin",
        "cardPin",
        "otp",
        "totp",
        "cvv",
        "otp_code",
        "otpCode",
        "totp_code",
        "verificationCode",
        "2fa_code",
    ):
        assert secret_field(name, value) is hidden, name


def test_a_path_given_to_the_working_folders_name_stays() -> None:
    assert not secret_field("PWD", "/tmp/project") and secret_field("PWD", "hunter2")
