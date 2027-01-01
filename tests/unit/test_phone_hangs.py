"""The phone's hangs of a second or more (item 4486): the form Dot Next tells one in."""

import pytest
from pydantic import ValidationError

from dotagent.server.phone_metrics import MOST_PLACES, PhoneHangPlace, PhoneReport, summary_of

# The same line stands in HangPlacesTests of ios/DotEngine.
_TOLD: str = (
    '{"app_version":"1","begins_at":10,"ends_at":20,"hang_ms":2400,"hang_places":'
    '[{"at":165304,"binary":"DotNext","samples":9}],"os_version":"iOS 27.2","source":"metrickit"}'
)


def test_a_hang_as_dot_next_writes_it_is_taken() -> None:
    told: PhoneReport = PhoneReport.model_validate_json(_TOLD)
    assert told.hang_ms == 2400
    assert told.hang_places == [PhoneHangPlace(binary="DotNext", at=165304, samples=9)]
    assert PhoneReport.model_validate_json(told.model_dump_json()) == told, "it is kept as it came"
    assert summary_of([told], 30.0).hang_reports == 0, "the delivery's own report counts it"


def test_a_hang_with_too_many_places_is_refused() -> None:
    place: PhoneHangPlace = PhoneHangPlace(binary="DotNext", at=1, samples=1)
    told: PhoneReport = PhoneReport.model_validate_json(_TOLD)
    with pytest.raises(ValidationError):
        PhoneReport.model_validate({**told.model_dump(), "hang_places": [place.model_dump()] * (MOST_PLACES + 1)})
