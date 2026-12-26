# Help

## The install says OpenCreator is too old

1. In Fluidd, update OpenCreator, and restart Klipper. Then install again.
2. If it names `mcu.py`, Kalico is still the old one. Over SSH, type this. It makes the updater look
   for a newer Kalico again:

   ```sh
   rm -f /usr/data/opencreator/klipper/config/.opencreator-updater/kalico-synced
   ```

3. Turn all heaters off. In Fluidd's console, type `OC_UPDATE`, and wait until it says it's done.
4. Install again.

If it still says so, look for a file ending in `.conflict` beside the one it names: you changed the
same lines as the update. Put the update's lines into your file.

## The install finds files of an older install

You used `setup.sh`, or copied the files by hand, before this was a plugin. The install then stops
and says what is in the way.

- **With `setup.sh`:** type `oc-ace-firmware original`, then
  `sh /usr/data/creator5-ace2k/setup.sh uninstall`. Then install the plugin, and flash again.
- **By hand:** delete the files it lists, if you put them there. Then install the plugin before you
  restart Klipper. You don't have to flash again.

Then set `updates.conf` back to the mode you had before, such as `mode: auto`. You can delete
`/usr/data/creator5-ace2k`, `/usr/data/creator5-ace2k-backup` and `/usr/data/oc-ace-firmware`.

## It can't download the firmware files

The plugin is installed anyway, and `oc-ace-firmware` tries again. If that fails too:

1. On your computer, download
   [ace2k_flash.pyz](https://github.com/tobecwb/ace2k/releases/download/v0.17.1/ace2k_flash.pyz) and
   [ace2k-0.17.1.bin](https://github.com/tobecwb/ace2k/releases/download/v0.17.1/ace2k-0.17.1.bin).
   To go back to the original firmware you only need the first.
2. Go to the folder that holds them, and copy them to the printer:

   ```sh
   scp ace2k_flash.pyz ace2k-0.17.1.bin opencreator@PRINTER_IP:/usr/data/opencreator/plugins/.data/ace2k/
   ```

## The power was cut during the install

Installing again says `already installed`. Remove it first:

```sh
oc-plugin remove ace2k
oc-plugin install https://github.com/ni4223/opencreator-plugin-ace2k.git
```

## The flash window closed

The work goes on. Type the same command again to see it.

## `oc-ace-firmware` isn't found

Type the full path instead:
`sh /usr/data/opencreator/plugins/ace2k/oc-ace-firmware/oc-ace-firmware`

## The flash says LOOK FIRST

It couldn't check everything itself. Look at the slots, the heads and the dryer before you type `yes`.

## A head can't be unloaded

1. Heat the head.
2. Pull the filament out by hand.
3. Type `UNSET_LANE_LOADED` in Fluidd's console.

After a failed unload the head stays at the purge bucket. Type `G28` before you change heads by hand,
or it can hit the parked ones.

## A spool ran out

Stay at the printer while you do this.

**The box "Filament runout" appears:**

1. Pull the old piece of filament out of the head and its tube. About 130 mm is left. If you leave
   it in, the new filament can jam behind it.
2. Put the new spool into the slot. Wait until the ACE stops feeding.
3. In Fluidd's console, type `TOOL_LOAD LANE=lane1`, with your lane's number. Wait until it's done.
4. Press **Load** in the box. The print goes on.

**Don't press Load before step 3.** The new spool only waits at the printer's inlet. The box takes it
for loaded, so the print would go on without filament. The same goes for **Switch to T2** and the
like: press it only if you loaded that head yourself.

**The print goes on without filament.** The printer can miss a runout that comes during a head
change. We saw it once, in a two-colour print. It's a bug in AFC, not in ace2k, and not fixed yet. So
don't start a print with several colours on a spool that is nearly empty. If it happens:

1. Cancel the print and clear the bed.
2. Type the head's number, such as `T0`. The printer homes and picks the head up.
3. Check that it's the right head. Type `UNSET_LANE_LOADED`.
4. Put the new spool into the slot, then load it as usual.

## The ACE won't go back to the original firmware

If the ACE is cool and still keeps ace2k: type `ACEK_RESTORE_STOCK` in Fluidd's console. Wait until all
four lights on the ACE flash fast without a pause. Then type `oc-ace-firmware original` again.

## I removed the plugin before going back

The printer works, but without the ACE. Install the plugin again, then type `oc-ace-firmware original`
to go back, or `oc-ace-firmware ace2k` to keep using it.

## Report a problem

Open an issue here with:

- what you did, what you expected, and what happened
- the time it happened, the slot, the head and the material
- the message in Fluidd's console, word for word
- the log files `printer.log` and `AFC.log`, and for a flash also the newest in `/usr/data/ace2k-flash/logs`
- a photo of the filament's tip, if a load or an unload failed

Get the logs before you restart the printer. They can hold your network address, serial numbers and tag IDs:
take those out before you post them.
