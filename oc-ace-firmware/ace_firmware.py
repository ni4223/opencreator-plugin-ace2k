"""oc-ace-firmware: put ace2k on an Anycubic ACE 2 Pro, or the original firmware back.

check() looks at everything and changes nothing. work() does the job, the same way in both
directions: it stops Klipper, asks the ACE whether its dryer is off, switches the ACE off in
Klipper's config, flashes, asks the ACE what it runs now, and gives Klipper the config for that
answer. So the config fits the ACE however a run ends.
"""

import argparse
import os
import shutil
import sys
import time
from dataclasses import dataclass

import background
import flasher
import release
from config import Config, ConfigError
from printer import Ace, Printer, PrinterError
from settings import ACE2K, ORIGINAL, RECOVERY, Firmware, Settings

COMMAND = "oc-ace-firmware"
NAMES = {ACE2K: "ace2k", ORIGINAL: "the original firmware", RECOVERY: "no firmware"}
DONE, STOPPED = "DONE.", "STOPPED."
AGAIN = "run the same command again"
OFF_AND_ON = "the ACE off and on (if it's hot, let it cool first)"
TOO_LATE = "Klipper found the ACE too late to use its lanes."
RESTART = "type RESTART in Fluidd's console, wait a minute, then"
OVERRIDDEN = (
    "\nNOTE: these macros of yours won't count, because Klipper reads the ACE's own after them:"
    "\n{}\nTo keep yours, copy it to the end of ace/ace2k.cfg."
)
RESTORE = "ACEK_RESTORE_STOCK"  # sends ace2k to its loader through Klipper, not over our own route


class Refused(Exception):
    """A check failed. Nothing was changed."""


class AlreadyThere(Exception):
    """The ACE already runs what was asked for."""


@dataclass(frozen=True)
class Look:
    """What check() found."""

    port: str
    firmware: Firmware | None  # None: Klipper must stop before the ACE can be asked
    by_klipper: bool  # Klipper talks to the ACE, so its lanes and dryer were checked


# --- the checks ------------------------------------------------------------------------------
def check(s, printer, config, target):
    """Look at everything a run needs. Raise Refused at the first thing that isn't right."""
    try:
        _check_files(s, target)
        if printer.updating():
            raise Refused("OpenCreator is installing an update. Try again in 10 minutes.")
        config.check(target)
        port = _check_port(printer, config, target)
        firmware = look_at_klipper(s, printer, config, target)
        if firmware:
            return Look(port, firmware, by_klipper=True)
        # A Klipper with ace2k's config keeps trying the port, so nobody else can ask there
        if printer.state() == "ready" and config.active() != ACE2K:
            if flasher.in_use(s, port):
                raise Refused("The ACE is being connected or updated. Try again in 5 minutes.")
            firmware = flasher.ask(s, port)
            if firmware is None:
                raise Refused("The ACE doesn't answer. Is it switched on? Then try again.")
        return Look(port, firmware, by_klipper=False)
    except (PrinterError, ConfigError) as e:
        raise Refused(str(e)) from e
    except OSError as e:  # such as a config file that is a dead link: Klipper can't start then
        raise Refused(f"I can't read a file. {e}") from e


def look_at_klipper(s, printer, config, target):
    """The ACE's firmware, or None when Klipper can't see the ACE. Raise Refused if in use."""
    if not _check_idle(printer):
        return None
    ace = printer.ace()
    if ace and ace.firmware.kind != config.active():
        raise Refused(
            "Klipper's config was changed, but Klipper wasn't restarted since. Restart it, then "
            "try again."
        )
    if not ace:
        return None
    if ace.connected and has(s, ace.firmware, target):
        raise AlreadyThere(f"The ACE already has {NAMES[target]}. Nothing to do.")
    if ace.in_head:  # Klipper knows this without the ACE too
        # Unloading needs the ACE. UNSET_LANE_LOADED only works on the head that is picked up
        raise Refused(
            f"Head {ace.in_head} still holds filament from the ACE. Unload it, then try again.\n"
            "If it can't be unloaded, type in Fluidd's console: G28 and then "
            f"AFC_SELECT_TOOL TOOL={ace.in_head}\n"
            "Heat that head, pull the filament out by hand, and type UNSET_LANE_LOADED\n"
            "At the end, switch the heater off: type TURN_OFF_HEATERS"
        )
    if not ace.connected and not ace.late:
        return None
    if why := _ace_in_use(ace):
        raise Refused(f"{why}\n{TOO_LATE} So first {RESTART} try again." if ace.late else why)
    return None if ace.late else ace.firmware


def _check_idle(printer):
    """Raise Refused when Klipper can't be stopped now. Return whether it is ready."""
    held, state = printer.held(), printer.state()
    if state is None:
        raise Refused("Moonraker doesn't answer. Switch the printer off and on, then try again.")
    if state == "startup" or (state == "disconnected" and not held):
        raise Refused("Klipper is starting. Wait a minute, then try again.")
    if state != "ready":
        return False
    if busy := printer.busy():
        raise Refused(f"{busy} Try again when it's done.")
    return True


def _check_files(s, target):
    try:
        # Usually all of it is there. Not after an install without internet, or when an update
        # through Fluidd wants a newer version: that doesn't run our update script
        release.fetch(s, target)
    except release.ReleaseError as e:
        raise Refused(str(e)) from e
    _check_sum(s.flasher, s.flasher_sha256)
    try:
        flasher.load(s.flasher)
    except ImportError as e:
        raise Refused(f"Klipper's Python can't load the flasher: {e}") from e
    for image in {target: s.image(target), ORIGINAL: s.image(ORIGINAL)}.values():
        if image.firmware.kind == ORIGINAL and not image.file.is_file():
            raise Refused(
                f"The original firmware isn't on the printer, so there is no way back to it.\n"
                f"Put {image.file.name} into the folder {image.file.parent.name}, next to "
                "printer.cfg."
            )
        _check_sum(image.file, image.sha256)
    if shutil.disk_usage(s.config).free < s.min_free_mb * 1024 * 1024:
        raise Refused(f"The printer's disk is full: {s.min_free_mb} MB must be free.")


def _check_sum(file, sha256):
    if not file.is_file():
        raise Refused(f"A file is missing: {file}")
    if release.sha256(file.read_bytes()) != sha256:
        raise Refused(f"This file is damaged, or another version: {file}\nCopy it again.")


def _check_port(printer, config, target):
    ports = printer.ports()
    if not ports:
        raise Refused("I can't find the ACE. Switch it on and check its USB cable.")
    if len(ports) > 1:
        raise Refused(f"I found more than one ACE: {', '.join(ports)}. Leave only one plugged in.")
    # ace2k's modules point /dev/ace2k at the ACE, whatever its number is
    if target == ACE2K and config.port() not in ("/dev/ace2k", ports[0]):
        raise Refused(
            f"The ACE is on {ports[0]}, but ace2k's config expects {config.port()}.\n"
            "Switch the printer off and on, then try again."
        )
    return ports[0]


def has(s, firmware, target):
    """Whether firmware is what target asks for. Any original version counts."""
    if firmware is None or firmware.kind != target:
        return False
    return target == ORIGINAL or firmware == s.image(target).firmware


def _ace_in_use(ace):
    """Why the ACE can't be flashed now, or None."""
    full = [str(n) for n, empty in enumerate(ace.lanes_empty, 1) if empty is False]
    if full:
        return f"There is filament in lane {', '.join(full)}. Eject it, then try again."
    if ace.lanes_empty != [True] * 4:
        return "I can't read whether all four lanes are empty. Try again in a minute."
    if ace.dryer.endswith(("error", "fault")):
        return f"The ACE's dryer has a fault ({ace.dryer}). Switch {OFF_AND_ON}, then try again."
    if ace.dryer:
        return f"The ACE's dryer isn't off ({ace.dryer}). Stop it, wait 10 minutes, then try again."
    return None


# --- the plan --------------------------------------------------------------------------------
def plan(s, look, target):
    """What will happen, in plain words."""
    now = NAMES[look.firmware.kind] if look.firmware else "not known yet, Klipper can't tell"
    goal = f"{NAMES[target]} ({s.image(target).firmware.version})"
    flash = not has(s, look.firmware, target)
    lines = [
        f"The ACE on {look.port} has now: {now}",
        f"I will install: {goal}" if flash else f"It keeps: {NAMES[target]}",
        "",
        "What I will do:",
        f"  1. Back up Klipper's config to {s.work / 'backups'}",
        "  2. Stop Klipper and switch the ACE off in its config",
        f"  3. Flash {goal} and ask the ACE what it runs"
        if flash
        else "  3. No flash this time: only the config doesn't fit the ACE",
        "  4. Switch on the config that fits, start Klipper, check that it finds the ACE",
        "",
        "This takes about 3 minutes. Leave the printer and the ACE switched on.",
        "Don't restart Klipper before the last line appears, even if the screen asks you to.",
        "If this window closes, the work goes on. The same command shows it again.",
    ]
    if flash and not look.by_klipper:
        lines += [
            "",
            "LOOK FIRST: I can't see the ACE's lanes and dryer right now. Go on only if all four",
            "lanes are empty, no head holds filament from the ACE, and the ACE isn't drying.",
        ]
    elif flash:
        lines += [
            "",
            "Checked: all four lanes are empty, no head holds filament from the ACE, and the dryer",
            "is off.",
        ]
    return "\n".join(lines)


# --- the work --------------------------------------------------------------------------------
def work(s, printer, config, look, target, log, locks=()):
    """Flash, and give Klipper the config that fits what the ACE runs afterwards."""
    said = log.with_name(log.name.replace("-run", "-flasher"))
    flashed, problem, refused, works = False, None, None, False
    with printer.hold() as holding:
        last_check(s, printer, config, look, target)
        printer.stop()
        print("Klipper is stopped.")
        found = look.firmware or flasher.ask(s, look.port)
        flash = found and not has(s, found, target)
        if flash and found.kind == ORIGINAL:
            # Unlike ace2k it can be flashed while it heats. Klipper is off, so from here on
            # nobody can start its dryer
            refused = _ace_in_use(Ace(found, True, *flasher.status(s, look.port)))
        if not refused:
            try:
                config.use(None)
                if flash:
                    print(f"Flashing {NAMES[target]}, about a minute ...")
                    flashed = True
                    flasher.run(s, s.image(target), look.port, said, (*locks, holding))
            except Exception as e:
                problem = f"{type(e).__name__}: {e}"
            print("Asking the ACE what it runs ...")
            found = flasher.ask(s, (printer.ports() or [look.port])[0], first=target)
            print(f"It runs {NAMES[found.kind]}." if found else "It doesn't answer.")
            works = found and found.kind != RECOVERY
            config.use(found.kind if works else None)
    print("Klipper starts ...")
    klipper = _start(printer, found if works else None)
    if refused:
        print(stopped(f"{refused} Nothing was changed. {klipper or ''}", AGAIN))
        return
    reached = has(s, found, target)
    output = said.read_text(errors="replace") if said.exists() else ""
    if output and (not reached or "calibration differs" in output):
        print(f"What the flasher said ({said}):")
        print("\n".join("  " + line for line in output.splitlines()[-6:]))
    if problem:
        print(f"What went wrong: {problem}")
    print(result(s, found, target, reached, flashed, flasher.REFUSED in output, klipper))


def last_check(s, printer, config, look, target):
    """Check all of it again, and back up. Refused: nothing was changed."""
    try:
        if check(s, printer, config, target) != look:
            raise Refused("Something changed since the question.")
        print(f"Backup: {config.back_up()}")
    except (AlreadyThere, ConfigError, OSError) as e:
        raise Refused(str(e)) from e
    _check_idle(printer)  # last, because all of the above takes a while


def _start(printer, firmware):
    """Wait for Klipper and for the ACE in it. Return what's wrong, or None."""
    try:
        printer.wait_ready()
    except PrinterError as e:
        return str(e)
    if firmware and not printer.wait_ace(firmware):
        if (ace := printer.ace()) and ace.late:
            return TOO_LATE
        return f"Klipper runs but has no connection to {NAMES[firmware.kind]}."
    return None


def result(s, found, target, reached, flashed, refused, klipper):
    """The last line: how it ended, and the one thing to do next."""
    if reached and not klipper:
        return f"{DONE} The ACE has {NAMES[target]} and Klipper uses it."
    next_step = AGAIN
    if found is None:
        state = "The ACE doesn't answer."
        next_step = f"switch {OFF_AND_ON}, then {AGAIN}"
    elif found.kind == RECOVERY:
        state = "The ACE waits for its firmware (lights flash fast)."
    elif flashed and not reached:
        state = f"The ACE still has {NAMES[found.kind]}, as before."
        if refused:  # its fans must go on until it's cool, so it may not be switched off
            state += " It's still warm or busy."
            next_step = f"leave the ACE switched on, wait 10 minutes, then {AGAIN}"
        elif found.kind == ORIGINAL:
            next_step = f"switch {OFF_AND_ON}, then {AGAIN}"
        elif klipper:
            next_step = f"switch the printer off and on, then {AGAIN}"
        else:
            next_step = (
                f"type {RESTORE} in Fluidd's console, wait until the ACE's lights flash fast "
                f"without a pause, then {AGAIN}"
            )
    else:
        state = f"The ACE has {NAMES[found.kind]} and its config is on."
        if not reached:
            state += " Nothing was flashed."
        if klipper == TOO_LATE:
            next_step = f"{RESTART} {AGAIN}"
        elif klipper:
            next_step = f"switch the printer off and on. If that doesn't help, read {s.klipper_log}"
            if found.kind == ACE2K and "ace2k" in klipper:  # its config is the likely cause
                next_step += f", or put the original firmware back: {COMMAND} {ORIGINAL}"
    if klipper:
        state += f" {klipper}"
    elif found is None or found.kind == RECOVERY:
        state += " The printer works without it."
    return stopped(state, next_step)


def stopped(state, next_step):
    """A last line. One line, whatever state is: follow() and the user look only at the last."""
    return " ".join(f"{STOPPED} {state} Next: {next_step}".split())


# --- the command -----------------------------------------------------------------------------
def main(argv=None, s=None, printer=None, ask=input):
    parser = argparse.ArgumentParser(
        prog=COMMAND, description="Change the firmware of an Anycubic ACE 2 Pro."
    )
    parser.add_argument("firmware", choices=(ACE2K, ORIGINAL), help="what the ACE gets")
    parser.add_argument(
        "--dry-run", action="store_true", help="check and show. It only downloads what is missing"
    )
    args = parser.parse_args(argv)
    s = s or Settings()
    logs = s.work / "logs"
    in_use = background.lock(s.here)
    if in_use is None:
        log = background.running_log(logs)
        if log is None:
            print("The command is open in another window. Answer its question there first.")
            return 1
        print("The command is running already. This is what it does:\n")
        return follow(log)
    try:
        # An update can replace the plugin while the question is open. The flash runs this copy
        shutil.rmtree(s.program, ignore_errors=True)
        shutil.copytree(s.here, s.program, ignore=shutil.ignore_patterns("__pycache__"))
        log = logs / time.strftime("%Y%m%d-%H%M%S-run.log")
        status = begin(s, printer or Printer(s), args.firmware, args.dry_run, ask, log, in_use)
    finally:
        os.close(in_use)  # a run that began holds it by itself
    return follow(log) if status is None else status


def begin(s, printer, target, dry_run, ask, log, in_use):
    """Check, explain and ask once. Return an exit status, or None when a run began."""
    config = Config(s)
    try:
        look = check(s, printer, config, target)
    except AlreadyThere as e:
        print(e)
        return 0
    except Refused as e:
        print(f"{e}\n\nNothing was changed.")
        return 1
    print(plan(s, look, target))
    if target == ACE2K and (lost := config.overridden()):  # check() has found all these files
        print(OVERRIDDEN.format("\n".join(f"  {found}" for found in lost)))
    if dry_run:
        print("\nThis was a dry run: nothing was changed.")
        return 0
    try:
        answer = ask("\nType yes to start: ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip().lower() != "yes":
        print("\nNot started. Nothing was changed.")
        return 1
    if not s.here.is_dir():
        print("\nThe plugin was removed meanwhile. Nothing was changed.")
        return 1

    def job(log_lock):
        try:
            work(s, printer, config, look, target, log, (in_use, log_lock))
        except Refused as e:
            print(stopped(f"{e} Nothing was changed.", AGAIN))
        except Exception as e:
            print(
                stopped(
                    f"{type(e).__name__}: {e}. Klipper starts by itself.",
                    f"switch the printer off and on, then {AGAIN}",
                )
            )

    log.parent.mkdir(parents=True, exist_ok=True)
    background.start(job, log)
    print()
    return None


def follow(log):
    """Show a run until it ends."""
    try:
        last = background.watch(log)
    except KeyboardInterrupt:
        print(f"\nThe work goes on. To see it again: {AGAIN}.")
        return 1
    if not last.startswith((DONE, STOPPED)):
        print(stopped("The run was cut short.", AGAIN))
    return 0 if last.startswith(DONE) else 1


if __name__ == "__main__":
    sys.exit(main())
