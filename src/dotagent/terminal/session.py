"""Programs on a pseudo-terminal: one that asks questions, a REPL, a server that must stay up while the agent works.

A session is one command run by zsh with a pseudo-terminal as its controlling terminal, stdin, stdout and stderr, in a
process group of its own, with the environment of the shell tool. What it prints is kept until it is read, the newest
``_KEPT_CHARS`` of it, and read as plain text: escape sequences are removed and no terminal emulator runs, so a
full-screen program (vim, htop) shows as garbled text. The sessions belong to a thread: at most ``[shell]
terminal_sessions`` whose program runs at a time (one whose program ended does not count, item 1990), each closed once
it was not used for ``terminal_idle_s``, and all of them when the daemon stops. The end of a run closes none: a server
outlives the run that started it.

A command in the background (item 229) is a session the run left to run on its own, as an eval or a long build: it is
not closed for being left unread while it runs, and when it ends by itself its chat is told, once, with no word of what
it printed: that is read with ``terminal_read``, as untrusted. A run at work on the chat is told at its next step, in a
system note (:meth:`Terminals.take_ended`); when no run works there, the run manager (:class:`TerminalWatcher`) starts
one to tell it. A session closed by the run, by the owner or by the daemon's stop tells nothing, and neither does one
whose end a run has read and closed before it was told.
"""

import asyncio
import codecs
import contextlib
import errno
import fcntl
import os
import pty
import re
import signal
import termios
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Protocol

from pydantic import JsonValue

from dotagent.agent.held_secrets import held_values
from dotagent.core.errors import TerminalInputFullError, ToolExecutionError, ToolInputError
from dotagent.core.logs import get_logger
from dotagent.core.text import duration_text, plain_text, redact_known, truncate_middle
from dotagent.policy.shell import typed_lines
from dotagent.process_groups import forget_group, record_group
from dotagent.secrets import known_secrets
from dotagent.tools.shell import kill_group

log = get_logger(__name__)

# A prompt for a secret on the last line of the output, which ends the text (``\Z``: a ``$`` also matches before a last
# line end, and a prompt already answered ends with one): what is typed next is a password, a passphrase or a PIN. The
# whole line may stand between the word and the colon (a long path in ssh's "Enter passphrase for key '...':"); a PIN
# is one only as "PIN:", "PIN code:" or "PIN for ...:", so that "Pin this version? [y/N]:" is not one.
_SECRET_PROMPT: re.Pattern[str] = re.compile(
    r"(?i)(?:\b(?:password|passphrase|passcode)\b[^\n]*|\bpin\b(?:[ \t]+(?:code|number))?(?:[ \t]+for\b[^\n]*)?)"
    r":[ \t]*\Z"
)
_KEPT_CHARS: int = 192 * 1024
_RECENT_CHARS: int = 2048
_READ_BYTES: int = 65536
# The most that may wait to be typed into a program that has not read it: a pseudo-terminal takes 1022 bytes ahead of
# the program, and a blocking write of more held the daemon for as long as the program did not read (measured
# 2026-10-15), so the rest waits here and is written as the program reads. One send is at most 10_000 characters
# (``terminal_send``), so a send into an empty wait always fits.
_PENDING_INPUT_MAX: int = 64 * 1024
# A read returns once the program has printed nothing for this long, so that a burst of output comes back whole.
_QUIET_S: float = 0.3
_CLOSE_GRACE_S: float = 1.0
_REAP_EVERY_S: float = 60.0
# The most of a command that the notice of its end names.
_NOTICE_COMMAND_CHARS: int = 300
# The basic REPL of Python 3.13 instead of the one that needs a terminal with cursor control.
_TERMINAL_ENV: dict[str, str] = {"TERM": "dumb", "PYTHON_BASIC_REPL": "1"}


def asks_for_secret(recent: str) -> bool:
    """Whether the last line of the ``recent`` output prompts for a password, a passphrase or a PIN."""
    return _SECRET_PROMPT.search(plain_text(recent)) is not None


def ended_notice(session_id: str, command: str, exit_status: int, seconds: float) -> str:
    """What the chat of a command in the background that ended is told (item 229): the session, its exit status, how
    long it ran and the command, as Dot saw them, on the first line, and none of what it printed, which is untrusted and
    read with ``terminal_read``. A run at work is told it in a system note, a run started for it as its goal."""
    shown: str = truncate_middle(" ".join(command.split()), _NOTICE_COMMAND_CHARS)
    return (
        f"The command in the background {session_id} ended with exit {exit_status} after {duration_text(seconds)}: "
        f"{shown}\nRead what it printed with terminal_read {session_id}, then go on with what it was started for."
    )


async def _loggable(command: str) -> str:
    """``command`` as a log line and the chat's page may hold it (items 690 and 4413): a secret Dot holds, a key of a
    known form and the value given to an option that names a secret masked. The secrets are read from the env file, off
    the event loop."""
    return redact_known(command, await asyncio.to_thread(known_secrets, filled=True))


def _controlling_terminal() -> None:
    """In the child, before the command starts: the pseudo-terminal on its stdin becomes its controlling terminal, so
    that programs that ask through /dev/tty (ssh, sudo) reach it."""
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


class TerminalSession:
    """One program on a pseudo-terminal, from ``terminal_open`` to its close."""

    def __init__(
        self,
        session_id: str,
        command: str,
        cwd: Path,
        confinement: tuple[str, ...],
        background: bool,
        title: str,
        shown: str,
        process: asyncio.subprocess.Process,
        master: int,
        follower: int,
    ) -> None:
        self.id: str = session_id
        self.command: str = command
        self.cwd: Path = cwd
        # The words that started the program: the sandbox profile of the run that opened it, or none
        # (:mod:`dotagent.policy.sandbox`). A session keeps that profile for its whole life, so a later run
        # types into it only from the same profile (items 2016 and 3479).
        self.confinement: tuple[str, ...] = confinement
        # Whether the run left it to run on its own (item 229): it is not closed while it runs for being left unread,
        # and its end is told to its chat.
        self.background: bool = background
        # What the command does in the few words its model gave it (item 4413), and the command, as the chat's page may
        # show them: the secrets Dot holds masked (:func:`_loggable`). The words are empty when it gave none.
        self.title: str = title
        self.shown: str = shown
        # When it started, for the pages (seconds since the epoch).
        self.started_at: float = time.time()
        self._process: asyncio.subprocess.Process = process
        self._master: int = master
        # Dot's own copy of the terminal's other end, held until the program has exited (:meth:`release_follower`).
        # When the program's exit closed that end last, macOS kept what it printed last from the read side, and a
        # program that leads its session waited in its exit for that output to drain, for good.
        self._follower: int | None = follower
        # What was typed and the program has not read yet, and whether the loop is asked to say when it takes more.
        self._pending: bytearray = bytearray()
        self._writing: bool = False
        self._decoder: codecs.IncrementalDecoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._unread: str = ""
        self._dropped: int = 0
        self._recent: str = ""
        # What was typed since the line was last empty: the start of the line the next text completes, or None once keys
        # a line editor acts upon (an arrow, Tab, a Ctrl- shortcut) made it unknown.
        self.pending_line: str | None = ""
        # Whether the program is still where it started: once a line went in, a shell may have changed directory.
        self.cwd_known: bool = True
        self.used_at: float = time.monotonic()
        self.ended: bool = False
        # Set once the program is gone, whether it ended by itself or the session was closed.
        self.finished: asyncio.Event = asyncio.Event()
        # Whether the session is being closed by hand: by the run, the owner, its idleness or the daemon's stop.
        self.closing: bool = False
        # The program's exit status, once it ended by itself.
        self.exit_status: int | None = None
        # When the program ended by itself (seconds since the epoch): the notice of its end says how long it ran.
        self.ended_at: float | None = None
        # Whether the chat was told that this command ended, in the note of a run at work or the goal of the run started
        # for it (:meth:`Terminals.take_ended`): a command's end is told once.
        self.told: bool = False
        self._arrived: asyncio.Event = asyncio.Event()
        # Neither a read nor a write of the terminal waits in the event loop: what is not there yet comes with the
        # loop's next word on the descriptor.
        os.set_blocking(master, False)
        asyncio.get_running_loop().add_reader(master, self._on_readable)

    @property
    def awaiting_secret(self) -> bool:
        """Whether the program's last line asks for a password: what is typed next is a secret."""
        return asks_for_secret(self._recent)

    def _on_readable(self) -> None:
        self._take()

    def _take(self) -> bool:
        """Take what the terminal holds now, and say whether it held something; its end (EIO, or a read of nothing)
        ends the session."""
        try:
            data: bytes = os.read(self._master, _READ_BYTES)
        except BlockingIOError:
            # The loop spoke too soon: nothing to read after all, and nothing ended.
            return False
        except OSError as error:
            # EIO is how the terminal says that nothing holds its other end any more: the program is gone.
            if error.errno != errno.EIO:
                log.warning("terminal_read_failed", session=self.id, errno=error.errno, error=str(error))
            data = b""
        if data:
            text: str = self._decoder.decode(data)
            self._unread += text
            if len(self._unread) > _KEPT_CHARS:
                self._dropped += len(self._unread) - _KEPT_CHARS
                self._unread = self._unread[-_KEPT_CHARS:]
            self._recent = (self._recent + text)[-_RECENT_CHARS:]
        else:
            self._drop_pending()
            asyncio.get_running_loop().remove_reader(self._master)
            self.ended = True
            self.finished.set()
        self._arrived.set()
        return bool(data)

    async def release_follower(self) -> None:
        """Once the program has exited: take what it printed last, then close Dot's copy of the terminal's other end,
        so that the read side comes to the end once nothing else holds it. A session closed by hand takes nothing
        more. The close runs off the event loop: a last close of that end with output still waiting is held by macOS
        until the output is read, which the loop goes on doing meanwhile."""
        if self._follower is None:
            return
        if not self.closing:
            # What is kept is the newest _KEPT_CHARS, so a program's descendants that still print cannot hold the loop.
            for _ in range(_KEPT_CHARS // _READ_BYTES + 1):
                if self.ended or not self._take():
                    break
        follower: int = self._follower
        self._follower = None
        await asyncio.to_thread(os.close, follower)

    def _ended_error(self) -> ToolExecutionError:
        return ToolExecutionError(
            "the program of this terminal session has ended: terminal_read returns what it printed last and closes "
            "the session",
            {"session": self.id},
        )

    def send(self, text: str) -> None:
        """Type ``text``; a line end in it presses Enter. What the program has not read yet waits here and is written
        as it reads (:meth:`_on_writable`), so a program that stopped reading holds nothing but its own session; one
        that left more than :data:`_PENDING_INPUT_MAX` unread is typed nothing more until it reads."""
        if self.ended:
            raise self._ended_error()
        data: bytes = text.encode()
        waiting: int = len(self._pending)
        if waiting + len(data) > _PENDING_INPUT_MAX:
            raise TerminalInputFullError(
                f"the program of this terminal session has not read {waiting} bytes typed into it before: read its "
                "output with terminal_read and wait for it to take input, or close the session",
                {"session": self.id, "waiting_bytes": waiting, "limit_bytes": _PENDING_INPUT_MAX},
            )
        self.used_at = time.monotonic()
        self._pending.extend(data)
        try:
            self._write_pending()
        except OSError as error:
            self._drop_pending()
            if error.errno == errno.EIO:
                raise self._ended_error() from error
            raise ToolExecutionError(
                "typing into the terminal session failed",
                {"session": self.id, "errno": error.errno, "error": str(error)},
            ) from error
        lines, self.pending_line = typed_lines(self.pending_line, text)
        self.cwd_known = self.cwd_known and not lines

    def _write_pending(self) -> None:
        """Write what waits, as much as the terminal takes now; for the rest the loop says when it takes more."""
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        while self._pending:
            try:
                written: int = os.write(self._master, self._pending)
            except BlockingIOError:
                break
            del self._pending[:written]
        if self._pending and not self._writing:
            loop.add_writer(self._master, self._on_writable)
            self._writing = True
        elif not self._pending and self._writing:
            loop.remove_writer(self._master)
            self._writing = False

    def _on_writable(self) -> None:
        try:
            self._write_pending()
        except OSError as error:
            # EIO: the program is gone, which the read side says and ends the session on.
            if error.errno != errno.EIO:
                log.warning("terminal_write_failed", session=self.id, errno=error.errno, error=str(error))
            self._drop_pending()

    def _drop_pending(self) -> None:
        """Forget what waited to be typed, and stop asking the loop when the terminal takes more."""
        self._pending.clear()
        if self._writing:
            asyncio.get_running_loop().remove_writer(self._master)
            self._writing = False

    async def read(self, wait_s: float) -> str:
        """What the program printed since the last read, as plain text: after waiting up to ``wait_s`` for something
        new, until it has printed nothing for ``_QUIET_S``."""
        self.used_at = time.monotonic()
        deadline: float = time.monotonic() + wait_s
        while not self.ended:
            remaining: float = deadline - time.monotonic()
            if remaining <= 0:
                break
            self._arrived.clear()
            try:
                await asyncio.wait_for(self._arrived.wait(), min(_QUIET_S, remaining) if self._unread else remaining)
            except TimeoutError:
                break
        text: str = plain_text(self._unread)
        dropped: int = self._dropped
        self._unread = ""
        self._dropped = 0
        self.used_at = time.monotonic()
        return f"[... {dropped} characters that were not read in time are left out ...]\n{text}" if dropped else text

    async def exit_code(self) -> int:
        """The exit status of the program, once it has ended."""
        return await self._process.wait()

    async def close(self) -> None:
        """End the program and everything it started in its process group, and release the terminal, also when the
        close is cancelled while it waits for the program (item 351: the terminal's file stayed open then)."""
        self.closing = True
        try:
            if self._process.returncode is None:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(self._process.pid, signal.SIGTERM)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._process.wait(), _CLOSE_GRACE_S)
            kill_group(self._process.pid)
            await self._process.wait()
        finally:
            if self._process.returncode is None:
                kill_group(self._process.pid)
            forget_group(self._process.pid)
            self._drop_pending()
            if not self.ended:
                asyncio.get_running_loop().remove_reader(self._master)
                self.ended = True
            self.finished.set()
            # The terminal's own end first: once it is closed, a close of the other end waits for no reader.
            os.close(self._master)
            if self._follower is not None:
                os.close(self._follower)
                self._follower = None


def ended_notices(sessions: Sequence[TerminalSession]) -> str:
    """The notice (:func:`ended_notice`) of each of ``sessions``, commands in the background that ended by
    themselves, one after the other."""
    notices: list[str] = []
    for session in sessions:
        if session.exit_status is None or session.ended_at is None:
            raise ValueError(f"the command of session {session.id} has not ended")
        notices.append(
            ended_notice(session.id, session.command, session.exit_status, session.ended_at - session.started_at)
        )
    return "\n\n".join(notices)


def running_sessions(sessions: Iterable[TerminalSession]) -> list[str]:
    """The ids of ``sessions`` whose program still runs, which the limit of a chat's sessions counts (item 1990). One
    whose program ended is kept for its last output and exit status until it is read, closed or idle, and holds no
    program: counted, three short commands left unread after their end held a chat's every session for half an hour,
    and five runs on the owner's Mac were refused a fourth."""
    return [session.id for session in sessions if not session.ended]


class TerminalWatcher(Protocol):
    """Who hears of the daemon's terminal sessions (item 229), the run manager: the pages follow a chat's sessions as
    they change, and a chat whose command in the background ended is told when no run works there."""

    async def sessions_changed(self, thread_id: str) -> None:
        """A session of the chat ``thread_id`` opened, ended or was closed."""
        ...

    async def command_ended(self, thread_id: str, session: TerminalSession) -> None:
        """The program of ``session``, a command in the background of the chat ``thread_id``, ended by itself."""
        ...


class Terminals:
    """The terminal sessions of the daemon, by thread."""

    def __init__(self, limit: int, idle_s: float, env: dict[str, str]) -> None:
        self._limit: int = limit
        self._idle_s: float = idle_s
        self._env: dict[str, str] = {**env, **_TERMINAL_ENV}
        self._sessions: dict[str, dict[str, TerminalSession]] = {}
        self._opening: asyncio.Lock = asyncio.Lock()
        self._opened: int = 0
        self._reaper: asyncio.Task[None] | None = None
        # What waits for the end of each session's program, by session.
        self._follows: dict[str, asyncio.Task[None]] = {}
        self._watcher: TerminalWatcher | None = None

    def watch(self, watcher: TerminalWatcher) -> None:
        """Have ``watcher`` hear of the sessions from now on, in place of the one before."""
        self._watcher = watcher

    def unwatch(self, watcher: TerminalWatcher) -> None:
        """Stop telling ``watcher``, if it is the one that hears."""
        if self._watcher is watcher:
            self._watcher = None

    async def open(
        self,
        thread_id: str,
        command: str,
        confinement: tuple[str, ...],
        cwd: Path,
        background: bool,
        run_id: str,
        title: str,
    ) -> TerminalSession:
        """Start ``command`` in zsh on a terminal of its own, started by ``confinement`` (the words of the run's
        sandbox, or none), with the secrets the owner gave this chat on a card, by their names."""
        held: dict[str, str] = await asyncio.to_thread(held_values, thread_id)
        return await self._open(thread_id, command, confinement, cwd, background, run_id, title, {**self._env, **held})

    async def open_pr_watch(
        self, thread_id: str, command: str, confinement: tuple[str, ...], cwd: Path, run_id: str, title: str
    ) -> TerminalSession:
        """Start a helper's PR watch in the receiving chat without loading per-chat secrets."""
        return await self._open(thread_id, command, confinement, cwd, True, run_id, title, self._env)

    async def _open(
        self,
        thread_id: str,
        command: str,
        confinement: tuple[str, ...],
        cwd: Path,
        background: bool,
        run_id: str,
        title: str,
        env: dict[str, str],
    ) -> TerminalSession:
        shown: str = await _loggable(command)
        words: str = await _loggable(title) if title else ""
        # A helper can open a watch in the same chat while its parent opens a terminal.
        async with self._opening:
            session: TerminalSession = await self._start_session(
                thread_id, command, confinement, cwd, background, run_id, words, shown, env
            )
        log.info(
            "terminal_opened",
            thread_id=thread_id,
            session=session.id,
            command=shown,
            background=background,
        )
        await self._changed(thread_id)
        return session

    async def _start_session(
        self,
        thread_id: str,
        command: str,
        confinement: tuple[str, ...],
        cwd: Path,
        background: bool,
        run_id: str,
        title: str,
        shown: str,
        env: dict[str, str],
    ) -> TerminalSession:
        if background and self._watcher is None:
            raise ToolInputError(
                "This process tells no chat when a command ends (a dotx command ends with its run): run it with shell, "
                "or in a terminal session you read.",
                {"command": command},
            )
        mine: dict[str, TerminalSession] = self._sessions.setdefault(thread_id, {})
        running: list[str] = running_sessions(mine.values())
        if len(running) >= self._limit:
            raise ToolInputError(
                f"This chat has {len(running)} terminal sessions running ({', '.join(running)}), the most it may "
                "have: close one with terminal_close first.",
                {"running": list[JsonValue](running), "limit": self._limit},
            )
        master, follower = pty.openpty()
        started: bool = False
        try:
            process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
                *confinement,
                "/bin/zsh",
                "-c",
                command,
                stdin=follower,
                stdout=follower,
                stderr=follower,
                cwd=str(cwd),
                env=env,
                start_new_session=True,
                preexec_fn=_controlling_terminal,
            )
            started = True
            record_group(process.pid, run_id, "terminal", command)
        except OSError as error:
            raise ToolExecutionError(
                "the terminal session could not start", {"command": command, "cwd": str(cwd), "error": str(error)}
            ) from error
        finally:
            if not started:
                os.close(master)
                os.close(follower)
        self._opened += 1
        session: TerminalSession = TerminalSession(
            f"t{self._opened}", command, cwd, confinement, background, title, shown, process, master, follower
        )
        mine[session.id] = session
        self._follows[session.id] = asyncio.create_task(self._follow(thread_id, session))
        if self._reaper is None:
            self._reaper = asyncio.create_task(self._reap())
        return session

    def sessions(self, thread_id: str) -> list[TerminalSession]:
        """The sessions of the chat ``thread_id``, in the order they opened."""
        return list(self._sessions.get(thread_id, {}).values())

    def get(self, thread_id: str, session_id: str) -> TerminalSession:
        mine: dict[str, TerminalSession] = self._sessions.get(thread_id, {})
        session: TerminalSession | None = mine.get(session_id)
        if session is None:
            raise ToolInputError(
                f"This chat has no terminal session {session_id}; open ones: {', '.join(mine) or 'none'}.",
                {"session": session_id, "open": list(mine)},
            )
        return session

    async def close(self, thread_id: str, session_id: str) -> None:
        session: TerminalSession = self.get(thread_id, session_id)
        del self._sessions[thread_id][session_id]
        await session.close()
        log.info("terminal_closed", thread_id=thread_id, session=session_id)
        await self._changed(thread_id)

    async def close_all(self) -> int:
        """Close every session of every chat, as the owner's emergency stop does (item 683): what waited to be typed is
        dropped and the programs end, with what they started. Returns how many were closed; one that fails to close is
        logged, and the others are closed all the same. A session that another close (the reaper's, a run's) took out of
        the chat while this one awaited is that close's to finish, and is passed over."""
        closed: int = 0
        for thread_id, mine in list(self._sessions.items()):
            for session_id in list(mine):
                session: TerminalSession | None = mine.pop(session_id, None)
                if session is None:
                    continue
                try:
                    await session.close()
                    closed += 1
                except OSError as error:
                    log.warning("terminal_not_closed", thread_id=thread_id, session=session_id, error=str(error))
            # The chat's page is told once, of all of them.
            await self._changed(thread_id)
        return closed

    def _untold_ends(self, thread_id: str) -> list[TerminalSession]:
        return [
            session
            for session in self.sessions(thread_id)
            if session.background and session.exit_status is not None and not session.told
        ]

    def has_untold_ends(self, thread_id: str) -> bool:
        """Whether a command in the background of the chat ``thread_id`` ended by itself and its chat was not told."""
        return bool(self._untold_ends(thread_id))

    def take_ended(self, thread_id: str) -> list[TerminalSession]:
        """The commands in the background of the chat ``thread_id`` that ended by themselves and that its chat was not
        told of, in the order they opened, each marked told: a command's end is told once, in the note of a run at work
        or the goal of the run started for it. A session a run read to its end is closed, and no longer here. Nothing
        awaits in it, so two runs do not take the same one."""
        ended: list[TerminalSession] = self._untold_ends(thread_id)
        for session in ended:
            session.told = True
        return ended

    def put_back_ended(self, sessions: Sequence[TerminalSession]) -> None:
        """Mark ``sessions`` not told again, as :meth:`take_ended` took them, when the run that was to tell them did not
        start: the next run of the chat tells them."""
        for session in sessions:
            session.told = False

    async def _changed(self, thread_id: str) -> None:
        if self._watcher is not None:
            await self._watcher.sessions_changed(thread_id)

    async def _follow(self, thread_id: str, session: TerminalSession) -> None:
        """Wait for the program of ``session`` to end, and for the session to take what it printed last
        (:meth:`TerminalSession.release_follower`). One that ended by itself is kept ``idle_s`` more for that to be
        read, and the watcher hears of it: of a command in the background, its chat is told. A session closed by hand
        tells nothing more. A watcher that fails is logged: nothing awaits this."""
        try:
            await session.exit_code()
            await session.release_follower()
            await session.finished.wait()
            if session.closing:
                return
            session.exit_status = await session.exit_code()
            session.ended_at = time.time()
            session.used_at = time.monotonic()
            log.info(
                "terminal_ended",
                thread_id=thread_id,
                session=session.id,
                background=session.background,
                exit_status=session.exit_status,
            )
            watcher: TerminalWatcher | None = self._watcher
            if watcher is None:
                return
            await watcher.sessions_changed(thread_id)
            if session.background:
                await watcher.command_ended(thread_id, session)
        except Exception:
            log.exception("terminal_end_not_told", thread_id=thread_id, session=session.id)
        finally:
            self._follows.pop(session.id, None)

    async def _reap(self) -> None:
        """Close idle sessions as long as the daemon runs, logging an error from any round before the next."""
        while True:
            await asyncio.sleep(min(_REAP_EVERY_S, self._idle_s / 2))
            try:
                await self._reap_idle()
            except Exception:
                log.exception("terminal_idle_reap_failed")

    async def _reap_idle(self) -> None:
        """Close the sessions that were not used for ``idle_s`` in one round; a command in the background is left alone
        while it runs. A session that fails to close is logged, and the others are still closed; one that another close
        (the emergency stop's, a run's) took out of the chat meanwhile is passed over."""
        now: float = time.monotonic()
        for thread_id, mine in list(self._sessions.items()):
            idle: list[TerminalSession] = [
                session
                for session in mine.values()
                if now - session.used_at > self._idle_s and (session.ended or not session.background)
            ]
            for session in idle:
                if mine.pop(session.id, None) is None:
                    continue
                try:
                    await session.close()
                except Exception:
                    log.exception("terminal_idle_close_failed", thread_id=thread_id, session=session.id)
                    continue
                log.info(
                    "terminal_idle_closed",
                    thread_id=thread_id,
                    session=session.id,
                    command=await _loggable(session.command),
                )
            if idle:
                await self._changed(thread_id)

    async def aclose(self) -> None:
        """Close every session, as the daemon stops: no watcher hears of it."""
        self._watcher = None
        if self._reaper is not None:
            self._reaper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reaper
        follows: list[asyncio.Task[None]] = list(self._follows.values())
        for follow in follows:
            follow.cancel()
        for follow in follows:
            with contextlib.suppress(asyncio.CancelledError):
                await follow
        sessions: list[TerminalSession] = [session for mine in self._sessions.values() for session in mine.values()]
        self._sessions.clear()
        # Every session is closed even when one fails to; the error is raised once all were tried.
        async with contextlib.AsyncExitStack() as closing:
            for session in sessions:
                closing.push_async_callback(session.close)
