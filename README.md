<p align="center">
  <picture>
    <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/images/hero-narrow-dark.webp">
    <source media="(max-width: 600px)" srcset="docs/images/hero-narrow-light.webp">
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.webp">
    <img src="docs/images/hero-light.webp" width="100%" alt="Dot, the agent that lives on your Mac. Ask from your iPhone. Dot works in your apps, files and browser, and asks before what matters.">
  </picture>
</p>

<p align="center">
  <a href="docs/guide.md"><b>Start here</b></a> ·
  <a href="docs/guide.tr.md">Türkçe</a> ·
  <a href="https://senoldogan-labs.github.io/Dot/">Docs</a> ·
  <a href="docs/safety.md">Safety</a> ·
  <a href="docs/roadmap.md">Roadmap</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

<p align="center">
  <a href="https://github.com/senoldogan-labs/Dot/actions/workflows/gate.yml"><img src="https://img.shields.io/github/actions/workflow/status/senoldogan-labs/Dot/gate.yml?branch=main&style=flat-square&label=checks&labelColor=1d1a17" alt="Checks on main"></a>
  <a href="docs/platforms.md"><img src="https://img.shields.io/badge/macOS-15.2%2B-2f62b5?style=flat-square&labelColor=1d1a17" alt="macOS 15.2 or later"></a>
  <a href="docs/phone.md"><img src="https://img.shields.io/badge/iOS-26%2B-2f62b5?style=flat-square&labelColor=1d1a17" alt="iOS 26 or later"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-6b4a2f?style=flat-square&labelColor=1d1a17" alt="MIT License"></a>
</p>

Dot is an open-source agent on your own Mac. Ask in plain words, from its iPhone app or the terminal. Every step it takes
is recorded.

- *"Find the hotel confirmation in my inbox and tell me the check-in time."*
- *"Every weekday at 7:30, tell me today's meetings."*
- *"The site still shows the old prices. Can you fix it?"*

## What it does

<table>
  <tr>
    <td align="center" width="50%"><img src="docs/images/dot-browser.webp" width="150" alt=""><br><b><a href="docs/browser-and-computer-use.md">Works the web</a></b><br>Reads, clicks and fills in pages in its own Chrome. You can watch, and take over.</td>
    <td align="center" width="50%"><img src="docs/images/dot-mac.webp" width="150" alt=""><br><b><a href="docs/deep-os.md">Uses your Mac</a></b><br>Apps, windows and settings. Where one command does the job, it uses that.</td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/images/dot-writes.webp" width="150" alt=""><br><b><a href="docs/runs.md">Writes and codes</a></b><br>Files, documents, code and shell, with several helpers side by side.</td>
    <td align="center" width="50%"><img src="docs/images/dot-memory.webp" width="150" alt=""><br><b><a href="docs/memory-and-schedules.md#memory">Remembers</a></b><br>Notes on you and how you like things done. Read, change or delete them.</td>
  </tr>
  <tr>
    <td align="center" width="50%"><img src="docs/images/dot-schedule.webp" width="150" alt=""><br><b><a href="docs/memory-and-schedules.md">Works on time</a></b><br>Once, or every morning, while your Mac is awake.</td>
    <td align="center" width="50%"><img src="docs/images/dot-asks.webp" width="150" alt=""><br><b><a href="docs/autonomy.md">Asks first</a></b><br>By default, risky steps wait for your yes. You can loosen that. Payments always wait.</td>
  </tr>
</table>

## In your pocket

Dot Next is a native iPhone app. You get the answer first; the steps are a tap away. Helpers show what they do and since
when, and each has a stop. Charts, pages, files and pictures stand in the chat.

<p align="center">
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/screen-answer-dark.webp"><img src="docs/images/screen-answer-light.webp" width="262" alt="A chat: Dot finds the hotel's check-in time in a mail and says how to get there from the airport"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/screen-helpers-dark.webp"><img src="docs/images/screen-helpers-light.webp" width="262" alt="A chat: three helpers compare standing desks, each with its time and a stop button"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/screen-chart-dark.webp"><img src="docs/images/screen-chart-light.webp" width="262" alt="A chat: a bar chart of the electricity used at home in two years, and one sentence on it"></picture>
</p>

<p align="center"><i>Real screens of the app, with made-up chats.</i></p>

## Get started

Dot itself needs a Mac (macOS 15.2 or later) and a model: a local one, an API key or a plan you already have. Install
[Google Chrome](https://www.google.com/chrome/) too, so that it can use the web.

```sh
brew install uv ripgrep
git clone https://github.com/senoldogan-labs/Dot.git
cd Dot
uv run dotx setup    # picks a model and starts Dot
uv run dotx run "Find the opening hours of the Helsinki Central Library and save them to hours.md"
```

### Add your iPhone

> [!IMPORTANT]
> Dot Next is experimental and not in the App Store. You [build it with Xcode](ios/README.md#install-from-xcode), with
> your own Apple developer account and your own app identifiers.

The phone needs iOS 26, the Mac macOS 26, and both need [Tailscale](https://tailscale.com), which links them privately.
Then `pair/install.sh` opens Dot Pair, the window on the Mac that shows the code your phone scans.

The [plain guide](docs/guide.md) walks through every step, from an empty Mac to a first answer.

## Your Mac, your rules

- **No telemetry.** Nothing goes to the people who make Dot. The model you choose and the services a task uses get what
  that task sends them. [What leaves this Mac](docs/safety.md#what-leaves-this-mac)
- **Your choice of model.** The default runs in Ollama's cloud; OpenAI, Anthropic, Google, OpenRouter and others work
  too. To keep conversations on your Mac, make a local model the default and use it for your tasks.
  [Models](docs/models.md) · [What else that takes](docs/safety.md#what-leaves-this-mac)
- **Rules you can read.** Every action passes one written policy. How much it leaves to you is your choice, chat by chat.
  [Safety](docs/safety.md#safety) · [Threat model](docs/threat-model.md)
- **A stop that stops.** One task, or everything at once.

Found a hole? [Report it privately](SECURITY.md).

## Go deeper

| Use it | Extend it | Build it |
| --- | --- | --- |
| [Dot on the phone](docs/phone.md) | [Apps, MCP, skills and plugins](docs/extending.md) | [Development](docs/development.md) |
| [Bots and teams](docs/agents-and-campaigns.md) | [Configuration](docs/configuration.md) | [Product](docs/product.md) and [design](docs/design.md) principles |
| [Voice](docs/voice.md) | [Command line](docs/command-line.md) | [What is proven, and what is not](docs/maturity.md) |

<p align="center"><sub><a href="LICENSE">MIT License</a></sub></p>
