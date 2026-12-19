"""Pin the exact daemon replies read by DotEngine's ScheduleView contract test."""

import subprocess
import sys
from pathlib import Path

from dotagent.server.views import ScheduleView

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "ios/DotEngine/Tests/Fixtures/Schedules"


def test_minimal_schedule_is_a_daemon_view() -> None:
    view = ScheduleView.model_validate_json((SAMPLES / "schedule-minimal.json").read_bytes())
    assert view.zone == "UTC"
    assert view.record.options.history_runs is None
    assert view.record.options.same_chat is None


def test_the_daemon_exports_the_committed_schedule_examples(tmp_path: Path) -> None:
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/schedule_view_fixtures.py"), "--out", str(tmp_path)], check=True
    )
    for name in ("schedule-minimal.json", "schedule-full.json"):
        assert (SAMPLES / name).read_bytes() == (tmp_path / name).read_bytes(), (
            f"{name} no longer matches the wire: run uv run python scripts/schedule_view_fixtures.py, "
            "then check the iPhone's ScheduleView decoder"
        )
