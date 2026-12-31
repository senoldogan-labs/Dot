"""The packed copy of the memory's own model (item 4441), so that a process which answers from it may stay.

The runtime reads the pinned file whole, joins the model's steps, lays the weights out for the processor and holds all
of that: half a gigabyte and more. The packed copy is that work as the runtime itself writes it down, 872 MB. The
runtime maps it from the disk, so the process holds some sixty megabytes of its own, and the rest are pages of a file,
which macOS drops when it needs the room and reads again when they are asked for.

A copy is a folder: ``graph.onnx`` and ``weights`` are the runtime's, and ``said.npy`` is what the pinned model says of
:data:`_PROOF`.

``python -m dotagent.memory.packed_model make <model> <vocabulary> <folder>`` writes a copy into an empty folder, and
``... answer <folder> <vocabulary>`` answers from one as :mod:`dotagent.memory.model_worker` does from the pinned file.
Both prove it first: the runtime compares the laid-out weights byte for byte with what it lays out as it loads them, and
the copy must say of the proof's text what the pinned model said.
"""

import fcntl
import os
import re
import shutil
import struct
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import onnxruntime
from numpy.typing import NDArray

from dotagent.memory.model_worker import Model, Vocabulary, open_model, open_vocabulary, serve, vectors_of

_GRAPH: str = "graph.onnx"
_WEIGHTS: str = "weights"
_SAID: str = "said.npy"
_PROOF: str = "The owner drinks coffee without milk and wants the weekly report on Friday."
# macOS's call to read a part of a file ahead (<sys/fcntl.h>), which Python does not name.
_F_RDADVISE: int = 44


class PackedModel:
    """The model of the copy in ``folder``."""

    def __init__(self, folder: Path) -> None:
        options = onnxruntime.SessionOptions()
        # The steps are joined already, and memory the runtime keeps for its next text would stay with the process.
        options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_DISABLE_ALL
        options.enable_cpu_mem_arena = False
        self._model: Model = open_model(folder / _GRAPH, options)
        self._weights = (folder / _WEIGHTS).open("rb")
        # Where the laid-out weights lie: the graph says each as "<its hash>|<offset>;<size>;<checksum>".
        places: list[tuple[bytes, bytes]] = re.findall(rb"\|(\d+);(\d+);", (folder / _GRAPH).read_bytes())
        self._laid_out: list[bytes] = [struct.pack("qi", int(at), int(size)) for at, size in places]

    def run(self, wanted: Sequence[str], given: Mapping[str, NDArray[np.int64]]) -> list[NDArray[np.float32]]:
        # macOS drops the pages of a file that rests for long. Asked for at once they are back in a third of the time
        # that meeting them one by one takes; where none is missing it costs a millisecond.
        if sys.platform == "darwin":
            for place in self._laid_out:
                fcntl.fcntl(self._weights, _F_RDADVISE, place)
        return self._model.run(wanted, given)


def proven(folder: Path, vocabulary: Vocabulary) -> PackedModel:
    """The model of the copy in ``folder``, which says of the proof's text what the pinned model did."""
    model: PackedModel = PackedModel(folder)
    if not np.allclose(vectors_of(model, vocabulary, [_PROOF])[0], np.load(folder / _SAID), atol=1e-4):
        raise ValueError("the packed copy does not answer as the model it was made of")
    return model


def make(model_path: Path, vocabulary_path: Path, folder: Path) -> None:
    """Write a copy of the model into the empty ``folder``; it is whole once this returns."""
    options = onnxruntime.SessionOptions()
    options.optimized_model_filepath = str(folder / _GRAPH)
    options.add_session_config_entry("session.optimized_model_external_initializers_file_name", _WEIGHTS)
    options.add_session_config_entry("session.save_external_prepacked_constant_initializers", "1")
    vocabulary: Vocabulary = open_vocabulary(vocabulary_path)
    np.save(folder / _SAID, vectors_of(open_model(model_path, options), vocabulary, [_PROOF])[0])
    proven(folder, vocabulary)
    for path in folder.iterdir():
        with path.open("rb") as file:
            os.fsync(file.fileno())


def answer_from(folder: Path, vocabulary_path: Path) -> None:
    """Answer from the copy in ``folder``. A broken one is taken away: the daemon makes another as it next starts."""
    vocabulary: Vocabulary = open_vocabulary(vocabulary_path)
    try:
        model: PackedModel = proven(folder, vocabulary)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    serve(model, vocabulary)


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(*map(Path, sys.argv[2:]))
    else:
        answer_from(*map(Path, sys.argv[2:]))
