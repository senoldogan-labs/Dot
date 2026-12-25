"""An error of Dot's crosses from one process to another whole (item 4179): `dotx eval check` proves its tasks in
processes of their own, and a kind that Python could not make again there broke the whole pool."""

import pickle

import pytest

from dotagent.core import errors
from dotagent.core.errors import DotError, ProviderRateLimitError


def _kinds() -> list[type[DotError]]:
    return [kind for kind in vars(errors).values() if isinstance(kind, type) and issubclass(kind, DotError)]


@pytest.mark.parametrize("kind", _kinds(), ids=lambda kind: kind.__name__)
def test_every_kind_arrives_with_its_message_and_its_context(kind: type[DotError]) -> None:
    # Made without its own arguments, which differ from kind to kind: what every one of them holds is what must arrive.
    sent: DotError = kind.__new__(kind, "it broke")
    DotError.__init__(sent, "it broke", {"path": "/tmp/x", "tries": 2})
    arrived: DotError = pickle.loads(pickle.dumps(sent))
    assert type(arrived) is kind
    assert (arrived.message, arrived.context, arrived.args) == ("it broke", {"path": "/tmp/x", "tries": 2}, sent.args)
    assert str(arrived) == str(sent)


def test_what_a_kind_holds_of_its_own_arrives_too() -> None:
    sent: ProviderRateLimitError = ProviderRateLimitError("slow down", 429, 3.0, {"model": "m"})
    arrived: ProviderRateLimitError = pickle.loads(pickle.dumps(sent))
    assert vars(arrived) == vars(sent)
    assert (arrived.status, arrived.retry_after_s) == (429, 3.0)
