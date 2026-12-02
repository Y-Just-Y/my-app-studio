"""Content-versioned URLs for trusted local static assets, refreshed per render."""

import hashlib
import os
from pathlib import Path
import re

STATIC_ROOT = Path(__file__).resolve().parent / "static"


def asset_url(name):
    """Hash ordinary files only; never accept a URL, traversal or linked path."""
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", name)
        or any(part in {"", ".", ".."} for part in name.split("/"))
    ):
        raise ValueError("Choose a local static asset.")
    path = STATIC_ROOT
    for part in ("", *name.split("/")):
        path = path / part
        if path.is_symlink() or (os.name == "nt" and path.is_junction()):
            raise ValueError("Static assets must use ordinary local paths.")
    if not path.is_file():
        raise ValueError("The static asset is unavailable.")
    try:
        with path.open("rb") as resource:
            version = hashlib.file_digest(resource, "sha256").hexdigest()
    except OSError:
        raise ValueError("The static asset is unavailable.") from None
    return f"/static/{name}?v={version}"
