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


def main(derived: Path, catalog: Path) -> int:
    inputs = extracted_files(derived)
    if not inputs:
        print(f"no .stringsdata under {derived}: build DotNext first", file=sys.stderr)
        return 2
    subprocess.run(["xcrun", "xcstringstool", "sync", catalog, "--stringsdata", *inputs], check=True)
    catalog.write_text(stable_catalog(json.loads(catalog.read_text(encoding="utf-8"))), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(*(Path(arg) for arg in sys.argv[1:])))
