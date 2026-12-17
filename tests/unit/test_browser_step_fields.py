"""Unit tests for browser Step field validation helpers (item 3216)."""

import pytest
from pydantic import ValidationError

from dotagent.browser.types import Step, _check_input_fields, _check_pointer_fields, _check_unused_fields


def test_input_fields_require_ref_text_and_key() -> None:
    _check_input_fields("fill", ref="e1", text="", key=None)
    _check_input_fields("press", ref=None, text=None, key="Enter")
    with pytest.raises(ValueError, match="fill needs a ref: the ref of the field to write in"):
        _check_input_fields("fill", ref=None, text="Ada", key=None)
    with pytest.raises(ValueError) as missing_ref:
        _check_input_fields("select", ref=None, text="Opt", key=None)
    assert str(missing_ref.value) == "select needs a ref"
    with pytest.raises(ValueError) as missing_text:
        _check_input_fields("select", ref="e1", text=None, key=None)
    assert str(missing_text.value) == "select needs text"
    for action in ("type", "insert"):
        with pytest.raises(ValueError, match=f"{action} needs text that is not empty"):
            _check_input_fields(action, ref="e1", text="", key=None)
    with pytest.raises(ValueError) as missing_key:
        _check_input_fields("press", ref=None, text=None, key=None)
    assert str(missing_key.value) == "press needs a key"


def test_pointer_fields_require_coordinates_and_drag_targets() -> None:
    _check_pointer_fields("click_at", ref=None, to_ref=None, x=10.0, y=20.0, to_x=None, to_y=None)
    _check_pointer_fields("drag_at", ref=None, to_ref=None, x=1.0, y=2.0, to_x=3.0, to_y=4.0)
    _check_pointer_fields("drag", ref="e1", to_ref="e2", x=None, y=None, to_x=None, to_y=None)
    for ref, y in (("e1", 20.0), (None, None)):
        with pytest.raises(ValueError) as bad_click:
            _check_pointer_fields("click_at", ref=ref, to_ref=None, x=10.0, y=y, to_x=None, to_y=None)
        assert str(bad_click.value) == "click_at needs x and y and no ref"
    for ref, to_ref in (("e1", None), (None, "e2")):
        with pytest.raises(ValueError) as bad_drag_at:
            _check_pointer_fields("drag_at", ref=ref, to_ref=to_ref, x=1.0, y=2.0, to_x=3.0, to_y=4.0)
        assert str(bad_drag_at.value) == "drag_at needs x, y, to_x and to_y and no refs"
    with pytest.raises(ValueError) as bad_drag:
        _check_pointer_fields("drag", ref="e1", to_ref=None, x=None, y=None, to_x=None, to_y=None)
    assert str(bad_drag.value) == "drag needs a to_ref"


def test_unused_fields_reports_extra_fields_in_order() -> None:
    _check_unused_fields("press", ref="e1", to_ref=None, text=None, key="Enter", x=None, y=None, to_x=None, to_y=None)
    with pytest.raises(ValueError) as click_unused:
        _check_unused_fields("click", ref="e1", to_ref="e2", text="x", key="Enter", x=1.0, y=2.0, to_x=3.0, to_y=4.0)
    assert str(click_unused.value) == "click does not use text, key, x/y, to_x/to_y, to_ref"
    with pytest.raises(ValueError) as click_at_unused:
        _check_unused_fields(
            "click_at",
            ref="e1",
            to_ref=None,
            text=None,
            key=None,
            x=1.0,
            y=2.0,
            to_x=None,
            to_y=None,
        )
    assert str(click_at_unused.value) == "click_at does not use ref"


def test_step_reports_first_error_in_original_order() -> None:
    with pytest.raises(ValidationError, match="fill needs a ref"):
        Step(action="fill", key="Enter")
    with pytest.raises(ValidationError, match="drag needs a to_ref"):
        Step(action="drag", ref="e1", key="Enter")
    with pytest.raises(ValidationError, match="click_at needs x and y and no ref"):
        Step(action="click_at", ref="e1", x=1.0, y=2.0, key="Enter")
    with pytest.raises(ValidationError, match="press does not use text, to_ref"):
        Step(action="press", key="Enter", text="a", to_ref="e2")
