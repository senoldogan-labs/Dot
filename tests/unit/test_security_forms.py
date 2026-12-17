"""Pure start-tag helpers of ``dotagent.tools.security._Forms`` (item 3387)."""

from dotagent.tools import security
from dotagent.tools.security import _control_field, _next_select, _tag_attrs


def test_tag_attrs_normalises_names_and_empty_values() -> None:
    attrs = _tag_attrs([("NAME", "query"), ("Selected", None), ("value", "first"), ("VALUE", "last")])
    assert attrs == {"name": "query", "selected": "", "value": "last"}


def test_control_field_parses_inputs_textareas_and_submit_buttons() -> None:
    blank_kind = _control_field("input", {"name": " q ", "type": "  ", "value": "hi"})
    assert blank_kind == security._Field("q", "text", "hi")
    assert _control_field("input", {"name": "go", "type": "SUBMIT", "value": "Go"}) is None
    assert _control_field("input", {"name": "   ", "type": "text"}) is None
    textarea = _control_field("textarea", {"name": " body ", "value": "ignored"})
    assert textarea == security._Field("body", "textarea", "")
    assert _control_field("button", {"name": "send", "value": "1"}) == security._Field("send", "submit", "1")
    assert _control_field("button", {"name": "cancel", "type": "button", "value": "1"}) is None
    assert _control_field("div", {"name": "box"}) is None


def test_next_select_tracks_default_and_selected_options() -> None:
    assert _next_select("select", {"name": "   "}, None) is None
    assert _next_select("option", {"value": "user"}, None) is None
    opened = _next_select("select", {"name": " role "}, None)
    assert opened == security._Field("role", "select", "")
    first = _next_select("option", {"value": "user"}, opened)
    assert first == security._Field("role", "select", "user")
    assert _next_select("option", {"value": "guest"}, first) == first
    selected = _next_select("option", {"value": "admin", "selected": ""}, first)
    assert selected == security._Field("role", "select", "admin")
