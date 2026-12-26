# ace2k on the Creator 5

Use an Anycubic ACE 2 Pro with the open [ace2k](https://github.com/tobecwb/ace2k) firmware on a
FlashForge Creator 5 with OpenCreator.

**This is an early test version.** It has run on one printer with one ACE. It's for people who are
at home with SSH, stay near the printer, and tell us what went wrong. ace2k isn't made or supported
by Anycubic, and flashing it may void your warranty.

## What it does

- **Insert:** put a spool in, and the ACE pulls it to the printer by itself
- **Load:** one button heats, loads, purges and docks the head. It never loads colder than the material needs
- **Unload:** shapes and cools the tip, pulls it out, wipes the nozzle and docks
- **Print:** the ACE keeps feeding while the head prints
- **Tags:** finds the spool in Spoolman. Anycubic's own tags also work without Spoolman, if you turn that on
- **Cable out in a print:** pauses, reconnects by itself, and Resume goes on
- **Dryer:** set it in Fluidd, and see temperature and humidity there *
- **Calibration:** `ACE_CALIBRATE` matches the feed to your head *
- **Flash:** one command to put ace2k on, one to go back

\* Built, but not tested yet. See [What is tested](#what-is-tested).

## What you gain and lose

Compared with AFC's own ACE driver and the original firmware.

| You gain | |
| --- | --- |
| **Two spools pulled in at once** | One in slot 1 or 2 and one in slot 3 or 4 go in together. Two that share a tag reader (1 and 2, or 3 and 4) go one after the other, by themselves |
| **A load that is checked** | The filament sensor must see the head take the filament. If not, it tries once more, then stops and says why |
| **A formed tip** | The tip is formed at a temperature for the material and cooled before it is pulled out |
| **An unload that is checked** | It makes sure that the tip came free before the ACE winds back. If not, it tries once more, 10 C hotter |
| **Filament fed ahead of the head** | The ACE feeds while you print, instead of waiting until the head has pulled the filament tight |
| **Spools found by their tag** | With Spoolman 0.27 or newer. **READ_TAG_AGAIN** reads a tag again |
| **A new spool during a print** * | Pulled in beside the print |
| **A pause that says why** | When the cable is out. Also when the ACE stops feeding or the filament is stuck * |
| **Less waste when a spool runs out** * | The filament left in the tube is used up first |

\* Built, but not tried in a real print yet.

| You lose | |
| --- | --- |
| **Some speed** | Filament moves at up to 80 mm/s, not 100 |
| **Several slots into one head, and more than one ACE** | Not supported |
| **Turning spools while drying** | Not supported |
| **Automatic unload of TPU, TPE and PEBA** | You pull it out by hand |
| **Tags of many brands** | Only Anycubic's own tags can be read without Spoolman, and that is off by default |

## You need

- A Creator 5 with OpenCreator, with Klipper running on the printer itself. Not a tunneled setup.
- OpenCreator updated after 25 December 2026. It must have
  [opencreator-fs#65](https://github.com/FlashForge-C5-Modding-Group/opencreator-fs/pull/65) and
  [kalico#32](https://github.com/FlashForge-C5-Modding-Group/kalico/pull/32). Install checks both.
- **One** ACE 2 Pro on the printer's USB port, working. Slot 1 feeds T0, slot 2 T1, slot 3 T2 and
  slot 4 T3. Several slots into one head don't work.
- The original firmware file. You need it to go back, and the flash refuses to start without it. It
  isn't included here: download
  [AFC_ACE2PRO.bin](https://github.com/AFCProject/AFC-Klipper-Add-On/blob/main/firmwares/ACE2/AFC_ACE2PRO.bin)
  from AFC yourself. "Original" here means AFC's build, whatever was on the ACE before.
- The SSH login of OpenCreator, `opencreator`.

Below, replace `PRINTER_IP` with your printer's address.

## 1. Pause automatic updates

An OpenCreator update can replace these files or no longer fit them. So pause updates for as long as
you test:

1. In Fluidd, install any OpenCreator update that is waiting. Restart Klipper.
2. Open `updates.conf`.
3. Change the last line to `mode: off`.
4. Save, and wait 2 minutes.

## 2. Install

This copies files. It doesn't flash the ACE yet.

1. On your computer, [download the ZIP](https://github.com/ni4223/opencreator-plugin-ace2k/archive/refs/heads/main.zip) and unpack it.
2. In a terminal, go to the folder that holds the unpacked folder. Copy it to the printer:

   ```sh
   scp -r opencreator-plugin-ace2k-main opencreator@PRINTER_IP:/usr/data/creator5-ace2k
   ```

3. Log in: `ssh opencreator@PRINTER_IP`
4. Look at what it would do. This changes nothing:

   ```sh
   sh /usr/data/creator5-ace2k/setup.sh install --dry-run
   ```

5. Install:

   ```sh
   sh /usr/data/creator5-ace2k/setup.sh install
   ```

The last lines start with `DONE.` or `STOPPED.` After `STOPPED.` nothing was changed, unless it lists
files that could not be put back. The line says why it stopped. It's safe to run it again.

**If it can't download ace2k's files:** download
[ace2k_flash.pyz](https://github.com/tobecwb/ace2k/releases/download/v0.17.1/ace2k_flash.pyz) and
[ace2k-0.17.1.bin](https://github.com/tobecwb/ace2k/releases/download/v0.17.1/ace2k-0.17.1.bin) on
your computer, copy both into `/usr/data/creator5-ace2k`, and install again.

**OpenCreator or Kalico is too old:**

1. In `updates.conf`, set `mode: manual`. Save, and wait 2 minutes.
2. In Fluidd, update OpenCreator if there is an update.
3. Over SSH, type this. It makes the updater look for a newer Kalico again:

   ```sh
   rm -f /usr/data/opencreator/klipper/config/.opencreator-updater/kalico-synced
   ```

4. Turn all heaters off. In Fluidd's console, type `OC_UPDATE`, and wait until it says it's done.
5. Restart Klipper: `sh /usr/data/opencreator/startup/commands/restart-klipper.sh`
6. Set `mode: off` again, and install.

If it still says that OpenCreator is too old, look for a file ending in `.conflict` beside the one it
names: you changed the same lines as the update. Put the update's lines into your file.

### What it changes

| Where | What |
|---|---|
| Klipper's `extras` folder | Adds 42 modules, for ace2k and for AFC |
| `ace/ace2k.cfg` | Added. If you changed it, yours stays |
| `printer.filament.cfg` | A few lines: a runout doesn't offer a head whose new spool isn't loaded yet |
| `/usr/data/oc-ace-firmware` | Added: the flash command, `oc-ace-firmware` |
| `/usr/data/creator5-ace2k-backup` | The original of every file it replaced |

## 3. Flash the ACE

1. Unload every head that holds filament from the ACE.
2. Eject all four lanes.
3. Stop the dryer. If it was on, wait 10 minutes and leave the ACE switched on.
4. In Fluidd, put `AFC_ACE2PRO.bin` into the folder `ace_firmware`, next to `printer.cfg`. Create the
   folder if it isn't there. "You need" above says where to get the file.
5. Log in over SSH. Check first. This changes nothing:

   ```sh
   oc-ace-firmware ace2k --dry-run
   ```

6. Flash:

   ```sh
   oc-ace-firmware ace2k
   ```

7. Read what it will do, then type `yes`. If it says `LOOK FIRST`, check the lanes, the heads and the
   dryer yourself before that.
8. Wait about 3 minutes for the last line, `DONE.` or `STOPPED.` Until then don't switch anything
   off, and **don't restart Klipper, even if the screen asks you to**. After `STOPPED.`, do what it
   says after `Next:`.

If the window closes, the work goes on. The same command shows it again. If the printer says
`not found`, type `sh /usr/data/oc-ace-firmware/oc-ace-firmware` instead of `oc-ace-firmware`.

The command also switches Klipper's config to ace2k.

## 4. First test

Use PLA or PETG. Stay at the printer, and be ready to press emergency stop.

1. Push a spool's filament firmly into slot 2. The ACE pulls it in for about 20 seconds and stops
   where the tube enters the printer.
2. Set the lane's material in Fluidd, if the tag didn't do it. To read the tag again, run the **READ_TAG_AGAIN** macro in Fluidd with the slot number, 1 to 4, as `LANE`. It takes about 30 seconds and heats nothing.
3. Home the printer. Clear the bed and empty the purge bucket.
4. Press the lane's load button. The head heats, takes the filament, purges and docks. After a
   restart the filament can move backwards first. That's normal.
5. Print something small with that head.
6. Unload the head. It docks by itself. Then eject the lane.
7. Try the other slots, then a print with two colours.

Good to know:

- **Load every head yourself before you start a print.** A spool that only waits in the tube isn't in
  the head, but the print start can take it for loaded. Then it prints without filament.
- **Outside a print, the head docks by itself after a load or an unload**, with its heater off. Only after a failed
  unload it stays at the purge bucket. From there a head change by hand can cross the docked heads:
  type `G28` first.
- TPU, TPE and PEBA can't be unloaded automatically.
- Don't leave the ACE alone while it dries. A cycle goes on with the USB cable out or the printer
  off. Then only the ACE's own power switch stops it.
- If the head can't be unloaded: heat it, pull the filament out by hand, type `UNSET_LANE_LOADED`.

## Spool tags

Optional. Without tags you set each lane's material yourself.

Every tag has its own fixed number, the UID. The ACE reads it and asks Spoolman which spool it belongs
to. So any tag the ACE can read will do, also one from a spool maker, once it is linked to a spool.

**Set up Spoolman, once**

1. Install [Spoolman](https://github.com/Donkie/Spoolman/wiki/Installation) 0.27 or newer on a
   computer that is on whenever you print. Give it a fixed address.
2. Connect it to the printer's Moonraker, so that Fluidd shows your spools.

**Link a tag to a spool**

These steps use [SpoolPainter](https://play.google.com/store/apps/details?id=com.spoolpainter.app), an
Android app. Blank NTAG215 or NTAG216 tags work.

1. In the app's **Settings**, enter your Spoolman address, such as `http://192.168.1.100:7912`, and save.
2. For a spool that is already in Spoolman, search for it and select it. For a new one, fill in the
   brand, material and colour.
3. Hold the tag against the phone. A tag from a spool maker is only linked: nothing is written to it.
4. Put the spool into a slot. The lane shows the spool from Spoolman.

If a tag wasn't linked yet, link it, then run **READ_TAG_AGAIN** with the slot number.
There are pictures of the app in the
[Snapmaker U1 tag guide](https://snapmakeru1-extended-firmware.pages.dev/nfc_spoolman_setup#4-writing-tags-with-the-app).
Only its Spoolman and app sections apply here, not the printer settings.

**Without Spoolman**, the ACE doesn't use what the app writes on a tag. Set the material in Fluidd.
Only Anycubic's own tags can be read directly, and that is off by default: see
`[ace2k_tag anycubic]` in `ace/ace2k.cfg`.

## When a spool runs out

These steps have not been tried from start to end yet.

**The box "Filament runout" appears.** With an ACE:

1. Pull the old piece of filament out of the head and its tube. About 130 mm is left. If you leave
   it in, the new filament can jam behind it.
2. Put the new spool into the slot. Wait until the ACE stops feeding.
3. In Fluidd's console, type `TOOL_LOAD LANE=lane1`, with your lane's number.
4. Press **Load** in the box. The print goes on.

**The print goes on without filament.** The printer can miss a runout that comes during a head
change. We saw it once, in a two-colour print. It's a bug in AFC, not in ace2k, and not fixed yet. So
don't start a print with several colours on a spool that is nearly empty. If it happens:

1. Cancel the print and clear the bed.
2. Type the head's number, such as `T0`. The printer homes and picks the head up.
3. Check that it's the right head. Type `UNSET_LANE_LOADED`.
4. Put the new spool into the slot, then load it as usual.

## Put the ACE's macros in one group

Optional. Fluidd lists new macros under **Uncategorized**. To get them together:

1. Open Fluidd's **Settings** (the cog icon) and scroll to **Macros**.
2. Click **Add Category**, name it `ACE`, and save.
3. Find each macro below, click its name, set **Category** to `ACE`, and click
   **Save**.

| Macro | What it does | What to enter |
| --- | --- | --- |
| `READ_TAG_AGAIN` | Reads a spool's tag again | `LANE`: 1 to 4 |
| `TOOL_LOAD` | Loads a head, purges and docks it | `LANE`: `lane1` to `lane4` |
| `TOOL_UNLOAD` | Unloads a head and docks it | `LANE`: `lane1` to `lane4` |
| `UNSET_LANE_LOADED` | Tells the printer that the head is empty, after you pulled the filament out by hand | Nothing |

Ejecting a spool has its own button on the lane. `ACE_CALIBRATE` isn't a macro, so
Fluidd can't put it in a group: type it in the console.

## What is tested

| Works, on one printer | Not tested |
|---|---|
| Flash to ace2k and back | **This installer on a real printer.** Its tests ran on a computer. Our printer got the same files by hand |
| Spool in, load, unload, eject | A new spool and Resume after a runout. The one runout we tried was missed, see "When a spool runs out" |
| PLA in two colours, 65 of 68 layers, until the spool ran out | T0's load check. Its filament wheel often didn't turn, cause unknown |
| PETG with one head, 24 minutes | Long or fast prints, and power lost in a print |
| USB cable out and in, while idle and in a print. The print paused in seconds, the ACE reconnected by itself, and Resume went on | TPU, and everything but PLA and PETG |
| Anycubic's own tags, one spool read three times. Off by default | Drying, and `ACE_CALIBRATE` |

## Not included: waiting to be merged

| Pull request | What it does | Without it |
|---|---|---|
| [kalico#31](https://github.com/FlashForge-C5-Modding-Group/kalico/pull/31) | After a head change, the head goes back on a path clear of the docks | A head change by hand from the purge bucket can cross the docked heads. Type `G28` first |
| [opencreator-fs#59](https://github.com/FlashForge-C5-Modding-Group/opencreator-fs/pull/59) | Loads an empty head from its ACE slot when a print starts | Load every head yourself before you print |
| [OpenCreator-Plugin-Spoolman#2](https://github.com/JayKuswahey/OpenCreator-Plugin-Spoolman/pull/2) | Finds the right spool when an ACE feeds the heads. Only for people who use that plugin | The plugin says `There is no tool ...`, and may not count a print with one head |

## Report a problem

Open an issue here with:

- what you did, what you expected, and what happened
- the time it happened, the slot, the head and the material
- the message in Fluidd's console, word for word
- the log files `printer.log` and `AFC.log`, and for a flash also the newest in `/usr/data/ace2k-flash/logs`
- a photo of the filament's tip, if a load or an unload failed

Get the logs before you restart the printer. They can hold your network address, serial numbers and tag IDs:
take those out before you post them.

## Go back to the original firmware

This puts AFC's build, `AFC_ACE2PRO.bin`, on the ACE, whatever was on it before.

1. Unload every head and eject all four lanes.
2. Stop the dryer. Leave the ACE switched on, and wait 10 minutes.
3. Log in over SSH and type `oc-ace-firmware original`. Read it, then type `yes`.
4. Wait for `DONE.`, about 3 minutes.

If the ACE is cool and still keeps ace2k: type `ACEK_RESTORE_STOCK` in Fluidd's console. Wait until all
four lights on the ACE flash fast without a pause. Then do step 3 again.

## Uninstall

Go back to the original firmware first. Uninstall refuses while the ACE has ace2k.

1. ```sh
   sh /usr/data/creator5-ace2k/setup.sh uninstall --dry-run
   ```
2. ```sh
   sh /usr/data/creator5-ace2k/setup.sh uninstall
   ```
3. Restart Klipper: `sh /usr/data/opencreator/startup/commands/restart-klipper.sh`
4. In `updates.conf`, set the mode you had before, such as `mode: auto`.

Every changed file is as it was. If you or an update changed one since, only our lines are taken
out, or the file stays and is listed as `keep`. If you don't have the ACE any more, add `--ace-gone`.

In `printer.cfg` the flash command leaves one switched-off line, `#[include ace/ace2k.cfg]`. It does
nothing.

These stay, and you can delete them: `/usr/data/creator5-ace2k`, `/usr/data/creator5-ace2k-backup`,
and `/usr/data/ace2k-flash` with the backups and logs of the flash command.

## A newer version of this repository

Delete `/usr/data/creator5-ace2k` on the printer, copy the new folder there, and install again. Then
restart Klipper. You don't have to flash the ACE again unless the notes say so.

## Licence

GPL-3.0. What comes from where is in [NOTICE.md](NOTICE.md). Tests: `python3 tests/test_installer.py`
