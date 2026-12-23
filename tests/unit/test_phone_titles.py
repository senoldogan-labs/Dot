"""Every notice of Dot reaches the phone under one of its fixed titles (item 3930): Apple reads an alert, so nothing a
watcher, a model or a third party wrote is in it, and the phone's catalogue says each title in Turkish."""

import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import ValidationError
from tests.unit.test_apns import _CONFIG, _DEVICE, _NOW, _Apple, _system

from dotagent.core.types import JsonObject
from dotagent.notify.apns import DOT_NEXT_TOPIC, ApnsSender
from dotagent.notify.apns_watch import ApnsWatch
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.notify.phone_titles import TOLD_SOURCES, TOLD_TITLE, told_phone_title
from dotagent.notify.push import PHONE_TITLES, PushMessage
from dotagent.notify.tellkinds import TellKind
from dotagent.store.db import Store

_ROOT: Path = Path(__file__).parents[2]
_CATALOGUE: Path = _ROOT / "ios/Next/Resources/Localizable.xcstrings"
_SOURCES: Path = _ROOT / "src/dotagent"


def test_the_phones_catalogue_holds_every_title_in_turkish() -> None:
    strings: dict[str, JsonObject] = json.loads(_CATALOGUE.read_text(encoding="utf-8"))["strings"]
    missing: list[str] = [
        title for title in sorted(PHONE_TITLES) if '"tr"' not in json.dumps(strings.get(title, {}), ensure_ascii=False)
    ]
    assert not missing


def test_a_title_that_is_not_a_fixed_one_makes_no_notice() -> None:
    with pytest.raises(ValidationError, match="PHONE_TITLES"):
        PushMessage(title="x", phone_title="Rent of the flat 42", body="b", route="#/", state="idle")


def test_every_title_kept_as_said_is_one_dot_says() -> None:
    """A title that was reworded where it is told would otherwise fall back to the plain one unseen."""
    code: str = "\n".join(
        path.read_text(encoding="utf-8") for path in _SOURCES.rglob("*.py") if path.name != "phone_titles.py"
    )
    assert not [title for title in sorted(TOLD_SOURCES) if f'"{title}"' not in code]


@pytest.mark.parametrize(
    ("title", "kind", "expected"),
    [
        ("Rent of the flat", "watcher", "A watcher has news for you"),
        ("Your morning brief", "brief", "Your morning brief"),
        ("Your Mac's disk is nearly full", "system", "Your Mac's disk is nearly full"),
        ("Dot did on its own", "initiative", "Dot did something on its own"),
        ("Words a model wrote", "system", TOLD_TITLE),
    ],
)
def test_a_tell_goes_under_a_fixed_title(title: str, kind: TellKind, expected: str) -> None:
    assert told_phone_title(title, kind) == expected


@pytest.mark.parametrize(
    ("kind", "data", "title", "route"),
    [
        (
            OWNER_TOLD_EVENT,
            {"title": "Rent", "text": "Pay it", "url": "#/runs/run_1", "kind": "watcher", "subject": "w1"},
            "A watcher has news for you",
            "#/runs/run_1",
        ),
        (
            "schedule_run_ended",
            {"schedule_id": "sch_1", "run_id": "run_1", "status": "done", "result": "The rent is paid."},
            "A task is done",
            "#/runs/run_1",
        ),
        (
            "schedule_missed",
            {"schedule_id": "sch_1", "name": "Rent", "status": "skipped"},
            "A schedule did not run",
            "#/settings/schedules",
        ),
    ],
)
async def test_dot_next_is_told_what_is_no_task_of_the_owners(
    tmp_path: Path, kind: str, data: JsonObject, title: str, route: str
) -> None:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        apple = _Apple({})
        config = _CONFIG.model_copy(update={"topic": DOT_NEXT_TOPIC})
        watch = ApnsWatch(store, ApnsSender(config, ec.generate_private_key(ec.SECP256R1()), apple))
        await store.set_apns_device("p1", _DEVICE, None, "production", _NOW)
        await watch.on_event(_system(kind, data), _NOW)
        assert len(apple.posted) == 1
        payload: JsonObject = apple.posted[0][2]
        assert payload["route"] == route
        assert '"title-loc-key": ' + json.dumps(title) in json.dumps(payload)
        assert "rent" not in json.dumps(payload).lower()
    finally:
        await store.close()
