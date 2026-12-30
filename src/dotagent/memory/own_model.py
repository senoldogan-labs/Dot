"""The memory's own model (item 4420): finding notes by meaning with nothing else installed.

The model is bge-m3, the one Ollama served before, as eight-bit ONNX: its vectors are those of Ollama's to a hundredth
(a cosine of 0.98 and more for the same text), so the notes' vectors and the thresholds of ``[memory]`` stay good. Its
two files, 574 MB, are fetched once by the daemon (:func:`keep_own_model`) from one pinned revision, are used only when
their size and SHA-256 are the pinned ones, and lie in ``models/`` of Dot's home, which a run may not change
(``runtime._dot_paths``). Nothing of the owner's is sent for it. Until they are there notes are found by their words.

:class:`OwnEmbedder` asks a process of its own. The daemon makes a packed copy of the model once
(:func:`keep_packed_copy`, item 4441), and a process on it (:mod:`dotagent.memory.packed_model`) holds some sixty
megabytes, so it stays and no message waits for the model to load. Without a copy the process reads the pinned file
(:mod:`dotagent.memory.model_worker`), holds half a gigabyte and more, and is ended once nobody asked for
:data:`IDLE_S`.
"""

import array
import asyncio
import base64
import binascii
import contextlib
import ctypes
import functools
import hashlib
import json
import os
import platform
import re
import shutil
import sys
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import IO

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from dotagent.core.errors import (
    DotError,
    EmbedderNotReadyError,
    ProviderError,
    ProviderProtocolError,
    ProviderTransportError,
)
from dotagent.core.logs import get_logger
from dotagent.core.paths import models_dir
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.memory.ranking import Vector, unit_vector
from dotagent.store.space import ensure_space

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
# macOS keeps the large blocks a process gives back for its next ones, 270 MB after four long texts, unless it is told
# that the process is to stay small.
_ENVIRONMENT: dict[str, str] = {"PATH": "/usr/bin:/bin", "ORT_DISABLE_TELEMETRY": "1", "MallocSpaceEfficient": "1"}
_COMPLAINT_LINES: int = 3
_COMPLAINT_CHARS: int = 300
_LINE_BYTES: int = 4 * 1024 * 1024
_FETCH_TIMEOUT: httpx.Timeout = httpx.Timeout(60.0, connect=15.0)
_PIECE_BYTES: int = 1024 * 1024
RETRY_AFTER_S: float = 3600.0
# A packed copy takes 304 MB of the disk, and while it is made what the runtime writes first as well.
_PACKED: str = "bge-m3-packed-"
_PACKING_BYTES: int = 1_200_000_000
_PACKING_S: float = 300.0
# After as many failures in a row a copy is left to the daemon's next start.
_COPY_FAILURES: int = 2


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


@functools.cache
def _processor() -> str:
    """The processor the weights are laid out for, "Apple M4"; only its kind where macOS does not say."""
    size: ctypes.c_size_t = ctypes.c_size_t(64)
    name: ctypes.Array[ctypes.c_char] = ctypes.create_string_buffer(size.value)
    asked: tuple[object, ...] = (b"machdep.cpu.brand_string", name, ctypes.byref(size), None, ctypes.c_size_t(0))
    if sys.platform == "darwin" and ctypes.CDLL(None).sysctlbyname(*asked) == 0:
        return name.value.decode("ascii", errors="replace")
    return platform.machine()


def packed_copy(folder: Path) -> Path:
    """Where the packed copy of the model in ``folder`` lies (item 4441). Its name says what it was made of and for, the
    pinned file, the runtime's version and the processor, so that no other is taken for it."""
    made_for: str = f"{WEIGHTS.sha256[:12]}-{version('onnxruntime')}-{_processor()}"
    return folder / f"{_PACKED}{re.sub('[^a-z0-9.]+', '-', made_for.lower())}"


def _drop_other_copies(folder: Path, copy: Path) -> None:
    """Remove what was packed for another runtime, processor or model, and what a making that was cut off left."""
    for other in folder.glob(f"{_PACKED}*"):
        if other != copy:
            shutil.rmtree(other)


async def _pack(folder: Path, copy: Path) -> None:
    """Make ``copy`` in a folder of its own, which gets its name once a process has written, proven and ended."""
    part: Path = Path(await asyncio.to_thread(tempfile.mkdtemp, dir=folder, prefix=f"{copy.name}-part-"))
    try:
        process: asyncio.subprocess.Process = await asyncio.create_subprocess_exec(
            *_NO_NETWORK,
            *(sys.executable, "-I", "-m", "dotagent.memory.packed_model", "make"),
            *(str(folder / WEIGHTS.name), str(folder / VOCABULARY.name), str(part)),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            cwd="/",
            env=_ENVIRONMENT,
        )
        try:
            _, said = await asyncio.wait_for(process.communicate(), _PACKING_S)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode != 0:
            raise ProviderProtocolError(f"its process ended with {process.returncode}: {_last_lines(said)}", {})
        await asyncio.to_thread(part.rename, copy)
    finally:
        await asyncio.to_thread(shutil.rmtree, part, ignore_errors=True)


async def keep_packed_copy(folder: Path, floor: int) -> bool:
    """Make the packed copy of the model in ``folder`` unless it is there (item 4441), and drop any other. Whether it
    is there now: it is not made where that would leave the disk less than ``floor`` bytes, and a failure is logged. The
    pinned file then answers alone, and the daemon's next start tries again."""
    if not runs_here() or not await asyncio.to_thread(files_ready, folder):
        return False
    try:
        copy: Path = await asyncio.to_thread(packed_copy, folder)
        await asyncio.to_thread(_drop_other_copies, folder, copy)
        if await asyncio.to_thread(copy.is_dir):
            return True
        what: str = "the packed copy of the memory's model"
        await asyncio.to_thread(ensure_space, folder, _PACKING_BYTES, floor, what)
        await _pack(folder, copy)
    except (DotError, OSError, TimeoutError) as error:
        log.warning("memory_model_not_packed", error_type=type(error).__name__, error=str(error))
        return False
    log.info("memory_model_packed", copy=copy.name)
    return True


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


def _last_lines(said: bytes) -> str:
    """The last a process wrote to its standard error: what it failed on."""
    lines: list[str] = said.decode("utf-8", errors="replace").strip().splitlines()
    return " ".join(lines[-_COMPLAINT_LINES:])[-_COMPLAINT_CHARS:]


class OwnEmbedder:
    """The memory's own model behind a process: one on the packed copy stays, one on the pinned file lives only while it
    is asked."""

    def __init__(self, folder: Path) -> None:
        self._folder: Path = folder
        self._process: asyncio.subprocess.Process | None = None
        # The packed copy the process answers from, ``None`` for the pinned file, and how often in a row one failed.
        self._copy: Path | None = None
        self._copy_failures: int = 0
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
        context: JsonObject = {"model": OWN_MODEL, "texts": len(texts)}
        async with self._asking:
            self._stay()
            try:
                answer: _Answer = await self._answer(texts, context)
            finally:
                # Also when who asked gave up (a run's start waits for its notes only so long): the process goes on, and
                # its late answer is passed over by its number.
                self._rest_later()
        if answer.error:
            raise ProviderProtocolError(f"the memory's model could not read a text: {answer.error}", context)
        return _rows(answer, len(texts), context)

    async def _answer(self, texts: list[str], context: JsonObject) -> _Answer:
        """The answer of the packed copy or the pinned file. What is wrong with a copy fails no lookup: the texts are
        asked again, of the pinned file once the copy failed twice in a row or was found broken and taken away."""
        while True:
            try:
                answer: _Answer = await self._answer_or_end(texts, context)
            except ProviderTransportError as error:
                if self._copy is None or self._copy_failures >= _COPY_FAILURES:
                    raise
                self._copy_failures += 1
                log.warning("memory_model_copy_failed", failures=self._copy_failures, error=error.message)
            else:
                if self._copy is not None:
                    self._copy_failures = 0
                return answer

    async def _answer_or_end(self, texts: list[str], context: JsonObject) -> _Answer:
        """The process's answer. One that gives none is ended, with an error that says why."""
        self._asked += 1
        try:
            async with asyncio.timeout(ANSWER_S):
                return await self._answered(self._asked, texts)
        except (TimeoutError, OSError, ValueError) as error:
            # In the message, which every caller logs and the owner is told, and not beside it.
            said: str = await self._end()
            cause: str = f"{type(error).__name__} {error} {said}".strip()
            raise ProviderTransportError(f"the memory's model did not answer: {cause}", context) from error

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
            return _last_lines(written.read())

    def _copy_to_use(self) -> Path | None:
        copy: Path = packed_copy(self._folder)
        return copy if self._copy_failures < _COPY_FAILURES and copy.is_dir() else None

    async def _running(self) -> asyncio.subprocess.Process:
        if self._process is not None and self._copy is None and await asyncio.to_thread(self._copy_to_use) is not None:
            # The packed copy was made since: a process on it takes the place of this one.
            await self._end()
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
        self._copy = await asyncio.to_thread(self._copy_to_use)
        source: tuple[str, ...] = (
            ("dotagent.memory.model_worker", str(self._folder / WEIGHTS.name))
            if self._copy is None
            else ("dotagent.memory.packed_model", "answer", str(self._copy))
        )
        self._process = await asyncio.create_subprocess_exec(
            *_NO_NETWORK,
            *(sys.executable, "-I", "-m", *source, str(self._folder / VOCABULARY.name)),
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
        """End the idle process by ending its input; one that is being asked again is left alone, and so is one on the
        packed copy, which holds little."""
        self._resting = None
        if self._copy is not None or self._asking.locked():
            return
        if self._process is not None and self._process.stdin is not None:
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
