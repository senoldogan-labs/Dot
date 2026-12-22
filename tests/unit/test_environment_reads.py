"""A ``ps`` that prints the environment of other programs asks in every preset (item 3833): a program can hold a key
there, and macOS does not ask the sandbox about the read."""

from pathlib import Path

import pytest

from dotagent.config import load_default_config
from dotagent.policy.engine import decide, route_for
from dotagent.policy.paths import expand_protected
from dotagent.policy.shell import ShellAssessment, assess_shell
from dotagent.policy.types import ActionInfo, Decision, Preset

_PRESETS: tuple[Preset, ...] = ("aggressive", "balanced", "cautious")


def _assessed(command: str, workspace: Path) -> ShellAssessment:
    protected: tuple[Path, ...] = expand_protected(load_default_config().policy.refused_paths, ())
    return assess_shell(command, workspace, workspace, protected, ())


# Each printed the variable of a throwaway process on macOS 26.6.
@pytest.mark.parametrize(
    "command",
    [
        "ps -E -p 1",
        "ps -p1 -E",
        "ps -axwwE",
        "ps -o command -E -p 1",
        "ps -wwEo command -p 1",
        "ps auxe",
        "ps axE",
        "ps eww -p 1",
        "ps e1",
        "ps ewwp1",
        "P=1; ps eww$P",
        "/bin/ps -E | grep KEY",
        "x=$(ps auxeww); echo done",
        "env ps -E",
        "FLAG=-E; ps $FLAG",
        'FLAG=-E; ps "$FLAG"',
        "FLAG=E; ps -$FLAG",
        "FLAG=-E; ps -$FLAG",
        "FLAG=auxe; ps $FLAG",
        "FLAG=eww; ps $FLAG",
        "NONE=; ps $NONE auxe",
        "X=-E; env ps $X",
        'X=-E; sh -c "ps $X"',
        "X='1 -E'; ps -p $X",
        "ps $(echo -E)",
        "ps -p 1 $UNSET_HERE",
        "ps -{E,A}",
        "ps -p {1,-E}",
        "a=(1 -E); ps -p ${a[@]}",
        "a=(1 -E); ps -p $a",
        "a=(1); a+=(-E); ps -p $a",
        "set -- 1 -E; ps -p $@",
        "F='1 -E'; ps -p ${=F}",
        "ps -p {$PID,-E}",
        "set -- 1 -E; ps -p $argv",
        "PATH='1:-E'; ps -p $path",
        "read -A a <<< '1 -E'; ps -p $a",
        "set -A a 1 -E; ps -p $a",
        "typeset -T LIST list; LIST='1:-E'; ps -p $list",
        "typeset -T LIST=1:-E list; ps -p $list",
        "declare -T X=1:-E x; ps -p $x",
        "ps -p $PID*",
        "ps -p $PID,{1,-E}",
        "ps -p $PID,$argv",
        "builtin read -A a <<< '1 -E'; ps -p $a",
        "while IFS= read -A a; do ps -p $a; done",
        "read -A 'a?prompt' <<< '1 -E'; ps -p $a",
        "set -Aa 1 -E; ps -p $a",
        "builtin set -A a 1 -E; ps -p $a",
        "builtin typeset -T X x; X='1:-E'; ps -p $x",
        "zstyle ':t' s 1 -E; zstyle -a ':t' s a; ps -p $a",
        "zparseopts -a opts E; ps -p $opts",
        "alias a=1; alias b=-E; ps -p $aliases",
        "hash -d a=1; ps -p $nameddirs",
        "set +A a 1 -E; ps -p $a",
        "stat -LAa /tmp; ps -p $a",
        "bash -c 'mapfile -t a <<< \"1 -E\"; ps -p $a'",
        "bash -c 'mapfile -t <<< \"1 -E\"; ps -p $MAPFILE'",
        "zstyle ':t' s 1 -E; zstyle -g a ':t' s; ps -p $a",
        "X='1 -E'; ps -p $X,$Y",
        "ps -*",
    ],
)
def test_a_ps_that_shows_environments_asks_in_every_preset(command: str, tmp_path: Path) -> None:
    found: ShellAssessment = _assessed(command, tmp_path)
    info: ActionInfo = ActionInfo(
        tool="shell", kind="shell", risk=found.risk, summary=command, target=command, flags=found.flags
    )
    decided: list[Decision] = [decide(info, "task", False, preset, [], None) for preset in _PRESETS]
    assert [one.verdict for one in decided] == ["ask"] * 3, found
    # A yolo run is not stopped (item 443).
    assert {route_for(one, "yolo") for one in decided} == {"waived"}
    assert found.flags == ("protected_read",)


# None of these printed it; ``-e`` is every process.
@pytest.mark.parametrize(
    "command",
    [
        "ps",
        "ps aux",
        "ps -e",
        "ps 1",
        "ps auxww1",
        "ps -axwwe",
        "ps -axo pid=,command=",
        "ps -oELAPSED -p 1",
        "ps -u EVE",
        "ps -p $PID -o etime",
        "ps -p $(pgrep Dot) -o etime",
        "PID=$(pgrep Dot); ps -p $PID",
        "ps -p ${pids[1]},$pids[-1]",
        "pgrep Dot | while read -r pid; do ps -p $pid -o comm; done",
        "for p in $(pgrep Dot); do ps -o etime= -p $p; done",
        'pgrep Dot | while read p; do ps -p "$p"; done',
        "ps -p $1",
        "ps -p $$",
        "ps -p $PID,$PPID",
        'ps -p "$PID,$PPID" -o etime',
        "ps -p ${PID},${PPID}",
        "ps -p $PID,1",
        "ps -t /dev/$TTY",
        "ps -o pid=$PID",
        "ps -p $pids[1]",
        "read -r p; ps -p $p",
        "set -e; ps -p $PID",
        "ps $$",
        "PID=12; ps $PID",
        "FLAGS=aux; ps $FLAGS",
        "ps -o $COLUMNS_WANTED",
    ],
)
def test_a_ps_that_shows_none_stays_safe(command: str, tmp_path: Path) -> None:
    assert _assessed(command, tmp_path).risk == "safe"
