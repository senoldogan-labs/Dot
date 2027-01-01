# Dot

- Before you change anything, read [docs/writing-a-change.md](docs/writing-a-change.md).
- `scripts/check.sh` runs the gate's checks that run on this machine; [docs/development.md](docs/development.md) says
  how a change lands.
- Point `DOT_HOME`, `DOT_LOG_DIR` and `DOT_CHROME_DIR` at throwaway folders for every test run and every `dotx` you run.
- `PLAN.md`, `reports/` and `config.toml` are the owner's local files: never commit them.
- Judge a change by [product](docs/product.md), [design](docs/design.md) and the [threat model](docs/threat-model.md);
  prove it works with the `verify` skill.
- No new test but the one that shows the fault, unless you can name the mistake it alone would notice; a useless test is
  deleted, a flaky one mended or deleted the same day.
- An item's records: [roadmap/README.md](roadmap/README.md) and [changes/README.md](changes/README.md).
