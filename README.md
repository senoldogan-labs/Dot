# Dot

[Start here: a plain guide to Dot](docs/guide.md) · [Türkçe](docs/guide.tr.md)

Dot is an always-on, open-source autonomous agent for macOS. Give it a goal in plain words and it uses your Mac's
apps, files and browser to work toward it, with a record of what it did. You use it from its iPhone app, Dot Next, or
from the command line.

<img src="docs/images/phone.png" width="260" alt="A completed Dot task on an iPhone, with its steps and answer">

- **Written safety contract.** Dot tracks untrusted input with taint and uses a macOS sandbox for shell commands
  by default. [Safety and privacy](docs/safety.md#safety)
- **Deep macOS control.** Dot uses native app commands and AppleScript alongside desktop and browser controls.
  [Deep-OS](docs/deep-os.md)
- **No telemetry.** Your chosen models and the services a task uses still receive the data sent to them.
  [What leaves this Mac](docs/safety.md#what-leaves-this-mac)

Install from source with [uv and the checkout prerequisites](docs/index.md#install-from-source).

```sh
git clone https://github.com/senoldogann/Dot.git
cd Dot
uv run dotx setup
```

[Docs site](https://senoldogann.github.io/Dot/) · [Getting started](docs/index.md) · [MIT License](LICENSE)

[Platform tiers](docs/platforms.md) · macOS is supported. Windows and Linux are not yet supported.
