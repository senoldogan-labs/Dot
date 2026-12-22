"""Which iPhone ``ios/Next/scripts/install_phone.sh`` installs on, from the JSON ``xcrun devicectl list devices`` writes
with ``--json-output``. The script asks here (:func:`pick_phone`, run as a module) instead of reading the human table,
whose first available row could be an iPad and whose identifier a pattern could miss (item 3078).
"""

import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from dotagent.core.errors import PhoneError

_OUTPUT_CHARS: int = 600
_UNAVAILABLE: str = "unavailable"


# The parts of ``devicectl list devices --json-output`` that Dot reads, each required: every device of the owner's Mac's
# listing had all of them (an Apple Watch, iPhones and an iPad, 2026-11-15), and a listing of another shape fails loudly
# rather than reading as no phone or as one in reach.
class _Connection(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tunnelState: str
    pairingState: str | None = None


class _Hardware(BaseModel):
    model_config = ConfigDict(extra="ignore")

    udid: str
    deviceType: str | None = None
    reality: str | None = None


class _DeviceProperties(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None


class _Device(BaseModel):
    model_config = ConfigDict(extra="ignore")

    identifier: str
    hardwareProperties: _Hardware
    connectionProperties: _Connection
    deviceProperties: _DeviceProperties | None = None


class _Result(BaseModel):
    model_config = ConfigDict(extra="ignore")

    devices: list[_Device]


class _Listing(BaseModel):
    model_config = ConfigDict(extra="ignore")

    result: _Result


def _parse(listing: str) -> _Listing:
    try:
        return _Listing.model_validate_json(listing)
    except ValueError as error:
        raise PhoneError(
            "the list of devices devicectl wrote is not JSON of the shape known", {"head": listing[:_OUTPUT_CHARS]}
        ) from error


def _is_installable(device: _Device) -> bool:
    """A paired physical iPhone in reach: not an iPad or a watch, not a simulator, not unpaired, and not
    unavailable (a disconnected tunnel on the local network is in reach)."""
    return (
        device.hardwareProperties.deviceType == "iPhone"
        and device.hardwareProperties.reality == "physical"
        and device.connectionProperties.pairingState == "paired"
        and device.connectionProperties.tunnelState != _UNAVAILABLE
    )


def _named(device: _Device) -> str:
    name: str | None = device.deviceProperties.name if device.deviceProperties is not None else None
    return f"{name} ({device.identifier})" if name else device.identifier


def pick_phone(listing: str, wanted: str | None) -> str:
    """The identifier of the iPhone ``ios/Next/scripts/install_phone.sh`` installs on, from the JSON ``listing``:
    the one paired physical iPhone in reach, or ``wanted`` (an identifier or a udid) when the owner names it.
    Refuses, saying why, when there is none, when more than one matches and none was named, or when the named
    device is not such a phone: installing on the wrong device is worse than not installing (item 3078)."""
    devices: list[_Device] = _parse(listing).result.devices
    if wanted is not None:
        named: list[_Device] = [d for d in devices if wanted in (d.identifier, d.hardwareProperties.udid)]
        if not named:
            raise PhoneError(f"no device {wanted} is in devicectl's list of devices", {"wanted": wanted})
        if not _is_installable(named[0]):
            raise PhoneError(f"{_named(named[0])} is not a paired physical iPhone in reach", {"wanted": wanted})
        return named[0].identifier
    phones: list[_Device] = [device for device in devices if _is_installable(device)]
    if not phones:
        raise PhoneError(
            "no paired iPhone is available: connect it by cable or put it on this Mac's Wi-Fi, unlocked", {}
        )
    if len(phones) > 1:
        raise PhoneError(
            "more than one paired iPhone is available: "
            + ", ".join(_named(phone) for phone in phones)
            + "; name one by its identifier",
            {"devices": [phone.identifier for phone in phones]},
        )
    return phones[0].identifier


def main(argv: Sequence[str]) -> int:
    """``python -m dotagent.phone.devicectl <listing.json> [device-id]``: print the identifier
    :func:`pick_phone` chooses from the listing devicectl wrote, for ``install_phone.sh``. A refusal is the
    message alone on stderr, so the script shows the owner why and installs nothing."""
    if len(argv) not in (1, 2):
        print("usage: python -m dotagent.phone.devicectl <listing.json> [device-id]", file=sys.stderr)
        return 2
    try:
        listing: str = Path(argv[0]).read_text(encoding="utf-8")
    except OSError as error:
        print(f"devicectl's list of devices could not be read: {error}", file=sys.stderr)
        return 1
    try:
        print(pick_phone(listing, argv[1] if len(argv) == 2 else None))
    except PhoneError as error:
        print(error.message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
