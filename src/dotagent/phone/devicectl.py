"""The Mac's own view of the phone and the way to start its WebDriverAgent runner: ``xcrun devicectl``.

The daemon asks it only two things: is the phone listed as available to this Mac, and launch the runner app (opening
it starts the server). Both go through :class:`DeviceControl`, so that a test supplies its own and no process starts.
The output of ``devicectl list devices`` is read as the JSON it writes with ``--json-output``. The phone install
script asks the same listing which phone to install on (:func:`pick_phone`, run as a module), instead of reading
the human table, whose first available row could be an iPad and whose identifier a pattern could miss (item 3078).
"""

import asyncio
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from dotagent.core.errors import PhoneError
from dotagent.core.types import FrozenModel

_LIST_TIMEOUT_S: float = 30.0
_LAUNCH_TIMEOUT_S: float = 60.0
_OUTPUT_CHARS: int = 600
_UNAVAILABLE: str = "unavailable"


class CommandResult(FrozenModel):
    returncode: int
    stdout: str
    stderr: str


class CommandRunner(Protocol):
    """Runs one program to its end within ``timeout_s`` seconds."""

    async def __call__(self, argv: Sequence[str], timeout_s: float) -> CommandResult: ...


class DeviceControl(Protocol):
    """What the daemon asks of the Mac about the phone."""

    async def is_available(self, udid: str) -> bool: ...

    async def launch(self, udid: str, bundle: str) -> None: ...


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


def device_available(listing: str, udid: str) -> bool:
    """Whether the JSON ``listing`` of ``devicectl list devices`` has the device ``udid`` and says it is not
    unavailable (a phone that is plugged in, or on the network and awake, is). Raises :class:`PhoneError` for a listing
    that is not what devicectl writes."""
    parsed: _Listing = _parse(listing)
    return any(
        udid in (device.identifier, device.hardwareProperties.udid)
        and device.connectionProperties.tunnelState != _UNAVAILABLE
        for device in parsed.result.devices
    )


def _is_installable(device: _Device) -> bool:
    """A paired physical iPhone in reach: not an iPad or a watch, not a simulator, not unpaired, and not
    unavailable (a disconnected tunnel on the local network is in reach, as :func:`device_available` reads it)."""
    return (
        device.hardwareProperties.deviceType == "iPhone"
        and device.hardwareProperties.reality == "physical"
        and device.connectionProperties.pairingState == "paired"
        and device.connectionProperties.tunnelState != _UNAVAILABLE
    )


def _named(device: _Device) -> str:
    name: str | None = device.deviceProperties.name if device.deviceProperties is not None else None
    return f"{name} ({device.identifier})" if name else device.identifier


def pick_phone(listing: str, wanted: str | None = None) -> str:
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


def launch_argv(udid: str, bundle: str) -> tuple[str, ...]:
    """The command that opens ``bundle`` on the phone, closing it first when it runs."""
    return ("xcrun", "devicectl", "device", "process", "launch", "--device", udid, "--terminate-existing", bundle)


def list_argv(output: Path) -> tuple[str, ...]:
    return ("xcrun", "devicectl", "list", "devices", "--json-output", str(output))


async def run_command(argv: Sequence[str], timeout_s: float) -> CommandResult:
    """The real :class:`CommandRunner`: the program as a child process, killed when it outlives ``timeout_s``."""
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except OSError as error:
        # ``xcrun`` missing, or no process to spare: the keeper's own error, not one that ends its loop (item 1313).
        raise PhoneError("a command could not be started", {"argv": list(argv), "error": str(error)}) from error
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout_s)
    except TimeoutError as error:
        process.kill()
        await process.wait()
        raise PhoneError("a command did not end in time", {"argv": list(argv), "timeout_s": timeout_s}) from error
    returncode: int | None = process.returncode
    if returncode is None:
        raise PhoneError("a command ended without an exit status", {"argv": list(argv)})
    # Their words go into an error's context only: a byte that is no UTF-8 is shown as a replacement mark there.
    return CommandResult(
        returncode=returncode, stdout=out.decode(errors="replace"), stderr=err.decode(errors="replace")
    )


class XcrunDevicectl:
    """:class:`DeviceControl` over ``xcrun devicectl``, through ``runner``."""

    def __init__(self, runner: CommandRunner) -> None:
        self._runner: CommandRunner = runner

    async def is_available(self, udid: str) -> bool:
        try:
            with tempfile.TemporaryDirectory(prefix="dot-devicectl-") as folder:
                output: Path = Path(folder) / "devices.json"
                result: CommandResult = await self._runner(list_argv(output), _LIST_TIMEOUT_S)
                if result.returncode != 0:
                    raise PhoneError(
                        "devicectl could not list the devices",
                        {"returncode": result.returncode, "stderr": result.stderr[:_OUTPUT_CHARS]},
                    )
                listing: str = await asyncio.to_thread(output.read_text, encoding="utf-8")
        except OSError as error:
            # A folder that cannot be made, or a listing devicectl wrote nowhere or unreadably (item 1313).
            raise PhoneError("devicectl's list of devices could not be read", {"error": str(error)}) from error
        return device_available(listing, udid)

    async def launch(self, udid: str, bundle: str) -> None:
        result: CommandResult = await self._runner(launch_argv(udid, bundle), _LAUNCH_TIMEOUT_S)
        if result.returncode != 0:
            raise PhoneError(
                "devicectl could not launch the runner app on the phone",
                {
                    "udid": udid,
                    "bundle": bundle,
                    "returncode": result.returncode,
                    "stdout": result.stdout[:_OUTPUT_CHARS],
                    "stderr": result.stderr[:_OUTPUT_CHARS],
                },
            )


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
