"""ace2k's real flasher (0.17.1) with our arguments, on ace2k's own simulated ACE and Klipper."""

import os
import sys
import termios
import types

import pytest
from world import ACE2K, LOADER, NEW, ORIGINAL, FakeSettings, Firmware, Image

import flasher

# ACE2K: a checkout of https://github.com/tobecwb/ace2k, v0.17.1. ACE2K_FLASH: its ace2k_flash.pyz
if not (os.environ.get("ACE2K") and os.environ.get("ACE2K_FLASH")):
    pytest.skip("ACE2K and ACE2K_FLASH aren't set", allow_module_level=True)
sys.path.insert(0, os.environ["ACE2K_FLASH"])
sys.path.insert(0, os.environ["ACE2K"] + "/firmware/tests/python")
import flash_sim as sim  # noqa: E402

FACTORY = Firmware(ORIGINAL, "AFCACE2PRO")


@pytest.fixture
def ace(tmp_path, monkeypatch):
    """ace(state, klipper=...): a simulated ACE, and how to ask and flash it."""

    tmp = tmp_path / "ace"
    tmp.mkdir()

    ask, status = flasher.ask, flasher.status  # the real ones, also when Command has fakes

    def make(state, klipper="off", **settings):
        clock, unit, host, new = sim.setup(tmp, state, image=sim.ace2k_image(version="0.17.1"))
        unit.version, unit.ace2k_version = "AFCACE2PRO", "0.17.1"
        for name, value in settings.items():
            setattr(host if hasattr(host, name) else unit, name, value)
        if klipper == "off":
            host.stop_klipper_now()
        factory = tmp / "factory.bin"
        factory.write_bytes(sim.factory_image())
        s = FakeSettings(here=tmp, data=tmp, work=tmp / "cal", proc=host.proc)
        monkeypatch.setattr("ace2k_flash.wire.SerialLink", lambda p, b=230400: host.open_link(p, b))
        monkeypatch.setattr("ace2k_flash.wire.Clock", lambda: clock)
        monkeypatch.setattr(flasher, "time", types.SimpleNamespace(monotonic=clock.now))
        monkeypatch.setattr("ace2k_flash.flasher.Deps", lambda **real: host.deps())

        def flash(target):
            from ace2k_flash.flasher import main

            image = Image(NEW, new, "") if target == ACE2K else Image(FACTORY, factory, "")
            return main(flasher.command(s, image, host.port)[3:])

        return types.SimpleNamespace(
            flash=flash, ask=lambda first=ORIGINAL: ask(s, host.port, first), host=host,
            status=lambda: status(s, host.port),
            unit=unit, in_use=lambda: flasher.in_use(s, host.port),
        )  # fmt: skip

    return make


def test_forward(ace):
    ace = ace("factory")
    assert ace.ask() == FACTORY
    assert ace.flash(ACE2K) == 2, ace.host.text()  # "flashed, the caller starts Klipper"
    assert ace.ask(ACE2K) == NEW
    assert list((ace.host.tmp / "cal").glob("ace-calibration-*"))


@pytest.mark.parametrize("target", [ACE2K, ORIGINAL])
def test_over_the_cable(ace, target):
    """From ace2k. Klipper is off, so it makes no difference what Klipper is like."""
    ace = ace("ace2k")
    assert ace.ask() == NEW
    assert ace.flash(target) in (0, 2), ace.host.text()
    assert ace.ask().kind == target
    assert ace.host.gcodes == [] and ace.host.commands == []


@pytest.mark.parametrize("target", [ACE2K, ORIGINAL])
@pytest.mark.parametrize("baud", [230400, 1000000])
def test_from_the_loader(ace, target, baud):
    ace = ace("recovery", boot_baud=baud)
    assert ace.ask().kind == LOADER.kind
    assert ace.flash(target) in (0, 2), ace.host.text()
    assert ace.ask().kind == target


@pytest.mark.parametrize("target", [ACE2K, ORIGINAL])
def test_refusal_by_a_busy_ace(ace, target):
    """ace2k's own last word, after Klipper has stopped: its dryer heats or a lane moves."""
    ace = ace("ace2k", enter_accepted=False)
    assert ace.flash(target) == 3, ace.host.text()  # "refused, and nothing was changed"
    assert "refused to enter recovery" in ace.host.text()
    assert ace.ask() == NEW


@pytest.mark.parametrize("patched", [False, True], ids=["unpatched", "disconnect patch"])
@pytest.mark.parametrize("target", [ACE2K, ORIGINAL])
def test_whole_command(request, ace, target, patched, command):
    """The whole command in one go, with the real flasher in the place of the fake one."""
    world = request.getfixturevalue("world" if target == ACE2K else "world2k")
    world.optional = patched
    ace = ace("factory" if target == ACE2K else "ace2k", klipper="on")
    host = ace.host

    def klipper_as_it_is():
        host.running, host.configured = world.klippy is not None, world.klippy == ACE2K
        host.state_override = "ready" if patched else None
        host._sync_proc()

    def run(s, image, port, log, keep_open=()):
        klipper_as_it_is()
        ace.flash(target)
        log.write_text(host.text())
        world.firmware = ace.ask(first=target)

    world.run = run
    world.ask = lambda s, port, first=ORIGINAL: ace.ask(first)
    world.status = lambda s, port: ace.status()
    answer_status(ace, b"", [b""] * 4)
    command(world, target)
    assert command.status == 0, command.text
    assert world.firmware.kind == world.klippy == target
    assert host.gcodes == [] and host.commands == []


# --- the one question that ace2k's flasher doesn't have ---------------------------------------
def answer_status(ace, dryer, lanes, silent=0):
    """Let the simulated original firmware answer GET_STATUS, but not the first times."""
    dryer = b"" if dryer is None else sim.fl.pb_bytes(2, dryer)
    payload = dryer + sim.fl.pb_uint(3, 22) + b"".join(sim.fl.pb_bytes(9, lane) for lane in lanes)
    real, asked = ace.unit._answer, []

    def answer(frame):
        if frame.cmd != 6 or ace.unit.state != "factory":
            return real(frame)
        asked.append(frame)
        return None if len(asked) <= silent else sim.reply(0x80, frame.seq, 6, payload)

    ace.unit._answer = answer
    return asked


EMPTY, FULL = b"\x08\x00", b"\x10\x02"  # the lane is ready; its filament was identified


@pytest.mark.parametrize(
    ("dryer", "found"),
    [(None, ""), (b"", ""), (b"\x08\x00", "")]
    + [(bytes([8, n, 16, 45]), state) for n, state in enumerate(flasher.DRYER) if n],
)
def test_dryer_of_the_original_firmware(ace, dryer, found):
    ace = ace("factory")
    asked = answer_status(ace, dryer, [b"", EMPTY, FULL, b"\x10\x01"], silent=2)
    assert ace.status() == ([True, True, False, False], found)
    # byte for byte what AFC sends for its get_status
    assert [(f.addr, f.cmd, f.payload) for f in asked] == [(0, 6, b"")] * 3
    assert set(ace.unit.received) == {6}


@pytest.mark.parametrize("state", ["factory", "recovery", "ace2k", "off"])
def test_dryer_is_not_known_without_an_answer(ace, state):
    assert ace(state).status() == ([], "not known")


@pytest.mark.parametrize("dryer", [b"\x08", b"\x10\x2d\x0a\x05", b"\x0a\x00", b"\x08\x06"])
def test_dryer_is_not_known_from_a_broken_answer(ace, dryer):
    """Cut short, a field of the wrong type, or a state that nobody knows."""
    ace = ace("factory")
    answer_status(ace, dryer, [b""] * 4)
    assert ace.status() == ([], "not known")


def test_dryer_is_not_known_when_a_message_is_a_number(ace):
    ace = ace("factory")
    ace.unit._answer = lambda f: sim.reply(0x80, f.seq, f.cmd, sim.fl.pb_uint(2, 0))
    assert ace.status() == ([], "not known")


@pytest.mark.parametrize("at", ["write", "read", "clear"])
def test_cable_drops_during_a_question(ace, world, command, monkeypatch, at):
    """pyserial raises termios.error then, which is no OSError. Klipper must come back ready."""

    def drop(*args):
        raise termios.error(5, "Input/output error")

    ace, before = ace("factory"), (world.s.config / "printer.cfg").read_bytes()
    monkeypatch.setattr(ace.unit, at, drop)
    assert ace.ask() is None and ace.unit.closed
    world.status, world.stop_stops_boards = lambda s, port: ace.status(), True
    command(world, ACE2K)
    assert command.last.startswith("STOPPED. I can't read") and "flash" not in world.log
    assert world.state == "ready" and world.restarts == 1
    assert (world.s.config / "printer.cfg").read_bytes() == before


def test_only_this_one_question_is_added(ace, monkeypatch):
    from ace2k_flash import wire

    allowed = wire.ALLOWED_COMMANDS - {6}
    monkeypatch.setattr(wire, "ALLOWED_COMMANDS", allowed)
    ace("factory").status()
    assert allowed | {6} == wire.ALLOWED_COMMANDS


def test_port_in_use(ace):
    ace = ace("ace2k", klipper="ready")
    assert ace.in_use()
    ace.host.stop_klipper_now()
    assert not ace.in_use()


def test_nothing_answers(ace):
    assert ace("off").ask() is None
