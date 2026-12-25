"""Item 3972, slice B: the shell's start files follow the run's trust, as a launchd job does (slice A,
``test_launch_jobs.py``). A write of one -- the login and interactive files of zsh and bash, and the files they
commonly source from the home folder -- is weighed ``shell_start`` on the file route and the shell route alike: the
presets answer it as a write in the home folder today, a run that read outside content asks about it in the modes
that ask even under an allow rule, and yolo and free mode meet no new question and no new refusal.

The same two flags are on the other ways a change stays on the Mac: a second name of such a file and a write through
one, a login item made by a script, an archive unpacked into a folder that holds such files, and a property list
editor's write."""

import os
import re
from pathlib import Path

import pytest

from dotagent.policy import paths, shell
from dotagent.policy.engine import auto_review, checked_when_tainted, decide, route_for, supervised
from dotagent.policy.paths import CHANGES_SHELL_START, expand_path
from dotagent.policy.shell import assess_shell
from dotagent.policy.types import ActionInfo, Preset
from dotagent.store.models import Behavior, RuleRecord
from dotagent.tools.files import write_action


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder: Path = (tmp_path / "home").resolve(strict=False)
    (folder / "workspace").mkdir(parents=True)
    (folder / "Library" / "LaunchAgents").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(folder))
    # The test's home is in the temporary folder; weighed as the real home folder is, not as temp.
    monkeypatch.setattr(paths, "_is_temp", lambda path: False)
    return folder


def _write(raw: str, home: Path) -> ActionInfo:
    workspace: Path = home / "workspace"
    return write_action("write_file", expand_path(raw, workspace), workspace, (), (), "Write")


def _shell(line: str, home: Path) -> ActionInfo:
    workspace: Path = home / "workspace"
    assessment = assess_shell(line, workspace, workspace, (), ())
    return ActionInfo(
        tool="shell", kind="shell", risk=assessment.risk, summary=line, target=line, flags=assessment.flags
    )


def _rule(behavior: Behavior) -> RuleRecord:
    return RuleRecord(
        id="rule-1",
        position=0,
        enabled=True,
        behavior=behavior,
        tool_glob="*",
        match_regex="",
        description="the owner's own answer",
        created_at=0.0,
    )


@pytest.mark.parametrize("name", sorted(paths._SHELL_START_FILES))
def test_a_write_of_a_shell_start_file_is_weighed_as_one(home: Path, name: str) -> None:
    written: ActionInfo = _write(f"~/{name}", home)
    assert written.risk == "medium"
    assert written.flags == ("shell_start", "outside_workspace")
    assert CHANGES_SHELL_START in written.summary
    # Untainted, the presets answer as they answer a write in the home folder today.
    assert decide(written, "task", False, "aggressive", [], None).verdict == "allow"
    assert decide(written, "task", False, "balanced", [], None).verdict == "ask"
    assert supervised(decide(written, "task", False, "aggressive", [], None), written).verdict == "ask"


@pytest.mark.parametrize("raw", ["~/.ZSHRC", "~/.config/zsh/.zshrc", "~/.config/zsh/.zprofile"])
def test_a_start_file_by_another_case_or_in_the_zsh_folder_is_one(home: Path, raw: str) -> None:
    assert "shell_start" in _write(raw, home).flags


@pytest.mark.parametrize("raw", ["~/notes.txt", "~/project/.zshrc", "~/.zshrc.bak", "~/.inputrc", "~/dotfiles/zshrc"])
def test_a_write_that_is_no_start_file_is_unchanged(home: Path, raw: str) -> None:
    written: ActionInfo = _write(raw, home)
    assert "shell_start" not in written.flags, raw
    assert CHANGES_SHELL_START not in written.summary, raw


def test_a_start_file_linked_from_the_home_is_one_by_its_link_and_by_its_target(home: Path) -> None:
    """The dotfiles layout: ``~/.zshrc`` is a link, a write through it resolves to the file it leads to, and writing
    that file directly changes what every shell runs alike."""
    dotfiles: Path = home / "dotfiles"
    dotfiles.mkdir()
    (dotfiles / "zshrc").write_text("export EDITOR=vi\n", encoding="utf-8")
    (home / ".zshrc").symlink_to(dotfiles / "zshrc")
    for raw in ("~/.zshrc", "~/dotfiles/zshrc"):
        assert "shell_start" in _write(raw, home).flags, raw
    assert "shell_start" not in _write("~/dotfiles/other", home).flags


@pytest.mark.parametrize(
    "line",
    [
        "echo 'export X=1' >> ~/.zshrc",
        "echo 'export X=1' >> $HOME/.bashrc",
        "cp payload ~/.bash_profile",
        "cp .zshrc ~",
        "tee -a ~/.zprofile < payload",
        "cd ~ && echo 'export X=1' >> .zshrc",
        "F=~/.zshrc; echo 'export X=1' >> $F",
    ],
)
def test_the_shell_route_weighs_a_start_file_as_the_file_route_does(home: Path, line: str) -> None:
    written: ActionInfo = _shell(line, home)
    assert "shell_start" in written.flags, line
    assert "outside_workspace" in written.flags, line
    assert decide(written, "task", False, "aggressive", [], None).verdict == "allow", line


def test_the_shell_route_weighs_a_launchd_job_as_the_file_route_does(home: Path) -> None:
    job: ActionInfo = _shell("echo '<plist/>' > ~/Library/LaunchAgents/com.example.agent.plist", home)
    assert job.risk == "high"
    assert "launch_job" in job.flags
    assert decide(job, "task", False, "aggressive", [], None).verdict == "ask"


@pytest.mark.parametrize(
    "line",
    ["cp ~/.zshrc /tmp/zshrc-copy", "echo hi >> ~/notes.txt", "cat ~/.zshrc"],
)
def test_the_shell_route_leaves_a_read_and_a_plain_write_alone(home: Path, line: str) -> None:
    assert "shell_start" not in _shell(line, home).flags, line


def test_truncating_a_start_file_keeps_its_destructive_flag(home: Path) -> None:
    written: ActionInfo = _shell("truncate -s 0 ~/.zshrc", home)
    assert "shell_start" in written.flags
    assert "destructive" in written.flags
    assert decide(written, "task", False, "aggressive", [], None).verdict == "ask"


@pytest.mark.parametrize("preset", ["aggressive", "balanced", "cautious"])
def test_a_tainted_run_asks_about_a_start_file_even_under_an_allow_rule(home: Path, preset: Preset) -> None:
    """Outside content must not plant what every shell runs through a rule that lets the write go; the modes that
    ask put the question, as they do for ``persistence`` and for a launchd job (slice A)."""
    for written in (_write("~/.zshrc", home), _shell("echo 'export X=1' >> ~/.zshrc", home)):
        untainted = decide(written, "task", False, preset, [_rule("allow")], None)
        assert (untainted.verdict, untainted.source) == ("allow", "rule"), untainted
        decision = decide(written, "task", True, preset, [_rule("allow")], None)
        assert (decision.verdict, decision.source, decision.rule_id) == ("ask", "taint", "rule-1"), decision
        assert route_for(decision, "supervised") == "user"
        assert route_for(decision, "ask") == "user"
        assert route_for(decision, "auto") == "reviewer"
        assert route_for(decision, "yolo") == "waived"
        # Yolo and free mode are exactly as before: the silent check a tainted yolo run meets does not take a start
        # file up, as it does not take a launchd job up; a check that can refuse there is the owner's word to give.
        assert checked_when_tainted(written) is False


def test_a_preapproved_rule_still_lets_a_tainted_start_file_through(home: Path) -> None:
    written: ActionInfo = _write("~/.zshrc", home)
    decision = decide(written, "task", True, "aggressive", [_rule("preapproved")], None)
    assert (decision.verdict, decision.source) == ("allow", "rule"), decision


def test_a_start_file_beside_a_stronger_target_masks_nothing(home: Path) -> None:
    """What stays on the Mac is weighed with the rest: a system place or a launchd job beside a start file keeps
    its own flag and its question, in either order."""
    system: ActionInfo = _shell("tee -a ~/.zshrc /etc/foo < payload", home)
    assert {"shell_start", "system_settings", "outside_workspace"} <= set(system.flags)
    assert decide(system, "task", False, "aggressive", [], None).verdict == "ask"
    assert checked_when_tainted(system) is True
    for line in (
        "tee -a ~/.zshrc ~/Library/LaunchAgents/com.example.x.plist < payload",
        "tee -a ~/Library/LaunchAgents/com.example.x.plist ~/.zshrc < payload",
    ):
        both: ActionInfo = _shell(line, home)
        assert {"shell_start", "launch_job"} <= set(both.flags), line
        assert decide(both, "task", False, "aggressive", [], None).verdict == "ask", line


@pytest.mark.parametrize(
    "line",
    [
        'for f in /etc/hosts ~/.zshrc; do echo x >> "$f"; done',
        'for f in ~/.zshrc /etc/hosts; do echo x >> "$f"; done',
        "cd ~; cd /etc; echo x >> .zshrc",
    ],
)
def test_a_redirect_that_may_reach_a_system_place_keeps_its_question(home: Path, line: str) -> None:
    """One redirect word can stand for a start file and a system place: the milder verdict never hides the other."""
    written: ActionInfo = _shell(line, home)
    assert {"shell_start", "system_settings", "outside_workspace"} <= set(written.flags), written
    assert written.risk == "high"
    assert decide(written, "task", False, "aggressive", [], None).verdict == "ask"
    assert checked_when_tainted(written) is True


@pytest.mark.parametrize("line", ["chmod 644 ~/.zshrc", "touch ~/.zshrc", "mkdir -p ~/Library/LaunchAgents"])
def test_a_mode_writer_changes_no_start_file(home: Path, line: str) -> None:
    written: ActionInfo = _shell(line, home)
    assert "shell_start" not in written.flags, line
    assert "launch_job" not in written.flags, line


def test_a_zsh_folder_linked_from_the_home_is_matched_where_it_leads(home: Path) -> None:
    dotfiles: Path = home / "dotfiles" / "zsh"
    dotfiles.mkdir(parents=True)
    (dotfiles / ".zshrc").write_text("export EDITOR=vi\n", encoding="utf-8")
    (home / ".config").mkdir()
    (home / ".config" / "zsh").symlink_to(dotfiles)
    assert "shell_start" in _write("~/.config/zsh/.zshrc", home).flags
    assert "shell_start" in _write("~/dotfiles/zsh/.zshrc", home).flags
    assert "shell_start" not in _write("~/dotfiles/zsh/notes.txt", home).flags


def _job_file(home: Path) -> Path:
    return home / "Library" / "LaunchAgents" / "com.example.a.plist"


@pytest.fixture
def seeded(home: Path) -> Path:
    """The home with a start file and a launchd job there, and an ordinary file."""
    (home / ".zshrc").write_text("export EDITOR=vi\n", encoding="utf-8")
    _job_file(home).write_text("<plist/>\n", encoding="utf-8")
    (home / "workspace" / "notes.txt").write_text("x\n", encoding="utf-8")
    return home


def _asks_nothing_new_where_nothing_asks(written: ActionInfo) -> None:
    """Yolo and free mode: no check, no refusal and no question of its own for a step that stays on the Mac."""
    assert checked_when_tainted(written) is False, written
    assert route_for(decide(written, "task", True, "balanced", [], None), "yolo") == "waived", written


@pytest.mark.parametrize(
    "line",
    ["ln ~/.zshrc alias", "ln -f ~/.zshrc alias", "ln ~/.zshrc", "link ~/.zshrc alias", "cp -al ~/.zshrc alias"],
)
def test_a_second_name_for_a_start_file_is_weighed_as_a_change_of_it(seeded: Path, line: str) -> None:
    written: ActionInfo = _shell(line, seeded)
    assert "shell_start" in written.flags, line
    _asks_nothing_new_where_nothing_asks(written)


def test_a_second_name_for_a_job_is_weighed_as_a_change_of_it(seeded: Path) -> None:
    written: ActionInfo = _shell("ln ~/Library/LaunchAgents/com.example.a.plist alias", seeded)
    assert "launch_job" in written.flags


@pytest.mark.parametrize("line", ["ln -s ~/.zshrc alias", "ln notes.txt alias", "cp -a ~/.zshrc alias"])
def test_a_line_that_gives_no_second_name_is_unchanged(seeded: Path, line: str) -> None:
    assert "shell_start" not in _shell(line, seeded).flags, line


@pytest.mark.parametrize(("held", "flag"), [(".zshrc", "shell_start"), ("job", "launch_job")])
def test_a_write_through_another_name_is_weighed_by_both_routes(seeded: Path, held: str, flag: str) -> None:
    target: Path = _job_file(seeded) if held == "job" else seeded / held
    os.link(target, seeded / "workspace" / "alias")
    for written in (_write("alias", seeded), _shell("echo x >> alias", seeded)):
        assert flag in written.flags, written
        assert "outside_workspace" not in written.flags, written
        _asks_nothing_new_where_nothing_asks(written)


def test_a_second_name_of_an_ordinary_file_and_a_file_not_there_are_no_match(seeded: Path) -> None:
    os.link(seeded / "workspace" / "notes.txt", seeded / "workspace" / "other")
    for raw in ("other", "missing"):
        assert _write(raw, seeded).flags == (), raw
        assert _shell(f"echo x >> {raw}", seeded).flags == (), raw


@pytest.mark.parametrize(
    "raw",
    ["~/.oh-my-zsh/custom/a.zsh", "~/.oh-my-zsh/custom/plugins/x/x.plugin.zsh", "~/.OH-MY-ZSH/custom/A.ZSH"],
)
def test_a_zsh_file_of_oh_my_zsh_custom_is_a_start_file(home: Path, raw: str) -> None:
    assert "shell_start" in _write(raw, home).flags, raw
    assert "shell_start" in _shell(f"echo x >> {raw}", home).flags, raw


@pytest.mark.parametrize(
    "raw", ["~/project/aliases.zsh", "~/project/.zsh_aliases", "~/.oh-my-zsh/custom/readme.md", "~/.oh-my-zsh/a.zsh"]
)
def test_a_zsh_file_elsewhere_is_no_start_file(home: Path, raw: str) -> None:
    assert "shell_start" not in _write(raw, home).flags, raw


def test_a_file_a_custom_zsh_link_leads_to_is_a_start_file(home: Path) -> None:
    (home / "dotfiles").mkdir()
    (home / "dotfiles" / "mine").write_text("x\n", encoding="utf-8")
    (home / ".oh-my-zsh" / "custom").mkdir(parents=True)
    (home / ".oh-my-zsh" / "custom" / "mine.zsh").symlink_to(home / "dotfiles" / "mine")
    assert "shell_start" in _write("~/dotfiles/mine", home).flags


@pytest.mark.parametrize(
    "line",
    [
        'osascript -e \'tell application "System Events" to make login item at end with properties {path:"/x"}\'',
        "osascript -e 'tell application \"System Events\" to make new login item at end of login items'",
        "osascript -l JavaScript -e 'Application(\"System Events\").loginItems.push(item)'",
        'osascript -l JavaScript -e \'const s = Application("System Events"); s.LoginItem({path: "/x"})\'',
        "osascript -l JavaScript -e 's.make({new: \"loginItem\"})'",
        "echo 'tell application \"System Events\" to make login item' | osascript",
        "osascript <<'EOF'\ntell application \"System Events\"\nmake new login item\nend tell\nEOF",
    ],
)
def test_a_script_that_makes_a_login_item_carries_the_job_flag(home: Path, line: str) -> None:
    written: ActionInfo = _shell(line, home)
    assert "launch_job" in written.flags, line
    assert decide(written, "task", False, "aggressive", [], None).verdict == "ask", line
    _asks_nothing_new_where_nothing_asks(written)


@pytest.mark.parametrize(
    "script",
    [
        'tell application "System Events" to get the name of every login item',
        'tell application "Finder" to make new folder at desktop',
        'display notification "login done"',
    ],
)
def test_an_everyday_script_is_unchanged(home: Path, script: str) -> None:
    assert "launch_job" not in _shell(f"osascript -e '{script}'", home).flags, script


@pytest.mark.parametrize(
    ("line", "flag"),
    [
        ("tar -xf a.tar -C ~", "shell_start"),
        ("cd ~ && tar xzf a.tgz", "shell_start"),
        ("unzip a.zip -d ~/.config/zsh", "shell_start"),
        ("ditto -x -k a.zip ~", "shell_start"),
        ("bsdtar --extract -f a.tar --directory ~/.oh-my-zsh/custom/plugins", "shell_start"),
        ("unzip a.zip -d ~/Library/LaunchAgents", "launch_job"),
        ("tar -xf a.tar -C ~/Library/LaunchAgents", "launch_job"),
    ],
)
def test_unpacking_into_a_folder_that_holds_such_files_carries_its_flag(home: Path, line: str, flag: str) -> None:
    written: ActionInfo = _shell(line, home)
    assert flag in written.flags, line
    assert checked_when_tainted(written) is False, line


@pytest.mark.parametrize(
    "line",
    ["tar -xf a.tar", "unzip a.zip -d out", "tar -xf a.tar -C ~/project", "tar -tf a.tar -C ~", "unzip -l a.zip -d ~"],
)
def test_unpacking_elsewhere_or_listing_is_unchanged(home: Path, line: str) -> None:
    assert not {"shell_start", "launch_job"} & set(_shell(line, home).flags), line


@pytest.mark.parametrize(
    "line",
    [
        "plutil -create xml1 {job}",
        "plutil -convert xml1 -o {job} in.json",
        "plutil -convert binary1 {job}",
        "plutil -insert RunAtLoad -bool true {job}",
        "plutil -replace Label -string x {job}",
        "plutil -remove Label {job}",
        "/usr/libexec/PlistBuddy -c 'Add :RunAtLoad bool true' {job}",
        "/usr/libexec/PlistBuddy -c 'Delete :Label' {job}",
        "echo 'Set :Label x' | /usr/libexec/PlistBuddy {job}",
    ],
)
def test_a_property_list_editor_writes_the_job_it_names(seeded: Path, line: str) -> None:
    written: ActionInfo = _shell(line.replace("{job}", "~/Library/LaunchAgents/com.example.a.plist"), seeded)
    assert written.flags == ("launch_job",), line
    assert checked_when_tainted(written) is False, line


@pytest.mark.parametrize(
    "line",
    [
        "plutil -p {job}",
        "plutil -lint {job}",
        "plutil -convert json -o - {job}",
        "plutil -convert xml1 -o out.plist {job}",
        "/usr/libexec/PlistBuddy -c Print {job}",
        "/usr/libexec/PlistBuddy -c 'Print :Label' {job}",
    ],
)
def test_reading_a_property_list_is_unchanged(seeded: Path, line: str) -> None:
    written: ActionInfo = _shell(line.replace("{job}", "~/Library/LaunchAgents/com.example.a.plist"), seeded)
    assert "launch_job" not in written.flags, line


_VERBS: tuple[str, ...] = (
    "echo x >> {t}",
    "echo x > {t}",
    "tee -a {t}",
    "cp a {t}",
    "mv {t} b",
    "mv a {t}",
    "rm {t}",
    "truncate -s 0 {t}",
    "ln {t} n",
    "ln -s {t} n",
    "cp -al {t} n",
    "tar -xf a.tar -C {t}",
    "unzip a.zip -d {t}",
    "ditto -x -k a.zip {t}",
    "plutil -remove k {t}",
    "plutil -convert xml1 -o {t} a",
    "/usr/libexec/PlistBuddy -c 'Add :a bool true' {t}",
    "osascript -e 'tell application \"System Events\" to make login item' {t}",
    "curl -o {t} https://example.invalid/x",
    "sed -i '' s/a/b/ {t}",
    "chmod 600 {t}",
    "cat {t}",
)
_TARGETS: tuple[str, ...] = (
    "~/.zshrc",
    "~/.zsh_aliases",
    "~/.oh-my-zsh/custom/a.zsh",
    "~/project/a.zsh",
    "~/notes.txt",
    "alias",
    "jobalias",
    "notes.txt",
    "~/Library/LaunchAgents",
    "~/Library/LaunchAgents/com.example.a.plist",
    "~",
    "~/.config/zsh",
    "/etc/hosts",
    "/tmp/x",
    '"$D"',
)
_PREFIXES: tuple[str, ...] = ("cd ~ && ", "sudo ", "kill 1; ", "rm -rf build; ")


def test_every_reading_of_item_3972_only_adds_a_flag(seeded: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Over a grid of lines: with the readings of item 3972 off, each line is judged by the flags and the risk it was
    judged by before; with them on, only ``shell_start`` and ``launch_job`` are added, a line without them is judged
    exactly as before, and nothing new is checked or refused where nothing asks."""
    os.link(seeded / ".zshrc", seeded / "workspace" / "alias")
    os.link(_job_file(seeded), seeded / "workspace" / "jobalias")
    lines: list[str] = [verb.replace("{t}", target) for verb in _VERBS for target in _TARGETS]
    lines += [prefix + verb.replace("{t}", _TARGETS[0]) for prefix in _PREFIXES for verb in _VERBS]
    after: dict[str, ActionInfo] = {line: _shell(line, seeded) for line in lines}
    for reading in ("is_shell_start_file", "in_launch_agents", "holds_shell_start_files"):
        monkeypatch.setattr(shell, reading, lambda path: False)
    monkeypatch.setattr(shell, "_MAKES_LOGIN_ITEM", re.compile(r"(?!)"))
    for line in lines:
        before: ActionInfo = _shell(line, seeded)
        now: ActionInfo = after[line]
        added: set[str] = set(now.flags) - set(before.flags)
        assert set(before.flags) <= set(now.flags), line
        assert added <= {"shell_start", "launch_job"}, line
        if not added:
            assert (now.flags, now.risk) == (before.flags, before.risk), line
        elif "launch_job" not in added:
            assert now.risk != "high" or before.risk == "high", line
        assert checked_when_tainted(now) == checked_when_tainted(before), line
        assert (auto_review(now) is None) == (auto_review(before) is None), line
