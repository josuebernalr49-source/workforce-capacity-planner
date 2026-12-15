# Contributing

Thanks for your interest! This repository is part of a personal portfolio, but issues and pull requests are welcome.

## Development setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install          # optional: runs ruff on every commit
```

## Everyday commands

| Task | Command |
|---|---|
| Lint | `ruff check .` |
| Format | `ruff format .` |
| Tests | `pytest` |
| Coverage | `pytest --cov --cov-report=term-missing` |

A `Makefile` wraps the same commands (`make lint`, `make test`, ...).

## Ground rules

1. **Synthetic data only.** Never commit real records, names, IDs or file paths from any organization.
2. **Every business rule has a test.** If a rule changes a number, the PR says which number and why.
3. **Never fail silently.** Rows that are dropped, unmapped or unparsable must be counted and reported.
4. **Keep commits small** and use [Conventional Commits](https://www.conventionalcommits.org/)
   (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `perf:`, `chore:`).
5. Update `CHANGELOG.md` under *Unreleased*.
