"""The conversation accepts bounded card data and rejects ambiguous chart and action payloads."""

import asyncio
import math
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from PIL import Image, UnidentifiedImageError
from pydantic import JsonValue, ValidationError

from dotagent.core.errors import ToolInputError
from dotagent.core.types import JsonObject
from dotagent.llm.types import ImageData
from dotagent.tools import cards
from dotagent.tools.cards import Chart, Post, Products, ShowCardsArgs, StoredImage, WorkspaceImage, _image_data
from dotagent.tools.context import ToolContext


@pytest.mark.parametrize(
    ("card", "error"),
    [
        ({"kind": "html", "html": "<script></script>"}, "literal_error"),
        (
            {"kind": "post", "platform": "x", "state": "draft", "text": "Hi", "publish": True},
            "extra_forbidden",
        ),
        # Kinds only the removed web interface drew (item 3925): a card nobody sees is refused, not shown.
        ({"kind": "table", "title": "Data", "columns": ["a"], "rows": [["a"]]}, "literal_error"),
        ({"kind": "choice", "prompt": "Pick", "options": ["North", "South"]}, "literal_error"),
        ({"kind": "image_gallery", "title": "Shots", "images": [{"path": "a.png", "alt": "A"}]}, "literal_error"),
        (
            {
                "kind": "chart",
                "title": "Data",
                "chart_type": "pie",
                "x": ["A"],
                "series": [{"name": "N", "values": [0]}],
            },
            "positive total",
        ),
        (
            {
                "kind": "chart",
                "title": "Data",
                "chart_type": "scatter",
                "x": ["A"],
                "series": [{"name": "N", "values": [2]}],
            },
            "numeric x",
        ),
    ],
)
def test_invalid_cards_have_specific_errors(card: JsonObject, error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        ShowCardsArgs.model_validate({"cards": [card]})


@pytest.mark.parametrize("value", [math.inf, math.nan, "2", True])
def test_chart_values_must_be_finite_numbers(value: float | str | bool) -> None:
    with pytest.raises(ValidationError):
        Chart.model_validate(
            {
                "kind": "chart",
                "title": "Data",
                "chart_type": "line",
                "x": ["A"],
                "series": [{"name": "N", "values": [value]}],
            }
        )


def test_valid_scatter_accepts_numeric_x_values() -> None:
    chart: Chart = Chart.model_validate(
        {
            "kind": "chart",
            "title": "Data",
            "chart_type": "scatter",
            "x": [-2, 0.5],
            "series": [{"name": "N", "values": [0, 1]}],
        }
    )
    assert chart.x == (-2, 0.5)
    assert chart.series[0].values == (0, 1)


def _workspace_with_pngs(base: Path) -> Path:
    """A workspace holding a real PNG at ``dot.png``, ``crawl/page.png`` and ``mcp-results/answer.png``, and one beside
    it in ``outside/``: every refusal below is of a real raster, so only the path rules can refuse it."""
    workspace: Path = base / "ws"
    for folder in (workspace, workspace / "crawl", workspace / "mcp-results", base / "outside"):
        folder.mkdir(parents=True)
    for target in (
        workspace / "dot.png",
        workspace / "crawl" / "page.png",
        workspace / "mcp-results" / "answer.png",
        base / "outside" / "dot.png",
    ):
        Image.new("RGB", (2, 2)).save(target)
    return workspace


@pytest.mark.macos
def test_a_workspace_png_is_read_with_its_media_type(tmp_path: Path) -> None:
    workspace: Path = _workspace_with_pngs(tmp_path)
    data: ImageData = _image_data(WorkspaceImage(path="dot.png", alt="A dot"), workspace, (), ())
    assert data.media_type == "image/png"


@pytest.mark.macos
@pytest.mark.parametrize("where", ["absolute", "outside", "crawl", "mcp-results"])
def test_a_raster_outside_the_runs_own_files_is_refused_by_its_path(tmp_path: Path, where: str) -> None:
    workspace: Path = _workspace_with_pngs(tmp_path)
    path: str = {
        "absolute": str(workspace / "dot.png"),
        "outside": "../outside/dot.png",
        "crawl": "crawl/page.png",
        "mcp-results": "mcp-results/answer.png",
    }[where]
    with pytest.raises(ToolInputError, match="raster files you made in the workspace"):
        _image_data(WorkspaceImage(path=path, alt="A dot"), workspace, (), ())


@pytest.mark.macos
def test_a_link_out_of_the_workspace_and_a_svg_are_refused(tmp_path: Path) -> None:
    workspace: Path = _workspace_with_pngs(tmp_path)
    (workspace / "link.png").symlink_to(tmp_path / "outside" / "dot.png")
    (workspace / "mark.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    with pytest.raises(ToolInputError, match="raster files you made in the workspace"):
        _image_data(WorkspaceImage(path="link.png", alt="A link"), workspace, (), ())
    with pytest.raises(UnidentifiedImageError):
        _image_data(WorkspaceImage(path="mark.svg", alt="A mark"), workspace, (), ())


def _product(**fields: str | float) -> JsonObject:
    item: JsonObject = {
        "title": "Mini PC 64 GB",
        "price": 1299.5,
        "currency": "EUR",
        "store": "Example Store",
        "url": "https://shop.example/p/1?ref=dot#specs",
    }
    item.update(fields)
    return item


def test_a_products_card_keeps_its_items_in_order() -> None:
    args: ShowCardsArgs = ShowCardsArgs.model_validate(
        {
            "cards": [
                {
                    "kind": "products",
                    "title": "Mini PCs",
                    "items": [_product(note="in stock"), _product(title="Second", price=0, currency="USD")],
                }
            ]
        }
    )
    card = args.cards[0]
    assert isinstance(card, Products)
    assert [item.title for item in card.items] == ["Mini PC 64 GB", "Second"]
    assert card.items[0].note == "in stock"
    assert card.items[1].image is None


@pytest.mark.parametrize(
    "url",
    [
        "http://shop.example/p/1",
        "javascript:alert(1)",
        "https:///p/1",
        "https://owner:secret@shop.example/p/1",
        "https://shop.example/p 1",
        "https://shop.example/p\n1",
        "https://shop.example/p\x7f1",
        "https://shop.example/p\x851",
        "https://shop.example:abc/p/1",
        "https://shop.example:99999/p/1",
        "/p/1",
        "https://shop.example/" + "a" * 2000,
    ],
)
def test_a_product_link_must_be_a_plain_https_address(url: str) -> None:
    with pytest.raises(ValidationError):
        ShowCardsArgs.model_validate({"cards": [{"kind": "products", "title": "T", "items": [_product(url=url)]}]})


@pytest.mark.parametrize(
    ("fields", "count"),
    [
        ({"currency": "eur"}, 1),
        ({"currency": "EURO"}, 1),
        ({"price": -1}, 1),
        ({"price": "12"}, 1),
        ({"note": "n" * 81}, 1),
        ({"title": ""}, 1),
        ({}, 13),
    ],
)
def test_a_products_card_refuses_bad_fields_and_more_than_twelve_items(
    fields: dict[str, str | float], count: int
) -> None:
    with pytest.raises(ValidationError):
        ShowCardsArgs.model_validate(
            {"cards": [{"kind": "products", "title": "T", "items": [_product(**fields)] * count}]}
        )


def test_a_products_photo_and_icon_are_saved_in_order_and_paired_with_their_own_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The photos and icons of every item go through one bounded save, in item order (photo then icon); each name is
    handed back to the item it was saved for, whichever of the two an item has."""
    saved: list[str] = []

    async def fake_store(images: tuple[WorkspaceImage, ...], ctx: ToolContext) -> tuple[StoredImage, ...]:
        saved.extend(image.path for image in images)
        return tuple(StoredImage(name=f"saved-{image.path}", alt=image.alt) for image in images)

    monkeypatch.setattr(cards, "_store_images", fake_store)
    args: ShowCardsArgs = ShowCardsArgs.model_validate(
        {
            "cards": [
                {
                    "kind": "products",
                    "title": "T",
                    "items": [
                        _product(title="A", image="a.png"),
                        _product(title="B", store_icon="b-icon.png"),
                        _product(title="C", image="c.png", store_icon="c-icon.png"),
                        _product(title="D"),
                    ],
                }
            ]
        }
    )
    card = args.cards[0]
    assert isinstance(card, Products)
    shown = asyncio.run(cards._shown_products(card.items, cast(ToolContext, None)))
    assert saved == ["a.png", "b-icon.png", "c.png", "c-icon.png"]
    assert [(item.title, item.image, item.store_icon) for item in shown] == [
        ("A", "saved-a.png", None),
        ("B", None, "saved-b-icon.png"),
        ("C", "saved-c.png", "saved-c-icon.png"),
        ("D", None, None),
    ]


def _post(**fields: JsonValue) -> JsonObject:
    post: JsonObject = {"kind": "post", "platform": "x", "state": "draft", "text": "Line one\n\nLine two"}
    post.update(fields)
    return post


def test_a_reply_draft_keeps_the_post_it_answers_and_handles_lose_their_at() -> None:
    args: ShowCardsArgs = ShowCardsArgs.model_validate(
        {
            "cards": [
                _post(
                    author={"handle": "@owner_x", "avatar": "me.png"},
                    in_reply_to={
                        "author": {"name": "Diego", "handle": "@diego", "verified": True},
                        "text": "A written decision beats raw notes.",
                        "url": "https://x.com/diego/status/1",
                    },
                    note="Softer than the first draft",
                ),
                _post(
                    state="posted", url="https://www.linkedin.com/feed/update/urn:li:activity:1", platform="linkedin"
                ),
            ]
        }
    )
    reply, posted = args.cards
    assert isinstance(reply, Post) and isinstance(posted, Post)
    assert reply.author is not None and reply.author.handle == "owner_x"
    assert reply.in_reply_to is not None and reply.in_reply_to.author.handle == "diego"
    assert reply.in_reply_to.author.verified
    assert reply.text == "Line one\n\nLine two"
    assert posted.url is not None and posted.author is None


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({"url": "https://x.com/owner/status/1"}, "only a posted post"),
        ({"state": "posted", "url": "https://evil.example/owner/status/1"}, "x.com or twitter.com"),
        ({"state": "posted", "url": "http://x.com/owner/status/1"}, "https address"),
        ({"platform": "linkedin", "state": "posted", "url": "https://x.com/a/status/1"}, "linkedin.com"),
        ({"author": {"handle": "not a handle"}}, "not a x handle"),
        ({"in_reply_to": {"author": {"handle": ""}, "text": "Hi"}}, "author's handle"),
        ({"platform": "pinterest"}, "literal_error"),
        ({"state": "scheduled"}, "literal_error"),
        ({"text": " "}, "string_pattern_mismatch"),
        ({"note": "n" * 81}, "string_too_long"),
    ],
)
def test_a_post_card_refuses_what_its_platform_would_not_show(fields: JsonObject, error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        ShowCardsArgs.model_validate({"cards": [_post(**fields)]})


def test_a_post_left_without_its_author_is_drawn_with_no_handle_and_every_avatar_is_paired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Avatars then media go through one bounded save, each name handed back to its own face; a post with no author
    is drawn with no handle."""
    saved: list[str] = []

    async def fake_store(images: tuple[WorkspaceImage, ...], ctx: ToolContext) -> tuple[StoredImage, ...]:
        saved.extend(image.path for image in images)
        return tuple(StoredImage(name=f"saved-{image.path}", alt=image.alt) for image in images)

    monkeypatch.setattr(cards, "_store_images", fake_store)
    ctx: ToolContext = cast(ToolContext, SimpleNamespace(runtime=SimpleNamespace(store=None)))
    reply = ShowCardsArgs.model_validate(
        {
            "cards": [
                _post(
                    in_reply_to={"author": {"handle": "diego", "avatar": "diego.png"}, "text": "Hi"},
                    media=[{"path": "shot.png", "alt": "Shot"}],
                )
            ]
        }
    ).cards[0]
    assert isinstance(reply, Post)
    shown = asyncio.run(cards._shown_post(reply, ctx))
    assert saved == ["diego.png", "shot.png"]
    assert shown.author is not None and (shown.author.handle, shown.author.avatar) == ("", None)
    assert shown.in_reply_to is not None and shown.in_reply_to.author.avatar == "saved-diego.png"
    assert [image.name for image in shown.media] == ["saved-shot.png"]


@pytest.mark.parametrize(
    ("card", "error"),
    [
        ({"kind": "action", "action": "open_url", "target": "github"}, "literal_error"),
        ({"kind": "action", "action": "connect_connector", "target": "not-an-app"}, "not an app of Settings"),
        ({"kind": "action", "action": "choose_scope", "target": "access"}, "not an app of Settings"),
        ({"kind": "action", "action": "open_setting", "target": "github"}, "not a setting a card opens"),
        ({"kind": "action", "action": "open_setting", "target": "vault"}, "not a setting a card opens"),
        # The run writes no label, line, icon or address: the card takes only the kind and the target.
        (
            {"kind": "action", "action": "connect_connector", "target": "github", "url": "https://example.com/x"},
            "extra_forbidden",
        ),
        ({"kind": "action", "action": "connect_connector", "target": "github", "label": "Connect"}, "extra_forbidden"),
    ],
)
def test_an_action_card_takes_a_fixed_kind_and_a_known_app_or_setting_only(card: JsonObject, error: str) -> None:
    """Item 2941: a card that needs the owner's hand names one of three actions and an app of Settings › Connect apps or
    one of the few settings, never a label or an address the run wrote."""
    with pytest.raises(ValidationError, match=error):
        ShowCardsArgs.model_validate({"cards": [card]})


def test_an_action_card_names_the_apps_and_settings_the_screens_have() -> None:
    wanted: list[tuple[str, str]] = [
        ("connect_connector", "github"),
        ("connect_connector", "gmail"),
        ("choose_scope", "github"),
        *(("open_setting", setting) for setting in cards.SETTING_IDS),
    ]
    for start in range(0, len(wanted), 6):
        shown: ShowCardsArgs = ShowCardsArgs.model_validate(
            {"cards": [{"kind": "action", "action": a, "target": t} for a, t in wanted[start : start + 6]]}
        )
        assert [(c.action, c.target) for c in shown.cards if isinstance(c, cards.Action)] == wanted[start : start + 6]
    assert {"github", "gmail"} <= cards.CONNECTOR_IDS


def test_an_action_card_reaches_the_run_as_it_was_asked_and_is_kept_with_the_cards() -> None:
    """The card is data the clients resolve from their own lists: the event holds the action and the target, nothing the
    run could aim at an address."""
    emitted: list[tuple[str, str, JsonObject, bool]] = []

    class Bus:
        async def emit(self, run_id: str, kind: str, data: JsonObject, durable: bool) -> None:
            emitted.append((run_id, kind, data, durable))

    ctx: ToolContext = cast(ToolContext, SimpleNamespace(run_id="run_1", runtime=SimpleNamespace(bus=Bus())))
    card = ShowCardsArgs.model_validate(
        {"cards": [{"kind": "action", "action": "connect_connector", "target": "github"}]}
    ).cards[0]
    shown = asyncio.run(cards._shown(card, ctx))
    asyncio.run(cards.emit_cards((shown,), ctx))
    assert emitted == [
        (
            "run_1",
            cards.CARDS_EVENT,
            {"version": 1, "cards": [{"kind": "action", "action": "connect_connector", "target": "github"}]},
            True,
        )
    ]
