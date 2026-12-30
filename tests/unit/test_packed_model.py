"""The packed copy of the memory's model (item 4441), with the runtime itself on a model of three megabytes."""

import io
import os
import shutil
from pathlib import Path

import numpy as np
import onnxruntime
import pytest
import sentencepiece

from dotagent.memory import own_model, packed_model
from dotagent.memory.model_worker import PROVIDERS, open_vocabulary, vectors_of
from dotagent.memory.own_model import ModelFile, OwnEmbedder, keep_packed_copy, packed_copy

_WIDTH: int = 512
_TEXTS: list[str] = ["the owner drinks coffee", "kahve"]


def _message(*fields: tuple[int, int | str | bytes]) -> bytes:
    """A protobuf message of ``fields``, each its number and value."""
    out: bytes = b""
    for number, value in fields:
        if isinstance(value, int):
            out += packed_model._written(number << 3) + packed_model._written(value)
        else:
            body: bytes = value.encode() if isinstance(value, str) else value
            out += packed_model._written(number << 3 | 2) + packed_model._written(len(body)) + body
    return out


def _weight(name: str, values: np.ndarray) -> bytes:
    return _message(*((1, size) for size in values.shape), (2, 1), (8, name), (9, values.tobytes()))


def _tensor(name: str, kind: int, *sizes: str | int) -> bytes:
    shape: bytes = _message(*((1, _message((2 if isinstance(size, str) else 1, size))) for size in sizes))
    return _message((1, name), (2, _message((1, _message((1, kind), (2, shape))))))


def _small_model() -> bytes:
    """An ONNX file with the inputs and the output of bge-m3: a table of the words' vectors, and one step over them."""
    draw = np.random.default_rng(4441)
    words, step = (draw.normal(size=(rows, _WIDTH)).astype(np.float32) for rows in (1024, _WIDTH))
    graph: bytes = _message(
        (1, _message((1, "words"), (1, "input_ids"), (2, "seen"), (4, "Gather"))),
        (1, _message((1, "seen"), (1, "step"), (2, "last_hidden_state"), (4, "MatMul"))),
        (2, "small"),
        (5, _weight("words", words)),
        (5, _weight("step", step)),
        (11, _tensor("input_ids", 7, "texts", "tokens")),
        (11, _tensor("attention_mask", 7, "texts", "tokens")),
        (12, _tensor("last_hidden_state", 1, "texts", "tokens", _WIDTH)),
    )
    return _message((1, 8), (8, _message((1, ""), (2, 17))), (7, graph))


@pytest.fixture(scope="module")
def pinned(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with the model's two files."""
    folder: Path = tmp_path_factory.mktemp("models")
    (folder / "small.onnx").write_bytes(_small_model())
    words = io.BytesIO()
    sentencepiece.SentencePieceTrainer.train(
        sentence_iterator=iter(_TEXTS * 4), model_writer=words, vocab_size=24, model_type="char", minloglevel=2
    )
    (folder / "small.spm").write_bytes(words.getvalue())
    return folder


@pytest.fixture
def copy(pinned: Path, tmp_path: Path) -> Path:
    made: Path = tmp_path / "copy"
    made.mkdir()
    packed_model.make(pinned / "small.onnx", pinned / "small.spm", made)
    return made


def _said(pinned: Path) -> np.ndarray:
    """What the pinned file says of the texts."""
    model = onnxruntime.InferenceSession(str(pinned / "small.onnx"), providers=PROVIDERS)
    return vectors_of(model, open_vocabulary(pinned / "small.spm"), _TEXTS)


def test_a_copy_says_what_its_model_says_and_writes_no_weight_twice(pinned: Path, copy: Path) -> None:
    model = packed_model.PackedModel(copy)
    said = vectors_of(model, open_vocabulary(pinned / "small.spm"), _TEXTS)
    assert np.allclose(said, _said(pinned), rtol=0.0, atol=1e-5)
    # Without its laid-out weights a copy answers as well, and its process holds them itself.
    assert b"prepacked" in (copy / "graph.onnx").read_bytes()
    source, weights = (pinned / "small.onnx").read_bytes(), (copy / "weights").read_bytes()
    laid_out: int = _WIDTH * _WIDTH * 4
    assert weights.startswith(source) and laid_out <= len(weights) - len(source) < 1.5 * laid_out


@pytest.mark.parametrize("damage", ["cut short", "a laid-out weight", "the weight it was laid out from"])
def test_a_damaged_copy_is_refused_and_taken_away(pinned: Path, copy: Path, damage: str) -> None:
    weights: Path = copy / "weights"
    source: int = (pinned / "small.onnx").stat().st_size
    if damage == "cut short":
        os.truncate(weights, source + 4096)
    else:
        # The step is the last weight of the pinned file, a megabyte long.
        at: int = weights.stat().st_size - 8192 if damage == "a laid-out weight" else source - 500_000
        with weights.open("r+b") as file:
            file.seek(at)
            file.write(bytes(4096))
    with pytest.raises(Exception, match=r"bounds|do not match|does not answer"):
        packed_model.answer_from(copy, pinned / "small.spm")
    assert not copy.exists()


async def test_the_daemon_makes_a_copy_and_asks_it(
    pinned: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The processes' own command lines: a wrong one would only be logged, and the pinned file would answer."""
    folder: Path = tmp_path / "models"
    shutil.copytree(pinned, folder)
    files: list[ModelFile] = [
        ModelFile(at=name, name=name, size=(folder / name).stat().st_size, sha256="0" * 64)
        for name in ("small.spm", "small.onnx")
    ]
    monkeypatch.setattr(own_model, "FILES", tuple(files))
    monkeypatch.setattr(own_model, "VOCABULARY", files[0])
    monkeypatch.setattr(own_model, "WEIGHTS", files[1])
    # Only a Mac has the sandbox.
    monkeypatch.setattr(own_model, "_NO_NETWORK", ())
    assert await keep_packed_copy(folder, 0)
    embedder: OwnEmbedder = OwnEmbedder(folder)
    try:
        told = np.array(await embedder.embed(_TEXTS))
        assert embedder._copy == packed_copy(folder)
    finally:
        await embedder.aclose()
    said = _said(pinned)
    assert np.allclose(told, said / np.linalg.norm(said, axis=1, keepdims=True), atol=1e-5)
