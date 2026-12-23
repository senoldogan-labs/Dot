"""The check after an update (item 2487): green tests are not a healthy Dot, so the first start of the daemon on new
code runs the doctor's checks and one small run on the main model, and tells the owner at once when either fails. It
only tells: nothing is rolled back.

What code runs is the commit of the checkout Dot runs from (``git rev-parse HEAD``), or its version when it is no git
checkout (:func:`running_code`); the store keeps the last one checked (:data:`CODE_KEY`), written before the check
starts, so that a check that brings the daemon down is not run again at every start. The checks are the doctor's quick
ones (``run_quick_checks``, those Settings › Maintenance › Diagnostics shows: all of ``dotx doctor`` but its throwaway
start of
Chrome); a required one that fails is told, and so are checks that could not run. The canary (``[health] canary``) is a
research run of the main model at its lowest effort, in the chat "Dot'un sağlığı", that reads a file the check writes in
the workspace and answers with the word in it; it must end done with that word within :data:`CANARY_TIMEOUT_S`, and one
that cannot start fails. It is an eval's run (``EVAL_SOURCE``): nobody watches it, it keeps no question for the owner,
and neither the brief nor the health report counts it. While the emergency stop is engaged it does not
start.

While the service stays running on the same commit, :func:`check_daily_canary` repeats the same doctor and canary probe
once every :data:`DAILY_CANARY_INTERVAL_S` (:data:`LAST_CANARY_KEY`), telling the owner under :data:`DAILY_TITLE` if a
required check or the canary fails (item 2934)."""

import asyncio
import secrets
import shutil
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

import dotagent
from dotagent.agent.manager import RunManager
from dotagent.config import AppConfig
from dotagent.core.command import command_within
from dotagent.core.errors import DotError
from dotagent.core.logs import get_logger
from dotagent.core.paths import failsafe_path
from dotagent.core.types import FrozenModel
from dotagent.doctor import CheckResult
from dotagent.evals import EVAL_SOURCE
from dotagent.health.night import chat_of_health, keep_and_tell
from dotagent.llm.types import Effort
from dotagent.proactive.text import one_line
from dotagent.runtime import Runtime
from dotagent.store.models import RunRecord

log = get_logger(__name__)

# The kv key of the code the last check after an update was made for.
CODE_KEY: str = "health.deployed"
# The kv key holding the epoch timestamp of the last live probe (deploy or daily canary, item 2934).
LAST_CANARY_KEY: str = "health.canary_at"
DAILY_CANARY_INTERVAL_S: float = 86_400.0
TITLE: str = "Güncellemeden sonra Dot'ta sorun var"
DAILY_TITLE: str = "Günlük kontrolde Dot'ta sorun var"
CANARY_TIMEOUT_S: float = 300.0
CANARY_FOLDER: str = ".dot-canary"
CANARY_FILE: str = "canary.txt"
_GIT_TIMEOUT_S: float = 30.0
_WHY_CHARS: int = 160

type Doctor = Callable[[AppConfig], Awaitable[list[CheckResult]]]


class CanaryOutcome(FrozenModel):
    """How the canary went: its run (``None`` when none started), whether it passed and, when not, why."""

    run_id: str | None
    passed: bool
    why: str


class DeployCheck(FrozenModel):
    """The check of one update: the required checks of the doctor that failed, and the canary (``None`` when it was
    off or held by the emergency stop)."""

    code: str
    failed_checks: tuple[str, ...]
    canary: CanaryOutcome | None

    def passed(self) -> bool:
        return not self.failed_checks and (self.canary is None or self.canary.passed)


def checkout_of_package() -> Path:
    """The folder Dot's package is installed from: the root of its checkout when it runs from one (``src/dotagent``)."""
    return Path(dotagent.__file__).resolve().parents[2]


async def running_code(root: Path, env: Mapping[str, str]) -> str:
    """The code Dot runs: the commit of the git checkout at ``root``, or ``version <v>`` when ``root`` is no checkout.
    Raises :class:`~dotagent.core.errors.RepairError` when git cannot tell the commit of a checkout."""
    if not (root / ".git").exists():
        return f"version {dotagent.__version__}"
    head: str = await command_within(("git", "-C", str(root), "rev-parse", "HEAD"), root, env, _GIT_TIMEOUT_S)
    return head.strip()


def canary_goal(word_file: str) -> str:
    """The canary's goal: Dot's own words, which name the file and what to answer."""
    return (
        "Dot'un güncelleme sonrası denemesi: çalışma alanındaki "
        f"{word_file} dosyasını oku ve yanıt olarak yalnızca içindeki kelimeyi yaz."
    )


def canary_verdict(run: RunRecord, word: str) -> CanaryOutcome:
    """Whether the canary's run ``run`` passed: it ended done with ``word`` in its answer. Pure."""
    if run.status != "done":
        first: str = next((line for line in run.result.splitlines() if line.strip()), "neden söylemedi")
        return CanaryOutcome(
            run_id=run.id, passed=False, why=f"görev {run.status} bitti: {one_line(first, _WHY_CHARS)}"
        )
    if word not in run.result:
        return CanaryOutcome(run_id=run.id, passed=False, why="görev bitti ama dosyadaki kelimeyi yazmadı")
    return CanaryOutcome(run_id=run.id, passed=True, why="")


async def run_canary(runtime: Runtime, manager: RunManager) -> CanaryOutcome:
    """Write a word in a file of the workspace, have the main model at its lowest effort read it and answer it, and
    remove the file. A run that does not end within :data:`CANARY_TIMEOUT_S` is stopped."""
    word: str = f"kanarya-{secrets.token_hex(4)}"
    folder: Path = runtime.workspace / CANARY_FOLDER
    await asyncio.to_thread(folder.mkdir, 0o700, True, True)
    await asyncio.to_thread((folder / CANARY_FILE).write_text, f"{word}\n", "utf-8")
    try:
        effort: Effort | None = await manager.firing_effort(None, "off")
        run: RunRecord = await manager.start(
            canary_goal(f"{CANARY_FOLDER}/{CANARY_FILE}"),
            "research",
            None,
            await chat_of_health(runtime),
            EVAL_SOURCE,
            None,
            effort,
            "standard",
            None,
            None,
            False,
            (),
        )
        try:
            async with asyncio.timeout(CANARY_TIMEOUT_S):
                ended: RunRecord = await manager.wait(run.id)
        except TimeoutError:
            await manager.stop(run.id)
            return CanaryOutcome(
                run_id=run.id, passed=False, why=f"görev {round(CANARY_TIMEOUT_S / 60)} dakikada bitmedi"
            )
        return canary_verdict(ended, word)
    finally:
        await asyncio.to_thread(shutil.rmtree, folder, True)


def told_text(check: DeployCheck) -> str:
    """What the owner is told of a check that failed: which checks of the doctor, and how the canary went. Pure."""
    parts: list[str] = []
    if check.failed_checks:
        parts.append("Doktor kontrolleri başarısız: " + ", ".join(check.failed_checks) + ".")
    if check.canary is not None and not check.canary.passed:
        parts.append(f"Deneme görevi geçmedi: {check.canary.why}.")
    parts.append(f"Kod: {check.code[:12]}. Hiçbir şey geri alınmadı.")
    return " ".join(parts)


async def _run_probe(runtime: Runtime, manager: RunManager, doctor: Doctor, code: str, title: str) -> DeployCheck:
    failed: tuple[str, ...]
    try:
        results: list[CheckResult] = await doctor(runtime.config)
        failed = tuple(result.name for result in results if not result.ok and result.required)
    except Exception as error:
        # The probe stamp is stored before running, so a doctor that broke is told now as a failed check, with its
        # traceback in the log: a crash of the checks is as likely a sign of a bad update as a check that fails.
        log.exception("deploy_doctor_crashed", code=code)
        failed = (f"doktor çalışmadı ({type(error).__name__}: {one_line(str(error), _WHY_CHARS)})",)
    canary: CanaryOutcome | None = None
    if runtime.config.health.canary and not await asyncio.to_thread(failsafe_path().exists):
        try:
            canary = await run_canary(runtime, manager)
        except DotError as error:
            # The canary could not start (the model cannot be asked, its chat is busy): that is what it is there to
            # find, so it is told to the owner, with the error, as a canary that failed.
            log.warning(
                "canary_not_started", error_type=type(error).__name__, error=error.message, context=error.context
            )
            canary = CanaryOutcome(run_id=None, passed=False, why=f"görev başlamadı: {error.message}")
    check: DeployCheck = DeployCheck(code=code, failed_checks=failed, canary=canary)
    if check.passed():
        log.info("deploy_check_passed", code=code, canary=canary is not None)
        return check
    log.warning(
        "deploy_check_failed",
        code=code,
        failed_checks=list(failed),
        canary=None if canary is None else canary.why,
        canary_run_id=None if canary is None else canary.run_id,
    )
    await keep_and_tell(runtime, manager, title, told_text(check), told_text(check))
    return check


async def check_after_deploy(runtime: Runtime, manager: RunManager, doctor: Doctor, code: str) -> DeployCheck | None:
    """Check the update to ``code`` when the store says the last check was made for other code (or none was): the
    doctor's checks (``doctor``), then the canary when ``[health] canary`` is on and the emergency stop is not engaged.
    A failure is kept in the health chat and told to the owner at once. ``None`` when ``code`` was checked already."""
    store = runtime.store
    if await store.kv_get(CODE_KEY) == code:
        return None
    await store.kv_set(CODE_KEY, code)
    await store.kv_set(LAST_CANARY_KEY, str(time.time()))
    return await _run_probe(runtime, manager, doctor, code, TITLE)


async def check_daily_canary(
    runtime: Runtime,
    manager: RunManager,
    doctor: Doctor,
    code: str,
    now: float | None = None,
    interval_s: float = DAILY_CANARY_INTERVAL_S,
) -> DeployCheck | None:
    """Run the doctor + live canary probe once every ``interval_s`` even when ``code`` has not changed (item 2934),
    catching upstream provider or CLI outages before the owner hits them. Returns ``None`` while the last probe is
    fresher than ``interval_s``."""
    at: float = time.time() if now is None else now
    store = runtime.store
    raw: str | None = await store.kv_get(LAST_CANARY_KEY)
    if raw is not None:
        try:
            if at - float(raw) < interval_s:
                return None
        except ValueError:
            log.warning("daily_canary_stamp_unreadable", key=LAST_CANARY_KEY, raw=raw[:80])
    await store.kv_set(LAST_CANARY_KEY, str(at))
    return await _run_probe(runtime, manager, doctor, code, DAILY_TITLE)
