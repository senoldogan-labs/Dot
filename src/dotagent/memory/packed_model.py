"""The packed copy of the memory's own model (item 4441), so that a process which answers from it may stay.

The runtime reads the pinned file whole, joins the model's steps, lays the weights out for the processor and holds all
of that: half a gigabyte and more. The packed copy is that work kept on the disk. The runtime maps it from there, so the
process holds some sixty megabytes of its own, and the rest are pages of a file, which macOS drops when it needs the
room and reads again when they are asked for.

A copy is a folder: ``graph.onnx`` holds the steps, the small weights and where the large ones lie; ``weights`` is a
clone of the pinned file with the laid-out weights after it; ``made.json`` says where those begin and what the pinned
model says of :data:`_PROOF`. A clone shares its file's blocks on the Mac's disk (APFS), so a copy takes the room of the
laid-out weights alone, 304 MB, where the runtime itself would write the others a second time (568 MB).

``python -m dotagent.memory.packed_model make <model> <vocabulary> <folder>`` writes a copy into an empty folder, and
``... answer <folder> <vocabulary>`` answers from one as :mod:`dotagent.memory.model_worker` does from the pinned file.
Both prove it first: the runtime compares the laid-out weights byte for byte with what it lays out as it loads them, and
the copy must say of the proof's text what the pinned model said.
"""

import fcntl
import json
import mmap
import os
import re
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import onnxruntime
from numpy.typing import NDArray

from dotagent.memory.model_worker import PROVIDERS, THREADS, Model, Vocabulary, open_vocabulary, serve, vectors_of

_GRAPH: str = "graph.onnx"
_WEIGHTS: str = "weights"
_MADE: str = "made.json"
_PROOF: str = "The owner drinks coffee without milk and wants the weekly report on Friday."
# The most a number of the vector may differ by; the vector is some 25 long.
_SAME: float = 1e-4
# Smaller weights stay in the graph's file.
_LARGE_BYTES: int = 1 << 20
# Each laid-out weight begins on a page of its own, as the runtime maps them one by one.
_PAGE: int = 16_384
_CLONE: tuple[str, ...] = ("/bin/cp", "-c") if sys.platform == "darwin" else ("/bin/cp", "--reflink=auto")
# macOS's call to read a part of a file ahead (<sys/fcntl.h>), which Python does not name.
_F_RDADVISE: int = 44
# The parts of an ONNX file that are read here, by their numbers in its protobuf messages.
_MODEL_GRAPH, _GRAPH_WEIGHT = 7, 5
_WEIGHT_NAME, _WEIGHT_BYTES, _WEIGHT_PLACE = 8, 9, 13
_KEY, _VALUE = 1, 2


def _number(data: bytes | mmap.mmap, at: int) -> tuple[int, int]:
    """The number at ``at`` as protobuf writes one, and where it ends."""
    value: int = 0
    shift: int = 0
    while True:
        value |= (data[at] & 0x7F) << shift
        shift += 7
        at += 1
        if data[at - 1] < 0x80:
            return value, at


def _written(value: int) -> bytes:
    """``value`` as :func:`_number` reads it."""
    out: bytearray = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _fields(data: bytes | mmap.mmap, at: int, end: int) -> Iterator[tuple[int, int, int, int]]:
    """The fields of the message at ``data[at:end]``: each one's number, where it begins, and its value's two ends."""
    while at < end:
        begins: int = at
        key, at = _number(data, at)
        match key & 7:
            case 0:
                ends = _number(data, at)[1]
            case 1:
                ends = at + 8
            case 2:
                size, at = _number(data, at)
                ends = at + size
            case 5:
                ends = at + 4
            case other:
                raise ValueError(f"a field of an unknown kind ({other}) in an ONNX file")
        yield key >> 3, begins, at, ends
        at = ends


def _with(data: bytes, at: int, end: int, number: int, change: Callable[[int, int], bytes]) -> bytes:
    """The message at ``data[at:end]`` with the value of each field ``number`` as ``change`` of its two ends says."""
    out: bytearray = bytearray()
    for field, begins, value, ends in _fields(data, at, end):
        if field == number:
            changed: bytes = change(value, ends)
            out += _written(field << 3 | 2) + _written(len(changed)) + changed
        else:
            out += data[begins:ends]
    return bytes(out)


def _entry(data: bytes, at: int, end: int) -> tuple[str, str]:
    parts: dict[int, str] = {field: data[value:ends].decode() for field, _, value, ends in _fields(data, at, end)}
    return parts[_KEY], parts[_VALUE]


def _weights_in(model: mmap.mmap) -> dict[str, tuple[int, int]]:
    """Where the bytes of each weight lie in an ONNX file that holds them itself, by the weight's name."""
    found: dict[str, tuple[int, int]] = {}
    for number, _, at, end in _fields(model, 0, len(model)):
        if number != _MODEL_GRAPH:
            continue
        for part, _, begins, ends in _fields(model, at, end):
            if part == _GRAPH_WEIGHT:
                weight = {field: (value, stop) for field, _, value, stop in _fields(model, begins, ends)}
                if _WEIGHT_BYTES in weight:
                    first, last = weight[_WEIGHT_NAME]
                    found[model[first:last].decode()] = weight[_WEIGHT_BYTES]
    return found


def _share(model_path: Path, written: Path, folder: Path) -> None:
    """Put the copy the runtime wrote into ``written`` together in ``folder``, with the bytes the pinned file has
    already taken from a clone of it. A weight whose bytes are not found there is added as the laid-out ones are."""
    graph: bytes = (written / _GRAPH).read_bytes()
    subprocess.run([*_CLONE, str(model_path), str(folder / _WEIGHTS)], check=True)
    with (
        model_path.open("rb") as model_file,
        (written / _WEIGHTS).open("rb") as whole_file,
        mmap.mmap(model_file.fileno(), 0, access=mmap.ACCESS_READ) as model,
        mmap.mmap(whole_file.fileno(), 0, access=mmap.ACCESS_READ) as whole,
        (folder / _WEIGHTS).open("ab") as out,
    ):
        there: dict[str, tuple[int, int]] = _weights_in(model)

        def added(at: int, size: int) -> int:
            place: int = -(-out.tell() // _PAGE) * _PAGE
            out.truncate(place)
            out.seek(place)
            out.write(whole[at : at + size])
            return place

        def moved(name: str, at: int, size: int) -> int:
            first, last = there.get(name, (0, 0))
            with memoryview(model) as old, memoryview(whole) as new:
                same: bool = old[first:last] == new[at : at + size]
            return first if same else added(at, size)

        def weight(at: int, end: int) -> bytes:
            fields = [(field, value, ends) for field, _, value, ends in _fields(graph, at, end)]
            name: str = next(graph[value:ends].decode() for field, value, ends in fields if field == _WEIGHT_NAME)
            places: dict[str, str] = dict(
                _entry(graph, value, ends) for field, value, ends in fields if field == _WEIGHT_PLACE
            )

            def place(at: int, end: int) -> bytes:
                key, said = _entry(graph, at, end)
                if key == "offset":
                    said = str(moved(name, int(said), int(places["length"])))
                elif key.startswith("prepacked"):
                    # A laid-out weight is said as "<its hash>|<offset>;<length>;<checksum>", and one may have several.
                    said = re.sub(
                        r"\|(\d+);(\d+);", lambda blob: f"|{added(int(blob[1]), int(blob[2]))};{blob[2]};", said
                    )
                return b"".join(
                    _written(number << 3 | 2) + _written(len(text.encode())) + text.encode()
                    for number, text in ((_KEY, key), (_VALUE, said))
                )

            return _with(graph, at, end, _WEIGHT_PLACE, place)

        (folder / _GRAPH).write_bytes(
            _with(graph, 0, len(graph), _MODEL_GRAPH, lambda at, end: _with(graph, at, end, _GRAPH_WEIGHT, weight))
        )


def _options() -> onnxruntime.SessionOptions:
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = THREADS
    return options


class PackedModel:
    """The model of the copy in ``folder``."""

    def __init__(self, folder: Path) -> None:
        options = _options()
        # The steps are joined already, and memory the runtime keeps for its next text would stay with the process.
        options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_DISABLE_ALL
        options.enable_cpu_mem_arena = False
        self._model: Model = onnxruntime.InferenceSession(str(folder / _GRAPH), options, providers=PROVIDERS)
        made = json.loads((folder / _MADE).read_text(encoding="utf-8"))
        self._proof: NDArray[np.float32] = np.array(made["proof"], dtype=np.float32)
        self._weights = (folder / _WEIGHTS).open("rb")
        size: int = os.fstat(self._weights.fileno()).st_size
        self._laid_out: bytes = struct.pack("qi", made["laid_out_at"], size - made["laid_out_at"])

    def run(self, wanted: Sequence[str], given: Mapping[str, NDArray[np.int64]]) -> list[NDArray[np.float32]]:
        # macOS drops the pages of a file that rests for long. Asked for in one go they are back in 0.10 s, met one by
        # one by the steps in 0.29 s; where none is missing it takes a millisecond.
        if sys.platform == "darwin":
            fcntl.fcntl(self._weights, _F_RDADVISE, self._laid_out)
        return self._model.run(wanted, given)

    def prove(self, vocabulary: Vocabulary) -> None:
        """Raise unless the copy says of the proof's text what the pinned model did."""
        said: NDArray[np.float32] = vectors_of(self, vocabulary, [_PROOF])[0]
        if said.shape != self._proof.shape or not np.allclose(said, self._proof, rtol=0.0, atol=_SAME):
            raise ValueError("the packed copy does not answer as the model it was made of")


def make(model_path: Path, vocabulary_path: Path, folder: Path) -> None:
    """Write a copy of the model into the empty ``folder``; it is whole once this returns."""
    written: Path = folder / "written"
    written.mkdir()
    options = _options()
    options.optimized_model_filepath = str(written / _GRAPH)
    for key, value in (
        ("session.optimized_model_external_initializers_file_name", _WEIGHTS),
        ("session.optimized_model_external_initializers_min_size_in_bytes", str(_LARGE_BYTES)),
        ("session.save_external_prepacked_constant_initializers", "1"),
    ):
        options.add_session_config_entry(key, value)
    vocabulary: Vocabulary = open_vocabulary(vocabulary_path)
    model: Model = onnxruntime.InferenceSession(str(model_path), options, providers=PROVIDERS)
    proof: list[float] = vectors_of(model, vocabulary, [_PROOF])[0].tolist()
    _share(model_path, written, folder)
    shutil.rmtree(written)
    made: dict[str, object] = {"laid_out_at": model_path.stat().st_size, "proof": proof}
    (folder / _MADE).write_text(json.dumps(made), encoding="utf-8")
    PackedModel(folder).prove(vocabulary)
    for path in folder.iterdir():
        with path.open("rb") as file:
            os.fsync(file.fileno())


def answer_from(folder: Path, vocabulary_path: Path) -> None:
    """Answer from the copy in ``folder``. One that is broken is taken away, and the daemon makes another as it next
    starts."""
    with ThreadPoolExecutor(2) as pool:
        loading, reading = pool.submit(PackedModel, folder), pool.submit(open_vocabulary, vocabulary_path)
        vocabulary: Vocabulary = reading.result()
        try:
            model: PackedModel = loading.result()
            model.prove(vocabulary)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
    serve(model, vocabulary)


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["make", model, vocabulary, folder]:
            # Some five seconds of work, beside whatever the Mac does now.
            os.nice(10)
            make(Path(model), Path(vocabulary), Path(folder))
        case ["answer", folder, vocabulary]:
            answer_from(Path(folder), Path(vocabulary))
        case other:
            sys.exit(f"what to do with {other}?")
