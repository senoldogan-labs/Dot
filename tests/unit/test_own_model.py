"""The memory's own model (item 4420): fetched once and only as pinned, asked through a process of its own that ends
when nobody asks, and a stand-in for that process in place of the 574 MB."""

import asyncio
import hashlib
import sys
import threading
from collections.abc import AsyncIterator, Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from numpy.typing import NDArray

from dotagent.config import AppConfig, load_default_config
from dotagent.core.errors import EmbedderNotReadyError, ProviderError, ProviderProtocolError, ProviderTransportError
from dotagent.core.paths import models_dir
from dotagent.memory import model_worker, own_model
from dotagent.memory.embedder import build_embedder, embeds_with
from dotagent.memory.own_model import (
    ModelFile,
    OwnEmbedder,
    fetch_own_model,
    files_ready,
    keep_own_model,
    keep_packed_copy,
    packed_copy,
)
from dotagent.server.daemon import _find_by_meaning

_BODIES: dict[str, bytes] = {"a/words.spm": b"words" * 40, "a/model.onnx": b"weights" * 400_000}

# The worker's part of the talk without a model: the vector of a text is its length and one. "die" ends the process,
# "wait" answers late, "bad" cannot be read.
_STAND_IN: str = """
import array, base64, json, sys, time
for line in sys.stdin:
    asked = json.loads(line)
    texts = asked["texts"]
    if "die" in texts:
        sys.exit("the model file is broken")
    if "wait" in texts:
        time.sleep(0.4)
    if "bad" in texts:
        print(json.dumps({"id": asked["id"], "error": "ValueError: no"}), flush=True)
        continue
    rows = array.array("f", [n for text in texts for n in (float(len(text)), 1.0)])
    print(json.dumps({"id": asked["id"], "width": 2, "vectors": base64.b64encode(rows.tobytes()).decode()}), flush=True)
"""

# The making's part: it writes the copy into the folder it is given.
_MAKING: str = """
import pathlib, sys, time
make, model, vocabulary, folder = sys.argv[1:]
pathlib.Path(folder, "graph.onnx").write_text("whole")
"""


def _held(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def _file(at: str, body: bytes) -> ModelFile:
    return ModelFile(at=at, name=Path(at).name, size=len(body), sha256=hashlib.sha256(body).hexdigest())


@pytest.fixture(autouse=True)
def small_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(own_model, "FILES", tuple(_file(at, body) for at, body in _BODIES.items()))


@pytest.fixture
def served() -> Iterator[tuple[str, dict[str, bytes], list[str]]]:
    """An address that serves the bodies of a dict, which a test may change, and the paths it was asked for."""
    bodies: dict[str, bytes] = dict(_BODIES)
    asked: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path[1:])
            body: bytes | None = bodies.get(self.path[1:])
            self.send_response(404 if body is None else 200)
            self.send_header("Content-Length", str(len(body or b"")))
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, format: str, *args: object) -> None:
            return None

    server: ThreadingHTTPServer = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", bodies, asked
    server.shutdown()
    server.server_close()


async def test_the_files_are_fetched_once(tmp_path: Path, served: tuple[str, dict[str, bytes], list[str]]) -> None:
    url, _, asked = served
    folder: Path = tmp_path / "models"
    assert not files_ready(folder)
    await fetch_own_model(folder, url)
    assert files_ready(folder)
    assert _held(folder) == {Path(at).name: body for at, body in _BODIES.items()}
    await fetch_own_model(folder, url)
    assert asked == list(_BODIES)


@pytest.mark.parametrize("sent", [b"weightz" * 400_000, b"weights" * 400_001, b"weights", None])
async def test_a_file_that_is_not_the_pinned_one_is_not_kept(
    tmp_path: Path, served: tuple[str, dict[str, bytes], list[str]], sent: bytes | None
) -> None:
    url, bodies, asked = served
    if sent is None:
        del bodies["a/model.onnx"]
    else:
        bodies["a/model.onnx"] = sent
    with pytest.raises(ProviderError):
        await fetch_own_model(tmp_path, url)
    assert not files_ready(tmp_path)
    assert list(_held(tmp_path)) == ["words.spm"]
    # The next try takes up what is there.
    bodies.update(_BODIES)
    await fetch_own_model(tmp_path, url)
    assert files_ready(tmp_path) and asked.count("a/words.spm") == 1


async def test_the_daemon_fetches_unless_no_address_is_named_or_it_is_there(
    tmp_path: Path, served: tuple[str, dict[str, bytes], list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, _, asked = served
    stopping: asyncio.Event = asyncio.Event()
    monkeypatch.setenv("DOT_MEMORY_MODEL_URL", "")
    told: list[ProviderError] = []

    async def tell(error: ProviderError) -> None:
        told.append(error)

    assert not await keep_own_model(tmp_path, stopping, tell) and not asked
    monkeypatch.setenv("DOT_MEMORY_MODEL_URL", f"{url}/")
    assert await keep_own_model(tmp_path, stopping, tell) and files_ready(tmp_path)
    assert not await keep_own_model(tmp_path, stopping, tell) and asked == list(_BODIES) and not told


async def test_a_failed_fetch_is_told_once_and_tried_again_until_the_daemon_stops(
    tmp_path: Path, served: tuple[str, dict[str, bytes], list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    url, bodies, asked = served
    monkeypatch.setenv("DOT_MEMORY_MODEL_URL", url)
    monkeypatch.setattr(own_model, "RETRY_AFTER_S", 0.02)
    bodies.clear()
    stopping: asyncio.Event = asyncio.Event()
    told: list[ProviderError] = []

    async def tell(error: ProviderError) -> None:
        told.append(error)

    keeping: asyncio.Task[bool] = asyncio.create_task(keep_own_model(tmp_path, stopping, tell))
    async with asyncio.timeout(10):
        while len(asked) < 3:  # noqa: ASYNC110 - the server's thread counts them
            await asyncio.sleep(0.01)
        stopping.set()
        assert not await keeping
    assert len(told) == 1 and "404" in str(told[0].context["error"])


@pytest.fixture
def scripts() -> dict[str, str]:
    """The stand-ins for the model's processes, each by its module and what it is told to do. A test may change them."""
    return {"model_worker": _STAND_IN, "packed_model answer": _STAND_IN, "packed_model make": _MAKING}


@pytest.fixture
def started() -> list[str]:
    """Which of ``scripts`` were started."""
    return []


@pytest.fixture
async def embedder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started: list[str], scripts: dict[str, str]
) -> AsyncIterator[OwnEmbedder]:
    """The embedder with its files in Dot's home and stand-ins for its processes."""
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    models_dir().mkdir()
    for file, body in zip(own_model.FILES, _BODIES.values(), strict=True):
        (models_dir() / file.name).write_bytes(body)
    real = asyncio.create_subprocess_exec

    async def stand_in(*words: str, **options: object) -> asyncio.subprocess.Process:
        assert words[0] == "/usr/bin/sandbox-exec" and "(deny network*)" in words[2]
        assert words[3:6] == (sys.executable, "-I", "-m")
        assert options["env"] == {
            "PATH": "/usr/bin:/bin",
            "ORT_DISABLE_TELEMETRY": "1",
            "MallocSpaceEfficient": "1",
        }
        module: str = words[6].removeprefix("dotagent.memory.")
        started.append(module if module == "model_worker" else f"{module} {words[7]}")
        return await real(sys.executable, "-I", "-c", scripts[started[-1]], *words[7:], **options)  # type: ignore[arg-type]

    monkeypatch.setattr(own_model.asyncio, "create_subprocess_exec", stand_in)
    made: OwnEmbedder = OwnEmbedder(models_dir())
    yield made
    await made.aclose()


async def _daemon_starts(embedder: OwnEmbedder) -> None:
    """What the daemon does for the model as it starts, on a disk that has room."""
    config: AppConfig = load_default_config()
    store = config.store.model_copy(update={"min_free_gb": 0.0})
    runtime = SimpleNamespace(
        memory=SimpleNamespace(embedder=embedder),
        config=config.model_copy(update={"store": store}),
        bus=None,
        help_vectors=None,
    )
    await _find_by_meaning(runtime, asyncio.Event())  # type: ignore[arg-type]


async def _idle_end_passed(embedder: OwnEmbedder) -> None:
    async with asyncio.timeout(10):
        while embedder._resting is not None:  # noqa: ASYNC110 - the timer that ends an idle process has no event
            await asyncio.sleep(0.01)


def _lengths(vectors: Sequence[Sequence[float]]) -> list[int]:
    return [round(first / second) for first, second in vectors]


async def test_every_text_has_its_vector_in_order_over_several_batches(embedder: OwnEmbedder) -> None:
    texts: list[str] = ["x" * n for n in range(1, 12)]
    assert _lengths(await embedder.embed(texts)) == list(range(1, 12))
    assert await embedder.embed([]) == []


async def test_a_search_does_not_wait_for_all_that_is_being_embedded(embedder: OwnEmbedder) -> None:
    many: asyncio.Task[list[tuple[float, ...]]] = asyncio.create_task(embedder.embed(["wait"] * 40))
    await asyncio.sleep(0.1)
    async with asyncio.timeout(3):
        await embedder.embed(["one"])
    assert not many.done()
    many.cancel()


async def test_one_who_gives_up_leaves_the_next_its_own_answer(embedder: OwnEmbedder) -> None:
    await embedder.embed(["warm"])
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(embedder.embed(["wait"]), 0.05)
    assert _lengths(await embedder.embed(["seventy"])) == [7]


async def test_a_process_that_ends_is_an_error_and_the_next_text_starts_another(embedder: OwnEmbedder) -> None:
    with pytest.raises(ProviderTransportError) as failed:
        await embedder.embed(["die"])
    assert "the model file is broken" in failed.value.message
    assert _lengths(await embedder.embed(["four"])) == [4]


async def test_a_text_the_model_cannot_read_is_an_error_of_that_text_alone(embedder: OwnEmbedder) -> None:
    with pytest.raises(ProviderProtocolError):
        await embedder.embed(["bad"])
    assert _lengths(await embedder.embed(["four"])) == [4]


async def test_the_process_ends_when_nobody_asks(embedder: OwnEmbedder, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(own_model, "IDLE_S", 0.05)
    await embedder.embed(["four"])
    process = embedder._process
    assert process is not None
    async with asyncio.timeout(10):
        assert await process.wait() == 0
    assert _lengths(await embedder.embed(["four"])) == [4]


async def test_no_message_waits_for_the_model_to_load(
    embedder: OwnEmbedder, started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4441: it is ready before the first message, and still there for the one after a pause."""
    monkeypatch.setattr(own_model, "IDLE_S", 0.05)
    await _daemon_starts(embedder)
    before: list[str] = list(started)
    assert _lengths(await embedder.embed(["four"])) == [4]
    await _idle_end_passed(embedder)
    assert _lengths(await embedder.embed(["seventy"])) == [7]
    assert started == before


@pytest.mark.parametrize("fails", ["raise SystemExit('broken')", "input(); raise SystemExit('broken')"])
async def test_a_packed_copy_that_fails_costs_no_lookup(
    embedder: OwnEmbedder, started: list[str], scripts: dict[str, str], monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    """Item 4441: at its start or in a question; the pinned file answers that question and the next ones, and rests."""
    scripts["packed_model answer"] = fails
    await _daemon_starts(embedder)
    monkeypatch.setattr(own_model, "IDLE_S", 0.05)
    assert _lengths(await embedder.embed(["four"])) == [4]
    process = embedder._process
    assert process is not None
    async with asyncio.timeout(10):
        assert await process.wait() == 0
    assert _lengths(await embedder.embed(["seventy"])) == [7]
    assert started == ["packed_model make", *["packed_model answer"] * 2, *["model_worker"] * 2]


async def test_a_copy_that_fails_now_and_then_is_kept(
    embedder: OwnEmbedder, started: list[str], scripts: dict[str, str]
) -> None:
    """Item 4441: a process that something else ended is no reason to go back to loading the model after each pause,
    nor is another one days later. Here each answers its first question and ends in its second."""
    scripts["packed_model answer"] = (
        f"import sys\nlines = iter(sys.stdin)\nsys.stdin = [next(lines)]\n{_STAND_IN}\nnext(lines)\nsys.exit('ended')"
    )
    await _daemon_starts(embedder)
    assert _lengths(await embedder.embed(["four"])) == [4]
    assert _lengths(await embedder.embed(["seventy"])) == [7]
    assert started == ["packed_model make", *["packed_model answer"] * 3]


async def test_a_making_that_fails_or_is_stopped_leaves_nothing(
    embedder: OwnEmbedder, started: list[str], scripts: dict[str, str]
) -> None:
    """Item 4441: a copy has its name only once it is whole, so half a one is never answered from."""
    files: dict[str, bytes] = _held(models_dir())
    scripts["packed_model make"] = f"{_MAKING}\nraise SystemExit('no space left on device')"
    await _daemon_starts(embedder)
    assert _held(models_dir()) == files
    scripts["packed_model make"] = f"{_MAKING}\ntime.sleep(600)"
    starting: asyncio.Task[None] = asyncio.create_task(_daemon_starts(embedder))
    async with asyncio.timeout(10):
        while not any(models_dir().glob("*/graph.onnx")):  # noqa: ASYNC110 - another process writes it
            await asyncio.sleep(0.01)
        starting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await starting
    assert _held(models_dir()) == files
    # Nor where the disk would be left too full.
    assert not await keep_packed_copy(models_dir(), 1 << 62) and _held(models_dir()) == files
    assert _lengths(await embedder.embed(["four"])) == [4]
    assert started == ["packed_model make", "packed_model make", "model_worker"]


async def test_a_copy_for_another_runtime_is_made_anew(
    embedder: OwnEmbedder, started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4441: it is laid out for one version of the runtime; the old one goes, and what a killed daemon left."""
    await _daemon_starts(embedder)
    old: Path = packed_copy(models_dir())
    left: Path = models_dir() / f"{old.name}-part-killed"
    await asyncio.to_thread(left.mkdir)
    await embedder.aclose()
    monkeypatch.setattr(own_model, "version", lambda name: "99.0")
    await _daemon_starts(embedder)
    new: Path = packed_copy(models_dir())
    assert [path for path in models_dir().iterdir() if path.is_dir()] == [new] and new != old
    assert started == ["packed_model make", "packed_model answer"] * 2


async def test_without_its_files_the_words_are_all_there_is(tmp_path: Path) -> None:
    with pytest.raises(EmbedderNotReadyError):
        await OwnEmbedder(tmp_path).embed(["four"])


async def test_dot_embeds_the_notes_itself_unless_it_cannot(monkeypatch: pytest.MonkeyPatch) -> None:
    config: AppConfig = load_default_config()
    assert embeds_with(config.memory) == "builtin"
    assert isinstance(await build_embedder(config), OwnEmbedder)
    # A config of before that named another model of Ollama's, and a Mac the model cannot run on.
    assert embeds_with(config.memory.model_copy(update={"embed_model": "nomic-embed-text"})) == "ollama"
    monkeypatch.setattr(own_model.sys, "platform", "darwin")
    monkeypatch.setattr(own_model.platform, "machine", lambda: "x86_64")
    assert embeds_with(config.memory) == "ollama"
    assert embeds_with(config.memory.model_copy(update={"embed_provider": "openai"})) == "openai"


class _Vocabulary:
    def encode(self, text: str) -> list[int]:
        return [0 if word == "?" else len(word) for word in text.split()]


class _Model:
    """Says each token's id and how many of its row are seen, so that a row's first state is known."""

    def run(self, wanted: Sequence[str], given: dict[str, NDArray[np.int64]]) -> list[NDArray[np.float32]]:
        self.given = given
        ids, seen = given["input_ids"], given["attention_mask"]
        return [np.stack([ids, np.repeat(seen.sum(1, keepdims=True), ids.shape[1], 1)], axis=2).astype(np.float32)]


def test_a_text_is_told_in_the_ids_of_the_model_and_its_vector_is_read_at_its_start() -> None:
    assert model_worker.token_ids(_Vocabulary(), "ab ? c") == [0, 3, 3, 2, 2]
    assert len(model_worker.token_ids(_Vocabulary(), "word " * 2_000)) == model_worker.MOST_TOKENS
    model: _Model = _Model()
    vectors = model_worker.vectors_of(model, _Vocabulary(), ["ab ? c", "ab"])
    assert model.given["input_ids"].tolist() == [[0, 3, 3, 2, 2], [0, 3, 2, 1, 1]]
    assert vectors.tolist() == [[0.0, 5.0], [0.0, 3.0]]
