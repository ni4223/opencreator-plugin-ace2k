import itertools
import time

import pytest
from world import ACE2K, NEW, SCALE, World

import ace_firmware
import background
import flasher
import release


def offline(*args, **kwargs):
    raise OSError("no internet")


class Command:
    """Runs the command against a World, and collects what the user sees."""

    def __init__(self, monkeypatch, capsys):
        self.capsys = capsys
        monkeypatch.setattr(background, "start", self.start)
        self.patch = monkeypatch
        seconds = itertools.count(999_999, -1)  # the printer's clock can go back
        monkeypatch.setattr(
            time,
            "strftime",
            lambda f, *_: f.replace("%Y%m%d-%H%M%S", f"20261224-{next(seconds):06}"),
        )

    def start(self, job, log):  # in this process; test_processes.py has the real one
        log.touch()
        said = self.capsys.readouterr().out
        job(0)
        log.write_text(self.capsys.readouterr().out)
        print(said, end="")

    def __call__(self, world, *words, answer="yes"):
        self.patch.setattr(flasher, "run", world.run)
        self.patch.setattr(flasher, "load", world.load)
        self.patch.setattr(flasher, "ask", world.ask)
        self.patch.setattr(flasher, "status", world.status)
        self.patch.setattr(flasher, "in_use", lambda s, port: world.port_in_use)
        self.patch.setattr(release.fetch, "__defaults__", (offline,))
        self.questions = 0

        def ask(question):
            self.questions += 1
            return answer() if callable(answer) else answer

        self.status = ace_firmware.main(list(words), world.s, world.printer, ask)
        self.text = self.capsys.readouterr().out
        self.last = self.text.strip().splitlines()[-1]
        assert world.wrong == [], self.text
        assert not world.paused, "Klipper is still held"
        assert world.klippy, "Klipper is off"
        return self


@pytest.fixture
def command(monkeypatch, capsys):
    return Command(monkeypatch, capsys)


@pytest.fixture
def world(tmp_path):
    """The ACE has the original firmware."""
    return World(tmp_path)


@pytest.fixture
def world2k(tmp_path, command):
    """The ACE has ace2k, put there by the command, with a calibration saved since."""
    world = World(tmp_path)
    assert command(world, ACE2K).status == 0
    assert world.firmware == NEW
    with (world.s.config / "printer.cfg").open("a") as f:
        f.write(SCALE)
    world.log.clear()
    world.asked = world.restarts = 0
    return world
