"""The pinned Mac dictation download and its two readings of Turkish speech."""

import asyncio
import hashlib
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

import httpx

from dotagent.core.logs import get_logger

log = get_logger(__name__)
_URL = "https://github.com/senoldogan-labs/Dot/releases/download/turkish-dictation-1/listen.zip"
_SHA = "b03d01fd9e5baf59e8a5ccb2682d6faf8e81ea473f407cfc4360fe4c025ec4e4"
TURKISH_FILES = {
    "listen": "79e237c7107788474870c718fd1de472e7e06c73e3c1d31fd6bbb0042d5fd3f6",
    "tr-az.tzf": "7026d94521e77c9a85daa14a24a5b255cb27fce9455de2bb4d1c92a3ff2cd3e6",
    "vad.onnx": "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31",
}

# Each name with how it is said or misheard. A form of six letters or more is taken for the name without asking the
# model (:func:`dotagent.voice.correction.phonetic_matches`), so none may be an ordinary Turkish word or phrase.
WORDS = {
    "Cloudflare": "klaudfler, klaudufler, Claudefler, Claude flor, kılavuz filler",
    "Vercel": "versel, verseyle",
    "GitHub": "githab",
    "checkout": "çekaut",
    "deploy": "diploy, diplog",
    "pull request": "pul rikuest",
    "merge": "mörç, mörc et",
    "branch": "brenç, branş",
    "commit": "komit",
    "Docker": "dakır",
    "container": "konteynır",
    "Supabase": "supabeyz",
    "Stripe": "strayp",
    "webhook": "vebhuk",
    "npm install": "en pi em instol",
    "build": "bild",
    "TypeScript": "taypskript, said script",
    "push": "puş",
    "Claude Code": "klod kod, klocod, clone con",
    "Codex": "kondeks",
    "terminal": "",
    "Kubernetes": "kubernetis",
    "Python": "payton",
    "debug": "dibag",
    "cache": "keş",
}


def projects(workspace: Path) -> list[str]:
    """Only names of repositories in Dot's workspace, never absolute paths or file contents."""
    try:
        return sorted(
            p.name
            for p in workspace.iterdir()
            if re.fullmatch(r"[\w.-]{2,40}", p.name) and not p.is_symlink() and (p / ".git").exists()
        )[:16]
    except OSError:
        return []


def install(folder: Path, data: bytes) -> None:
    """Put the pinned archive's files in ``folder``; ``ValueError`` when it is not the archive this version names."""
    if hashlib.sha256(data).hexdigest() != _SHA:
        raise ValueError("unexpected dictation download")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    with tempfile.TemporaryDirectory(dir=folder) as temp, zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in ("LICENSE", "NOTICE.md", "tr-az.tzf", "vad.onnx", "listen"):
            path = Path(temp) / name
            path.write_bytes(archive.read(name))
            path.chmod(0o700 if name == "listen" else 0o600)
            path.replace(folder / name)


async def download(folder: Path) -> None:
    """Fetch and install the archive. A failure is logged and leaves Apple's dictation in its place."""
    try:
        async with asyncio.timeout(120), httpx.AsyncClient(follow_redirects=True) as client:
            async with client.stream("GET", _URL) as response:
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 48_000_000:
                        raise ValueError("oversized dictation download")
            await asyncio.to_thread(install, folder, bytes(data))
    except (httpx.HTTPError, TimeoutError, OSError, ValueError, zipfile.BadZipFile, KeyError) as error:
        log.warning("dictation_download_failed", reason=type(error).__name__)


def readings(output: bytes) -> tuple[str, str]:
    """The hearing with the word list and the one without, from what the program printed."""
    answers: list[str] = []
    words: list[str] = []
    for line in output.splitlines():
        if line == b"null":
            answers.append(" ".join(words).strip())
            words.clear()
        else:
            words.extend(word["text"] for word in json.loads(line))
    if len(answers) != 2 or words:
        raise ValueError("incomplete dictation")
    plain, guided = answers
    return guided or plain, plain
