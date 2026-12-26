"""Real processes: a lost SSH connection, a killed run, a second window."""

import os
import signal
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from world import ROOT, FakeSettings

import background

HERE = Path(__file__).parent
RUN = """
import sys, time
from pathlib import Path
sys.path.insert(0, {tests!r})
from world import *
import ace_firmware, flasher
world = World(Path({tmp!r}))
def run(*args, **kwargs):
    print("flash begins")
    time.sleep(1.5)
    world.run(*args, **kwargs)
flasher.load = world.load
flasher.run, flasher.ask, flasher.status = run, world.ask, world.status
sys.exit(ace_firmware.main(["ace2k"], world.s, world.printer))
"""
SECOND = """
import sys
from pathlib import Path
sys.path.insert(0, {tests!r})
from world import *
import ace_firmware
tmp = Path({tmp!r})
s = FakeSettings(here=tmp / "here", data=tmp / "here", work=tmp / "work")
sys.exit(ace_firmware.main(["original"], s, printer=object()))
"""

RUN_FLASHER = """
import sys
from pathlib import Path
sys.path.insert(0, {tests!r})
from world import *
import background, flasher
tmp = Path({tmp!r})
s = FakeSettings(here=tmp, data=tmp, work=tmp)
lock = background.lock(tmp)
flasher.run(s, s.image("ace2k"), "/dev/x", tmp / "log", (lock,))
"""


def python(code, **names):
    names = {k: str(v) for k, v in names.items()}
    return subprocess.Popen(
        [sys.executable, "-c", code.format(tests=str(HERE), **names)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        text=True,
    )


def wait_for(done, seconds=10):
    end = time.monotonic() + seconds
    while not (found := done()):
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.05)
    return found


def begin(tmp, code=RUN, **names):
    """Start a run, answer yes, and return it and its log once it flashes."""
    window = python(code, tmp=tmp, **names)
    window.stdin.write("yes\n")
    window.stdin.flush()
    logs = tmp / "work/logs"
    log = wait_for(
        lambda: next((f for f in logs.glob("*-run.log") if "flash begins" in f.read_text()), None)
    )
    return window, log


@pytest.mark.parametrize("how", [signal.SIGHUP, signal.SIGKILL, signal.SIGINT])
def test_lost_connection(tmp_path, how):
    window, log = begin(tmp_path)
    os.killpg(window.pid, how)  # everything that hangs on the SSH session
    window.wait()
    wait_for(lambda: "DONE." in log.read_text())
    wait_for(lambda: background.running_log(log.parent) is None)


def test_second_window_shows_the_run(tmp_path):
    window, _ = begin(tmp_path)
    second = python(SECOND, tmp=tmp_path)
    text, _ = second.communicate(timeout=10)
    assert "running already" in text and "flash begins" in text and "DONE." in text
    assert second.returncode == 0
    assert "DONE." in window.communicate(timeout=10)[0] and window.returncode == 0


def test_question_open_in_another_window(tmp_path):
    first = python(RUN, tmp=tmp_path)
    wait_for(lambda: (tmp_path / "here/ace2k_flash.pyz").exists())
    time.sleep(0.5)
    second = python(SECOND, tmp=tmp_path)
    assert "another window" in second.communicate(timeout=10)[0]
    text, _ = first.communicate("")  # the connection is lost at the question
    assert "Not started" in text and not (tmp_path / "work/logs").exists()


def test_killed_run_is_reported_as_cut_short(tmp_path, capsys):
    from ace_firmware import follow

    log = tmp_path / "1-run.log"
    log.write_text("Flashing ...\n")
    assert follow(log) == 1
    assert "cut short. Next: run the same command again" in capsys.readouterr().out


@pytest.mark.parametrize("watched", ["10-klipper.sh", "99-opencreator-updater.sh"])
def test_both_loops_are_released_when_the_run_is_killed(tmp_path, watched):
    beats = tmp_path / "beats"
    loop = subprocess.Popen(["sh", "-c", f"while :; do echo >> {beats}; sleep 0.05; done"])
    for pid, name in ((loop.pid, watched), (9_000_001, "10-klipper.sh")):
        if name != watched or pid == loop.pid:
            folder = tmp_path / "proc" / str(pid)
            folder.mkdir(parents=True)
            (folder / "cmdline").write_text(f"sh\0/x/{name}\0")
    code = """
import sys, time
from pathlib import Path
sys.path.insert(0, {tests!r})
from world import *
with Printer(Settings(proc=Path({proc!r}))).hold():
    print("held", flush=True)
    time.sleep(60)
"""

    def paused():
        before = beats.stat().st_size
        time.sleep(0.3)
        return beats.stat().st_size == before

    try:
        run = python(code, proc=tmp_path / "proc")
        assert run.stdout.readline() == "held\n"
        wait_for(paused)
        run.kill()
        wait_for(lambda: not paused())
    finally:
        loop.kill()


def test_flash_goes_on_when_the_whole_run_is_killed(tmp_path):
    """Klipper stays held, and no second run can start, until the flasher itself has ended."""
    beats, end = tmp_path / "beats", tmp_path / "end"
    loop = subprocess.Popen(["sh", "-c", f"while :; do echo >> {beats}; sleep 0.05; done"])
    code = """
import os, subprocess, sys
from pathlib import Path
sys.path.insert(0, {tests!r})
import world as w
import ace_firmware, flasher
w.LOOP = {loop}
class World(w.World):
    def kill(self, pid, how):
        super().kill(pid, how)
        if pid == w.LOOP:
            os.kill(pid, how)
world = World(Path({tmp!r}))
def run(s, image, port, log, keep_open=()):
    child = subprocess.Popen(["sh", "-c", "sleep 4; echo > {end}"], pass_fds=keep_open)
    print("flash begins", os.getpid())
    child.wait()
flasher.load = world.load
flasher.run, flasher.ask, flasher.status = run, world.ask, world.status
sys.exit(ace_firmware.main(["ace2k"], world.s, world.printer))
"""
    try:
        window, log = begin(tmp_path, code, loop=loop.pid, end=end)
        os.kill(int(log.read_text().split("flash begins ")[1].split()[0]), signal.SIGKILL)
        size = beats.stat().st_size
        time.sleep(1)
        held = beats.stat().st_size == size
        locked = background.lock(tmp_path / "here") is None
        shown = background.running_log(log.parent) == log
        assert not end.exists(), "too slow: the flash ended before the checks"
        assert (held, locked, shown) == (True, True, True)
        assert "cut short" in window.communicate(timeout=10)[0] and end.exists()
        wait_for(lambda: beats.stat().st_size > size)
    finally:
        loop.kill()


def install_flasher(tmp, code, limit=600):
    """Our flasher.py, with code in the place of ace2k's flasher."""
    (tmp / "program").mkdir()
    with zipfile.ZipFile(tmp / "ace2k_flash.pyz", "w") as z:
        z.writestr("ace2k_flash/__init__.py", "")
        z.writestr("__main__.py", code)
    ours = (ROOT / "oc-ace-firmware/flasher.py").read_text()
    assert "RUN_LIMIT_S = 600" in ours
    (tmp / "program/flasher.py").write_text(
        ours.replace("RUN_LIMIT_S = 600", f"RUN_LIMIT_S = {limit}")
    )
    (tmp / "program/settings.py").write_text((ROOT / "oc-ace-firmware/settings.py").read_text())
    (tmp / "program/ace2k_mips_baud.py").write_text(
        "def install(): print('baud fix is on', flush=True)"
    )


@pytest.mark.parametrize("killed", [False, True], ids=["run lives", "run killed"])
def test_hung_flasher_is_ended(tmp_path, killed):
    """Else Klipper would stay held, and no other run could start, until the power is cut."""
    install_flasher(tmp_path, "import time; print('hangs', flush=True); time.sleep(60)", limit=3)
    began = time.monotonic()
    run = python(RUN_FLASHER, tmp=tmp_path)
    log = tmp_path / "log"
    wait_for(lambda: log.exists() and "hangs" in log.read_text())
    if killed:
        run.kill()
        run.wait()
        assert background.lock(tmp_path) is None, "the flasher should still hang"
    run.wait(20)
    wait_for(lambda: background.lock(tmp_path) is not None)
    assert 3 <= time.monotonic() - began < 20
    assert log.read_text() == "baud fix is on\nhangs\n"


def test_flash_goes_on_when_the_run_is_killed(tmp_path):
    """And both locks stay until it ends, so no second flash can start beside it."""
    install_flasher(
        tmp_path,
        "import sys, time; print('it writes', flush=True); time.sleep(1.5)\n"
        f"open({str(tmp_path / 'end')!r}, 'w').write(' '.join(sys.argv))",
    )
    run = python(RUN_FLASHER, tmp=tmp_path)
    wait_for(lambda: (tmp_path / "log").exists() and "writes" in (tmp_path / "log").read_text())
    run.kill()
    run.wait()
    assert background.lock(tmp_path) is None
    wait_for((tmp_path / "end").exists)
    wait_for(lambda: background.lock(tmp_path) is not None)
    s = FakeSettings(here=tmp_path, data=tmp_path)
    assert (
        f"--version {s.image('ace2k').firmware.version} --port /dev/x"
        in (tmp_path / "end").read_text()
    )
