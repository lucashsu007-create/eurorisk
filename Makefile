.PHONY: all update build test lint app

# One command from raw data to dashboard data: fetch new ECB days, rebuild every derived table.
all:
	uv run eurorisk all

update:
	uv run eurorisk update

build:
	uv run eurorisk build

test:
	uv run pytest

lint:
	uv run ruff check src tests app

app:
	uv run streamlit run app/dashboard.py
