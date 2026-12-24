"""Every system symbol the iPhone app draws by name is in its table (item 3067), told before a merge (item 4154): the
app's own test of it (``SymbolMappingTests``) runs on a Mac, and only in the whole iPhone run."""

import re
from pathlib import Path

_NEXT: Path = Path(__file__).parents[2] / "ios/Next"
_WRITTEN: tuple[str, ...] = (
    r'(?:systemName|systemImage):\s*"([^"]+)"',
    r'Symbol\(name:\s*"([^"]+)"',
    r'AppGlyph\(name:\s*"([^"]+)"',
)


def test_every_symbol_the_app_names_is_in_its_table() -> None:
    source: str = (_NEXT / "Design/Symbols.swift").read_text(encoding="utf-8")
    table: str = source[source.index("static let table: [String: AppSymbol] = [") :]
    listed: set[str] = set(re.findall(r'^\s*"([^"]+)":\s*\.(?:icon|keepSF)', table, re.MULTILINE))
    assert len(listed) > 150, "the table is not read as it is written"
    drawn: set[tuple[str, str]] = {
        (path.name, name)
        for path in _NEXT.rglob("*.swift")
        if not {"Tests", "UITests", "scripts"} & set(path.relative_to(_NEXT).parts)
        for pattern in _WRITTEN
        for name in re.findall(pattern, path.read_text(encoding="utf-8"))
    }
    assert len(drawn) > 100
    assert sorted((file, name) for file, name in drawn if name not in listed) == []
