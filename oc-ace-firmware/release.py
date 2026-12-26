"""ace2k's flasher and firmware: from its own release on GitHub, and checked."""

import contextlib
import hashlib
import http.client
import os
import ssl
import urllib.request


class ReleaseError(Exception):
    """A file isn't there and can't be downloaded."""


def fetch(s, target, urlopen=urllib.request.urlopen):
    """Download what target needs and isn't in the plugin's data folder yet."""
    files = s.release_files(target)
    for file, checksum in files:
        if file.is_file() and sha256(file.read_bytes()) == checksum:
            continue
        own = s.certificates if s.certificates.exists() else None
        try:
            context = ssl.create_default_context(cafile=own)
            with urlopen(s.release + file.name, timeout=60, context=context) as answer:
                data = answer.read()
            if sha256(data) != checksum:
                raise OSError("The download isn't the file I expect")
            write(file, data)
        except (OSError, http.client.HTTPException) as e:
            links = "\n".join(f"  {s.release}{file.name}" for file, _ in files)
            raise ReleaseError(
                f"I can't download {file.name}: {e}\n"
                f"Download this on your computer, and copy it to {file.parent}\n{links}"
            ) from e


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def write(file, data):
    """Replace the file in one step, so a power cut never leaves half of it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_name(file.name + ".new")
    try:
        with new.open("wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        new.replace(file)
    finally:
        with contextlib.suppress(OSError):
            new.unlink()
