"""CLI for loading baseline data into the configured storage backend.

Usage:
    python -m scripts.seed_data            # seed only if the store is empty
    python -m scripts.seed_data --force    # re-seed regardless
"""

from __future__ import annotations

import argparse
import sys

from app.config import get_settings
from app.logging_setup import configure_logging
from app.repositories.factory import get_repository
from app.seed import seed_analysts, seed_baseline


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns a process exit code."""
    parser = argparse.ArgumentParser(description="Seed baseline users and transactions.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Seed even when the store already contains transactions.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.log_level)

    repository = get_repository()
    written = seed_baseline(repository, force=args.force)
    analysts = seed_analysts()

    print(f"Backend          : {settings.storage_backend}")
    print(f"Rows written     : {written}")
    print(f"Analysts created : {analysts}")
    print(f"Total stored     : {repository.count()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
