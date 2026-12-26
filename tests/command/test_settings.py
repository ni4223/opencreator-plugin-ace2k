"""The real Settings, which the other tests replace in part: do its checksums fit the files?"""

import dataclasses
import hashlib
import os
import shutil
from pathlib import Path

import pytest
from world import ACE2K, ORIGINAL, ROOT

import ace_firmware
import flasher
import release
from settings import Settings


@pytest.fixture
def real(tmp_path):
    (tmp_path / "config/ace_firmware").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    return dataclasses.replace(Settings(), data=tmp_path / "data", config=tmp_path / "config")


@pytest.mark.parametrize("target", [ACE2K, ORIGINAL])
def test_check_files_accepts_this_repository(real, monkeypatch, target):
    """All that comes with the plugin is checked for real. The rest is downloaded or the user's."""
    check, elsewhere = ace_firmware._check_sum, []

    def check_sum(file, sha256):
        if ROOT in file.parents:
            check(file, sha256)
        else:
            elsewhere.append((file, sha256))

    monkeypatch.setattr(ace_firmware, "_check_sum", check_sum)
    monkeypatch.setattr(release, "fetch", lambda s, target: None)
    monkeypatch.setattr(flasher, "load", lambda pyz: None)
    original = real.image(ORIGINAL)
    original.file.write_bytes(b"")
    ace_firmware._check_files(real, target)
    images = {target: real.image(target), ORIGINAL: original}.values()
    expected = [(real.flasher, real.flasher_sha256), *((i.file, i.sha256) for i in images)]
    assert elsewhere == expected


@pytest.mark.skipif("ACE2K_FLASH" not in os.environ, reason="ACE2K_FLASH isn't set")
def test_check_files_with_the_real_release(real, monkeypatch):
    """Nothing is replaced but AFC's firmware, which isn't free to share."""
    flash = Path(os.environ["ACE2K_FLASH"])
    if not (flash.parent / "ace2k-0.17.1.bin").is_file():
        pytest.skip("ace2k-0.17.1.bin isn't next to ACE2K_FLASH")
    for file, _ in real.release_files(ACE2K):
        shutil.copy(flash.parent / file.name, file)
    own = real.image(ORIGINAL).file
    own.write_bytes(b"AFC's")
    image = Settings.image

    def with_own(self, kind):
        found = image(self, kind)
        sha256 = hashlib.sha256(b"AFC's").hexdigest()
        return found if kind == ACE2K else dataclasses.replace(found, sha256=sha256)

    monkeypatch.setattr(Settings, "image", with_own)
    ace_firmware._check_files(real, ACE2K)
