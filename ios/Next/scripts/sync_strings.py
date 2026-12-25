"""Synchronize a scratch catalog with compiler outputs in a stable order."""

import json
import subprocess
import sys
from pathlib import Path


def stable_catalog(catalog: dict) -> str:
    """Keep comment text and translations; make merged translator comment ordering reproducible."""
    for entry in catalog["strings"].values():
        if comment := entry.get("comment"):
            entry["comment"] = "\n".join(sorted(set(comment.splitlines())))
    return json.dumps(catalog, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def extracted_files(derived: Path) -> list[Path]:
    return sorted(
        path
        for path in derived.rglob("*.stringsdata")
        if not path.name.startswith("ExtractedAppShortcuts")
        and any(part in {"DotNext.build", "DotNextShare.build", "DotNextLiveActivity.build"} for part in path.parts)
    )


def source_of(record: Path) -> Path:
    """The Swift file a ``.stringsdata`` was read from, by the compiler's own word in it."""
    held: object = json.loads(record.read_text(encoding="utf-8"))
    source: object = held.get("source") if isinstance(held, dict) else None
    if not isinstance(source, str) or not source:
        raise ValueError(f"{record} names no source file, so its strings cannot be told from a deleted file's")
    return Path(source)


def main(derived: Path, catalog: Path) -> int:
    # A build that went on from a kept one (item 4276) may still hold the strings of a file that was deleted since.
    records: list[Path] = extracted_files(derived)
    inputs: list[Path] = [record for record in records if source_of(record).is_file()]
    if len(inputs) < len(records):
        print(f"left out {len(records) - len(inputs)} .stringsdata of deleted files", file=sys.stderr)
    if not inputs:
        print(f"no .stringsdata under {derived}: build DotNext first", file=sys.stderr)
        return 2
    subprocess.run(["xcrun", "xcstringstool", "sync", catalog, "--stringsdata", *inputs], check=True)
    catalog.write_text(stable_catalog(json.loads(catalog.read_text(encoding="utf-8"))), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(*(Path(arg) for arg in sys.argv[1:])))
