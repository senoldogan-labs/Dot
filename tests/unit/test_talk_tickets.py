"""Who may open a Talk session (item 2652): a ticket is good once, for 30 s, for one chat, and one session is open at a
time; the guard lets one WebSocket through, on its exact path, from a page of this Mac's own loopback address, or from
a paired phone's app with no ``Origin`` (item 2739)."""

from pathlib import Path

from starlette.types import Message, Receive, Scope, Send

from dotagent.server.guard import TALK_SOCKET_PATH, LocalGuard, check_phone_socket, check_socket
from dotagent.server.phones import PairedPhones
from dotagent.voice.talk_tickets import (
    EMPTY,
    TICKET_MAX_CHARS,
    TICKET_S,
    TicketState,
    digest_of,
    ended,
    issued,
    redeemed,
)

PORT: int = 8420
HOST: str = f"127.0.0.1:{PORT}"
ORIGIN: str = f"http://127.0.0.1:{PORT}"


def _with_ticket(ticket: str, now: float) -> TicketState:
    after: TicketState | None = issued(EMPTY, digest_of(ticket), "chat-1", now)
    assert after is not None
    return after


def test_a_ticket_opens_its_chat_once() -> None:
    state: TicketState = _with_ticket("good", 100.0)
    first = redeemed(state, "good", 101.0)
    assert (first.thread_id, first.refused) == ("chat-1", None)
    assert first.state.talking_in == "chat-1"
    again = redeemed(ended(first.state), "good", 102.0)
    assert (again.thread_id, again.refused) == (None, "unknown")


def test_a_wrong_try_uses_the_ticket_up() -> None:
    state: TicketState = _with_ticket("good", 100.0)
    wrong = redeemed(state, "bad", 101.0)
    assert wrong.refused == "unknown"
    assert redeemed(wrong.state, "good", 102.0).refused == "unknown"


def test_a_late_or_oversized_ticket_is_refused() -> None:
    state: TicketState = _with_ticket("good", 100.0)
    assert redeemed(state, "good", 100.0 + TICKET_S + 1).refused == "expired"
    assert redeemed(state, "x" * (TICKET_MAX_CHARS + 1), 101.0).refused == "unknown"


def test_one_session_at_a_time() -> None:
    open_state: TicketState = redeemed(_with_ticket("good", 100.0), "good", 101.0).state
    assert issued(open_state, digest_of("second"), "chat-2", 102.0) is None
    assert issued(ended(open_state), digest_of("second"), "chat-2", 102.0) is not None


def test_a_new_ticket_replaces_an_unused_one() -> None:
    state: TicketState = _with_ticket("first", 100.0)
    replaced: TicketState | None = issued(state, digest_of("second"), "chat-2", 101.0)
    assert replaced is not None
    assert redeemed(replaced, "first", 102.0).refused == "unknown"


def test_the_guard_lets_the_talk_socket_through_from_this_macs_page_alone() -> None:
    assert check_socket(TALK_SOCKET_PATH, [HOST], [ORIGIN], PORT) is None
    assert check_socket(TALK_SOCKET_PATH, [f"localhost:{PORT}"], [f"http://localhost:{PORT}"], PORT) is None
    refused: list[tuple[str, list[str], list[str]]] = [
        ("/api/voice/other", [HOST], [ORIGIN]),
        (TALK_SOCKET_PATH, [HOST], []),
        (TALK_SOCKET_PATH, [HOST], ["null"]),
        (TALK_SOCKET_PATH, [HOST], ["https://evil.example"]),
        (TALK_SOCKET_PATH, [HOST], [ORIGIN, ORIGIN]),
        (TALK_SOCKET_PATH, ["mac.example.ts.net"], ["https://mac.example.ts.net"]),
        (TALK_SOCKET_PATH, [], [ORIGIN]),
        (TALK_SOCKET_PATH, [HOST, HOST], [ORIGIN]),
        (TALK_SOCKET_PATH, [HOST], [f"http://127.0.0.1:{PORT + 1}"]),
    ]
    for path, hosts, origins in refused:
        assert check_socket(path, hosts, origins, PORT) is not None, (path, hosts, origins)


def test_the_guard_lets_a_phones_app_open_the_talk_socket_with_no_origin() -> None:
    """Item 2739: the guard calls this only for a socket that carries a listed phone's key; the phone comes through the
    tailnet name of ``[server] reach`` (or the loopback address), and a page that carries a phone's key is refused."""
    reach: frozenset[str] = frozenset({"mac.example.ts.net"})
    assert check_phone_socket(TALK_SOCKET_PATH, ["mac.example.ts.net"], [], PORT, reach) is None
    assert check_phone_socket(TALK_SOCKET_PATH, ["mac.example.ts.net:443"], [], PORT, reach) is None
    assert check_phone_socket(TALK_SOCKET_PATH, [HOST], [], PORT, reach) is None
    refused: list[tuple[str, list[str], list[str]]] = [
        ("/api/voice/other", ["mac.example.ts.net"], []),
        (TALK_SOCKET_PATH, ["other.example.ts.net"], []),
        (TALK_SOCKET_PATH, [], []),
        (TALK_SOCKET_PATH, ["mac.example.ts.net", "mac.example.ts.net"], []),
        (TALK_SOCKET_PATH, ["mac.example.ts.net"], ["https://mac.example.ts.net"]),
        (TALK_SOCKET_PATH, ["mac.example.ts.net"], ["null"]),
    ]
    for path, hosts, origins in refused:
        assert check_phone_socket(path, hosts, origins, PORT, reach) is not None, (path, hosts, origins)


async def test_a_held_phone_opens_no_talk_socket_and_a_hold_ends_an_open_one(tmp_path: Path) -> None:
    """While a run holds the phone (item 2338) a session would start runs from its key, as a write would: the guard
    refuses the upgrade, and a session open when the hold begins ends at the phone's next frame (item 2739)."""
    phones: PairedPhones = PairedPhones.load(tmp_path / "phones.json")
    _, key = await phones.pair("Dot Next", 1000.0)
    holding: dict[str, bool] = {"on": True}
    reached: list[Message] = []
    sent: list[Message] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        reached.append(await receive())
        reached.append(await receive())

    async def receive() -> Message:
        # The run takes the phone once the session has had its first frame.
        holding["on"] = bool(reached)
        return {"type": "websocket.receive", "bytes": b"\x00\x00"}

    async def send(message: Message) -> None:
        sent.append(message)

    def held(phone_id: str) -> bool:
        return holding["on"]

    guard: LocalGuard = LocalGuard(app, token="talk-token", port=PORT, reach=frozenset(), phones=phones, held=held)
    scope: Scope = {
        "type": "websocket",
        "path": TALK_SOCKET_PATH,
        "headers": [(b"host", HOST.encode()), (b"authorization", f"Bearer {key}".encode())],
    }
    await guard(scope, receive, send)
    assert (sent, reached) == ([{"type": "websocket.close", "code": 1008}], [])
    holding["on"] = False
    await guard(scope, receive, send)
    assert [message["type"] for message in reached] == ["websocket.receive", "websocket.disconnect"]
