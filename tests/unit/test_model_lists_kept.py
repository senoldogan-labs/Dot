"""The lists of models Dot keeps on disk are written by more than one process: the daemon and ``dotx`` (item 3767)."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from dotagent.claude_code.models import PlanModel, PlanModels, keep_models, kept_models
from dotagent.opencode import server


def _keep_plan(count: int) -> int:
    model = PlanModel(id="opus", resolved="claude-opus-5-6", label="Opus", efforts=(), fast=False)
    keep_models(PlanModels(fetched_at=0.0, models=(model,) * count))
    kept = kept_models()
    return 0 if kept is None else len(kept.models)


def _keep_free(count: int) -> int:
    path: Path = server.opencode_dir() / "models.json"
    model = server.FreeModel(id="free", name="Free", vision=False, tools=True, thinking=False, efforts=())
    server._write_models(path, server._ModelList(fetched_at=0.0, models=(model,) * count))
    kept = server._read_models(path)
    return 0 if kept is None else len(kept.models)


@pytest.mark.parametrize("keep", [_keep_plan, _keep_free])
def test_lists_kept_at_the_same_moment_are_each_read_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, keep: Callable[[int], int]
) -> None:
    monkeypatch.setenv("DOT_HOME", str(tmp_path))
    counts: list[int] = [1, 400] * 40
    with ThreadPoolExecutor(8) as writers:
        assert set(writers.map(keep, counts)) <= {1, 400}
    assert [path.name for path in tmp_path.rglob("*") if path.is_file()] == ["models.json"]
