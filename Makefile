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

# Stable path of the ESP32 (survives ttyUSB0 -> ttyUSB1 renumbering)
PORT ?= $(firstword $(wildcard /dev/serial/by-id/*) $(wildcard /dev/ttyUSB*))

firmware-upload:  # stop the daemon first: it holds the port
	@test -n "$(PORT)" || { echo "no ESP32 serial port found (USB cable?)"; exit 1; }
	@test -w "$(PORT)" || { echo "no write access to $(PORT): run 'newgrp uucp' or log out and in"; exit 1; }
	-systemctl --user stop iphone-hid 2>/dev/null
	cd firmware && uvx platformio run -t upload --upload-port "$(PORT)"

install:
	./scripts/install.sh
