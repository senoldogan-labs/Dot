"""Pure helpers extracted from ``dotagent.browser.snapshot.refs_at_point`` (item 3346)."""

from dotagent.browser import snapshot

_BOUNDS_PAGE: str = """- main [ref=e1] [box=10,20,100,50]:
  - button "Zero" [ref=e2] [box=10,20,0,50]
  - button "NoRef" [box=10,20,40,40]
  - iframe [ref=e3]:
    - button "UnboxedFrame" [ref=f1e1] [box=10,20,40,40]
  - button "Inside" [ref=e4] [box=10,20,40,30]"""

_ANCESTORS_PAGE: str = """- main [ref=e1] [box=0,0,400,400]:
  - generic [box=0,0,400,400]:
    - form [ref=e2] [box=0,0,200,200]:
      - img [ref=e3] [box=10,10,20,20]
  - button "Other" [ref=e4] [box=250,0,80,30]"""

_CONTROL_PAGE: str = """- main [ref=e1] [box=0,0,400,400]:
  - button "Outer" [ref=e2] [box=0,0,200,100]:
    - button "NoRef" [box=10,10,100,80]:
      - img [ref=e3] [box=20,20,30,30]
    - link "Inner" [ref=e4] [box=120,10,60,30]
  - generic [ref=e5] [box=250,10,50,50]"""


def test_holding_point_respects_half_open_bounds_and_skips_unusable_boxes() -> None:
    lines = snapshot.parse_snapshot(_BOUNDS_PAGE)
    assert snapshot._holding_point(lines, 10, 20) == [0, 5]
    assert snapshot._holding_point(lines, 50, 20) == [0]
    assert snapshot._holding_point(lines, 10, 50) == [0]
    assert snapshot._holding_point(lines, 110, 20) == []
    assert snapshot._holding_point(lines, 10, 70) == []


def test_ancestors_of_collects_every_strict_ancestor() -> None:
    lines = snapshot.parse_snapshot(_ANCESTORS_PAGE)
    parents = snapshot._parents(lines)
    assert snapshot._ancestors_of([3], parents) == {0, 1, 2}
    assert snapshot._ancestors_of([0], parents) == set()


def test_pressed_control_skips_refless_controls_and_preserves_self() -> None:
    lines = snapshot.parse_snapshot(_CONTROL_PAGE)
    parents = snapshot._parents(lines)
    assert snapshot._pressed_control(lines, parents, 3) == 1
    assert snapshot._pressed_control(lines, parents, 4) == 4
    assert snapshot._pressed_control(lines, parents, 5) == 5
    assert snapshot.refs_at_point(lines, 25, 25) == ("e2",)
    assert snapshot.refs_at_point(lines, 130, 20) == ("e4",)
