.PHONY: all update build test lint app site

# One command from raw data to dashboard data: fetch new ECB days, rebuild every derived table.
all:
	uv run eurorisk all

update:
	uv run eurorisk update

build:
	uv run eurorisk build

test:
	uv run pytest
	node --test site/tests/*.test.mjs

lint:
	uv run ruff check src tests app

app:
	uv run streamlit run app/dashboard.py

# Website explorer data for the local preview (site/index.html); add --to <dir> to sync the site.
site:
	uv run python tools/export_site.py
