"""The models Dot stores as JSON keep the values they accepted (item 2698).

``dotagent.store.stored_schemas`` names every pydantic model whose JSON Dot writes and reads back, and renders each
one's JSON schema into ``tests/fixtures/stored_schemas/``: a change to a stored shape fails here until
``uv run python scripts/stored_schemas.py`` writes the files again in the same pull request, so the review reads it as a
diff. What the failure says besides "stale" is what matters: a change that removes a value the schema accepted (a
``Literal`` member, an enum value, a field, a union branch, a type, or that adds a constraint or a required field with
no default) is not one to write down and go on with, since a stored row or file written by an older Dot holds that
value and will fail to load - as the owner's team review did after item 2653 removed ``routines`` from ``OverloadKind``
(PR #1841, ``GONE_REASON_KINDS``). The model must accept the old value on read or the stored data must be migrated, and
only then is the snapshot written again.
"""

import difflib
import json
from pathlib import Path

import pytest

from dotagent.core.types import JsonObject
from dotagent.store.stored_schemas import (
    SNAPSHOT_DIR,
    STORED,
    removed_values,
    render_stored_schemas,
    stale_files,
)

_FOLDER: Path = Path(__file__).resolve().parent.parent.parent / SNAPSHOT_DIR
_SHOWN_LINES: int = 120
_REMOVAL: str = (
    "A model Dot stores as JSON no longer accepts a value that data written by an older Dot holds, so a stored row or "
    "file would fail to load. Accept the old value on read (as GONE_REASON_KINDS does for the team review, PR #1841) "
    "or migrate the stored data, then run `uv run python scripts/stored_schemas.py` and commit "
    f"{SNAPSHOT_DIR} with the change; writing the snapshot again without either hides the break."
)
_CHANGE: str = (
    "The JSON schema of a model Dot stores changed; the check found no value it no longer accepts (a description, a "
    "title or another note beside the shape changed, or a value was added). Run `uv run python "
    f"scripts/stored_schemas.py`, read the diff, and commit {SNAPSHOT_DIR} with the change; a field an older stored "
    "document lacks must have a default."
)


def _shown(stale: list[str], rendered: dict[str, str]) -> list[str]:
    """The start of the diff of each stale snapshot, checked-in against rendered."""
    lines: list[str] = []
    for name in stale:
        kept: Path = _FOLDER / name
        before: list[str] = kept.read_text(encoding="utf-8").splitlines() if kept.exists() else []
        after: list[str] = rendered.get(name, "").splitlines()
        lines.extend(difflib.unified_diff(before, after, f"checked in/{name}", f"rendered/{name}", lineterm="", n=1))
    return lines[:_SHOWN_LINES]


def test_every_model_dot_stores_as_json_keeps_the_values_it_accepted() -> None:
    rendered: dict[str, str] = render_stored_schemas()
    stale: list[str] = stale_files(_FOLDER, rendered)
    if not stale:
        return
    broken: list[str] = []
    for stored in STORED:
        name: str = f"{stored.name}.json"
        kept: Path = _FOLDER / name
        if name not in rendered or not kept.exists():
            continue
        before: JsonObject = json.loads(kept.read_text(encoding="utf-8"))
        after: JsonObject = json.loads(rendered[name])
        broken.extend(
            f"  {stored.model} ({stored.where}): {lost}" for lost in removed_values(before, after, stored.model)
        )
    shown: list[str] = _shown(stale, rendered)
    if broken:
        pytest.fail(
            f"{_REMOVAL}\n\nWhat was removed:\n"
            + "\n".join(broken)
            + f"\n\nStale: {', '.join(stale)}\n"
            + "\n".join(shown)
        )
    pytest.fail(f"{_CHANGE}\n\nStale: {', '.join(stale)}\n" + "\n".join(shown))


def test_each_stored_model_has_its_own_snapshot() -> None:
    names: list[str] = [stored.name for stored in STORED]
    assert len(names) == len(set(names)), f"two stored models share a snapshot name: {names}"
    assert all(stored.where for stored in STORED), "a stored model does not say where Dot keeps it"


def test_a_removed_literal_member_names_the_model_and_the_value() -> None:
    before: JsonObject = {
        "title": "TeamReviewState",
        "type": "object",
        "properties": {"every": {"enum": ["off", "daily", "weekly"]}},
        "required": ["every"],
    }
    after: JsonObject = {
        "title": "TeamReviewState",
        "type": "object",
        "properties": {"every": {"enum": ["off", "daily"]}},
        "required": ["every"],
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.every no longer accepts the value 'weekly'"
    ]


def test_a_literal_that_shrank_to_one_member_is_read_as_a_const() -> None:
    """Pydantic writes a one-member ``Literal`` as ``const``, so a two-to-one removal is no enum against enum."""
    before: JsonObject = {
        "type": "object",
        "properties": {"kind": {"enum": ["orders", "done_share"], "type": "string"}},
    }
    after: JsonObject = {"type": "object", "properties": {"kind": {"const": "done_share", "type": "string"}}}
    assert removed_values(before, after, "OverloadReason") == [
        "OverloadReason.kind no longer accepts the value 'orders'"
    ]


def test_an_added_literal_member_is_no_removal() -> None:
    before: JsonObject = {"type": "object", "properties": {"every": {"enum": ["off", "daily"]}}}
    after: JsonObject = {"type": "object", "properties": {"every": {"enum": ["off", "daily", "weekly"]}}}
    assert removed_values(before, after, "TeamReviewState") == []


def test_a_removed_field_is_named() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {"every": {"type": "string"}, "error": {"type": "string"}},
    }
    after: JsonObject = {"type": "object", "properties": {"every": {"type": "string"}}}
    assert removed_values(before, after, "TeamReviewState") == ["TeamReviewState no longer has the field 'error'"]


def test_a_removed_union_branch_is_named() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {"review": {"anyOf": [{"$ref": "#/$defs/TeamReview"}, {"type": "null"}]}},
    }
    after: JsonObject = {"type": "object", "properties": {"review": {"$ref": "#/$defs/TeamReview"}}}
    assert removed_values(before, after, "TeamReviewState") == ["TeamReviewState.review no longer accepts null"]


def test_a_new_required_field_with_no_default_is_named() -> None:
    before: JsonObject = {"type": "object", "properties": {"every": {"type": "string"}}, "required": ["every"]}
    after: JsonObject = {
        "type": "object",
        "properties": {"every": {"type": "string"}, "manager": {"type": "string"}},
        "required": ["every", "manager"],
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState has a new required field 'manager', which a stored document written before it lacks"
    ]


def test_a_new_optional_field_is_no_removal() -> None:
    before: JsonObject = {"type": "object", "properties": {"every": {"type": "string"}}, "required": ["every"]}
    after: JsonObject = {
        "type": "object",
        "properties": {"every": {"type": "string"}, "manager": {"type": "string", "default": "dot"}},
        "required": ["every"],
    }
    assert removed_values(before, after, "TeamReviewState") == []


def test_a_tightened_constraint_is_named() -> None:
    before: JsonObject = {"type": "object", "properties": {"why": {"type": "string", "maxLength": 100}}}
    after: JsonObject = {"type": "object", "properties": {"why": {"type": "string", "maxLength": 40}}}
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.why is narrower: maxLength fell from 100 to 40"
    ]


def test_a_narrowed_optional_field_is_named() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {"why": {"anyOf": [{"type": "string", "maxLength": 100}, {"type": "null"}]}},
    }
    after: JsonObject = {
        "type": "object",
        "properties": {"why": {"anyOf": [{"type": "string", "maxLength": 40}, {"type": "null"}]}},
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.why is narrower: maxLength fell from 100 to 40"
    ]


def test_any_becoming_typed_is_named() -> None:
    before: JsonObject = {"type": "object", "properties": {"why": {}}}
    after: JsonObject = {"type": "object", "properties": {"why": {"type": "string"}}}
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.why accepted any value and now accepts only string"
    ]


def test_a_changed_ref_is_named() -> None:
    before: JsonObject = {"type": "object", "properties": {"review": {"$ref": "#/$defs/TeamReview"}}}
    after: JsonObject = {"type": "object", "properties": {"review": {"$ref": "#/$defs/ReviewNote"}}}
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.review no longer accepts TeamReview (it now accepts ReviewNote)"
    ]


def test_an_integer_widened_to_a_number_is_no_removal() -> None:
    before: JsonObject = {"type": "object", "properties": {"count": {"type": "integer"}}}
    after: JsonObject = {"type": "object", "properties": {"count": {"type": "number"}}}
    assert removed_values(before, after, "TeamReviewState") == []
    optional_before: JsonObject = {
        "type": "object",
        "properties": {"count": {"anyOf": [{"type": "integer"}, {"type": "null"}]}},
    }
    optional_after: JsonObject = {
        "type": "object",
        "properties": {"count": {"anyOf": [{"type": "number"}, {"type": "null"}]}},
    }
    assert removed_values(optional_before, optional_after, "TeamReviewState") == []


def test_an_unconstrained_extra_value_is_no_closure() -> None:
    before: JsonObject = {"type": "object", "properties": {"every": {"type": "string"}}}
    after: JsonObject = {
        "type": "object",
        "properties": {"every": {"type": "string"}},
        "additionalProperties": {},
    }
    assert removed_values(before, after, "TeamReviewState") == []


def test_a_new_ref_is_read_against_what_the_field_held() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {"config": {"type": "object", "additionalProperties": {"type": "string"}}},
    }
    after: JsonObject = {
        "type": "object",
        "properties": {"config": {"$ref": "#/$defs/Config"}},
        "$defs": {
            "Config": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            }
        },
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.config has a new required field 'url', which a stored document written before it lacks"
    ]


def test_a_ref_written_out_whole_is_no_removal() -> None:
    review: JsonObject = {
        "type": "object",
        "properties": {"note": {"type": "string"}},
        "required": ["note"],
    }
    before: JsonObject = {
        "type": "object",
        "properties": {"review": {"$ref": "#/$defs/Review"}},
        "$defs": {"Review": review},
    }
    after: JsonObject = {"type": "object", "properties": {"review": review}}
    assert removed_values(before, after, "TeamReviewState") == []


def test_a_narrowed_branch_among_branches_of_one_type_is_named() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {
            "why": {
                "anyOf": [
                    {"type": "string", "maxLength": 100},
                    {"type": "string", "pattern": "^a"},
                ]
            }
        },
    }
    after: JsonObject = {
        "type": "object",
        "properties": {
            "why": {
                "anyOf": [
                    {"type": "string", "maxLength": 40},
                    {"type": "string", "pattern": "^a"},
                ]
            }
        },
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.why is narrower: maxLength fell from 100 to 40"
    ]


def test_a_closed_object_is_named() -> None:
    before: JsonObject = {"type": "object", "properties": {"every": {"type": "string"}}}
    after: JsonObject = {
        "type": "object",
        "properties": {"every": {"type": "string"}},
        "additionalProperties": False,
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState no longer accepts fields it does not name"
    ]


def test_a_new_format_is_named() -> None:
    before: JsonObject = {"type": "object", "properties": {"mail": {"type": "string"}}}
    after: JsonObject = {"type": "object", "properties": {"mail": {"type": "string", "format": "email"}}}
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.mail is narrower: a new format of 'email'"
    ]


def test_a_narrowed_all_of_is_named() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {"why": {"allOf": [{"type": "string", "maxLength": 100}]}},
    }
    after: JsonObject = {
        "type": "object",
        "properties": {"why": {"allOf": [{"type": "string", "maxLength": 40}]}},
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.why is narrower: maxLength fell from 100 to 40"
    ]


def test_a_type_narrowed_to_values_is_named() -> None:
    before: JsonObject = {"type": "object", "properties": {"every": {"type": "string"}}}
    after: JsonObject = {"type": "object", "properties": {"every": {"type": "string", "enum": ["off", "daily"]}}}
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.every is narrower: it accepted any string, now only 'off', 'daily'"
    ]


def test_a_removed_type_and_a_number_narrowed_to_an_integer_are_named() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {
            "count": {"type": ["integer", "string"]},
            "score": {"type": "number"},
        },
    }
    after: JsonObject = {
        "type": "object",
        "properties": {
            "count": {"type": "string"},
            "score": {"type": "integer"},
        },
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.count no longer accepts the type integer",
        "TeamReviewState.score no longer accepts the type number",
    ]


def test_narrowed_items_flattened_all_of_and_shared_defs_are_named() -> None:
    before: JsonObject = {
        "type": "object",
        "properties": {
            "tags": {"type": "array", "items": {"type": "string", "maxLength": 20}},
            "pair": {"type": "array", "prefixItems": [{"type": "string", "maxLength": 10}]},
            "note": {"allOf": [{"$ref": "#/$defs/Note"}]},
        },
        "$defs": {
            "Note": {"type": "object", "properties": {"body": {"type": "string", "maxLength": 80}}},
        },
    }
    after: JsonObject = {
        "type": "object",
        "properties": {
            "tags": {"type": "array", "items": {"type": "string", "maxLength": 10}},
            "pair": {"type": "array", "prefixItems": [{"type": "string", "maxLength": 5}]},
            "note": {"$ref": "#/$defs/Note"},
        },
        "$defs": {
            "Note": {"type": "object", "properties": {"body": {"type": "string", "maxLength": 40}}},
        },
    }
    assert removed_values(before, after, "TeamReviewState") == [
        "TeamReviewState.tags is narrower: maxLength fell from 20 to 10",
        "TeamReviewState.pair is narrower: maxLength fell from 10 to 5",
        "Note.body is narrower: maxLength fell from 80 to 40",
    ]
