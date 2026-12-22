"""The ports at which WebDriverAgent on the owner's iPhone answers (items 2343, 2345): its server (8100) and its picture
stream (9100). WebDriverAgent asks for no password, so nothing of Dot reaches them: the sandbox of a run's processes and
Dot's browser refuse them at every host, as a phone answers at its Tailscale address, at the home network's and behind
any name."""

DEFAULT_PHONE_PORTS: tuple[int, ...] = (8100, 9100)
