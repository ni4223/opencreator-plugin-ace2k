"""Every path, version and checksum of the command. Nothing else holds one."""

from dataclasses import dataclass
from pathlib import Path

ORIGINAL = "original"
ACE2K = "ace2k"
RECOVERY = "recovery"  # the ACE's loader: no firmware runs, it waits for one


@dataclass(frozen=True)
class Firmware:
    """What runs on the ACE: ORIGINAL, ACE2K or RECOVERY, and its version."""

    kind: str
    version: str


@dataclass(frozen=True)
class Image:
    """A firmware file to flash."""

    firmware: Firmware
    file: Path
    sha256: str


@dataclass(frozen=True)
class Settings:
    here: Path = Path(__file__).resolve().parent
    work: Path = Path("/usr/data/ace2k-flash")  # backups, logs, calibration files
    config: Path = Path("/usr/data/opencreator/klipper/config")
    extras: Path = Path("/usr/data/opencreator/klipper/klipper/klippy/extras")
    klipper_log: Path = Path("/usr/data/opencreator/klipper/logs/printer.log")
    start_loop: str = "10-klipper.sh"  # starts Klipper again whenever it ends
    updater_loop: str = "99-opencreator-updater.sh"  # starts the first of these updaters
    updaters: tuple[str, ...] = ("opencreator_updater.py", "oc-mcu-flash")
    moonraker: str = "http://127.0.0.1:7125"
    proc: Path = Path("/proc")
    tty: Path = Path("/sys/class/tty")
    dev: Path = Path("/dev")

    # The config file that switches the ACE on, below config/, for each firmware
    old_include: str = "ace/ace-2-pro.cfg"
    new_include: str = "ace/ace2k.cfg"
    new_modules: tuple[str, ...] = (
        "ace2k.py",
        "ace2k_mips_baud.py",
        "ace2k_tag.py",
        "ace2k_tags/__init__.py",
        "AFC_ACE2K.py",
    )

    baud_fix_sha256: str = "02aa0ff438301437203446eb2f29ebb69f99c6776eb1084c5a6dc22a9f203a74"
    flasher_sha256: str = "9b194003afd1fb97a61719f13f4a545c93c8bcd03e5f6fabd80592cb05c1e466"
    min_free_mb: int = 20

    @property
    def flasher(self) -> Path:
        return self.here / "ace2k_flash.pyz"

    @property
    def baud_fix(self) -> Path:
        return self.here / "ace2k_mips_baud.py"

    def image(self, kind: str) -> Image:
        if kind == ACE2K:
            return Image(
                Firmware(ACE2K, "0.17.1"),
                self.here / "ace2k-0.17.1.bin",
                "46eebb0b37257e5a1c1828889da95c86697925537aee9762bb741667160a9ba6",
            )
        return Image(  # Anycubic's firmware with AFC's changes: never shipped, the user's own file
            Firmware(ORIGINAL, "AFCACE2PRO"),
            self.config / "ace_firmware/AFC_ACE2PRO.bin",
            "9816f711228413e27928ad5eeb63bc71caa3237b7ff48a1cad576334389d9e1c",
        )
