"""What is left of the iPhone modules beside Dot Next's asks: the install script's choice of the phone, and an old
``[phone]`` table in ``config.toml``."""

import json
from pathlib import Path

import pytest

from dotagent.config import AppConfig, load_config
from dotagent.core.errors import PhoneError
from dotagent.phone.devicectl import pick_phone
from dotagent.runtime import _tool_groups


def _listed(
    identifier: str,
    *,
    device_type: str = "iPhone",
    reality: str = "physical",
    pairing: str = "paired",
    tunnel: str = "connected",
    name: str = "Phone",
) -> dict[str, object]:
    return {
        "identifier": identifier,
        "hardwareProperties": {"udid": f"udid-{identifier}", "deviceType": device_type, "reality": reality},
        "connectionProperties": {"tunnelState": tunnel, "pairingState": pairing},
        "deviceProperties": {"name": name},
    }


def _listing(*devices: dict[str, object]) -> str:
    return json.dumps({"info": {}, "result": {"devices": list(devices)}})


def test_the_install_picks_the_paired_physical_iphone_from_the_json_listing() -> None:
    """Item 3078: the install script read devicectl's table with a pattern a full identifier never matched, and
    the first available row could be an iPad. The JSON listing decides, by what each device is."""
    phone: str = "12345678-1234-1234-1234-1234567890AB"
    listing: str = _listing(
        _listed("ipad-first", device_type="iPad", name="Pad"),
        _listed("watch", device_type="Apple Watch", name="Watch"),
        _listed("simulator", reality="simulated", name="Sim"),
        _listed("unpaired", pairing="unpaired", name="Other"),
        _listed("away", tunnel="unavailable", name="Away"),
        _listed(phone, tunnel="disconnected", name="Mine"),
    )
    assert pick_phone(listing, None) == phone
    # An explicit id, by identifier or by udid, picks that phone among several.
    two: str = _listing(_listed("one", name="One"), _listed("two", name="Two"))
    assert pick_phone(two, "two") == "two"
    assert pick_phone(two, "udid-one") == "one"
    with pytest.raises(PhoneError, match="more than one paired iPhone") as caught:
        pick_phone(two, None)
    assert "One (one)" in caught.value.message and "Two (two)" in caught.value.message
    # No eligible phone, and an explicit id that is none, say so instead of installing somewhere else.
    with pytest.raises(PhoneError, match="no paired iPhone is available"):
        pick_phone(_listing(_listed("ipad", device_type="iPad")), None)
    with pytest.raises(PhoneError, match="no device"):
        pick_phone(two, "three")
    with pytest.raises(PhoneError, match="not a paired physical iPhone in reach"):
        pick_phone(listing, "ipad-first")
    with pytest.raises(PhoneError, match="shape"):
        pick_phone("not json", None)


def test_an_old_phone_table_still_loads_and_offers_no_wda_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Item 3331: ``config.toml`` ignores the ``[phone]`` table, so an old one loads and a run is offered none of the
    four WebDriverAgent screen tools."""
    seen: list[object] = []
    monkeypatch.setattr("dotagent.config.log.info", lambda event, **kwargs: seen.append(kwargs.get("keys")))
    path: Path = tmp_path / "config.toml"
    path.write_text(
        '[phone]\nenabled = true\nwda_urls = ["http://100.64.0.1:8100"]\nudid = "00008110-0001"\ntake = "ask"\n',
        encoding="utf-8",
    )
    loaded: AppConfig = load_config(path)
    assert seen == [("phone",)]
    # The Mac's desktop tools are left out here: the Linux unit run imports no macOS framework.
    core_only: AppConfig = loaded.model_copy(update={"desktop": loaded.desktop.model_copy(update={"enabled": False})})
    offered: set[str] = {tool.spec.name for group in _tool_groups(core_only, False) for tool in group}
    assert not offered & {"phone_status", "phone_snapshot", "phone_screenshot", "phone_act"}
