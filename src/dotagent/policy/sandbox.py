"""The macOS sandbox the processes of a run start in, so that what the shell guard cannot read still keeps out of Dot's
own files.

The shell guard (:mod:`dotagent.policy.shell`) reads a line, not what the programs it starts do: a script a run writes
and then runs, or code that builds a path, reaches whatever the user's account reaches. So the processes of a run (a
shell command, a terminal session, an AppleScript and what it runs, the search tools' ripgrep) start under
``sandbox-exec``: those of a run the owner started outside yolo, and those of a run nobody started (a schedule's, a
watcher's, Dot's own initiative's) in every mode (item 2016, ``[shell] sandbox_unattended``,
:meth:`SwitchedSandbox.for_run`). Its profile allows everything but four things: reading or changing Dot's own files
(its keys, token, settings, database, browser profiles and journals) and the stores no program has any use for
(``[policy] sealed_paths``: the data of the user's browsers, Mail and Messages, item 531), changing what it loads and
runs or its emergency stop, changing anything in Dot's home or its logs but the run's workspace (item 676: the daemon
opens and writes files there with the owner's rights, so a link a command left in their place would have it write
elsewhere), and renaming or removing a folder above any of them, which would move them away from the paths the profile
names. The search tools may not read the user's protected locations either: a search has no reason to, while the
programs a shell runs (ssh, git, a cloud CLI) read their own credentials there, so those stay open to a command and are
the guard's to keep. macOS refuses such a call with "Operation not permitted", whatever path, symbolic link or letter
case names the file. A hard link is the exception: the profile matches the path a file has, so a hard link that a
process outside the sandbox (a yolo run, a run while ``[shell] sandbox = false``) made to one of them earlier is another
path to it, which the profile does not name; so the daemon refuses to start, and refuses to switch the sandbox on,
while a sealed file has a name outside the sealed places (:func:`refuse_hard_linked`, items 561 and 3466), and only
logs it while both ``[shell] sandbox`` and ``sandbox_unattended`` are off. ``[shell] sandbox = false`` starts the
processes of the owner's runs without it, and Settings › Rules switches it while the daemon runs
(:class:`SwitchedSandbox`); ``[shell] sandbox_unattended = false`` has the runs nobody started follow that switch
and yolo as the owner's do. While the owner's free mode is on, a run they started outside yolo
starts in the same profile with its file rules left out (item 3479, ``paths_open``): the gate decides such a run's
steps as yolo steps, so its file tools write the paths above without asking, and its shell and search tools reach
them too. Every other rule of the profile stays, and a run nobody started keeps the whole profile in free mode
too, as its file tools keep the seal (item 2026).

A process that has another program act for it would act outside the sandbox, so the profile refuses that too:
opening an application, a document or an address through Launch Services (``open``, a program's own call), starting the
programs that hand one something to run (:data:`HANDING_PROGRAMS`: ``launchctl``, ``shortcuts``, ``lsregister``, where
macOS installs them), the services that run what such a program hands them (:data:`HANDING_SERVICES`: the Shortcuts
service and Launch Services' database, whatever program asks), creating a job of launchd, and writing a job for launchd
into the user's ``~/Library/LaunchAgents``. An application that is already open is still driven (Mail, Calendar,
Safari), with its own powers; ``desktop_open_app`` opens one from Dot's own process, and asks first for one that is not
on the sealed system volume, however it is named.

The clipboard is closed too (item 534): the profile refuses a lookup of the pasteboard's service
(:data:`CLIPBOARD_SERVICES`), so no process of a run reads what the user has just copied (a password from their
password manager) or puts text there, whatever the line that started it says: ``pbpaste`` and ``pbcopy``, an
AppleScript's ``the clipboard``, a program's own ``NSPasteboard``. The shell guard asks before a run tries it
(:mod:`dotagent.policy.shell`), by the names it can read; the sandbox is what holds when it cannot read them (a name
spelt by a quote the shell takes out twice, a script in a file). What another application does for a process of a run
is outside it (Apple Events, as below: Terminal's ``do script``, a keystroke that pastes into an application the run
then reads back): the guard's names and the Automation permission stand in the way of that. The tools
``desktop_clipboard_write`` and ``desktop_clipboard_read`` run in Dot's own process, outside the sandbox, and ask as
the policy says.

Apple Events are the exception, and the profile cannot refuse them: ``(deny appleevent-send …)`` compiles and holds
nothing (measured on macOS 26: with the rule over the terminal apps, Script Editor, Automator, Shortcuts, System
Events, the Finder and Xcode, a script still drove the Finder and the terminal apps, and started an application that
was not running). A run's AppleScript can therefore still have another application act for it, with the powers of that
application; the Automation permission the owner grants (TCC) and the policy's reading of the script
(:mod:`dotagent.tools.apple`) are what stand in its way.

The environment of another process is the second exception: any process of the user's account may read it
(``KERN_PROCARGS2``, what ``ps -E`` prints), and macOS does not ask the sandbox about it (measured on macOS 26.6, item
3833: a throwaway process's variable was read under this profile, with ``sysctl-read`` and ``process-info*`` denied,
and under ``(deny default)``). Only a program signed with the ``restrict`` flag, as Apple's own are, has its variables
left out. So what Dot hands a program in its environment is open to a command of a run while that program runs.

What the sandbox costs: macOS starts no program that runs as root from inside it (``ps``, ``top``, ``sudo``,
``crontab``), a run's command opens nothing (``open``), and it neither reads nor writes the clipboard (``pbcopy`` fails:
``desktop_clipboard_write`` is the way to put text there). What it does not cover: Apple Events and
environments, as above; a program that speaks to a service through its own interface, not through the programs above;
and the programs Dot starts itself
(its browser, the MCP servers), which run from where they are installed, which a process of a run may change when the
user's account may; Dot's own code is among what it loads and runs.
"""

import asyncio
import os
import stat
from collections.abc import Collection, Sequence
from pathlib import Path

from dotagent.core.errors import ConfigError
from dotagent.core.logs import get_logger
from dotagent.core.types import FrozenModel
from dotagent.policy.paths import within
from dotagent.policy.types import ActionInfo, ApprovalMode

SANDBOX_EXEC: str = "/usr/bin/sandbox-exec"
# The program that reads and writes the user's keychains, which an MCP child may not start (:func:`keychain_rules`).
SECURITY_PROGRAM: Path = Path("/usr/bin/security")
_CHECKED_PROGRAM: str = "/usr/bin/true"
# How long the doctor probe of sandbox-exec itself may wait (item 3472).
SANDBOX_EXEC_PROBE_TIMEOUT_S: float = 5.0

log = get_logger(__name__)

# The programs that hand another one something to run outside the sandbox: launchd a job, the Shortcuts service a
# shortcut, Launch Services an application to know by its name.
HANDING_PROGRAMS: tuple[Path, ...] = (
    Path("/bin/launchctl"),
    Path("/usr/bin/shortcuts"),
    Path(
        "/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/LaunchServices.framework/Versions/A/"
        "Support/lsregister"
    ),
)
# The services that run what such a program hands them, outside the sandbox whatever program asks: the Shortcuts
# service runs a shortcut (its "Run Shell Script" among them), and Launch Services' database is what ``open`` finds a
# bundle by, so a program a run wrote could register a bundle it made and have it opened by its bundle id.
HANDING_SERVICES: tuple[str, ...] = (
    "com.apple.siri.VoiceShortcuts.xpc",
    "com.apple.lsd.modifydb",
)


# The service of the clipboard: a process that cannot look it up can neither read what the user copied nor put text on
# the clipboard (item 534). Measured on macOS 26: ``pbpaste`` prints nothing and an AppleScript's ``the clipboard``
# fails with -4960 under a profile that refuses it; ``bootstrap_look_up`` answers 1100 where it answers 0 outside.
CLIPBOARD_SERVICES: tuple[str, ...] = ("com.apple.pasteboard.1",)
# The socket of usbmuxd, which forwards ports of the iPhones on a cable or Wi-Fi sync (item 2364), as the sandbox
# matches it: its resolved path (``/var/run`` is a link to ``/private/var/run``).
USBMUXD_SOCKET: str = "/private/var/run/usbmuxd"
# The services of CoreDevice, through which ``devicectl`` launches an app on an iPhone over its tunnel without usbmuxd
# (iOS 17 on): WebDriverAgent among them, on a port of the command's choosing (item 2364, the independent review of the
# branch). Refused, ``devicectl list devices`` times out waiting for CoreDeviceService (measured on this Mac).
COREDEVICE_SERVICES: tuple[str, ...] = (
    "com.apple.remoted",
    "com.apple.remoted.control",
    "com.apple.remoted.coredevice",
    "com.apple.CoreDevice.CoreDeviceService",
    "com.apple.CoreDevice.remotepairingd",
)


class Sandbox(FrozenModel):
    """The words that start a process of a run in the sandbox: ``commands`` for a shell command, a terminal session and
    an AppleScript, ``search`` for ripgrep. :data:`UNSANDBOXED` has none."""

    commands: tuple[str, ...]
    search: tuple[str, ...]


UNSANDBOXED: Sandbox = Sandbox(commands=(), search=())


def _quoted(text: str) -> str:
    """``text`` as a string of the profile's language."""
    escaped: str = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _filters(kind: str, names: Sequence[str | Path]) -> str:
    return " ".join(f"({kind} {_quoted(str(name))})" for name in names)


def _param_rule(name: str, rule: str, kind: str) -> str:
    """``rule`` over the folder the ``sandbox-exec -D name=<path>`` parameter names, when the process is started with
    one: a profile without it holds as if the rule were not there."""
    return f"(if (param {_quoted(name)}) ({rule} ({kind} (param {_quoted(name)}))))"


def sandbox_profile(
    sealed: tuple[Path, ...],
    unwritable: tuple[Path, ...],
    launch_agents: Path,
    closed: tuple[Path, ...] = (),
    open_folders: tuple[Path, ...] = (),
    *,
    phone_ports: Collection[int],
    daemon_port: int,
    paths_open: bool = False,
    open_params: tuple[str, ...] = (),
) -> str:
    """A profile that allows everything but reading or changing ``sealed``, changing ``unwritable``, changing anything
    in ``closed`` but in ``open_folders`` (Dot's home and its logs, but for the run's own workspace, item 676: the
    daemon opens, writes and moves files there with the owner's rights, so a link a command left in their place would
    have it write where the command may not), removing, renaming or replacing an open folder itself, and renaming or
    removing a folder above any of them (a file can still be made inside such a folder); and having another program act
    outside it: opening anything through Launch Services, starting :data:`HANDING_PROGRAMS` where macOS installs them or
    the services of :data:`HANDING_SERVICES` they would hand something to, creating a job of launchd, writing into
    ``launch_agents``, where launchd finds the jobs it starts at a login, and looking up the clipboard's service
    (:data:`CLIPBOARD_SERVICES`); and reaching any address at ``phone_ports``, those of WebDriverAgent on the owner's
    iPhone (items 2337, 2345, :func:`dotagent.phone.ports.phone_ports`): WebDriverAgent asks for no password, so a
    process of a run that reached it would drive the phone around the phone tools, their handover and their rules; and
    reaching ``daemon_port``, the daemon's own port on this Mac (item 3514): a process that reached it with a phone key
    it had come by would call the phone and hold routes as that phone, around the run it is part of; and,
    for the phone's ports, connecting to :data:`USBMUXD_SOCKET` and looking up :data:`COREDEVICE_SERVICES`, the two
    other ways to an iPhone's ports (item 2364). The paths must be resolved: the sandbox matches the path a file has,
    not the link a process names it by. Apple Events are not among them: macOS does not hold this profile to
    ``appleevent-send``. With ``paths_open`` (free mode, item 3479) every file rule above is left out — ``sealed``,
    ``unwritable``, ``closed`` and ``open_folders``, ``launch_agents`` and the folders above them — and every other
    rule is kept as it stands. ``open_params`` name ``sandbox-exec -D`` parameters whose folder is open as
    ``open_folders`` are, the rules after it holding inside it too, for a process started with them (item 3769: an MCP
    server's own folder, which only its start knows); a process started without one has no such folder."""
    ancestors: list[Path] = sorted(
        {
            folder
            for path in (*sealed, *unwritable, *closed, *open_folders, launch_agents)
            for folder in path.parents
            if folder != Path(folder.anchor)
        }
    )
    rules: list[str] = ["(version 1)", "(allow default)"]
    if not paths_open:
        # The open folders are allowed back right after what closes them, so every rule below holds inside them too.
        if closed:
            rules.append(f"(deny file-write* {_filters('subpath', sorted(set(closed)))})")
        if open_folders:
            rules.append(f"(allow file-write* {_filters('subpath', sorted(set(open_folders)))})")
        rules.extend(_param_rule(name, "allow file-write*", "subpath") for name in open_params)
        if sealed:
            rules.append(f"(deny file-read* file-write* {_filters('subpath', sorted(set(sealed)))})")
        if unwritable:
            rules.append(f"(deny file-write* {_filters('subpath', sorted(set(unwritable)))})")
        rules.append(f"(deny file-write* {_filters('subpath', [launch_agents])})")
        if ancestors or open_folders:
            rules.append(f"(deny file-write* {_filters('literal', sorted(set(ancestors) | set(open_folders)))})")
        rules.extend(_param_rule(name, "deny file-write*", "literal") for name in open_params)
    rules.append("(deny lsopen)")
    rules.append(f"(deny process-exec {_filters('literal', list(HANDING_PROGRAMS))})")
    rules.append(f"(deny mach-lookup {_filters('global-name', HANDING_SERVICES)})")
    rules.append(f"(deny mach-lookup {_filters('global-name', CLIPBOARD_SERVICES)})")
    rules.append("(deny job-creation)")
    # Every address, not loopback alone, as in confined_server: an IPv4 address written in IPv6 reaches the same
    # listener past a rule of loopback's names. The daemon's port is denied whether or not any phone port is.
    denied: str = " ".join(f'(remote tcp "*:{port}")' for port in sorted(set(phone_ports) | {daemon_port}))
    rules.append(f"(deny network-outbound {denied})")
    if phone_ports:
        # usbmuxd forwards a port of an iPhone on a cable or Wi-Fi sync to any process that asks it (the socket is open
        # to every user), WebDriverAgent's among them, past the ports above (item 2364, the deep review of 2026-12-01).
        # The rule names the socket's resolved path: the sandbox matches it, not ``/var/run``, which is a link.
        rules.append(f'(deny network-outbound (remote unix-socket (path-literal "{USBMUXD_SOCKET}")))')
        rules.append(f"(deny mach-lookup {_filters('global-name', COREDEVICE_SERVICES)})")
    return "\n".join(rules)


def keychain_rules(keychains: Path) -> str:
    """Rules that keep a process from the user's keychains (item 3769): reading or changing anything in ``keychains``
    (the resolved ``~/Library/Keychains``) and starting :data:`SECURITY_PROGRAM`. Dot's vault and the tokens of the
    accounts signed in are items of the login keychain there (services ``dot-vault`` and ``dot-oauth``), and
    ``security`` reads them unasked: it made them, so their access lists trust it. A copy of ``security`` is trusted as
    much, by Apple's signature, so the file rule is what stops it: the Security framework reads a keychain's file in the
    process that asks (Apple's own sandbox profiles open ``~/Library/Keychains`` to a service "for Keychain Access").
    A program that asks for an item of the login keychain then fails as one without it does."""
    return "\n".join(
        (
            f"(deny file-read* file-write* {_filters('subpath', [keychains])})",
            f"(deny process-exec {_filters('literal', [SECURITY_PROGRAM])})",
        )
    )


class Seal(FrozenModel):
    """What the sandbox of a run's processes seals, as paths (item 2026), so that Dot's own tools, which read and
    write in the daemon's process, keep the same seal for a run nobody started: ``sealed`` is neither read nor
    written (Dot's own files, ``[policy] sealed_paths``), ``unwritable`` not written (what Dot loads and runs), and
    nothing in ``closed`` is written but in ``open_folders`` (Dot's home and its logs, but the workspace). The paths
    are resolved, as :func:`build_sandbox` takes them."""

    sealed: tuple[Path, ...]
    unwritable: tuple[Path, ...]
    closed: tuple[Path, ...]
    open_folders: tuple[Path, ...]


# A seal that refuses nothing: the sandbox of a stand-in runtime that seals no path.
NO_SEAL: Seal = Seal(sealed=(), unwritable=(), closed=(), open_folders=())


def seal_refusal(seal: Seal, path: Path, writes: bool) -> str | None:
    """Why ``seal`` refuses a read of the resolved ``path``, or a write of it when ``writes``; ``None`` when it does
    not: as the sandbox of the run's processes would (:func:`sandbox_profile`), letter case aside."""
    if any(within(path, sealed) for sealed in seal.sealed):
        return "it is one of Dot's own files or a sealed store, which a run nobody started neither reads nor writes"
    if not writes:
        return None
    if any(within(path, location) for location in seal.unwritable):
        return "it is part of what Dot loads and runs, which a run nobody started does not change"
    if any(within(path, location) for location in seal.closed) and not any(
        within(path, location) for location in seal.open_folders
    ):
        return "it is in Dot's home or its logs outside the workspace, where a run nobody started writes nothing"
    return None


def sealed_step(seal: Seal, info: ActionInfo) -> str | None:
    """Why ``seal`` refuses the step ``info`` in Dot's own process (item 2026), ``None`` when it does not: its
    target when the step is a read or a write of a file (an absolute path, as the file tools resolve it), and every
    file it reads besides (``info.reads``). The reason names the path."""
    named: list[tuple[str, bool]] = [(read, False) for read in info.reads]
    if info.kind in ("read", "write") and Path(info.target).is_absolute():
        named.insert(0, (info.target, info.kind == "write"))
    for path, writes in named:
        found: str | None = seal_refusal(seal, Path(path), writes)
        if found is not None:
            return f"{path}: {found}"
    return None


def build_sandbox(
    sealed: tuple[Path, ...],
    protected: tuple[Path, ...],
    unwritable: tuple[Path, ...],
    launch_agents: Path,
    closed: tuple[Path, ...] = (),
    open_folders: tuple[Path, ...] = (),
    *,
    phone_ports: Collection[int],
    daemon_port: int,
    paths_open: bool = False,
) -> Sandbox:
    """The sandbox of a run's processes: a command may neither read nor change ``sealed`` (Dot's own files) nor change
    ``unwritable`` (what Dot loads and runs) nor anything in ``closed`` but in ``open_folders`` (item 676); a search may
    not read any ``protected`` location either. Neither has another program act for it (:func:`sandbox_profile`). With
    ``paths_open`` (free mode, item 3479) the file rules of both profiles are left out and the rest kept."""
    return Sandbox(
        commands=(
            SANDBOX_EXEC,
            "-p",
            sandbox_profile(
                sealed,
                unwritable,
                launch_agents,
                closed,
                open_folders,
                phone_ports=phone_ports,
                daemon_port=daemon_port,
                paths_open=paths_open,
            ),
        ),
        search=(
            SANDBOX_EXEC,
            "-p",
            sandbox_profile(
                protected,
                unwritable,
                launch_agents,
                closed,
                open_folders,
                phone_ports=phone_ports,
                daemon_port=daemon_port,
                paths_open=paths_open,
            ),
        ),
    )


def confined_server(words: tuple[str, ...], writable: tuple[Path, ...], port: int) -> tuple[str, ...]:
    """The words that start a server of Dot's own (OpenCode's, item 677) in the sandbox that ``words`` start a command
    of a run in: the folders ``writable`` (resolved) are its own to write, and no process of it, the commands its agent
    runs among them, reaches back to it at ``port`` on this Mac, where it answers its own asks."""
    program, flag, profile = words
    rules: list[str] = [
        profile,
        f"(allow file-write* {_filters('subpath', sorted(set(writable)))})",
        # Every address, not "localhost" alone: an IPv4 address written in IPv6 (``::ffff:127.0.0.1``) reaches the
        # same listener past a rule of loopback's names.
        f'(deny network-outbound (remote tcp "*:{port}"))',
    ]
    return (program, flag, "\n".join(rules))


def _sealed_roots(paths: Sequence[Path]) -> list[Path]:
    """``paths`` without repeats (letter case aside) and without a place another of them already holds, so that a
    name found by searching a folder is counted once however the list names it."""
    roots: list[Path] = []
    for path in paths:
        if not any(within(path, kept) for kept in roots):
            roots = [kept for kept in roots if not within(kept, path)]
            roots.append(path)
    return roots


def _note_name(
    path: Path, status: os.stat_result, names: dict[tuple[int, int], list[Path]], links: dict[tuple[int, int], int]
) -> None:
    """Record one sealed name of a regular file that has more than one name, with how many it has."""
    if status.st_nlink <= 1:
        return
    key: tuple[int, int] = (status.st_dev, status.st_ino)
    found: list[Path] = names.setdefault(key, [])
    if path not in found:
        found.append(path)
    links[key] = max(links.get(key, 0), status.st_nlink)


def _scan_sealed(
    root: Path, names: dict[tuple[int, int], list[Path]], links: dict[tuple[int, int], int], unreadable: list[Path]
) -> None:
    """Record the sealed names under ``root``: itself when it is a regular file, and every regular file in it when it
    is a folder, searched without following a link (a folder swapped for one is refused by ``O_NOFOLLOW`` and named
    in ``unreadable``, as a folder that cannot be read is). A place that is not there records nothing."""
    try:
        status: os.stat_result = os.lstat(root)
    except OSError:
        return
    if stat.S_ISREG(status.st_mode):
        _note_name(root, status, names, links)
        return
    if not stat.S_ISDIR(status.st_mode):
        return
    stack: list[Path] = [root]
    while stack:
        _scan_folder(stack.pop(), stack, names, links, unreadable)


def _scan_folder(
    folder: Path,
    stack: list[Path],
    names: dict[tuple[int, int], list[Path]],
    links: dict[tuple[int, int], int],
    unreadable: list[Path],
) -> None:
    """Record the sealed names directly in ``folder``, queueing its folders on ``stack``; the folder is opened
    without following a link, and one that cannot be opened or read is named in ``unreadable``."""
    try:
        handle: int = os.open(folder, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        unreadable.append(folder)
        return
    try:
        for entry in list(os.scandir(handle)):
            try:
                entry_status: os.stat_result = os.stat(entry.name, dir_fd=handle, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(entry_status.st_mode):
                stack.append(folder / entry.name)
            elif stat.S_ISREG(entry_status.st_mode):
                _note_name(folder / entry.name, entry_status, names, links)
    except OSError:
        unreadable.append(folder)
    finally:
        os.close(handle)


def hard_linked(paths: Sequence[Path]) -> dict[Path, int]:
    """The sealed regular files that have a name outside the sealed places ``paths``, each with how many names it has
    on this Mac (items 561 and 3466). A profile of paths cannot close a hard link made outside the sandbox: it is
    another path to the same file, and a run's command that reads it reads what the profile seals. A folder among
    ``paths`` is searched; a file whose names all lie in the sealed places is not returned, as the profile closes
    every one of them, and a folder that cannot be read is logged and skipped, so a name it holds counts as outside.
    Blocking, and as slow as the sealed folders are large: it stats every file in them."""
    names: dict[tuple[int, int], list[Path]] = {}
    links: dict[tuple[int, int], int] = {}
    unreadable: list[Path] = []
    for root in _sealed_roots(paths):
        _scan_sealed(root, names, links, unreadable)
    if unreadable:
        log.warning(
            "sealed_folders_not_scanned",
            folders=[str(folder) for folder in unreadable[:10]],
            count=len(unreadable),
        )
    linked: dict[Path, int] = {
        path: links[key] for key, found in names.items() if len(found) < links[key] for path in found
    }
    return dict(sorted(linked.items(), key=lambda item: str(item[0])))


def refuse_hard_linked(paths: Sequence[Path]) -> None:
    """Refuse (``ConfigError``) while a sealed file has another name outside the sealed places ``paths``
    (:func:`hard_linked`): the sandbox would seal the name it knows and leave the other open, so starting, or
    switching it on, fails closed instead of logging (item 3466). Blocking."""
    linked: dict[Path, int] = hard_linked(paths)
    if not linked:
        return
    named: str = ", ".join(f"{path} ({count} names)" for path, count in list(linked.items())[:10])
    more: str = f" and {len(linked) - 10} more" if len(linked) > 10 else ""
    raise ConfigError(
        f"a sealed file has another name outside the sealed places, which the sandbox cannot close: {named}{more}; "
        "remove the other name, or turn off [shell] sandbox and sandbox_unattended",
        {"paths": [str(path) for path in linked]},
    )


async def check_sandbox(sandbox: Sandbox) -> None:
    """Start a program that does nothing in each profile of ``sandbox``, so that a Mac without ``sandbox-exec``, or a
    profile it cannot read, stops the daemon at its start rather than every process of a run."""
    for words in (sandbox.commands, sandbox.search):
        if not words:
            continue
        try:
            process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
                *words,
                _CHECKED_PROGRAM,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as error:
            raise ConfigError(
                "the macOS sandbox for the processes of a run cannot start; [shell] sandbox = false runs them without "
                "it",
                {"program": words[0], "error": str(error)},
            ) from error
        _, stderr = await process.communicate()
        if process.returncode != 0:
            raise ConfigError(
                "the macOS sandbox refused its profile; [shell] sandbox = false runs the processes of a run without it",
                {
                    "program": words[0],
                    "returncode": process.returncode,
                    "stderr": stderr.decode("utf-8", errors="replace")[:500],
                },
            )


class SandboxExecProbe(FrozenModel):
    """Whether ``sandbox-exec`` still starts and applies a trivial profile on this Mac (item 3472): ``ok``, and
    ``why`` in words the doctor row can show as they are."""

    ok: bool
    why: str


def sandbox_exec_verdict(returncode: int | None, stderr: str, error: str | None) -> SandboxExecProbe:
    """The verdict of one probe run, from what it gave back alone: ``error`` when it could not start or did not
    answer in time, else its exit code and what it printed. Pure, so a unit test holds every case a Mac whose
    ``sandbox-exec`` is gone or refuses a profile would give."""
    if error is not None:
        return SandboxExecProbe(ok=False, why=f"{SANDBOX_EXEC} cannot start: {error}")
    if returncode == 0:
        return SandboxExecProbe(ok=True, why=f"{SANDBOX_EXEC} starts and applies a trivial profile")
    said: str = stderr.strip().splitlines()[0][:200] if stderr.strip() else "it said nothing"
    return SandboxExecProbe(ok=False, why=f"{SANDBOX_EXEC} refused a trivial profile (exit {returncode}): {said}")


async def probe_sandbox_exec() -> SandboxExecProbe:
    """Start a program that does nothing under a profile that allows everything, so the answer is about
    ``sandbox-exec`` itself and not about one of Dot's profiles (item 3472): the doctor's early warning for a macOS
    release that drops or breaks the deprecated program Dot's sandbox is built on. Bounded by
    :data:`SANDBOX_EXEC_PROBE_TIMEOUT_S`; the real run is the Mac's, a unit test holds :func:`sandbox_exec_verdict`."""
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            SANDBOX_EXEC,
            "-p",
            "(version 1) (allow default)",
            _CHECKED_PROGRAM,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        return sandbox_exec_verdict(None, "", str(error))
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), SANDBOX_EXEC_PROBE_TIMEOUT_S)
    except TimeoutError:
        process.kill()
        await process.wait()
        return sandbox_exec_verdict(None, "", f"it did not answer within {SANDBOX_EXEC_PROBE_TIMEOUT_S:g}s")
    return sandbox_exec_verdict(process.returncode, stderr.decode("utf-8", errors="replace"), None)


class SwitchedSandbox:
    """Where the processes of a run start. A run the owner started: outside yolo, in the sandbox while ``[shell]
    sandbox`` says so at the daemon's start or as the owner switched it since in Settings › Rules (item 262). A run
    nobody started (a schedule's, a watcher's, Dot's own initiative: item 2016): in the sandbox in every
    mode, yolo and free mode too, whatever that switch says, while ``[shell] sandbox_unattended`` holds
    (``unattended``). While free mode is on, a run the owner started outside yolo starts in ``paths_open`` instead
    (item 3479): the same profile with its file rules left out, as its file tools reach those paths unasked. The
    sandboxes are built at start whatever the settings, and checked to start each time the switch is turned on, so
    that a Mac without ``sandbox-exec`` refuses the switch rather than every process of a run."""

    def __init__(self, built: Sandbox, seal: Seal, on: bool, unattended: bool, *, paths_open: Sandbox,
                 mcp: tuple[Sandbox, Sandbox] = (UNSANDBOXED, UNSANDBOXED)) -> None:  # fmt: skip
        self._built: Sandbox = built
        self._paths_open: Sandbox = paths_open
        self._mcp_full, self._mcp_open = mcp
        self._seal: Seal = seal
        self._on: bool = on
        self._unattended: bool = unattended

    @property
    def on(self) -> bool:
        return self._on

    def current(self) -> Sandbox:
        """The sandbox a process of a run the owner started outside yolo starts in now: the built one, or
        :data:`UNSANDBOXED` while off."""
        return self._built if self._on else UNSANDBOXED

    def unattended(self) -> Sandbox:
        """The sandbox what nobody watches starts in (item 2016): the commands of a schedule's or a watcher's check
        (:func:`dotagent.scheduler.precheck.run_check`, :func:`dotagent.proactive.looks.look_check`). The built one
        while ``[shell] sandbox_unattended`` holds, whatever the owner's switch says; else as :meth:`current`."""
        return self._built if self._unattended else self.current()

    def seal_for(self, unattended: bool) -> Seal | None:
        """What Dot's own tools keep from a run (item 2026): a run nobody started (``unattended``) the paths its
        sandbox seals, in every mode while ``[shell] sandbox_unattended`` holds; any other run nothing (``None``)."""
        return self._seal if unattended and self._unattended else None

    def for_run(self, approvals: ApprovalMode, unattended: bool, *, free: bool) -> Sandbox:
        """The sandbox a process of a run in the approval mode ``approvals`` starts in: one nobody started
        (``unattended``, decided by Dot as the run starts, never by a model) in the built one in every mode, free
        mode too, while ``[shell] sandbox_unattended`` holds, as its file tools keep the seal; else a yolo run's
        without it, whose lines the guard lets change Dot's own files as well; else, while the owner's free mode is
        on (``free``) and the sandbox is on, in the profile with its file rules left out (item 3479), as the gate
        decides such a run's steps as yolo steps and its file tools write those paths unasked; and any other in
        :meth:`current`."""
        if unattended and self._unattended:
            return self._built
        if approvals == "yolo" or not self._on:
            return UNSANDBOXED
        if free:
            return self._paths_open
        return self._built

    def for_mcp(self, approvals: ApprovalMode, unattended: bool, *, free: bool) -> Sandbox:
        """The sandbox an MCP stdio child of a run starts in (item 3769), by the rule :meth:`for_run` picks a run's
        processes by, in the MCP profile (Dot's secrets, vault, database, browser profiles and ``DOT_KEYCHAIN``
        sealed, :mod:`dotagent.mcp.confinement`): full unattended, none in yolo mode or with the shell sandbox off,
        its file rules left out in free mode, else full."""
        if unattended and self._unattended:
            return self._mcp_full
        if approvals == "yolo" or not self._on:
            return UNSANDBOXED
        return self._mcp_open if free else self._mcp_full

    def mcp_outside_runs(self) -> Sandbox:
        """The sandbox of an MCP stdio child no run asks for (item 3769: connecting, listing, a prompt, a search from
        the web search page): the full MCP profile while the owner's switch is on, else none."""
        return self._mcp_full if self._on else UNSANDBOXED

    def confines_as_far(self, session: tuple[str, ...], run: tuple[str, ...]) -> bool:
        """Whether a terminal session started by the words ``session`` keeps its lines in at least as far as the
        commands of a run that start with ``run`` do (item 3479): the same profile, or a run with no sandbox (yolo, or
        the switch off), which may run anything itself; else the session's profile is no more open than the run's, the
        full one over the one with its file rules left out. A session with no sandbox, or in a profile this switch did
        not build, takes no line from a confined run."""
        if session == run or run == UNSANDBOXED.commands:
            return True
        closed: dict[tuple[str, ...], int] = {self._paths_open.commands: 1, self._built.commands: 2}
        return session in closed and run in closed and closed[session] >= closed[run]

    async def switch(self, on: bool) -> None:
        """Start the processes of the owner's runs outside yolo in the sandbox, or without it, from the next one on; a
        process or a terminal session already started keeps where it started, and the runs nobody started keep the
        sandbox while ``[shell] sandbox_unattended`` holds. Switching it on first refuses a sealed file with a name
        outside the sealed places, as the daemon's start does (:func:`refuse_hard_linked`, item 3466), and starts its
        profiles (:func:`check_sandbox`): when either refuses, nothing changes and the error says why."""
        if on:
            await asyncio.to_thread(refuse_hard_linked, self._seal.sealed)
            await check_sandbox(self._built)
            await check_sandbox(self._paths_open)
            await check_sandbox(self._mcp_full)
            await check_sandbox(self._mcp_open)
        self._on = on
        log.info("sandbox_switched", on=on)
