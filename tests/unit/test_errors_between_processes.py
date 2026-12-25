"""An error of Dot's crosses from one process to another whole (item 4179): `dotx eval check` proves its tasks in
processes of their own, and a kind that Python could not make again there broke the whole pool."""

import pickle

from dotagent.core.errors import ProviderRateLimitError


def test_what_a_kind_holds_of_its_own_arrives_too() -> None:
    sent: ProviderRateLimitError = ProviderRateLimitError("slow down", 429, 3.0, {"model": "m"})
    arrived: ProviderRateLimitError = pickle.loads(pickle.dumps(sent))
    assert vars(arrived) == vars(sent)
    assert (arrived.status, arrived.retry_after_s) == (429, 3.0)
