"""The phone says every sentence of the Mac's catalogues of apps, ready-made bots and search engines in Turkish (item
3935): its table holds each one, and none that the catalogues no longer have."""

import re
from collections.abc import Iterator
from pathlib import Path

from dotagent.agent.template_catalogue import catalogue
from dotagent.agent.templates import TEMPLATES
from dotagent.connections.directory import PLUGINS, plugin_view
from dotagent.server import routes_websearch as web_search

_TABLE: Path = Path(__file__).parents[2] / "ios/Next/Resources/tr.lproj/MacWords.strings"
_ENTRY: re.Pattern[str] = re.compile(r'^"((?:[^"\\]|\\.)*)" = "((?:[^"\\]|\\.)*)";$', re.MULTILINE)


def _of_the_apps() -> Iterator[str]:
    for listing in PLUGINS:
        view = plugin_view(listing)
        yield view.does
        for way in view.ways:
            yield from (way.does, way.how)


def _of_the_bots() -> Iterator[str]:
    for template in (*TEMPLATES, *catalogue()):
        yield from (template.role, template.needs, template.schedule, *template.questions)


def _of_the_engines() -> Iterator[str]:
    yield from (about for _, about in web_search.ABOUT_ENGINES.values())
    yield from (web_search.LACKS_KEY, web_search.LACKS_ANTHROPIC_MODEL, web_search.LACKS_ADDRESS)
    yield from (web_search.LACKS_SERVER, web_search.LACKS_BROWSER)
    yield web_search.LACKS_OLLAMA_KEY.format(name="OLLAMA_API_KEY")
    yield web_search.LACKS_ANTHROPIC_KEY.format(name="ANTHROPIC_API_KEY")


def test_the_phone_says_every_sentence_of_the_macs_catalogues_in_turkish() -> None:
    turkish: dict[str, str] = dict(_ENTRY.findall(_TABLE.read_text(encoding="utf-8")))
    said: set[str] = {words for words in (*_of_the_apps(), *_of_the_bots(), *_of_the_engines()) if words}
    assert said - turkish.keys() == set()
    assert turkish.keys() - said == set()
    assert not [english for english, own in turkish.items() if own.strip() in ("", english)]
