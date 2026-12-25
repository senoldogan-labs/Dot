"""The models Dot stores as JSON, and the schema of each as a file that is checked in (item 2698).

On 2026-12-06 item 2653 removed ``routines`` from the ``Literal`` of ``OverloadKind``
(:mod:`dotagent.agent.team_load`), a model the team review keeps in the store's ``kv`` table and reads back with
``TeamReviewState.model_validate_json``: the owner's stored review then failed to load on every tick, until the review
accepted the old value again (PR #1841, ``GONE_REASON_KINDS``). A ``Literal`` is a promise to every row written before
it as much as to the code that writes it now, so the promise is checked here: :data:`STORED` names every pydantic model
whose JSON Dot writes and reads back, :func:`render_stored_schemas` renders each one's JSON schema, and
``tests/unit/test_stored_schemas.py`` compares it with ``tests/fixtures/stored_schemas/``. A change that removes an
accepted value (a ``Literal`` member, an enum value, a field, a union branch, a type, or that adds a constraint or a
required field with no default) fails with the model, where it is kept and the value that was lost, and says to accept
the old value on read or migrate the data before the snapshot is written again.

The files are written by ``uv run python scripts/stored_schemas.py``, as the prompt surface is by
``scripts/prompt_surface.py`` (item 1858): a change to a stored shape is committed with its snapshot, so the review
reads it as a diff, and an added value is safe once the snapshot is written again.

What is in the list: a model whose ``model_dump_json`` (or ``TypeAdapter.dump_json``) output Dot writes somewhere it
reads back with ``model_validate_json`` (or ``TypeAdapter.validate_json``) - a key of the store's ``kv`` table, a JSON
column of one of its tables, or a file in Dot's home - and a model kept inside one of those (a question's options in
its ``args``, the routing of a queued message in its ``target``). What is not: a model of a provider's answer, a page,
a log line or a process's one-off message (read but never written by Dot as state), and a record whose columns are
SQLite's, not JSON.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, TypeAdapter

from dotagent.agent.attachments import StoredAttachment
from dotagent.agent.context_parts import ContextParts
from dotagent.agent.handover import ChatSession
from dotagent.agent.helper_reports import DetachedHelper
from dotagent.agent.kept_ends import KeptEnd
from dotagent.agent.lanes import RoutedMessage
from dotagent.agent.plan_limit_resumes import PlanLimitResumes
from dotagent.agent.playbooks import PlaybookMeta
from dotagent.agent.prompt_pin import PromptPin
from dotagent.agent.questions import QuestionOption
from dotagent.agent.task_results import UntoldTaskResult
from dotagent.agent.team_review import TeamReviewState
from dotagent.browser.job_replay import JobRecording
from dotagent.browser.site_action_store import AuditLine
from dotagent.browser.site_actions import SiteAction
from dotagent.channels.handles import ImessageState
from dotagent.channels.imessage import SentLog, SentPictures
from dotagent.channels.seen import SeenCommand
from dotagent.claude_code.models import PlanModels
from dotagent.core.types import JsonObject
from dotagent.evals.results import EvalReport
from dotagent.help.added import AddedServers
from dotagent.help.elsewhere import SkillCopy
from dotagent.llm.pricing import PriceBook
from dotagent.mcp.connected import ConnectedServers
from dotagent.mcp.signin import StoredSignIn
from dotagent.memory.service import OwnerSection
from dotagent.notify.settings import PushSettings
from dotagent.oauth.accounts import PendingRevoke
from dotagent.oauth.tokens import Account, Tokens
from dotagent.payments.keys import KeysFile
from dotagent.payments.proof import PaymentProof
from dotagent.phone.access import KeptReports
from dotagent.plugins.approval import PluginApprovals
from dotagent.plugins.gallery import GalleryMarker
from dotagent.plugins.scout_types import ScoutState
from dotagent.pr_review.model import ReviewState
from dotagent.proactive.brief import BriefState
from dotagent.proactive.checkin import CheckinState
from dotagent.proactive.defaults import Given
from dotagent.proactive.todos import InitiativeState
from dotagent.proactive.watchers import Book as WatchersBook
from dotagent.process_groups import GroupRecord
from dotagent.repair.problems import Book
from dotagent.restart_flag import RestartFlag
from dotagent.scheduler.daily_slots import DailyWindow
from dotagent.scheduler.failures import FiringFailures
from dotagent.scheduler.idle import IdleState
from dotagent.scheduler.notes import ScheduleNotes
from dotagent.scheduler.recovery import ScheduleRetries
from dotagent.scheduler.watch import WatchState
from dotagent.server.phone_metrics import _Kept
from dotagent.store.daily import DailyMetric
from dotagent.store.models import (
    AgentLook,
    ChatChoices,
    DraftMailbox,
    FollowUpOf,
    MemoryRecord,
    MergedSource,
    ModeAudit,
    OwnerWord,
    RunMade,
    RunPicks,
    ScheduleCommand,
)
from dotagent.undo.journal import JournalEntry
from dotagent.updates.state import UpdatesState
from dotagent.vault.saved_keys import SavedKey
from dotagent.watchdog import WatchdogState

# The folder of the checked-in files, from the repository's root.
SNAPSHOT_DIR: Path = Path("tests") / "fixtures" / "stored_schemas"


@dataclass(frozen=True, slots=True)
class Stored:
    """One stored document: its snapshot's name, the model the failure names, where Dot keeps it, and the model class
    (or :class:`~pydantic.TypeAdapter` of the list or tuple around one)."""

    name: str
    model: str
    where: str
    shape: type[BaseModel] | TypeAdapter[Any]

    def schema(self) -> JsonObject:
        """The JSON schema of the model, as pydantic renders it."""
        if isinstance(self.shape, TypeAdapter):
            return cast(JsonObject, self.shape.json_schema())
        return self.shape.model_json_schema()


# The models, grouped by where Dot keeps them. A model added to a place below joins this list in the commit that adds
# it: an unlisted model is a shape no snapshot protects.
STORED: tuple[Stored, ...] = (
    # The store's JSON columns, read back with model_validate_json or a TypeAdapter.
    Stored("chat_choices", "ChatChoices", "the `choices` column of `threads`", ChatChoices),
    Stored("draft_mailbox", "DraftMailbox", "the `mailbox` column of `drafts`", DraftMailbox),
    Stored("follow_up_of", "FollowUpOf", "the `follow_up` column of `queued_messages`", FollowUpOf),
    Stored(
        "merged_source", "MergedSource", "the `merged_from` column of `memories`", TypeAdapter(tuple[MergedSource, ...])
    ),
    Stored("memory_record", "MemoryRecord", "the `note` column of `memory_trash`", MemoryRecord),
    Stored("mode_audit", "ModeAudit", "the `mode_audit` column of `runs` and a queued message's audit key", ModeAudit),
    Stored(
        "question_option",
        "QuestionOption",
        "the `args` of a question kept for the owner (the store's `approvals` table)",
        QuestionOption,
    ),
    Stored("payment_proof", "PaymentProof", "the `payment_proof` column of `approvals`", PaymentProof),
    Stored("routed_message", "RoutedMessage", "the `target` of a queued message after `routed:`", RoutedMessage),
    Stored("owner_word", "OwnerWord", "the `owner_words` column of `runs`", TypeAdapter(tuple[OwnerWord, ...])),
    Stored("run_made", "RunMade", "the `made_by_run` column of `schedules`", RunMade),
    Stored("run_picks", "RunPicks", "the `picks` column of `queued_messages`", RunPicks),
    Stored("schedule_command", "ScheduleCommand", "the `command` column of `schedules`", ScheduleCommand),
    Stored(
        "context_parts",
        "ContextParts",
        "the data of a run's `context_parts` event",
        ContextParts,
    ),
    Stored("kept_end", "KeptEnd", "the `<run id>.json` files under `run-ends`", KeptEnd),
    # The store's kv table, read back by the daemon.
    Stored("daily_window", "DailyWindow", "the scheduler.daily.* maintenance windows in the kv table", DailyWindow),
    Stored("agent_look", "AgentLook", "the `look:dot` key of the store's kv table", AgentLook),
    Stored("team_review_state", "TeamReviewState", "the `team_review` key of the store's kv table", TeamReviewState),
    Stored("prompt_pin", "PromptPin", "the `prompt_pin:<thread id>` keys of the store's kv table", PromptPin),
    Stored(
        "initiative_state", "InitiativeState", "the `proactive.initiative` key of the store's kv table", InitiativeState
    ),
    Stored("brief_state", "BriefState", "the `proactive.brief` key of the store's kv table", BriefState),
    Stored("checkin_state", "CheckinState", "the `proactive.checkin` key of the store's kv table", CheckinState),
    Stored("proactive_defaults", "Given", "the `proactive.defaults` key of the store's kv table", Given),
    Stored("watchers_book", "Book", "the `proactive.watchers` key of the store's kv table", WatchersBook),
    Stored("push_settings", "PushSettings", "the `phone.push.<phone id>` keys of the store's kv table", PushSettings),
    Stored(
        "detached_helper",
        "DetachedHelper",
        "the `detached_helpers` key of the store's kv table",
        TypeAdapter(list[DetachedHelper]),
    ),
    Stored("plan_limit_resumes", "PlanLimitResumes", "the `plan_limit_resumes` kv key", PlanLimitResumes),
    Stored(
        "untold_task_result",
        "UntoldTaskResult",
        "the `task_results_untold` key of the store's kv table",
        TypeAdapter(list[UntoldTaskResult]),
    ),
    Stored("watch_state", "WatchState", "the `scheduler.watch.<id>` keys of the store's kv table", WatchState),
    Stored("idle_state", "IdleState", "the `scheduler.idle.<id>` keys of the store's kv table", IdleState),
    Stored(
        "schedule_retries", "ScheduleRetries", "the `schedule_retries` key of the store's kv table", ScheduleRetries
    ),
    Stored("firing_failures", "FiringFailures", "the `schedule_failures` key of the store's kv table", FiringFailures),
    Stored("schedule_notes", "ScheduleNotes", "the `schedule_notes` key of the store's kv table", ScheduleNotes),
    Stored("imessage_state", "ImessageState", "the `channels.imessage` key of the store's kv table", ImessageState),
    Stored(
        "seen_command",
        "SeenCommand",
        "the `channels.imessage.command`, `channels.imessage.reading` and `channels.imessage.lost` keys of the store's "
        "kv table",
        SeenCommand,
    ),
    Stored("sent_log", "SentLog", "the `imessage.sent` key of the store's kv table", SentLog),
    Stored("sent_pictures", "SentPictures", "the `imessage.pictures` key of the store's kv table", SentPictures),
    Stored("owner_section", "OwnerSection", "the `owner.section` key of the store's kv table", OwnerSection),
    Stored("restart_flag", "RestartFlag", "the `service.restart_pending` key of the store's kv table", RestartFlag),
    Stored("repair_book", "Book", "the `repair.book` key of the store's kv table", Book),
    Stored("scout_state", "ScoutState", "the `plugins.scout` key of the store's kv table", ScoutState),
    Stored(
        "phone_metrics", "PhoneReports", "the `phone.metrics.<phone id>` key of the store's kv table (`_Kept`)", _Kept
    ),
    Stored(
        "oauth_accounts",
        "Account",
        "the `oauth.accounts` key of the store's kv table",
        TypeAdapter(list[Account]),
    ),
    Stored(
        "oauth_pending_revokes",
        "PendingRevoke",
        "the `oauth.pending_revokes` key of the store's kv table",
        TypeAdapter(list[PendingRevoke]),
    ),
    Stored("oauth_tokens", "Tokens", "the login Keychain's item of a signed-in account", Tokens),
    Stored("saved_keys", "SavedKey", "the `vault.saved_keys` key of the store's kv table", TypeAdapter(list[SavedKey])),
    # The files Dot writes in its home and reads back.
    Stored("added_servers", "AddedServers", "the `added-servers.json` file in Dot's home", AddedServers),
    Stored(
        "skill_copy",
        "SkillCopy",
        "the `.added-elsewhere.json` marker of a skill copied from another agent",
        SkillCopy,
    ),
    Stored("payment_keys", "KeysFile", "the `payment_keys.json` file in Dot's home", KeysFile),
    Stored("connected_servers", "ConnectedServers", "the connected-servers record in Dot's home", ConnectedServers),
    Stored("plugin_approvals", "PluginApprovals", "the `plugin-servers.json` file in Dot's home", PluginApprovals),
    Stored("stored_sign_in", "StoredSignIn", "the MCP sign-in files under Dot's home", StoredSignIn),
    Stored("updates_state", "UpdatesState", "the `updates/state.json` file in Dot's home", UpdatesState),
    Stored("watchdog_state", "WatchdogState", "the `watchdog.json` file in Dot's home", WatchdogState),
    Stored("process_group", "GroupRecord", "a process group's record under Dot's home", GroupRecord),
    Stored("site_action", "SiteAction", "a version file under `<home>/site-actions/`", SiteAction),
    Stored("site_action_audit_line", "AuditLine", "the `audit.jsonl` beside a site action", AuditLine),
    Stored("job_recording", "JobRecording", "`recording.json` of a schedule under `<home>/job-replays/`", JobRecording),
    Stored("undo_journal_entry", "JournalEntry", "the undo journal (`journal.jsonl`) of a run", JournalEntry),
    Stored("daily_metric", "DailyMetric", "the daily metrics file (`metrics.jsonl`)", DailyMetric),
    Stored("price_book", "PriceBook", "the `prices.json` file in Dot's home", PriceBook),
    Stored("eval_report", "EvalReport", "an eval report's JSON file", EvalReport),
    Stored("playbook_meta", "PlaybookMeta", "a learned skill's `playbook.json` file", PlaybookMeta),
    Stored("plan_models", "PlanModels", "the `claude-code/models.json` file in Dot's home", PlanModels),
    Stored("chat_session", "ChatSession", "a chat's Claude Code session file in Dot's home", ChatSession),
    Stored(
        "stored_attachment",
        "StoredAttachment",
        "an upload's `meta.json` beside its file in the workspace",
        StoredAttachment,
    ),
    Stored("kept_reports", "KeptReports", "the `phone_access.json` file in Dot's home", KeptReports),
    Stored("review_state", "ReviewState", "the `pr_review/state.json` file in Dot's home", ReviewState),
    Stored("gallery_marker", "GalleryMarker", "a plugin's `gallery.json` marker", GalleryMarker),
)


def render_stored_schemas() -> dict[str, str]:
    """The snapshot files by name: each model's JSON schema, sorted and indented, so that the same code renders the
    same file anywhere."""
    return {
        f"{stored.name}.json": json.dumps(stored.schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        for stored in STORED
    }


def stale_files(folder: Path, rendered: dict[str, str]) -> list[str]:
    """The names of ``rendered`` that ``folder`` lacks or holds otherwise, and of the files it holds that are not
    rendered any more."""
    kept: set[str] = {path.name for path in folder.iterdir()} if folder.is_dir() else set()
    differing: list[str] = [
        name
        for name, text in rendered.items()
        if name not in kept or (folder / name).read_text(encoding="utf-8") != text
    ]
    return sorted([*differing, *(kept - set(rendered))])


def write_schemas(folder: Path, rendered: dict[str, str]) -> None:
    """Write ``rendered`` into ``folder``, removing the files it holds that are not rendered any more."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.iterdir():
        if path.name not in rendered:
            path.unlink()
    for name, text in rendered.items():
        (folder / name).write_text(text, encoding="utf-8")


# The keywords pydantic writes for a constraint, by the direction of a change that narrows what a value may be.
_NARROWING_MAX: tuple[str, ...] = ("maxLength", "maxItems", "maxProperties", "maximum", "exclusiveMaximum")
_NARROWING_MIN: tuple[str, ...] = ("minLength", "minItems", "minProperties", "minimum", "exclusiveMinimum")
_NARROWING_OTHER: tuple[str, ...] = ("pattern", "multipleOf", "uniqueItems", "format")
# The keywords that say what a schema accepts at all; one with none of them accepts any value.
_ACCEPTANCE: tuple[str, ...] = ("type", "enum", "const", "$ref", "anyOf", "oneOf", "allOf")


def _value(value: object) -> str:
    """A value as a failure message writes it: a string quoted the Python way, anything else as JSON."""
    return repr(value) if isinstance(value, str) else json.dumps(value, sort_keys=True)


def _ref_name(ref: object) -> str:
    """The model a ``$ref`` names, as pydantic writes it (``#/$defs/Name``)."""
    return str(ref).rsplit("/", 1)[-1]


def _branch(branch: object) -> str:
    """What a branch of a union accepts, in a few words."""
    if isinstance(branch, dict):
        if "$ref" in branch:
            return _ref_name(branch["$ref"])
        if "const" in branch:
            return _value(branch["const"])
        if "type" in branch and not isinstance(branch["type"], list):
            return str(branch["type"])
        if "enum" in branch and isinstance(branch["enum"], list):
            return "one of " + ", ".join(_value(member) for member in branch["enum"])
    return json.dumps(branch, sort_keys=True)


def _accepted_values(schema: dict[str, Any]) -> list[object] | None:
    """The values a ``Literal`` or an enum accepts, as pydantic writes them: an ``enum`` list, or a one-member
    ``Literal`` as a ``const``. ``None`` for a schema that does not name them."""
    values: object = schema.get("enum")
    if isinstance(values, list):
        return list(values)
    return [schema["const"]] if "const" in schema else None


def _type_names(value: object) -> set[str]:
    """The names a schema's ``type`` accepts, one or in a list."""
    if isinstance(value, str):
        return {value}
    return {str(one) for one in value} if isinstance(value, list) else set()


def _json_type(value: object) -> str:
    """The name JSON Schema gives the type of ``value``."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, list):
        return "array"
    return "object" if isinstance(value, dict) else ""


def _accepts_value(schema: object, value: object) -> bool:
    """Whether ``schema`` accepts ``value``: its ``const``, its ``enum``, or its ``type``. A branch that says less is
    read as not accepting it, which reports a value no snapshot names rather than hiding one."""
    if not isinstance(schema, dict):
        return False
    if "const" in schema:
        return bool(schema["const"] == value)
    values: object = schema.get("enum")
    if isinstance(values, list):
        return value in values
    kinds: set[str] = _type_names(schema.get("type"))
    return _json_type(value) in kinds or (kinds == {"number"} and _json_type(value) == "integer")


def _branch_key(schema: object) -> tuple[str, str]:
    """What kind of branch a branch is, so that a narrowed one is compared with the one it narrows: its ref, the values
    it names, its one type, or the branch whole."""
    if not isinstance(schema, dict):
        return ("schema", json.dumps(schema, sort_keys=True))
    if "$ref" in schema:
        return ("ref", _ref_name(schema["$ref"]))
    if "const" in schema or isinstance(schema.get("enum"), list):
        return ("values", "")
    kinds: set[str] = _type_names(schema.get("type"))
    # A JSON number accepts every integer, so a branch that says one is the branch the other narrows.
    normalized: set[str] = {"number" if one == "integer" else one for one in kinds}
    return (
        ("type", next(iter(normalized)))
        if len(normalized) == 1
        else (("types", "|".join(sorted(normalized))) if normalized else ("schema", json.dumps(schema, sort_keys=True)))
    )


def _named(schema: dict[str, Any]) -> bool:
    """Whether a schema names what it accepts at all; one without any of :data:`_ACCEPTANCE` accepts any value."""
    return any(key in schema for key in _ACCEPTANCE)


def _names_ref(schema: dict[str, Any], ref: str) -> bool:
    """Whether ``schema``, or a branch of one of its unions, is the ``ref`` itself."""
    if schema.get("$ref") == ref:
        return True
    for keyword in ("anyOf", "oneOf", "allOf"):
        branches: object = schema.get(keyword)
        if isinstance(branches, list) and any(
            isinstance(branch, dict) and branch.get("$ref") == ref for branch in branches
        ):
            return True
    return False


def _definitions(schema: JsonObject) -> dict[str, Any]:
    """The definitions a schema's refs name, from ``$defs`` or ``definitions``."""
    found: dict[str, Any] = {}
    for key in ("$defs", "definitions"):
        defs: object = schema.get(key)
        if isinstance(defs, dict):
            found.update(cast(dict[str, Any], defs))
    return found


@dataclass(frozen=True, slots=True)
class _Refs:
    """The definitions of both schemas, so that a ref one side introduces can be read on the other."""

    before: dict[str, Any]
    after: dict[str, Any]


def _target(ref: object, defs: dict[str, Any], seen: frozenset[str]) -> dict[str, Any] | None:
    """The schema ``ref`` names in ``defs``, ``None`` when it names none or one already being read."""
    if not isinstance(ref, str):
        return None
    name: str = _ref_name(ref)
    target: object = defs.get(name)
    return cast(dict[str, Any], target) if name not in seen and isinstance(target, dict) else None


def removed_values(before: JsonObject, after: JsonObject, model: str) -> list[str]:
    """What ``after`` no longer accepts that ``before`` did, each as a line naming the model and the value: a
    ``Literal`` member or enum value, a field, a union branch, a type or a ``$ref``, a value a type allowed before, a
    new constraint, a closed object, or a new required field that a stored document written before it lacks. Empty when
    the change only adds or widens."""
    found: list[str] = []
    _compare(before, after, model, found, _Refs(_definitions(before), _definitions(after)), frozenset())
    return found


def _unfolded_ref(
    before: dict[str, Any],
    after: dict[str, Any],
    refs: _Refs,
    seen: frozenset[str],
) -> tuple[dict[str, Any], dict[str, Any], frozenset[str]] | None:
    """When one side is a ``$ref`` and the other is inline, unfold the ``$ref`` to compare its target."""
    old_ref: object = before.get("$ref")
    new_ref: object = after.get("$ref")
    if not isinstance(old_ref, str) and isinstance(new_ref, str):
        # A field that becomes a model: read the model it names against what the field held before.
        target: dict[str, Any] | None = _target(new_ref, refs.after, seen)
        if target is not None:
            return before, target, seen | {_ref_name(new_ref)}
    elif isinstance(old_ref, str) and not isinstance(new_ref, str) and not _names_ref(after, old_ref):
        # A field that was a model and is written out now: read the model it was against what it is.
        target = _target(old_ref, refs.before, seen)
        if target is not None:
            return target, after, seen | {_ref_name(old_ref)}
    return None


def _lost_values(before: dict[str, Any], after: dict[str, Any], where: str) -> list[str]:
    """Values of an ``enum`` or ``const`` that ``after`` drops, or a ``type`` narrowed to fixed values."""
    old_values: list[object] | None = _accepted_values(before)
    new_values: list[object] | None = _accepted_values(after)
    if old_values is not None and new_values is not None:
        return [f"{where} no longer accepts the value {_value(one)}" for one in old_values if one not in new_values]
    if old_values is None and new_values is not None:
        old_types: set[str] = _type_names(before.get("type"))
        if old_types:
            kinds: str = " or ".join(sorted(old_types))
            allowed: str = ", ".join(_value(member) for member in new_values)
            return [f"{where} is narrower: it accepted any {kinds}, now only {allowed}"]
    return []


def _lost_ref_or_types(before: dict[str, Any], after: dict[str, Any], where: str) -> list[str]:
    """A ``$ref`` or ``type`` that ``before`` accepted and ``after`` no longer does."""
    found: list[str] = []
    old_ref: object = before.get("$ref")
    new_ref: object = after.get("$ref")
    if isinstance(old_ref, str) and old_ref != new_ref and not _names_ref(after, old_ref) and _named(after):
        now: str = f" (it now accepts {_ref_name(new_ref)})" if isinstance(new_ref, str) else ""
        found.append(f"{where} no longer accepts {_ref_name(old_ref)}{now}")
    old_types: set[str] = _type_names(before.get("type"))
    new_types: set[str] = _type_names(after.get("type"))
    if old_types and new_types:
        lost: set[str] = old_types - new_types
        # A JSON number is every number, the integers among them.
        if "number" in new_types:
            lost.discard("integer")
        found.extend(f"{where} no longer accepts the type {one}" for one in sorted(lost))
    return found


def _compare_properties(
    before: dict[str, Any],
    after: dict[str, Any],
    where: str,
    found: list[str],
    refs: _Refs,
    seen: frozenset[str],
) -> None:
    """Compare ``properties``: fields ``after`` drops, then each shared field's schema."""
    old_properties: object = before.get("properties")
    new_properties: object = after.get("properties")
    if not isinstance(old_properties, dict) or not isinstance(new_properties, dict):
        return
    found.extend(f"{where} no longer has the field {name!r}" for name in old_properties if name not in new_properties)
    for name, schema in old_properties.items():
        if name in new_properties:
            _compare(schema, new_properties[name], f"{where}.{name}", found, refs, seen)


def _new_required_fields(before: dict[str, Any], after: dict[str, Any], where: str) -> list[str]:
    """Required fields ``after`` adds with no ``default``, which a stored document written before it lacks."""
    new_required: object = after.get("required")
    if not isinstance(new_required, list):
        return []
    old_required: object = before.get("required")
    new_properties: object = after.get("properties")
    was: set[str] = {str(name) for name in old_required} if isinstance(old_required, list) else set()
    found: list[str] = []
    for name in new_required:
        if str(name) in was:
            continue
        field: object = new_properties.get(str(name)) if isinstance(new_properties, dict) else None
        if isinstance(field, dict) and "default" in field:
            continue
        found.append(f"{where} has a new required field {name!r}, which a stored document written before it lacks")
    return found


def _compare_extra_properties(
    before: dict[str, Any],
    after: dict[str, Any],
    where: str,
    found: list[str],
    refs: _Refs,
    seen: frozenset[str],
) -> None:
    """Compare ``additionalProperties``: closed objects and narrowed extra-field schemas."""
    old_extra: object = before.get("additionalProperties")
    new_extra: object = after.get("additionalProperties")
    if new_extra is False and old_extra is not False:
        found.append(f"{where} no longer accepts fields it does not name")
    elif isinstance(new_extra, dict):
        if isinstance(old_extra, dict):
            _compare(old_extra, new_extra, where, found, refs, seen)
        elif (old_extra is None or old_extra is True) and _named(new_extra):
            found.append(f"{where} is narrower: extra fields must now be {_branch(new_extra)}")


def _item_pairs(before: dict[str, Any], after: dict[str, Any], where: str) -> list[tuple[object, object, str]]:
    """Paired item schemas from ``items`` and ``prefixItems``."""
    pairs: list[tuple[object, object, str]] = []
    for key in ("items", "prefixItems"):
        old_items: object = before.get(key)
        new_items: object = after.get(key)
        if isinstance(old_items, list) and isinstance(new_items, list):
            pairs.extend((one, other, where) for one, other in zip(old_items, new_items, strict=False))
        elif isinstance(old_items, dict) and isinstance(new_items, dict):
            pairs.append((old_items, new_items, where))
    return pairs


def _all_of_pairs(before: dict[str, Any], after: dict[str, Any], where: str) -> list[tuple[object, object, str]]:
    """Paired schemas from ``allOf``, or a one-branch ``allOf`` written out directly in ``after``."""
    old_all: object = before.get("allOf")
    new_all: object = after.get("allOf")
    if isinstance(old_all, list) and isinstance(new_all, list):
        return [(one, other, where) for one, other in zip(old_all, new_all, strict=False)]
    if isinstance(old_all, list) and len(old_all) == 1 and _branch_key(old_all[0]) == _branch_key(after):
        return [(old_all[0], after, where)]
    return []


def _definition_pairs(before: dict[str, Any], after: dict[str, Any]) -> list[tuple[object, object, str]]:
    """Paired schemas of definitions named in both ``$defs`` or ``definitions`` maps."""
    pairs: list[tuple[object, object, str]] = []
    for key in ("$defs", "definitions"):
        old_defs: object = before.get(key)
        new_defs: object = after.get(key)
        if isinstance(old_defs, dict) and isinstance(new_defs, dict):
            pairs.extend((schema, new_defs[name], str(name)) for name, schema in old_defs.items() if name in new_defs)
    return pairs


def _compare(before: object, after: object, where: str, found: list[str], refs: _Refs, seen: frozenset[str]) -> None:
    """Walk two JSON schemas side by side, adding what ``after`` no longer accepts to ``found``."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return
    if not _named(before) and _named(after):
        found.append(f"{where} accepted any value and now accepts only {_branch(after)}")
        return
    unfolded: tuple[dict[str, Any], dict[str, Any], frozenset[str]] | None = _unfolded_ref(before, after, refs, seen)
    if unfolded is not None:
        _compare(unfolded[0], unfolded[1], where, found, refs, unfolded[2])
        return
    found.extend(_lost_values(before, after, where))
    for keyword in ("anyOf", "oneOf"):
        _union(before, after, keyword, where, found, refs, seen)
    found.extend(_lost_ref_or_types(before, after, where))
    found.extend(_narrower(before, after, where))
    _compare_properties(before, after, where, found, refs, seen)
    found.extend(_new_required_fields(before, after, where))
    _compare_extra_properties(before, after, where, found, refs, seen)
    nested: list[tuple[object, object, str]] = [
        *_item_pairs(before, after, where),
        *_all_of_pairs(before, after, where),
        *_definition_pairs(before, after),
    ]
    for left, right, child_where in nested:
        _compare(left, right, child_where, found, refs, seen)


def _union(
    before: dict[str, Any],
    after: dict[str, Any],
    keyword: str,
    where: str,
    found: list[str],
    refs: _Refs,
    seen: frozenset[str],
) -> None:
    """What a union ``before`` accepted that ``after`` no longer does: a branch gone, or the branch it narrowed."""
    old_branches: object = before.get(keyword)
    if not isinstance(old_branches, list):
        return
    new_branches: object = after.get(keyword)
    candidates: list[object] = new_branches if isinstance(new_branches, list) else [after]
    for branch in old_branches:
        values: list[object] | None = _accepted_values(branch) if isinstance(branch, dict) else None
        if values is not None:
            lost: list[object] = [
                value for value in values if not any(_accepts_value(one, value) for one in candidates)
            ]
            if lost:
                found.extend(f"{where} no longer accepts the value {_value(value)}" for value in lost)
            continue
        key: tuple[str, str] = _branch_key(branch)
        same: list[object] = [one for one in candidates if _branch_key(one) == key]
        if len(same) == 1:
            _compare(branch, same[0], where, found, refs, seen)
            continue
        position: int = [one for one in old_branches if _branch_key(one) == key].index(branch)
        if position < len(same):
            # Two branches of the same shape: the one that narrows is the one in the same place.
            _compare(branch, same[position], where, found, refs, seen)
            continue
        found.append(f"{where} no longer accepts {_branch(branch)}")


def _narrower(before: dict[str, Any], after: dict[str, Any], where: str) -> list[str]:
    """The constraints ``after`` adds or tightens, which a value accepted before may now fail."""
    found: list[str] = []
    for key in (*_NARROWING_MAX, *_NARROWING_MIN):
        old: object = before.get(key)
        new: object = after.get(key)
        if isinstance(new, bool) or not isinstance(new, int | float):
            continue
        if isinstance(old, bool) or not isinstance(old, int | float):
            found.append(f"{where} is narrower: a new {key} of {new}")
        elif (key in _NARROWING_MAX and new < old) or (key in _NARROWING_MIN and new > old):
            found.append(f"{where} is narrower: {key} fell from {old} to {new}")
    for key in _NARROWING_OTHER:
        old = before.get(key)
        new = after.get(key)
        if new is not None and old != new:
            found.append(f"{where} is narrower: {'a new' if old is None else 'a changed'} {key} of {_value(new)}")
    return found
