"""The memory's own model (item 4420): finding notes by meaning with nothing else installed.

The model is bge-m3, the one Ollama served before, as eight-bit ONNX: its vectors are those of Ollama's to a hundredth
(a cosine of 0.98 and more for the same text), so the notes' vectors and the thresholds of ``[memory]`` stay good. Its
two files, 574 MB, are fetched once by the daemon (:func:`keep_own_model`) from one pinned revision, are used only when
their size and SHA-256 are the pinned ones, and lie in ``models/`` of Dot's home, which a run may not change
(``runtime._dot_paths``). Nothing of the owner's is sent for it. Until they are there notes are found by their words.

:class:`OwnEmbedder` asks a process of its own (:mod:`dotagent.memory.model_worker`), started with the first text and
ended once nobody asked for :data:`IDLE_S`: the model holds more than a gigabyte while it is loaded.
"""

import array
import asyncio
import base64
import binascii
import contextlib
import hashlib
import json
import os
import platform
import sys
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import IO

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from dotagent.core.errors import (
    EmbedderNotReadyError,
    ProviderError,
    ProviderProtocolError,
    ProviderTransportError,
)
from dotagent.core.logs import get_logger
from dotagent.core.paths import models_dir
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.memory.ranking import Vector, unit_vector

log = get_logger(__name__)

OWN_MODEL: str = "bge-m3"
_REVISION: str = "4de13258303883538bd53b696b452bf8099f0858"
_SOURCE: str = f"https://huggingface.co/Xenova/bge-m3/resolve/{_REVISION}"


class ModelFile(FrozenModel):
    """A file of the model: its place under the source, its name in Dot's home, and what it must be."""

    at: str
    name: str
    size: int
    sha256: str


WEIGHTS: ModelFile = ModelFile(
    at="onnx/model_int8.onnx",
    name="bge-m3-int8.onnx",
    size=568_456_694,
    sha256="a206e10e995aa2a833924bcd725ba5dd6c3425cd34bac3cf2b5677cd2a1c51d6",
)
VOCABULARY: ModelFile = ModelFile(
    at="sentencepiece.bpe.model",
    name="bge-m3.spm",
    size=5_069_051,
    sha256="cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
)
FILES: tuple[ModelFile, ...] = (VOCABULARY, WEIGHTS)
DOWNLOAD_MB: int = 574

IDLE_S: float = 300.0
# The first answer waits for the model to load too: some two or three seconds, more on a busy Mac.
ANSWER_S: float = 60.0
# Texts in one question: a search that comes while many texts are embedded waits for one such batch.
BATCH: int = 4
# The process reads the owner's notes, so it reaches no network: the model's runtime reports its use to its maker unless
# it is told not to.
_NO_NETWORK: tuple[str, ...] = ("/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)")
_ENVIRONMENT: dict[str, str] = {"PATH": "/usr/bin:/bin", "ORT_DISABLE_TELEMETRY": "1"}
_COMPLAINT_LINES: int = 3
_COMPLAINT_CHARS: int = 300
_LINE_BYTES: int = 4 * 1024 * 1024
_FETCH_TIMEOUT: httpx.Timeout = httpx.Timeout(60.0, connect=15.0)
_PIECE_BYTES: int = 1024 * 1024
RETRY_AFTER_S: float = 3600.0


def runs_here() -> bool:
    """Whether this Mac can run the model: its runtime has no build for a Mac with an Intel processor."""
    return not (sys.platform == "darwin" and platform.machine() == "x86_64")


def source_url() -> str:
    """Where the files come from; ``DOT_MEMORY_MODEL_URL`` names another place, and none when it is empty."""
    override: str | None = os.environ.get("DOT_MEMORY_MODEL_URL")
    return _SOURCE if override is None else override.rstrip("/")


def files_ready(folder: Path) -> bool:
    """Whether every file of the model is in ``folder``. A file has its name only once its SHA-256 was the pinned one
    (:func:`_fetch_file`)."""
    return all(_is_there(folder / file.name, file.size) for file in FILES)


def _missing(folder: Path) -> list[ModelFile]:
    """The files that are still to come, after making ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    return [file for file in FILES if not _is_there(folder / file.name, file.size)]


def _is_there(path: Path, size: int) -> bool:
    try:
        return path.stat().st_size == size
    except OSError:
        return False


async def _fetch_file(client: httpx.AsyncClient, url: str, file: ModelFile, folder: Path) -> None:
    """Fetch ``file`` into ``folder`` under a name of its own, and give it its name when it is what it must be."""
    part: Path = folder / f"{file.name}.part"
    digest = hashlib.sha256()
    size: int = 0
    try:
        async with client.stream("GET", f"{url}/{file.at}") as response:
            response.raise_for_status()
            with part.open("wb") as out:
                async for piece in response.aiter_bytes(_PIECE_BYTES):
                    size += len(piece)
                    if size > file.size:
                        break
                    digest.update(piece)
                    await asyncio.to_thread(out.write, piece)
        if size != file.size or digest.hexdigest() != file.sha256:
            raise ProviderProtocolError(
                "a file of the memory's model is not the pinned one", {"file": file.name, "size": size}
            )
        await asyncio.to_thread(part.replace, folder / file.name)
    finally:
        await asyncio.to_thread(part.unlink, missing_ok=True)


async def fetch_own_model(folder: Path, url: str) -> None:
    """Bring the files that are not in ``folder`` yet there from ``url``; a failure is a :class:`ProviderError`."""
    try:
        missing: list[ModelFile] = await asyncio.to_thread(_missing, folder)
        async with httpx.AsyncClient(timeout=_FETCH_TIMEOUT, follow_redirects=True) as client:
            for file in missing:
                await _fetch_file(client, url, file, folder)
    except (httpx.HTTPError, OSError) as error:
        raise ProviderTransportError(
            "the memory's model could not be fetched", {"url": url, "error": f"{type(error).__name__}: {error}"[:300]}
        ) from error


async def keep_own_model(
    folder: Path, stopping: asyncio.Event, tell: Callable[[ProviderError], Awaitable[None]]
) -> bool:
    """Fetch the model unless it is there, again an hour after a failure, until ``stopping`` is set. The first failure
    is given to ``tell``. Whether it was fetched now."""
    told: bool = False
    if files_ready(folder) or not runs_here():
        return False
    url: str = source_url()
    while url and not stopping.is_set():
        try:
            log.info("memory_model_fetching", url=url, megabytes=DOWNLOAD_MB)
            await fetch_own_model(folder, url)
        except ProviderError as error:
            log.warning("memory_model_not_fetched", error=error.message, context=error.context)
            if not told:
                told = True
                await tell(error)
        else:
            log.info("memory_model_fetched")
            return True
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stopping.wait(), RETRY_AFTER_S)
    return False


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    width: int = 0
    vectors: str = ""
    error: str = ""


def _rows(answer: _Answer, expected: int, context: JsonObject) -> list[Vector]:
    numbers: array.array[float] = array.array("f")
    try:
        numbers.frombytes(base64.b64decode(answer.vectors, validate=True))
    except (ValueError, binascii.Error) as error:
        raise ProviderProtocolError("the memory's model answered with broken vectors", context) from error
    if answer.width <= 0 or len(numbers) != expected * answer.width:
        raise ProviderProtocolError(
            "the memory's model did not answer with one vector per text",
            {**context, "expected": expected, "numbers": len(numbers), "width": answer.width},
        )
    width: int = answer.width
    return [unit_vector(numbers[at : at + width], context) for at in range(0, len(numbers), width)]


class OwnEmbedder:
    """The memory's own model behind a process that lives only while it is asked."""

    def __init__(self, folder: Path) -> None:
        self._folder: Path = folder
        self._process: asyncio.subprocess.Process | None = None
        self._asking: asyncio.Lock = asyncio.Lock()
        self._asked: int = 0
        self._starting: asyncio.Task[None] | None = None
        self._resting: asyncio.TimerHandle | None = None
        # What the process says of its own trouble: a file, which never fills up and holds it back as a pipe would.
        self._complaints: IO[bytes] | None = None

    @property
    def model(self) -> str:
        return OWN_MODEL

    async def embed(self, texts: Sequence[str]) -> list[Vector]:
        """One unit vector per text, in the order of ``texts``."""
        if not texts:
            return []
        if not await asyncio.to_thread(files_ready, self._folder):
            raise EmbedderNotReadyError("the memory's model is not on this Mac yet", {"model": OWN_MODEL})
        vectors: list[Vector] = []
        for at in range(0, len(texts), BATCH):
            vectors.extend(await self._ask(list(texts[at : at + BATCH])))
        return vectors

    async def _ask(self, texts: list[str]) -> list[Vector]:
        async with self._asking:
            self._stay()
            self._asked += 1
            asked: int = self._asked
            context: JsonObject = {"model": OWN_MODEL, "texts": len(texts)}
            try:
                async with asyncio.timeout(ANSWER_S):
                    answer: _Answer = await self._answered(asked, texts)
            except (TimeoutError, OSError, ValueError) as error:
                # In the message, which every caller logs and the owner is told, and not beside it.
                said: str = await self._end()
                cause: str = f"{type(error).__name__} {error} {said}".strip()
                raise ProviderTransportError(f"the memory's model did not answer: {cause}", context) from error
            except asyncio.CancelledError:
                # Who asked gave up (a run's start waits for its notes only so long): the process goes on, and its
                # late answer is passed over by its number.
                self._rest_later()
                raise
            self._rest_later()
        if answer.error:
            raise ProviderProtocolError(f"the memory's model could not read a text: {answer.error}", context)
        return _rows(answer, len(texts), context)

    async def _answered(self, asked: int, texts: list[str]) -> _Answer:
        process: asyncio.subprocess.Process = await self._running()
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(json.dumps({"id": asked, "texts": texts}).encode() + b"\n")
        await process.stdin.drain()
        while line := await process.stdout.readline():
            try:
                answer: _Answer = _Answer.model_validate_json(line)
            except ValidationError as error:
                raise ValueError("a line that is no answer") from error
            if answer.id == asked:
                return answer
        raise ConnectionError(f"(its process ended with {await process.wait()})")

    def _last_words(self) -> str:
        """The last the process wrote to its standard error, what it failed on, and an end to the file of them."""
        if self._complaints is None:
            return ""
        with self._complaints as written:
            self._complaints = None
            written.seek(0)
            lines: list[str] = written.read().decode("utf-8", errors="replace").strip().splitlines()
        return " ".join(lines[-_COMPLAINT_LINES:])[-_COMPLAINT_CHARS:]

    async def _running(self) -> asyncio.subprocess.Process:
        if self._process is None or self._process.returncode is not None:
            # Shielded: a process started for one who gives up is kept for the next, not lost sight of.
            if self._starting is None or self._starting.done():
                self._starting = asyncio.create_task(self._start(), name="memory-model-start")
            await asyncio.shield(self._starting)
        assert self._process is not None
        return self._process

    async def _start(self) -> None:
        await asyncio.to_thread(self._last_words)
        self._complaints = await asyncio.to_thread(tempfile.TemporaryFile)
        self._process = await asyncio.create_subprocess_exec(
            *_NO_NETWORK,
            sys.executable,
            "-I",
            "-m",
            "dotagent.memory.model_worker",
            str(self._folder / WEIGHTS.name),
            str(self._folder / VOCABULARY.name),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=self._complaints,
            cwd="/",
            env=_ENVIRONMENT,
            limit=_LINE_BYTES,
        )

    def _stay(self) -> None:
        if self._resting is not None:
            self._resting.cancel()
            self._resting = None

    def _rest_later(self) -> None:
        self._stay()
        self._resting = asyncio.get_running_loop().call_later(IDLE_S, self._rest)

    def _rest(self) -> None:
        """End the idle process by ending its input; one that is being asked again is left alone."""
        self._resting = None
        if self._process is not None and self._process.stdin is not None and not self._asking.locked():
            self._process.stdin.close()
            self._process = None

    async def _end(self) -> str:
        """End the process at once; the last it said of its own trouble."""
        self._stay()
        if self._starting is not None and not self._starting.done():
            await asyncio.wait({self._starting})
        process, self._process = self._process, None
        if process is not None and process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
        return await asyncio.to_thread(self._last_words)

    async def aclose(self) -> None:
        await self._end()


def build_own_embedder() -> OwnEmbedder:
    return OwnEmbedder(models_dir())
