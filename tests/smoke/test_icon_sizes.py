"""Every icon draws about the same area at the same size (item 849): the owner saw the speaker of an answer's foot, and
the "+" and the microphone of the box, smaller than the copy beside them, all in boxes of one size, since the shapes
fill their 24 grid unequally. Each icon is drawn in Chrome as the page draws it, at 240 px, and what it draws is
measured: its area is the median icon's within a tenth (what size the set draws is its own and moves with a redesign;
that no icon is smaller than its neighbours is what the owner saw), its longer side within the box and its middle at
the box's, and its stroke as thick on the screen as the design system's `--icon-stroke`, read from the page, for every
icon whatever the frame it is seen through. The chevrons, a fold's mark, keep their size.
The page's own files, served to the browser here; nothing leaves the Mac."""

from pathlib import Path

import pytest
from playwright.async_api import Route, async_playwright

pytestmark = [pytest.mark.browser, pytest.mark.asyncio]

_STATIC: Path = Path(__file__).resolve().parents[2] / "src" / "dotagent" / "server" / "static"
_ORIGIN: str = "http://icons.test"
# The marks of a fold, which keep their own small size.
_OWN_SIZE: frozenset[str] = frozenset({"chevron", "chevronLeft", "chevronUp", "chevronDown"})
# What every icon draws, in the 24 units of a box: an area within a tenth of the median icon's (a line of three dots
# draws no area, so its width is read), its longer side at most 22 and a half so that its stroke is not cut, its
# middle within one of the box's.
_MOST_SIDE: float = 22.5
_MEASURE: str = """async () => {
  const { icon } = await import('/js/icons.js');
  const source = await (await fetch('/js/icons.js')).text();
  const names = [...new Set([...source.matchAll(/^  (\\w+): \\[/gm)].map((found) => found[1]))];
  const shapes = names.filter((name) => { try { icon(name); return true; } catch { return false; } });
  // The design system's stroke, in the 24 units of a box.
  const out = [{ token: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--icon-stroke')) }];
  for (const name of shapes) {
    const node = icon(name);
    node.setAttribute('width', '240');
    node.setAttribute('height', '240');
    document.body.append(node);
    const box = node.getBBox();
    // The frame as the browser took it: a viewBox it could not read is none, and fails here.
    const view = node.viewBox.baseVal;
    const unit = 24 / view.width;
    // The computed width comes back as `calc(1.93px)` where the frame scales it: the number inside is the pixels.
    const stroke = parseFloat(getComputedStyle(node).strokeWidth.replace(/^calc\\(/, '')) * (240 / view.width);
    // A close frame leaves half the stroke past its edge, which the icon draws rather than cuts.
    const cut = getComputedStyle(node).overflow !== 'visible';
    if (view.width === 0 || view.width !== view.height) {
      out.push({ name, w: 0, h: 0, cx: 0, cy: 0, stroke: 0, unread: node.getAttribute('viewBox') });
      node.remove();
      continue;
    }
    out.push({ name, w: box.width * unit, h: box.height * unit,
      cx: (box.x - view.x + box.width / 2) * unit, cy: (box.y - view.y + box.height / 2) * unit, stroke, cut });
    node.remove();
  }
  return out;
}"""


async def _serve(route: Route) -> None:
    path: str = route.request.url.removeprefix(_ORIGIN + "/")
    if path == "":
        await route.fulfill(
            body='<!doctype html><link rel="stylesheet" href="/css/app.css"><body></body>', content_type="text/html"
        )
        return
    kind: str = "text/css" if path.endswith(".css") else "text/javascript"
    await route.fulfill(body=(_STATIC / path).read_bytes(), content_type=kind)


async def test_every_icon_draws_about_the_same_area_with_the_same_stroke() -> None:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.route(f"{_ORIGIN}/**", _serve)
            await page.goto(f"{_ORIGIN}/")
            drawn: list[dict[str, float | str]] = await page.evaluate(_MEASURE)
        finally:
            await browser.close()
    stroke_token: float = float(drawn[0]["token"])
    drawn = drawn[1:]
    assert len(drawn) > 80, len(drawn)
    assert stroke_token > 0, stroke_token
    faults: list[str] = []
    # What the set draws: the median area of the shapes that draw one, which a redesign of the set moves as a whole.
    areas: list[float] = sorted(
        float(icon["w"]) * float(icon["h"])
        for icon in drawn
        if "unread" not in icon and icon["name"] not in _OWN_SIZE and min(float(icon["w"]), float(icon["h"])) >= 4
    )
    median: float = areas[len(areas) // 2]
    for icon in drawn:
        name, w, h = str(icon["name"]), float(icon["w"]), float(icon["h"])
        if "unread" in icon:
            faults.append(f"{name}: a frame the browser cannot read, {icon['unread']}")
            continue
        cx, cy, stroke = float(icon["cx"]), float(icon["cy"]), float(icon["stroke"])
        # The stroke on the screen is the token's, in the 24 grid, at 240 px ten times that, for every icon (a
        # stroke that is not a number is a stroke the page did not draw).
        if not abs(stroke - stroke_token * 10) <= 0.5:
            faults.append(f"{name}: a stroke of {stroke:.1f} px, not {stroke_token * 10:.1f}")
        if icon["cut"]:
            faults.append(f"{name}: its stroke is cut at the frame's edge")
        if name in _OWN_SIZE:
            continue
        area: float = w * h if min(w, h) >= 4 else max(w, h) ** 2
        # A long thin shape (a grip, a line) reaches its longer side's bound before its area: that is its size.
        if not 0.9 * median <= area <= 1.1 * median and max(w, h) < _MOST_SIDE - 1:
            faults.append(f"{name}: draws {w:.1f} by {h:.1f}, not about the set's {median:.0f}")
        if max(w, h) > _MOST_SIDE:
            faults.append(f"{name}: {max(w, h):.1f} long, past {_MOST_SIDE}")
        if abs(cx - 12) > 1 or abs(cy - 12) > 1:
            faults.append(f"{name}: its middle at {cx:.1f}, {cy:.1f}")
    assert faults == [], "\n".join(faults)
