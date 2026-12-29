# Getting started

Dot runs on your Mac, and you talk to it from **Dot Next**, its iPhone app. Pairing the two needs **Dot Pair**, a small
window on the Mac. So you need:

- a Mac with macOS 26 or later (Dot's engine alone runs on macOS 15.2 or later, but Dot Pair needs macOS 26);
- an iPhone with iOS 26 or later.

The [plain guide](guide.md) walks through the whole way to a first answer.

## Install from source

Install [uv](https://docs.astral.sh/uv/), Python 3.13, ripgrep and Xcode's Command Line Tools. You can install uv and
ripgrep with [Homebrew](https://brew.sh) (`brew install uv ripgrep`), Python with `uv python install 3.13` and the
Command Line Tools with `xcode-select --install`. Install [Google Chrome](https://www.google.com/chrome/) if you want
Dot to use its browser tools.

```sh
git clone https://github.com/senoldogan-labs/Dot.git
cd Dot
uv run dotx setup
pair/install.sh
```

`uv run dotx setup` installs the project dependencies, lets you choose a model and sets up the service.
`pair/install.sh` builds Dot Pair, puts it in Applications and opens it. [Checkout setup details](overview.md#install)

## Put Dot Next on the iPhone

Dot Next is experimental and is not in the App Store. Install **Dot Next Agent** from TestFlight if you were invited.
If not, build it with Xcode and your own Apple developer account
([Install from Xcode](https://github.com/senoldogan-labs/Dot/blob/main/ios/README.md#install-from-xcode), steps 1 to 3,
after you put your own team and app identifiers in `ios/project.yml`).

## Pair the iPhone

Press the button Dot Pair shows until a QR code appears, install Tailscale on the iPhone and sign in with the same
account, then scan the code with Dot Next. [The guide's steps](guide.md#pair-the-two) ·
[Phone setup and pairing](phone.md)

## Connect a model

Choose a provider during setup. Later, add or replace a key in **Settings › AI services** on the iPhone, and pick the
model of a task in the message box. For Ollama, start its local server and install a model that supports tools. Ollama
cloud models also require `ollama signin`. Hosted models receive the conversation and the tool results a task uses.
[Models and providers](models.md) · [What leaves this Mac](safety.md#what-leaves-this-mac)

## Start your first chat

In Dot Next, tap the write button on **Chats** and type a goal, such as “Make a checklist for packing for a weekend
trip.” Read the [safety contract](safety.md#safety) before asking Dot to work with files or accounts you care about.
