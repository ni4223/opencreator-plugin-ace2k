# Details

## What it does

- **Insert:** put a spool in, and the ACE pulls it to the printer by itself
- **Load:** one button heats, loads, purges and docks the head. It never loads colder than the material needs
- **Unload:** shapes and cools the tip, pulls it out, wipes the nozzle and docks
- **Print:** the ACE keeps feeding while the head prints
- **Tags:** reads the tag's UID and finds the spool in Spoolman. Anycubic's own tags also work without Spoolman, if you turn that on
- **Cable out in a print:** pauses, reconnects by itself, and Resume goes on
- **Flash:** one command to put ace2k on, one to go back

## What you gain and lose

Compared with AFC's own ACE driver and the original firmware.

| You gain | |
| --- | --- |
| **Spools found by the tag's UID** | The ACE reads the UID and looks it up in Spoolman 0.27 or newer. Works with any tag the ACE can read, also a blank one. **READ_TAG_AGAIN** reads a tag again |
| **Two spools pulled in at once** | One in slot 1 or 2 and one in slot 3 or 4 go in together. Two that share a tag reader (1 and 2, or 3 and 4) go one after the other, by themselves |
| **A load that is checked** | The filament sensor must see the head take the filament. If not, it tries once more, then stops and says why |
| **Less yo-yo** | The filament goes in without the original's back and forth. It only goes back if the head didn't take it |
| **A formed tip** | The tip is formed at a temperature for the material and cooled before it is pulled out |
| **An unload that is checked** | It makes sure that the tip came free before the ACE winds back. If not, it tries once more, 10 C hotter |
| **Feeding a little ahead** | Both feed the filament while you print. The original waits until the head has pulled it tight. This one feeds small amounts before that |
| **A pause that says why** | When the cable is out. |

| You lose | |
| --- | --- |
| **Top motor speed** | 80 mm/s, not 100. A load can still be quicker, because there is less back and forth |
| **Several slots into one head, and more than one ACE** | Not supported |
| **Turning spools while drying** | Not supported |
| **Automatic unload of TPU, TPE and PEBA** | You pull it out by hand |
| **Tags of many brands** | Only Anycubic's own tags can be read without Spoolman, and that is off by default |

## What was tested

On a real Creator 5 with an ACE 2 Pro:

- Flash to ace2k and back
- Install the plugin from GitHub on OpenCreator 0.2.3, remove it, install it again
- Spool in, load, unload, eject
- Prints in PLA with one and two colours, and in PETG
- Cable out and back in, while idle and during a print. The print paused, the ACE reconnected and Resume went on
- Spools found by their tag in Spoolman, and Anycubic's own tags

## Not included: waiting to be merged

| Pull request | What it does | Without it |
|---|---|---|
| [kalico#31](https://github.com/FlashForge-C5-Modding-Group/kalico/pull/31) | After a head change, the head goes back on a path clear of the docks | A head change by hand from the purge bucket can cross the docked heads. Type `G28` first |
| [opencreator-fs#59](https://github.com/FlashForge-C5-Modding-Group/opencreator-fs/pull/59) | Loads an empty head from its ACE slot when a print starts | Load every head yourself before you print |
| [OpenCreator-Plugin-Spoolman#2](https://github.com/JayKuswahey/OpenCreator-Plugin-Spoolman/pull/2) | Finds the right spool when an ACE feeds the heads. Only for people who use that plugin | The plugin says `There is no tool ...`, and may not count a print with one head |

## What the plugin adds

| Where | What |
|---|---|
| `/usr/data/opencreator/plugins/ace2k` | The plugin. Klipper gets 6 links to it |
| `/usr/data/opencreator/plugins/.data/ace2k` | ace2k's flasher and firmware |
| `ace/ace2k.cfg` | Your ACE settings. If the file is there already, it stays |
| `ace/ace2k-on.cfg` | Only while the ACE has ace2k. The flash makes it, and it switches the settings on |
| `/opt/bin/oc-ace-firmware` | A link to the flash command |

It changes none of OpenCreator's files. The flash switches OpenCreator's own ACE config off, which is
one line in `printer.cfg`.

**Your own settings and macros for the ACE** go into `ace/ace2k.cfg`. Klipper reads that file last. If
you have your own `TOOL_LOAD` or `CHANGE_TOOL`, put it at the end of that file, else it doesn't count.

## Turn it off for a while

**`oc-plugin disable ace2k`** switches it off: the printer works without the ACE. `oc-plugin enable ace2k` brings it back. Don't switch on OpenCreator's own ACE
config in between. With both on, Klipper stops and says which one to switch off.

**Before you disable or remove it, unload every head and eject all four lanes.** AFC forgets the
ACE's spools as soon as Klipper runs without the ACE. If a head was still loaded, a load refuses
later, or the unload leaves filament in the tube. Then you have to pull it out by hand.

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

## For developers

`klipper/` has the driver and ace2k's modules, laid out as in ace2k's release. `sections/` has one
small file for each config section, which Klipper loads and which leads to `klipper/`. The tests need
pytest and pyserial, and a checkout of OpenCreator's Kalico and of opencreator-fs. Neither is changed:

```sh
git clone -b something https://github.com/FlashForge-C5-Modding-Group/kalico ../kalico
git clone https://github.com/FlashForge-C5-Modding-Group/opencreator-fs ../opencreator-fs
KALICO=../kalico OPENCREATOR_FS=../opencreator-fs python3 -m pytest tests
```

The tests with ace2k's real flasher are skipped, unless `ACE2K` is a checkout of
[ace2k](https://github.com/tobecwb/ace2k) v0.17.1 and `ACE2K_FLASH` is the `ace2k_flash.pyz` of that
release.
