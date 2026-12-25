"""Put the ace2k setup on a FlashForge Creator 5 with OpenCreator, or take it off again.

It works out every change first, in memory. Only when nothing speaks against it are they written,
and if one fails, all of them are taken back. It never flashes the ACE and never restarts Klipper.
Start it with setup.sh, which uses Klipper's Python.
"""

import argparse
import contextlib
import dataclasses
import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import ssl
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE / "oc-ace-firmware"))

import flasher  # noqa: E402 - the flash command's own code: how to ask Klipper and the ACE
from config import Config, ConfigError  # noqa: E402
from printer import Printer, PrinterError  # noqa: E402
from settings import ACE2K, ORIGINAL, Settings  # noqa: E402

RELEASE = "https://github.com/tobecwb/ace2k/releases/download/v0.17.1/"
CERTIFICATES = "/opt/etc/ssl/certs/ca-certificates.crt"  # the printer's own are missing
FLASH_COMMAND = "usr/data/oc-ace-firmware"
SHORT_COMMAND = "opt/bin/oc-ace-firmware"
BACKUP = "usr/data/creator5-ace2k-backup"
RESTART = "sh /usr/data/opencreator/startup/commands/restart-klipper.sh"
# What opencreator-fs#65 put into OpenCreator's macros. Our config relies on it
NEEDED_MACROS = {
    "ace/ace-macros.cfg": "_AFC_TOOL_LOAD LANE={params.LANE}",
    "printer.afc-standalone.cfg": "[gcode_macro _DOCK_AFTER_UNLOAD]",
}
MIN_FREE_MB = 30  # the flash command wants 20


class Stop(Exception):
    """It can't go on. Nothing was changed."""


class Setup:
    """The printer whose files are below root, and the changes to make there."""

    def __init__(self, root=Path("/"), urlopen=urllib.request.urlopen):
        s = Settings()
        self.root, self.urlopen = root, urlopen
        self.s = dataclasses.replace(
            s,
            here=root / FLASH_COMMAND,
            **{
                name: root / getattr(s, name).relative_to("/")
                for name in ("config", "extras", "proc", "tty", "dev")
            },
        )
        self.printer = Printer(self.s, urlopen=urlopen)
        self.ace2k_cfg = self.s.config / self.s.new_include
        self.originals = root / BACKUP / "original"
        self.record_file = root / BACKUP / "installed.json"
        self.record = {"files": {}, "folders": []}  # what is ours on this printer
        if self.record_file.exists():
            self.record = json.loads(self.record_file.read_text())
        self.changes = {}  # path: its new (bytes, mode), or None to delete it
        self.backups = {}  # the same, for the originals to keep
        self.notes = []

    # --- the checks --------------------------------------------------------------------------
    def check_printer(self):
        mcu = self.s.extras.parent / "mcu.py"
        for file in (mcu, self.s.extras / "AFC.py", self.s.config / "printer.cfg"):
            if not file.is_file():
                raise Stop(f"This doesn't look like a Creator 5 with OpenCreator: no {file}")
        if "ignore_reflash_warning" not in mcu.read_text():
            raise Stop(
                "This printer's Kalico is too old: Klipper wouldn't start with ace2k's config.\n"
                "Update it first. See 'OpenCreator or Kalico is too old' in the README."
            )
        for name, text in NEEDED_MACROS.items():
            file = self.s.config / name
            if not file.is_file() or text not in file.read_text():
                raise Stop(
                    f"This printer's OpenCreator is too old: {file} lacks opencreator-fs#65.\n"
                    "Update it first. See 'OpenCreator or Kalico is too old' in the README."
                )
        conf = self.s.config / "updates.conf"
        text = conf.read_text() if conf.is_file() else ""
        mode = re.search(r"^[ \t]*mode[ \t]*[:=][ \t]*(\w+)", text, re.M)
        if not mode or mode[1].lower() not in ("off", "manual"):
            raise Stop(
                "Automatic updates are on. An update could undo or break this setup.\n"
                "In Fluidd, open updates.conf, change the last line to 'mode: off', save it, and\n"
                "wait 2 minutes."
            )
        if shutil.disk_usage(self.s.config).free < MIN_FREE_MB * 1024 * 1024:
            raise Stop(f"The printer's disk is full: {MIN_FREE_MB} MB must be free.")

    def check_idle(self):
        """Nothing may be running. A Klipper that has stopped is fine: this may repair it."""
        if self.printer.updating():
            raise Stop("OpenCreator is installing an update. Try again in 10 minutes.")
        state = self.printer.state()
        if state == "ready":
            if busy := self.printer.busy():
                raise Stop(f"{busy} Try again when it's done.")
        elif state not in ("error", "shutdown"):
            raise Stop(f"Klipper isn't ready (Moonraker says: {state}). Get it ready first.")

    def check_original(self, ace_gone):
        """Raise Stop unless the ACE has its original firmware."""
        go_back = "Put the original firmware back first: oc-ace-firmware original"
        if Config(self.s).active() == ACE2K:
            raise Stop(f"Klipper's config is still the one for ace2k.\n{go_back}")
        ace = self.printer.ace() if self.printer.state() == "ready" else None
        if ace and ace.connected and ace.firmware.kind == ORIGINAL:
            return
        found, why = None, "I can't find the ACE. Switch it on and check its USB cable."
        if ports := self.printer.ports():
            why = "The ACE doesn't answer, so I can't tell which firmware it has."
            with contextlib.suppress(ImportError):
                flasher.load(self.s.flasher)
                if flasher.in_use(self.s, ports[0]):
                    raise Stop("Klipper is talking to the ACE. Try again in 5 minutes.")
                found = flasher.ask(self.s, ports[0])
        if found and found.kind != ORIGINAL:
            raise Stop(f"The ACE doesn't have its original firmware.\n{go_back}")
        if not found and not ace_gone:
            raise Stop(f"{why}\nIf you don't have this ACE any more, add --ace-gone")

    # --- install -----------------------------------------------------------------------------
    def plan_install(self):
        for path, new in self._new_files().items():
            now = read(path)
            if now and now[0] == new[0]:
                continue
            if path == self.ace2k_cfg and now and not self._is_ours(path, now):
                self.notes.append(f"keep   {path} (you changed it)")
                continue
            self._add(path, now, new)
        for path, hunks in self._patches().items():
            now = read(path)
            if not now:
                raise Stop(f"A file is missing: {path}\nUpdate OpenCreator first.")
            # An older version of our own change is replaced, not patched again
            base = self._original(path) if self._is_ours(path, now) else now
            text = patch(base[0].decode(), hunks)
            if text is None:
                raise Stop(
                    f"{path} is another version than this setup knows, or you changed the same\n"
                    "lines. Please report it, with that file."
                )
            if text.encode() != now[0]:
                self._add(path, now, (text.encode(), now[1]))
        if self.changes:
            made = [str(f.relative_to(self.root)) for f in missing_folders(self.changes)]
            self.record["folders"] = sorted({*made, *self.record["folders"]})
            record = json.dumps(self.record, indent=1).encode()
            # The record goes before the files, so uninstall can clean up after a power cut
            self.changes = {**self.backups, self.record_file: (record, 0o644), **self.changes}

    def _add(self, path, now, new):
        """Plan new for path. now is the original, unless this script put it there."""
        files, key = self.record["files"], self._key(path)
        if self._is_ours(path, now):
            files[key]["before"] = sha256(now[0])  # still there if the power is cut now
        else:
            files[key] = {"had": now is not None}
            if now:
                self.backups[self._backup(path)] = now
        files[key]["sha256"] = sha256(new[0])
        self.changes[path] = new
        self.notes.append(f"{'change' if now else 'add   '} {path}")

    def _new_files(self):
        found = {}
        for file in sorted((HERE / "klipper").rglob("*.py")):
            found[self.s.extras / file.relative_to(HERE / "klipper")] = (file.read_bytes(), 0o644)
        for file in sorted((HERE / "oc-ace-firmware").glob("*")):
            if file.is_file():
                mode = 0o644 if file.suffix else 0o755
                found[self.s.here / file.name] = (file.read_bytes(), mode)
        image = self.s.image(ACE2K)
        for path, checksum in (
            (self.s.flasher, self.s.flasher_sha256),
            (image.file, image.sha256),
        ):
            found[path] = (self._get(path, checksum), 0o644)
        short = self.root / SHORT_COMMAND
        if short.parent.is_dir():
            text = f'#!/bin/sh\nexec sh /{FLASH_COMMAND}/oc-ace-firmware "$@"\n'
            found[short] = (text.encode(), 0o755)
        found[self.ace2k_cfg] = ((HERE / "config/ace2k.cfg").read_bytes(), 0o644)
        return found

    def _get(self, path, checksum):
        """A file of ace2k's release: already on the printer, next to this script, or online."""
        for file in (path, HERE / path.name):
            if file.is_file() and sha256(file.read_bytes()) == checksum:
                return file.read_bytes()
        url = RELEASE + path.name
        own = CERTIFICATES if os.path.exists(CERTIFICATES) else None
        try:
            with self.urlopen(url, timeout=60, context=ssl.create_default_context(cafile=own)) as f:
                data = f.read()
        except (OSError, http.client.HTTPException) as e:
            raise Stop(
                f"I can't download {url}\n({e})\n"
                f"Download it on your computer, and copy it to {HERE}"
            ) from e
        if sha256(data) != checksum:
            raise Stop(f"The download of {path.name} isn't the file I expect. Try again.")
        return data

    # --- uninstall ---------------------------------------------------------------------------
    def plan_uninstall(self):
        if not self.record["files"]:
            raise Stop("This setup isn't installed.")
        patches = self._patches()
        for key, info in self.record["files"].items():
            path = self.root / key
            now, old = read(path), self._original(path) if info["had"] else None
            if now == old:
                continue
            if now and not self._is_ours(path, now):
                # You or an update changed it since. Take only our lines out, or leave it
                text = path in patches and patch(now[0].decode(), patches[path], back=True)
                if not text:
                    self.notes.append(f"keep   {path} (changed since the install)")
                    continue
                old = (text.encode(), now[1])
                if old == now:
                    continue
            self.changes[path] = old
            self.notes.append(f"{'put back' if old else 'delete  '} {path}")
        self.changes[self.record_file] = None  # last: until then uninstall can run again

    def tidy(self):
        """Take away what Python made out of our modules, and the folders we made."""
        for path, new in self.changes.items():
            if new is None:
                for file in (path.parent / "__pycache__").glob(f"{path.stem}.*.pyc"):
                    file.unlink()
        for key in sorted(self.record["folders"], reverse=True):
            remove_empty([self.root / key / "__pycache__", self.root / key])

    # --- files -------------------------------------------------------------------------------
    def _patches(self):
        """The files this setup only changes, each with its hunks."""
        text = (HERE / "patches/config.patch").read_text()
        parts = re.split(r"^diff --git .*\n", text, flags=re.M)[1:]
        return {
            self.s.config / re.search(r"^\+\+\+ b/(.+)$", part, re.M)[1]: read_hunks(part)
            for part in parts
        }

    def _key(self, path):
        return str(path.relative_to(self.root))

    def _backup(self, path):
        return self.originals / self._key(path)

    def _original(self, path):
        old = read(self._backup(path))
        if not old:
            raise Stop(f"The backup of {path} is missing: {self._backup(path)}")
        return old

    def _is_ours(self, path, now):
        """Whether the file is exactly as this script left it."""
        info = self.record["files"].get(self._key(path))
        return bool(info and now and sha256(now[0]) in (info["sha256"], info.get("before")))

    def apply(self):
        """Write the changes. If one fails, take all of them back."""
        if links := [p for p in self.changes if p.is_symlink()]:
            raise Stop(f"{links[0]} is a link. Take it away first.")
        before = {path: read(path) for path in self.changes}
        made = missing_folders(self.changes)
        try:
            for path, new in self.changes.items():
                write(path, new)
            os.sync()
        except BaseException as e:
            signal.signal(signal.SIGINT, signal.SIG_IGN)  # a second Ctrl-C mustn't stop this
            failed = []
            for path, old in before.items():
                try:
                    write(path, old)
                except OSError:
                    failed.append(str(path))
            remove_empty(made)
            if failed:
                raise SystemExit(
                    f"STOPPED. {type(e).__name__}: {e}\nThese files could not be put back: "
                    f"{', '.join(failed)}\nThe originals are in {self.originals}"
                ) from e
            raise Stop(f"{type(e).__name__}: {e}. Everything was put back.") from e


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    """The file's (bytes, mode), or None."""
    return (path.read_bytes(), path.stat().st_mode & 0o777) if path.is_file() else None


def write(path, content):
    """Replace the file in one step, so a power cut leaves the old or the new one."""
    if content is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    try:
        with new.open("wb") as f:
            f.write(content[0])
            f.flush()
            os.fsync(f.fileno())
        new.chmod(content[1])
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)


def missing_folders(paths):
    """The folders that must be made for these files, the deepest first."""
    return sorted({f for p in paths for f in p.parents if not f.exists()}, reverse=True)


def remove_empty(folders):
    for folder in folders:
        with contextlib.suppress(OSError):  # it's gone, or something else is in it
            folder.rmdir()


def read_hunks(text):
    """The (old, new) text of every hunk of a unified diff."""
    hunks = []
    for body in re.split(r"^@@ .*\n", text, flags=re.M)[1:]:
        lines = body.splitlines(keepends=True)
        hunks.append(tuple("".join(x[1:] for x in lines if x[0] in " " + s) for s in "-+"))
    return hunks


def patch(text, hunks, back=False):
    """The text with every hunk applied, or taken out (back). None: it doesn't fit exactly.

    A text that has all of them already stays as it is. The lines may have moved, but each hunk
    with its context must be there word for word, once.
    """
    if back:
        hunks = [(new, old) for old, new in hunks]
    if all(text.count(new) == 1 for _, new in hunks):
        return text
    for old, new in hunks:
        if text.count(old) != 1:
            return None
        text = text.replace(old, new)
    return text


def main(argv=None, setup=None):
    parser = argparse.ArgumentParser(prog="setup.sh", description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--dry-run", action="store_true", help="check and show, change nothing")
    parser.add_argument("--ace-gone", action="store_true", help="uninstall without the ACE")
    args = parser.parse_args(argv)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # a lost SSH window doesn't stop it halfway
    try:
        setup = setup or Setup()
        setup.check_idle()
        if args.action == "install":
            setup.check_printer()
            setup.plan_install()
        else:
            setup.plan_uninstall()
            setup.check_original(args.ace_gone)
        print("\n".join(setup.notes))
        if args.dry_run:
            print("\nThis was a dry run: nothing was changed.")
            return 0
        if not setup.changes:
            print("Everything is installed already. Nothing was changed.")
            return 0
        setup.check_idle()  # again: the download can take a while
        in_use = Config(setup.s).active() == ACE2K
        setup.apply()
        if args.action == "uninstall":
            setup.tidy()
    except (Stop, ConfigError, PrinterError, OSError, ValueError) as e:
        print(f"STOPPED. {e}\nNothing was changed.")
        return 1
    print(f"\nDONE. The originals are in {setup.originals.parent}")
    if args.action == "install" and not in_use:
        print("Next: flash the ACE, as in the README. That also restarts Klipper.")
        print("Try it first: oc-ace-firmware ace2k --dry-run")
    else:
        print(f"Klipper still runs the old files. Next, restart it:\n{RESTART}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
