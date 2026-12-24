# Platform tiers

| Platform | Support |
| --- | --- |
| macOS 15.2 and later | **Tier 1, supported.** Dot is developed and tested on Apple silicon. It installs from source. Dot Pair, the window that pairs a phone, needs macOS 26. |
| Windows and Linux | **Not yet supported.** Dot's background service and Mac tools depend on macOS. Linux runs a subset of the development checks. |

The iPhone app connects to Dot running on a Mac. [Phone setup](phone.md)

## Host capabilities

The authenticated daemon endpoint `GET /api/capabilities` reports the host platform and which OS-level integrations
(desktop control, AppleScript, Safari, iMessage, Keychain, launchd, shell sandbox, native voice, keep-awake, and
portable browser/schedules/MCP) are supported by the platform running the daemon (item 2933).

See [Maturity](maturity.md) for dated evidence from real runs and the gaps those runs leave open.
