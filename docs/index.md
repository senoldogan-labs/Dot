# Getting started

Install Dot on a Mac running macOS 15.2 or later. Dot runs on the Mac and you chat with it from your iPhone or the
command line.

## Install from source

Install [uv](https://docs.astral.sh/uv/), Python 3.13, ripgrep and Xcode's Command Line Tools. You can install uv and
ripgrep with `brew install uv ripgrep`, Python with `uv python install 3.13` and the Command Line Tools with
`xcode-select --install`. Install [Google Chrome](https://www.google.com/chrome/) if you want Dot to use its browser tools.

```sh
git clone https://github.com/senoldogann/Dot.git
cd Dot
uv run dotx setup
```

The last command installs the project dependencies, lets you choose a model and sets up the service. [Checkout setup
details](overview.md#install)

## Connect a model

Choose a provider during setup or open **Settings › AI services** on the phone to connect one, and the chat's settings
to choose the model of a task. For Ollama, start its local server and install a model that supports tools. Ollama cloud
models also require `ollama signin`. Hosted models receive the conversation and the tool results a task uses.
[Models and providers](models.md) · [What leaves this Mac](safety.md#what-leaves-this-mac)

## Start your first chat

In the iPhone app, or with `uv run dotx chat` on the Mac, type a goal, such as “Make a checklist for packing for a
weekend trip.” Open **Show steps** to see what Dot did. Read the [safety contract](safety.md#safety) before asking Dot
to work with files or accounts you care about.

## Connect your phone

Run `pair/install.sh` on the Mac and follow the steps **Dot Pair** shows to set up Tailscale. On your iPhone, sign in to
the same tailnet, then scan Dot Pair's QR code with Dot Next. [Phone setup and pairing](phone.md)
