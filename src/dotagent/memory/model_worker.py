"""The process that turns texts into vectors with the memory's own model (item 4420).

``python -m dotagent.memory.model_worker <model> <vocabulary>`` loads the model (bge-m3 as eight-bit ONNX) and its
vocabulary, then answers each line of its standard input with one of its standard output, both JSON: ``{"id": 1,
"texts": [...]}`` with ``{"id": 1, "width": 1024, "vectors": "<base64 of 32-bit floats, row after row>"}``, or with
``{"id": 1, "error": "..."}``. It ends when its input does. It is a process of its own (:mod:`dotagent.memory.own_model`
starts and ends it) because the model holds half a gigabyte of memory and more, which only a process that ends gives
back. From a packed copy of the model :mod:`dotagent.memory.packed_model` answers in its place (item 4441).
"""

import base64
import json
import sys
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime
import sentencepiece
from numpy.typing import NDArray

# The model reads up to 8,192 tokens; a note has 600 characters, and what is longer is told by its start.
MOST_TOKENS: int = 512
_THREADS: int = 4
_START, _PAD, _END, _UNKNOWN = 0, 1, 2, 3


class Vocabulary(Protocol):
    def encode(self, text: str) -> list[int]: ...


class Model(Protocol):
    def run(self, wanted: Sequence[str], given: Mapping[str, NDArray[np.int64]]) -> list[NDArray[np.float32]]: ...


def open_model(path: Path, options: onnxruntime.SessionOptions) -> Model:
    options.intra_op_num_threads = _THREADS
    model: Model = onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    return model


def open_vocabulary(path: Path) -> Vocabulary:
    vocabulary: Vocabulary = sentencepiece.SentencePieceProcessor(model_file=str(path))
    return vocabulary


def token_ids(vocabulary: Vocabulary, text: str) -> list[int]:
    """The ids the model knows ``text`` by, between its start and its end: those of the vocabulary, each one higher, as
    the model keeps the first places for its own marks."""
    pieces: list[int] = [piece + 1 if piece else _UNKNOWN for piece in vocabulary.encode(text)]
    return [_START, *pieces[: MOST_TOKENS - 2], _END]


def vectors_of(model: Model, vocabulary: Vocabulary, texts: Sequence[str]) -> NDArray[np.float32]:
    """One row per text: what the model says at the text's start, which is the vector bge-m3 is trained to give."""
    rows: list[list[int]] = [token_ids(vocabulary, text) for text in texts]
    width: int = max(map(len, rows))
    ids = np.array([row + [_PAD] * (width - len(row)) for row in rows], dtype=np.int64)
    seen = np.array([[1] * len(row) + [0] * (width - len(row)) for row in rows], dtype=np.int64)
    states: NDArray[np.float32] = model.run(["last_hidden_state"], {"input_ids": ids, "attention_mask": seen})[0]
    return states[:, 0]


def answer(model: Model, vocabulary: Vocabulary, line: str) -> dict[str, object]:
    asked = json.loads(line)
    try:
        vectors = vectors_of(model, vocabulary, asked["texts"]).astype("<f4")
    except Exception as error:  # noqa: BLE001 - whatever stops one answer is told, and the next one is tried
        return {"id": asked["id"], "error": f"{type(error).__name__}: {error}"[:300]}
    return {"id": asked["id"], "width": vectors.shape[1], "vectors": base64.b64encode(vectors.tobytes()).decode()}


def serve(model: Model, vocabulary: Vocabulary) -> None:
    """Answer the lines of the standard input until it ends."""
    for line in sys.stdin:
        sys.stdout.write(json.dumps(answer(model, vocabulary, line)) + "\n")
        sys.stdout.flush()


def main(model_path: Path, vocabulary_path: Path) -> None:
    with ThreadPoolExecutor(2) as pool:
        loading = pool.submit(open_model, model_path, onnxruntime.SessionOptions())
        reading = pool.submit(open_vocabulary, vocabulary_path)
        model, vocabulary = loading.result(), reading.result()
    serve(model, vocabulary)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
