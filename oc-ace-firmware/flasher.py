"""ace2k's own flasher (ace2k_flash.pyz): run it, and use its protocol code to ask the ACE.

The questions here only read. Run as a program, this file starts the flasher with the
baud-rate fix this printer needs: `flasher.py PYZ <the flasher's own arguments>`.

Klipper is always off when the flasher runs. It then reaches the ACE over its USB cable, whatever
runs on it, and ace2k itself refuses to leave while it heats or moves filament.
"""

import contextlib
import runpy
import signal
import subprocess
import sys
import time

from settings import ACE2K, ORIGINAL, RECOVERY, Firmware

RUN_LIMIT_S = 600  # a run takes about a minute and has its own time limits: longer is hung
ASK_ROUNDS = 3  # after a failed write the ACE may still be starting
REFUSED = "refused to enter recovery"  # what the flasher says when ace2k is warm or busy
GET_STATUS = 6  # of the original firmware's protocol
DRYER = ("", "starting", "keeping", "stopping", "ptc_error", "ntc_error")  # its states, as AFC says


def load(pyz):
    """Load the flasher's modules, and make 250000 baud possible. Before anything else here."""
    if str(pyz) not in sys.path:
        sys.path.insert(0, str(pyz))
    import ace2k_flash  # noqa: F401 - so that a problem shows now, not with Klipper stopped

    import ace2k_mips_baud  # not at the top: it needs pyserial, which only Klipper's Python has

    ace2k_mips_baud.install()


def command(s, image, port):
    """The flasher's command line. The same for both directions."""
    return [
        sys.executable, str(s.program / "flasher.py"), str(s.flasher),
        str(image.file), "--version", image.firmware.version, "--port", port, "--yes",
        "--moonraker", s.moonraker, "--calibration-dir", str(s.work), "--config-follows",
    ]  # fmt: skip


def run(s, image, port, log, keep_open=()):
    """Run the flasher until it ends. Its exit status isn't used: the ACE is asked.

    keep_open are files that stay open until the flasher ends, also when we are killed.
    """
    # It writes to a file, not to us: a pipe would end the flash if we were ended
    with log.open("wb") as out:
        subprocess.run(
            command(s, image, port),
            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, pass_fds=keep_open,
        )  # fmt: skip


def in_use(s, port):
    """Whether a program has the port open."""
    from ace2k_flash import host

    return bool(host.port_holders(port, s.proc))


def ask(s, port, first=ORIGINAL):
    """Ask the ACE itself what it runs. Only reads. None: nothing answered."""
    questions = [_ask_original, _ask_ace2k]
    if first == ACE2K:
        questions.reverse()
    for _ in range(ASK_ROUNDS):
        for question in questions:
            found = question(port)
            if found:
                return found
    return None


def status(s, port):
    """Ask the original firmware itself, as AFC does every 2 s: (lanes_empty, dryer) of an Ace."""
    from ace2k_flash import wire

    wire.ALLOWED_COMMANDS |= {GET_STATUS}  # the flasher never asks this one. It only reads

    def question(link):
        unit = wire.Unit(link, wire.Clock())
        answers = (unit.ask(GET_STATUS) for _ in range(ASK_ROUNDS))
        return next((_read_status(answer.payload) for answer in answers if answer), None)

    return _on(port, wire.BAUD, question) or ([], "not known")


def _read_status(payload):
    """Field 9 is a lane, its field 2 the filament. Field 2 is the dryer, its field 1 the state.

    A field that is 0 isn't sent: an empty lane, a dryer that is off.
    """
    from ace2k_flash import wire

    def number(message, field):
        return wire.pb_fields(message).get(field, [0])[0]

    fields = wire.pb_fields(payload)
    dryer = number(fields.get(2, [b""])[0], 1)
    return [number(lane, 2) == 0 for lane in fields.get(9, [])], DRYER[dryer]


def _ask_original(port):
    from ace2k_flash import wire

    def identify(link):
        seen = wire.identify(wire.Unit(link, wire.Clock()))
        if seen and seen.kind == "factory":
            return Firmware(ORIGINAL, seen.version)
        return seen and Firmware(RECOVERY, seen.boot_version)

    return next(filter(None, (_on(port, baud, identify) for baud in wire.BOOT_BAUDS)), None)


def _ask_ace2k(port):
    from ace2k_flash import klipper, wire

    def version(link):
        unit = klipper.KlipperUnit(link, wire.Clock())
        words = unit.dictionary(time.monotonic() + 15)
        found = words and unit.version(words)
        return found and Firmware(ACE2K, found)

    return _on(port, klipper.ACE2K_BAUD, version)


def _on(port, baud, question):
    """Open the port, ask, close. None when that fails in any way.

    pyserial raises several kinds of errors when the cable drops, and an answer that can't be read
    raises others. No error may end the run here: Klipper is off and must come back.
    """
    from ace2k_flash import wire

    try:
        with contextlib.closing(wire.SerialLink(port, baud)) as link:
            return question(link) or None
    except Exception:
        return None


if __name__ == "__main__":
    signal.alarm(RUN_LIMIT_S)  # ends this process, also when the run that started it is gone
    pyz = sys.argv[1]
    load(pyz)
    sys.argv = sys.argv[1:]
    runpy.run_path(pyz, run_name="__main__")
