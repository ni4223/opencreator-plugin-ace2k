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
    # The plugin manager's folder for this plugin: updates leave it alone
    data: Path = Path(__file__).resolve().parents[2] / ".data/ace2k"
    work: Path = Path("/usr/data/ace2k-flash")  # backups, logs, calibration files
    config: Path = Path("/usr/data/opencreator/klipper/config")
    klippy: Path = Path("/usr/data/opencreator/klipper/klipper/klippy")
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
    new_switch: str = "ace/ace2k-on.cfg"  # while it exists, the plugin includes new_include
    plugin_include: str = "plugins/ace2k.cfg"  # the plugin manager's link to config/switch.cfg
    macros: str = "ace/ace-macros.cfg"  # OpenCreator's, included by new_include
    extended_macros: str = "printer.afc-standalone.cfg"  # its versions for a printer without ACE
    # The plugin manager's links that this config needs, below klippy/plugins/
    new_modules: tuple[str, ...] = (
        "AFC_ACE2K.py",
        "ace2k.py",
        "ace2k_driver.py",
        "ace2k_env.py",
        "ace2k_mips_baud.py",
        "ace2k_tag.py",
    )

    release: str = "https://github.com/tobecwb/ace2k/releases/download/v0.17.1/"
    certificates: Path = Path("/opt/etc/ssl/certs/ca-certificates.crt")  # the printer has no others
    flasher_sha256: str = "9b194003afd1fb97a61719f13f4a545c93c8bcd03e5f6fabd80592cb05c1e466"
    min_free_mb: int = 20

    @property
    def program(self) -> Path:
        """This program's copy that a flash runs: an update may replace the plugin meanwhile."""
        return self.work / "program"

    @property
    def flasher(self) -> Path:
        return self.data / "ace2k_flash.pyz"

    def release_files(self, target: str) -> list[tuple[Path, str]]:
        """What target needs from ace2k's release, each file with its checksum."""
        image = self.image(ACE2K)
        files = [(self.flasher, self.flasher_sha256), (image.file, image.sha256)]
        return files if target == ACE2K else files[:1]

    def image(self, kind: str) -> Image:
        if kind == ACE2K:
            return Image(
                Firmware(ACE2K, "0.17.1"),
                self.data / "ace2k-0.17.1.bin",
                "46eebb0b37257e5a1c1828889da95c86697925537aee9762bb741667160a9ba6",
            )
        return Image(  # Anycubic's firmware with AFC's changes: never shipped, the user's own file
            Firmware(ORIGINAL, "AFCACE2PRO"),
            self.config / "ace_firmware/AFC_ACE2PRO.bin",
            "9816f711228413e27928ad5eeb63bc71caa3237b7ff48a1cad576334389d9e1c",
        )
