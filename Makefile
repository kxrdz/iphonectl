# Developer tasks. `make check` is what CI runs.
.PHONY: check lint format typecheck test firmware firmware-upload install

check: lint typecheck test

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run shellcheck scripts/*.sh
	openspec validate --all --strict

format:
	uv run ruff check --fix .
	uv run ruff format .

typecheck:
	uv run mypy

test:
	uv run pytest

firmware:
	cd firmware && uvx platformio run

firmware-upload:  # stop the daemon first: it holds the port
	cd firmware && uvx platformio run -t upload --upload-port /dev/ttyUSB0

install:
	./scripts/install.sh
