"""Typed host platform capabilities (item 2933): reports which OS-level integrations are supported by the platform
running the daemon, so clients (web UI, desktop, phone) and future Linux/Windows adapters can discover platform
support instead of hardcoding macOS assumptions."""

from __future__ import annotations

import sys
from typing import Literal

from dotagent.core.types import FrozenModel
from dotagent.tools.groups import _PURPOSES, CORE_GROUP

type HostPlatform = Literal["macos", "linux", "windows", "other"]

_MACOS_ONLY_GROUPS: frozenset[str] = frozenset({"desktop", "phone", "codes"})
# Derived directly from ``dotagent.tools.groups`` so the portable set stays in lockstep with real group names.
PORTABLE_TOOL_GROUPS: frozenset[str] = frozenset({CORE_GROUP, *_PURPOSES}) - _MACOS_ONLY_GROUPS


class HostCapabilities(FrozenModel):
    """OS-level capabilities supported by the host platform running the Dot daemon."""

    platform: HostPlatform
    desktop_control: bool
    apple_script: bool
    imessage: bool
    keychain: bool
    launchd: bool
    shell_sandbox: bool
    voice_native: bool
    phone_usb: bool
    keep_awake: bool
    browser: bool
    web_ui: bool
    schedules: bool
    mcp: bool


def _platform_of(platform_name: str) -> HostPlatform:
    if platform_name == "darwin":
        return "macos"
    if platform_name.startswith("linux"):
        return "linux"
    if platform_name in ("win32", "cygwin", "msys"):
        return "windows"
    return "other"


def detect_capabilities(platform_name: str | None = None) -> HostCapabilities:
    """Detect host platform capabilities for ``platform_name`` (defaults to :data:`sys.platform`)."""
    host: HostPlatform = _platform_of(sys.platform if platform_name is None else platform_name)
    is_mac: bool = host == "macos"
    return HostCapabilities(
        platform=host,
        desktop_control=is_mac,
        apple_script=is_mac,
        imessage=is_mac,
        keychain=is_mac,
        launchd=is_mac,
        shell_sandbox=is_mac,
        voice_native=is_mac,
        phone_usb=is_mac,
        keep_awake=is_mac,
        browser=True,
        web_ui=True,
        schedules=True,
        mcp=True,
    )


def supported_tool_groups(caps: HostCapabilities) -> frozenset[str]:
    """Built-in tool groups from :mod:`dotagent.tools.groups` supported by a host with ``caps``."""
    groups: set[str] = set(PORTABLE_TOOL_GROUPS)
    if caps.desktop_control or caps.apple_script:
        groups.add("desktop")
    if caps.phone_usb:
        groups.add("phone")
    if caps.imessage:
        groups.add("codes")
    return frozenset(groups)
