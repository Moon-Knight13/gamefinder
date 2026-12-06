# Contributing to GameFinder

Thanks for your interest in contributing! GameFinder is a personal project but
pull requests and feedback are welcome.

## Reporting Issues

- **Bugs** — [open a bug report](https://github.com/Moon-Knight13/gamefinder/issues/new?template=bug_report.yml)
- **Feature ideas** — [open a feature request](https://github.com/Moon-Knight13/gamefinder/issues/new?template=feature_request.yml)
- **Security** — see [SECURITY.md](SECURITY.md) for responsible disclosure

## Development Setup

```bash
git clone https://github.com/Moon-Knight13/gamefinder.git
cd gamefinder
pip install -e ".[dev]"
cp .env.example .env       # add your DISCORD_TOKEN
```

## Before Submitting a PR

1. **Run the test suite** — `pytest -v` (386 tests must pass)
2. **Run the linter** — `ruff check .` (must be clean)
3. **One PR per change** — keep PRs focused and small
4. **Write tests** for new features or bug fixes
5. **Follow existing patterns** — match the code style you see in the codebase

## Code Guidelines

- All DB queries must include `guild_id` in the WHERE clause (guild isolation)
- Never commit credentials or tokens — `.env` stays out of git
- Bot uses slash commands only — no message content parsing
- Keep dependencies minimal — no external services beyond Discord

## License

By contributing, you agree that your contributions will be licensed under
the [MIT License](LICENSE).
