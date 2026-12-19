# Platform tiers

| Platform | Support |
| --- | --- |
| macOS 15.2 and later | **Tier 1, supported.** Dot is developed and tested on Apple silicon. The signed desktop app ships in a universal DMG. |
| Windows and Linux | **Not yet supported.** Dot's background service and Mac tools depend on macOS. Linux runs a subset of the development checks. |

The iPhone app and the phone web app connect to Dot running on a Mac. [Phone setup](phone.md)

## Host capabilities

The authenticated daemon endpoint `GET /api/capabilities` reports the host platform and which OS-level integrations
(desktop control, AppleScript, iMessage, Keychain, launchd, shell sandbox, native voice, USB phone control,
keep-awake, and portable browser/schedules/MCP/web UI) are supported by the platform running the daemon (item 2933).

See [Maturity](maturity.md) for dated evidence from real runs and the gaps those runs leave open.
