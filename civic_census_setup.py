#!/usr/bin/env python3
"""Save only a Census API key at a private hidden prompt, without a network call."""

from getpass import getpass
import os
from pathlib import Path
import tempfile

from app.private_files import private_directory, private_file


def main():
    """The person enters their key privately; it never belongs in chat or Git."""
    folder = Path(__file__).resolve().parent / "runtime"
    private_directory(folder, app_owned=True)
    target = folder / "census.env"
    if target.is_symlink():
        raise ValueError("The private Census configuration must be an ordinary file.")
    print("Paste the free Census API key at the hidden prompt.")
    key = getpass("Census API key (hidden): ").strip()
    if not 16 <= len(key) <= 256 or not key.isascii() or not key.isalnum():
        raise ValueError("Check the Census key from your activation email.")
    descriptor, name = tempfile.mkstemp(prefix=".census-env-", dir=folder)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(f"CENSUS_API_KEY={key}\n")
        private_file(Path(name))
        os.replace(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    print("Private Census configuration saved. No API request was made.")


if __name__ == "__main__":
    main()
