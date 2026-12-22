"""The undo journal: what the file tools note before they change a file, and how ``dotx undo`` takes the changes of a
run back from those notes and from what is at each path now."""

import shutil
import stat
import threading
from pathlib import Path

import pytest

from dotagent.core.errors import UndoError
from dotagent.tools.files import _edit_blocking, atomic_write
from dotagent.tools.write_turn import WriteTurn
from dotagent.undo import restore
from dotagent.undo.journal import (
    JOURNAL_FILE,
    JournalEntry,
    JournalTarget,
    backup_path,
    note_change,
    read_journal,
    run_journal,
)
from dotagent.undo.restore import (
    FileState,
    FolderCleanup,
    RunChange,
    UndoStep,
    apply_undo,
    created_dirs,
    current_states,
    due_steps,
    forced_steps,
    plan_undo,
    remove_empty_dirs,
)

RUN_ID: str = "run-1"
CHILD_ID: str = "run-2"
MIB: int = 1024 * 1024


def _target(root: Path, run_id: str, max_file_bytes: int, max_run_bytes: int) -> JournalTarget:
    """The journal of ``run_id`` below the undo dir ``root``, with the given caps on the copies."""
    return JournalTarget(
        directory=run_journal(root, run_id),
        tool="write_file",
        max_file_bytes=max_file_bytes,
        max_run_bytes=max_run_bytes,
    )


def _changes(root: Path, run_ids: tuple[str, ...]) -> list[RunChange]:
    return [
        RunChange(run_id=run_id, entry=entry) for run_id in run_ids for entry in read_journal(run_journal(root, run_id))
    ]


def _plan(changes: list[RunChange]) -> list[UndoStep]:
    return plan_undo(changes, current_states(sorted({change.entry.path for change in changes})))


@pytest.mark.macos
def test_a_changed_file_is_put_back_as_it_was_with_its_permission_bits(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    notes.chmod(0o640)
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    _edit_blocking(notes, "one", "two", False, target, tmp_path, WriteTurn())
    atomic_write(notes, "three\n", target)
    first, second = read_journal(run_journal(root, RUN_ID))
    assert (first.seq, first.existed, first.mode, first.backup, first.copied) == (0, True, 0o640, True, 4)
    # Only the run's first change to a path keeps a copy: it holds what was there before the run.
    assert (second.seq, second.backup, second.copied) == (1, False, 0)
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert [(step.path, step.state, step.action, step.changes) for step in plan] == [
        (str(notes), "ready", "restore", 2)
    ]
    apply_undo(due_steps(plan), root)
    assert notes.read_text(encoding="utf-8") == "one\n"
    assert stat.S_IMODE(notes.stat().st_mode) == 0o640
    assert [step.state for step in _plan(_changes(root, (RUN_ID,)))] == ["as_before"]


@pytest.mark.macos
def test_a_created_file_is_deleted_and_the_folders_made_for_it_are_removed(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    work: Path = tmp_path / "work"
    work.mkdir()
    made: Path = work / "a" / "b" / "new.txt"
    atomic_write(made, "new\n", _target(root, RUN_ID, MIB, MIB))
    changes: list[RunChange] = _changes(root, (RUN_ID,))
    assert changes[0].entry.created_dirs == (str(work / "a"), str(work / "a" / "b"))
    plan: list[UndoStep] = _plan(changes)
    assert [(step.state, step.action) for step in plan] == [("ready", "delete")]
    apply_undo(due_steps(plan), root)
    assert remove_empty_dirs(created_dirs(changes)) == FolderCleanup(removed=(work / "a" / "b", work / "a"), left=())
    assert list(work.iterdir()) == []


@pytest.mark.macos
def test_a_file_saved_after_the_plan_is_not_written_over_nor_deleted(tmp_path: Path) -> None:
    """Item 2389 (the deep review of 2026-12-01): a path the plan found as the run left it is looked at again as it is
    put back, so the owner's save between the plan and the step (a chat rewound while they work) is refused, not
    written over with the old copy or, for a file the run created, deleted."""
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    atomic_write(notes, "two\n", _target(root, RUN_ID, MIB, MIB))
    made: Path = tmp_path / "made.txt"
    atomic_write(made, "new\n", _target(root, RUN_ID, MIB, MIB))
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert sorted((step.path, step.state) for step in plan) == [(str(made), "ready"), (str(notes), "ready")]
    notes.write_text("the owner's\n", encoding="utf-8")
    made.write_text("the owner's too\n", encoding="utf-8")
    for step in plan:
        with pytest.raises(UndoError, match="changed after the plan was made"):
            apply_undo([step], root)
    assert notes.read_text(encoding="utf-8") == "the owner's\n"
    assert made.read_text(encoding="utf-8") == "the owner's too\n"


def test_a_file_put_back_after_the_plan_needs_nothing(tmp_path: Path) -> None:
    """Item 2389: a path the owner put back as it was before the run, between the plan and the step, is left as it is:
    the step neither refuses nor writes it again."""
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    atomic_write(notes, "two\n", _target(root, RUN_ID, MIB, MIB))
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert [(step.path, step.state) for step in plan] == [(str(notes), "ready")]
    notes.write_text("one\n", encoding="utf-8")
    apply_undo(plan, root)
    assert notes.read_text(encoding="utf-8") == "one\n"


@pytest.mark.macos
def test_a_file_changed_after_the_run_is_a_conflict_taken_back_only_with_force(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    atomic_write(notes, "two\n", _target(root, RUN_ID, MIB, MIB))
    notes.write_text("three\n", encoding="utf-8")
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert [(step.state, step.reason) for step in plan] == [
        ("conflict", "it changed after the run's last change to it")
    ]
    assert due_steps(plan) == []
    apply_undo(forced_steps(plan), root)
    assert notes.read_text(encoding="utf-8") == "one\n"


@pytest.mark.macos
def test_a_file_deleted_after_the_run_is_a_conflict_that_force_writes_back(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "sub" / "notes.txt"
    notes.parent.mkdir()
    notes.write_text("one\n", encoding="utf-8")
    atomic_write(notes, "two\n", _target(root, RUN_ID, MIB, MIB))
    shutil.rmtree(notes.parent)
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert [(step.state, step.reason) for step in plan] == [
        ("conflict", "it was deleted after the run's last change to it")
    ]
    apply_undo(forced_steps(plan), root)
    assert notes.read_text(encoding="utf-8") == "one\n"


@pytest.mark.macos
def test_a_file_past_the_caps_is_changed_without_a_copy_and_cannot_be_put_back(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    big, first, second, new = (tmp_path / name for name in ("big.txt", "first.txt", "second.txt", "new.txt"))
    big.write_text("12345", encoding="utf-8")
    first.write_text("1234", encoding="utf-8")
    second.write_text("1234", encoding="utf-8")
    target: JournalTarget = _target(root, RUN_ID, 4, 6)
    for path in (big, first, second, new):
        atomic_write(path, "changed", target)
    assert {path.read_text(encoding="utf-8") for path in (big, first, second, new)} == {"changed"}
    steps: dict[str, UndoStep] = {step.path: step for step in _plan(_changes(root, (RUN_ID,)))}
    assert (steps[str(big)].state, steps[str(big)].reason) == (
        "cannot",
        "no copy of it was kept: it is larger than [agent] undo_max_file_bytes (4 bytes)",
    )
    assert (steps[str(second)].state, steps[str(second)].reason) == (
        "cannot",
        "no copy of it was kept: the copies of the run would pass [agent] undo_max_run_bytes (6 bytes)",
    )
    assert (steps[str(first)].state, steps[str(first)].action) == ("ready", "restore")
    # A file the run created needs no copy to be taken back.
    assert (steps[str(new)].state, steps[str(new)].action) == ("ready", "delete")


def test_the_file_is_left_as_it_is_when_its_change_cannot_be_noted(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    root.mkdir()
    run_journal(root, RUN_ID).write_text("a file where the journal folder belongs", encoding="utf-8")
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    with pytest.raises(UndoError, match="the file was not changed"):
        atomic_write(notes, "two\n", _target(root, RUN_ID, MIB, MIB))
    assert notes.read_text(encoding="utf-8") == "one\n"


@pytest.mark.macos
def test_a_journal_line_cut_short_is_left_out_and_the_next_change_is_noted_after_it(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    atomic_write(notes, "two\n", target)
    # The disk filled as the line of the next change was written, in the middle of a letter: that change was not made.
    with (run_journal(root, RUN_ID) / JOURNAL_FILE).open("ab") as journal:
        journal.write(b'{"seq": 1, "ts": 1.5, "tool": "write_file", "path": "/caf\xc3')
    assert [entry.seq for entry in read_journal(run_journal(root, RUN_ID))] == [0]
    atomic_write(notes, "three\n", target)
    first, second = read_journal(run_journal(root, RUN_ID))
    assert (first.seq, second.seq, second.backup) == (0, 1, False)
    apply_undo(due_steps(_plan(_changes(root, (RUN_ID,)))), root)
    assert notes.read_text(encoding="utf-8") == "one\n"


@pytest.mark.macos
def test_the_changes_of_a_delegated_run_are_taken_back_to_the_copy_its_parent_kept(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    atomic_write(notes, "two\n", _target(root, RUN_ID, MIB, MIB))
    atomic_write(notes, "three\n", _target(root, CHILD_ID, MIB, MIB))
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID, CHILD_ID)))
    assert [(step.state, step.origin.run_id, step.changes) for step in plan] == [("ready", RUN_ID, 2)]
    apply_undo(due_steps(plan), root)
    assert notes.read_text(encoding="utf-8") == "one\n"


@pytest.mark.macos
def test_a_runs_changes_keep_the_order_of_its_journal_when_its_clock_went_back(tmp_path: Path) -> None:
    """Item 2495: the clock set back between two changes of a run does not make the later one first, which would take
    the file back to what the first change wrote, with the copy of what was there never used."""
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    atomic_write(notes, "two\n", target)
    atomic_write(notes, "three\n", target)
    first, second = read_journal(run_journal(root, RUN_ID))
    changes: list[RunChange] = [
        RunChange(run_id=RUN_ID, entry=first.model_copy(update={"ts": 2000.0})),
        RunChange(run_id=RUN_ID, entry=second.model_copy(update={"ts": 1000.0})),
    ]
    plan: list[UndoStep] = _plan(changes)
    assert [(step.state, step.origin.entry.seq) for step in plan] == [("ready", 0)]
    apply_undo(due_steps(plan), root)
    assert notes.read_text(encoding="utf-8") == "one\n"


@pytest.mark.macos
def test_a_file_a_helper_changed_after_its_parent_made_it_is_taken_back_only_in_an_order_its_journals_prove(
    tmp_path: Path,
) -> None:
    """Item 2495 (the independent security review): a parent made a file, then its helper changed it. With the clock
    set back between the two, the helper's change merges first by the clock and its copy (the parent's write) would be
    put back over a file that was not there before the runs; the helper's copy shows it followed the parent's write, so
    the order the clocks give is not proven and the step cannot be carried out. In the clocks' own order the file made
    is deleted."""
    root: Path = tmp_path / "undo"
    made: Path = tmp_path / "made.txt"
    atomic_write(made, "parent\n", _target(root, RUN_ID, MIB, MIB))
    atomic_write(made, "helper\n", _target(root, CHILD_ID, MIB, MIB))
    parent, helper = (change.entry for change in _changes(root, (RUN_ID, CHILD_ID)))
    in_order: list[UndoStep] = _plan(_changes(root, (RUN_ID, CHILD_ID)))
    assert [(step.state, step.action, step.origin.run_id) for step in in_order] == [("ready", "delete", RUN_ID)]
    set_back: list[RunChange] = [
        RunChange(run_id=RUN_ID, entry=parent.model_copy(update={"ts": 2000.0})),
        RunChange(run_id=CHILD_ID, entry=helper.model_copy(update={"ts": 1000.0})),
    ]
    plan: list[UndoStep] = _plan(set_back)
    assert [(step.state, step.origin.run_id) for step in plan] == [("cannot", CHILD_ID)]
    assert "order" in (plan[0].reason or "")
    apply_undo(due_steps(plan), root)
    assert made.read_text(encoding="utf-8") == "helper\n"


def test_changes_noted_at_once_in_one_journal_are_numbered_one_after_another(tmp_path: Path) -> None:
    """Item 2495 (the independent security review): two writers noting changes in one journal at once each read the
    journal the other left, under its lock, so no change is numbered twice and the copy of what was there before the
    first is the one kept."""
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    start: threading.Barrier = threading.Barrier(8)

    def note(number: int) -> None:
        start.wait()
        for turn in range(10):
            note_change(target, notes, f"{number}-{turn}\n".encode())

    writers: list[threading.Thread] = [threading.Thread(target=note, args=(number,)) for number in range(8)]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()
    entries = read_journal(run_journal(root, RUN_ID))
    assert [entry.seq for entry in entries] == list(range(80))
    assert [entry.seq for entry in entries if entry.backup] == [0]
    assert backup_path(run_journal(root, RUN_ID), 0).read_bytes() == b"one\n"


@pytest.mark.macos
def test_a_folder_the_run_made_that_cannot_be_looked_at_is_left_and_the_rest_reported(tmp_path: Path) -> None:
    """Item 2495 (the independent security review): a folder the run made whose permissions were taken away leaves its
    file a step that cannot be carried out, and is left by the folders' clean-up with why, once the other files were
    taken back, rather than stopping the outcome's report."""
    root: Path = tmp_path / "undo"
    work: Path = tmp_path / "work"
    work.mkdir()
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    atomic_write(work / "a" / "new.txt", "new\n", target)
    atomic_write(notes, "two\n", target)
    changes: list[RunChange] = _changes(root, (RUN_ID,))
    (work / "a").chmod(0o000)
    try:
        plan: list[UndoStep] = _plan(changes)
        assert sorted((Path(step.path).name, step.state) for step in plan) == [
            ("new.txt", "cannot"),
            ("notes.txt", "ready"),
        ]
        apply_undo(due_steps(plan), root)
        cleanup: FolderCleanup = remove_empty_dirs(created_dirs(changes))
    finally:
        (work / "a").chmod(0o700)
    assert notes.read_text(encoding="utf-8") == "one\n"
    assert cleanup.removed == ()
    assert [item.folder for item in cleanup.left] == [work / "a"]
    assert cleanup.left[0].reason != ""


@pytest.mark.macos
def test_a_file_that_cannot_be_read_is_one_step_that_cannot_be_taken_back(tmp_path: Path) -> None:
    """Item 2495: one changed file the owner made unreadable (``chmod 000``) is a step that cannot be carried out, with
    why; the other files of the run are planned and taken back as ever."""
    root: Path = tmp_path / "undo"
    shut: Path = tmp_path / "shut.txt"
    notes: Path = tmp_path / "notes.txt"
    shut.write_text("one\n", encoding="utf-8")
    notes.write_text("one\n", encoding="utf-8")
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    atomic_write(shut, "two\n", target)
    atomic_write(notes, "two\n", target)
    shut.chmod(0o000)
    try:
        plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
        assert [(step.path, step.state) for step in plan] == [(str(notes), "ready"), (str(shut), "cannot")]
        assert "cannot be looked at" in (plan[1].reason or "")
        apply_undo(due_steps(plan), root)
    finally:
        shut.chmod(0o600)
    assert notes.read_text(encoding="utf-8") == "one\n"
    assert shut.read_text(encoding="utf-8") == "two\n"


@pytest.mark.macos
def test_a_copy_that_is_not_the_one_noted_is_not_written_back(tmp_path: Path) -> None:
    root: Path = tmp_path / "undo"
    notes: Path = tmp_path / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    atomic_write(notes, "two\n", _target(root, RUN_ID, MIB, MIB))
    backup_path(run_journal(root, RUN_ID), 0).write_bytes(b"forged\n")
    with pytest.raises(UndoError, match="a change could not be taken back"):
        apply_undo(due_steps(_plan(_changes(root, (RUN_ID,)))), root)
    assert notes.read_text(encoding="utf-8") == "two\n"


@pytest.mark.macos
def test_a_link_that_came_above_a_changed_file_is_not_followed(tmp_path: Path) -> None:
    """Item 350: the tools note a path with its links resolved, so a folder above it that is a link now came since.
    Taking the change back through it would put the file back, or delete it, in the folder the link names; the step
    cannot be taken, even with force, and a link that comes after the plan was made is refused when it is carried
    out."""
    root: Path = tmp_path / "undo"
    work: Path = tmp_path / "work"
    elsewhere: Path = tmp_path / "elsewhere"
    work.mkdir()
    elsewhere.mkdir()
    made: Path = work / "project" / "config"
    atomic_write(made, "made by the run\n", _target(root, RUN_ID, MIB, MIB))
    # The folder is moved away and a link to another folder, holding a file of that name, put in its place.
    (work / "project").rename(tmp_path / "moved")
    (elsewhere / "config").write_text("made by the run\n", encoding="utf-8")
    (work / "project").symlink_to(elsewhere, target_is_directory=True)
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert [(step.state, step.action) for step in plan] == [("cannot", "delete")]
    assert plan[0].reason is not None and "link" in plan[0].reason
    assert forced_steps(plan) == []
    # A plan made before the link came is refused when it is carried out.
    with pytest.raises(UndoError, match="link"):
        apply_undo([plan[0].model_copy(update={"state": "ready"})], root)
    assert (elsewhere / "config").read_text(encoding="utf-8") == "made by the run\n"


@pytest.mark.macos
def test_a_link_that_comes_between_the_check_and_the_write_is_not_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The security review of item 681: the link may come after the step looked at the path and before it acts; the
    folder is opened with no link followed, so neither the delete nor the write-back reaches the folder the link
    names."""
    root: Path = tmp_path / "undo"
    work: Path = tmp_path / "work"
    elsewhere: Path = tmp_path / "elsewhere"
    work.mkdir()
    elsewhere.mkdir()
    made: Path = work / "project" / "config"
    atomic_write(made, "made by the run\n", _target(root, RUN_ID, MIB, MIB))
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    (work / "project").rename(tmp_path / "moved")
    (elsewhere / "config").write_text("the owner's\n", encoding="utf-8")
    (work / "project").symlink_to(elsewhere, target_is_directory=True)
    monkeypatch.setattr(restore, "_linked_above", lambda path: False)
    with pytest.raises(UndoError):
        apply_undo(due_steps(plan), root)
    assert (elsewhere / "config").read_text(encoding="utf-8") == "the owner's\n"


@pytest.mark.macos
def test_a_folder_the_run_made_below_a_link_that_came_since_is_not_removed(tmp_path: Path) -> None:
    """Item 350: the empty folders a run made are removed when its changes are taken back, but not one that a link
    above it now puts in another folder."""
    root: Path = tmp_path / "undo"
    work: Path = tmp_path / "work"
    elsewhere: Path = tmp_path / "elsewhere"
    work.mkdir()
    (elsewhere / "b").mkdir(parents=True)
    atomic_write(work / "a" / "b" / "new.txt", "new\n", _target(root, RUN_ID, MIB, MIB))
    changes: list[RunChange] = _changes(root, (RUN_ID,))
    shutil.rmtree(work / "a")
    (work / "a").symlink_to(elsewhere, target_is_directory=True)
    assert remove_empty_dirs(created_dirs(changes)) == FolderCleanup(removed=(), left=())
    assert (elsewhere / "b").is_dir()


def _volume_ignores_case(folder: Path) -> bool:
    """Whether the file system of ``folder`` keeps the case of a name but does not tell two cases apart (a Mac's
    default)."""
    probe: Path = folder / "case-probe"
    probe.write_text(".", encoding="utf-8")
    try:
        return (folder / "CASE-PROBE").exists()
    finally:
        probe.unlink()


@pytest.mark.macos
def test_a_file_named_in_another_letter_case_has_one_history_and_goes_back_to_what_it_was(tmp_path: Path) -> None:
    """Item 561: ``doc.txt`` and ``DOC.TXT`` are one file where the volume does not tell case apart, and the journal
    knew it by the spelling it was given: the second spelling had a history of its own, whose "before" was the first
    change's result, so taking the run back put back v1 and called the other spelling a conflict."""
    if not _volume_ignores_case(tmp_path):
        pytest.skip("this volume tells letter case apart: doc.txt and DOC.TXT are two files here")
    root: Path = tmp_path / "undo"
    work: Path = tmp_path / "work"
    work.mkdir()
    doc: Path = work / "doc.txt"
    doc.write_text("original\n", encoding="utf-8")
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    atomic_write(doc, "v1\n", target)
    atomic_write(work / "DOC.TXT", "v2\n", target)
    atomic_write(work / "Doc.Txt", "v3\n", target)
    entries = read_journal(run_journal(root, RUN_ID))
    # One spelling, the one the folder holds, and only the first change keeps a copy.
    assert [(entry.path, entry.backup) for entry in entries] == [(str(doc), True), (str(doc), False), (str(doc), False)]
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert [(Path(step.path).name, step.state, step.changes) for step in plan] == [("doc.txt", "ready", 3)]
    apply_undo(due_steps(plan), root)
    assert doc.read_text(encoding="utf-8") == "original\n"


@pytest.mark.macos
def test_a_file_made_in_one_letter_case_and_changed_in_another_is_known_by_the_case_it_was_made_in(
    tmp_path: Path,
) -> None:
    if not _volume_ignores_case(tmp_path):
        pytest.skip("this volume tells letter case apart: doc.txt and DOC.TXT are two files here")
    root: Path = tmp_path / "undo"
    work: Path = tmp_path / "work"
    work.mkdir()
    target: JournalTarget = _target(root, RUN_ID, MIB, MIB)
    atomic_write(work / "Report.txt", "made\n", target)
    atomic_write(work / "report.txt", "changed\n", target)
    paths: list[str] = [entry.path for entry in read_journal(run_journal(root, RUN_ID))]
    assert paths == [str(work / "Report.txt")] * 2
    plan: list[UndoStep] = _plan(_changes(root, (RUN_ID,)))
    assert [(step.state, step.action, step.changes) for step in plan] == [("ready", "delete", 2)]


def _journal_entry(existed: bool, backup: bool, before: str | None, skipped: str | None = None) -> JournalEntry:
    return JournalEntry(
        seq=0,
        ts=1_000.0,
        tool="write_file",
        path="/w/notes.txt",
        existed=existed,
        mode=0o644 if existed else None,
        backup=backup,
        before=before,
        copied=4 if backup else 0,
        skipped=skipped,
        created_dirs=(),
        after="after-sha",
        size=4,
    )


def test_blocked_reason_reports_folder_linked_and_unreadable_states() -> None:
    unreadable: FileState = FileState(kind="unreadable", digest=None, error="Permission denied")
    expected: str = "it cannot be looked at now, so what it holds is not known: Permission denied"
    assert restore._blocked_reason(FileState(kind="folder", digest=None)) == "a folder is there now"
    assert restore._blocked_reason(FileState(kind="linked", digest=None)) == restore._LINKED_REASON
    assert restore._blocked_reason(unreadable) == expected
    assert restore._blocked_reason(FileState(kind="absent", digest=None)) is None
    assert restore._blocked_reason(FileState(kind="file", digest="abc")) is None
    assert restore._blocked_reason(FileState(kind="other", digest=None)) is None


def test_created_verdict_covers_absent_matching_and_changed_paths() -> None:
    changed: tuple[str, str] = ("conflict", "it changed after the run's last change to it")
    assert restore._created_verdict("after-sha", FileState(kind="absent", digest=None)) == ("as_before", None)
    assert restore._created_verdict("after-sha", FileState(kind="file", digest="after-sha")) == ("ready", None)
    assert restore._created_verdict("after-sha", FileState(kind="file", digest="other-sha")) == changed
    assert restore._created_verdict("after-sha", FileState(kind="other", digest=None)) == changed


def test_existing_verdict_covers_unbacked_restored_ready_deleted_and_changed_paths() -> None:
    unbacked: JournalEntry = _journal_entry(True, False, None, skipped="too large")
    backed: JournalEntry = _journal_entry(True, True, "before-sha")
    now_after: FileState = FileState(kind="file", digest="after-sha")
    now_before: FileState = FileState(kind="file", digest="before-sha")
    now_absent: FileState = FileState(kind="absent", digest=None)
    now_other: FileState = FileState(kind="other", digest=None)
    now_folder: FileState = FileState(kind="folder", digest=None)
    no_copy: tuple[str, str] = ("cannot", "no copy of it was kept: too large")
    deleted: tuple[str, str] = ("conflict", "it was deleted after the run's last change to it")
    changed: tuple[str, str] = ("conflict", "it changed after the run's last change to it")
    folder_blocked: tuple[str, str] = ("cannot", "a folder is there now")
    assert restore._existing_verdict(unbacked, "after-sha", now_after) == no_copy
    assert restore._existing_verdict(backed, "after-sha", now_before) == ("as_before", None)
    assert restore._existing_verdict(backed, "after-sha", now_after) == ("ready", None)
    assert restore._existing_verdict(backed, "after-sha", now_absent) == deleted
    assert restore._existing_verdict(backed, "after-sha", now_other) == changed
    assert restore._verdict(backed, "after-sha", now_folder) == folder_blocked
