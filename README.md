# ACE 2 Pro plugin for OpenCreator

Put a spool in your ACE 2 Pro and the Creator 5 knows which one it is.

It runs the ACE on a different firmware, [ace2k](https://github.com/tobecwb/ace2k). The plugin flashes it for you and
makes it work with OpenCreator.

> **Use this at your own risk.** It puts new firmware on your ACE, controls its heater, and has only run on one
> printer so far. Stay near it while it prints or dries. If something breaks, we're not responsible.
>
> Changing the firmware may void your warranty. You can go back to the original at any time.

## Features

- Reads the tag on your spool and finds it in Spoolman, whatever brand it is ([setup](docs/spool-tags.md))
- Load two new spools into the ACE at the same time, no waiting for the first one to finish
- Multi Load: load, unload or eject multiple spools in one go ([how](#multi-load))
- Notices when a load or unload fails, and tries again by itself
- Loads with a lot less "yo-yo"
- Better tip formation on unload
- Auto drying: starts by itself during a print when the humidity gets too high ([how](docs/drying.md))
- Pauses the print if the ACE gets disconnected
- One command puts the original firmware back on the ACE

You don't need this to use an ACE 2 Pro, OpenCreator already does that. It's also one ACE only, one slot per head.
[Here's what you gain and lose](docs/details.md#what-you-gain-and-lose).

## You need

- A Creator 5 with the newest OpenCreator, with Klipper running on the printer itself. Tunneled setups
  (Klipper on a Raspberry Pi) aren't supported yet: we don't have one to test on, and the install stops there.
  You're free to try and adapt it. Tell us how it goes
- One ACE 2 Pro, plugged into the printer and working
- [AFC_ACE2PRO.bin](https://github.com/AFCProject/AFC-Klipper-Add-On/blob/main/firmwares/ACE2/AFC_ACE2PRO.bin),
  the original firmware. Download it now. It's your way back
- SSH, to type commands on the printer

## Install

### 1. In Fluidd: get ready

1. Press unload for each head that has filament from the ACE.
2. Press eject for each slot, and take the spools out. The ACE can't have filament in it while its firmware changes.
3. If the ACE was drying, stop it and wait 10 minutes.
4. Open **Configuration**, make a folder called `ace_firmware`, and upload `AFC_ACE2PRO.bin` into it.

### 2. In SSH: install

Log in, with your printer's address for `PRINTER_IP`:

```sh
ssh opencreator@PRINTER_IP
```

Install the plugin, then wait a minute while Klipper restarts:

```sh
oc-plugin install ace2k
```

Change the ACE's firmware. Read what it says, then type `yes`:

```sh
oc-ace-firmware ace2k
```

This takes about 3 minutes. **Don't switch anything off and don't restart Klipper** until you see `DONE.`
If you see `STOPPED.`, do what it says after `Next:`.

### 3. Try one spool

Use PLA or PETG:

1. Push the filament into slot 1. The ACE pulls it in and stops by itself.
2. In Fluidd, set the material for that slot.
3. Home the printer, then press the slot's load button.
4. Print something small.

## Using it

- **Slot 1 feeds head T0**, slot 2 feeds T1, slot 3 feeds T2 and slot 4 feeds T3.
- **Load each head before you print with it.** Filament in the slot isn't in the head yet.
- **Take TPU out by hand.** It can't be unloaded automatically.
- **Dry your spools** with the **ACE_DRYER** button. [How it works](docs/drying.md). Stay near while it dries. With
  **Dry now** it goes on even with the printer off, and then only the ACE's own power switch stops it.

## Multi Load

Multi Load is a HappyScreen plugin that loads, unloads or ejects multiple spools in one go.

1. On the printer's screen, open **Settings > HappyPlugins** and turn on **Multi Load**.
2. On Home, hold a widget, press **+** and choose **Multi Load**.
3. Open it, choose **Loading Mode** or **Unloading Mode**, select the spools and start.

## More

| I want to | Go to |
|---|---|
| Fix a problem | [Help](docs/help.md) |
| Set up automatic spool detection | [NFC tags and Spoolman](docs/spool-tags.md) |
| Dry my filament | [Drying](docs/drying.md) |
| Know what to do when a spool runs out | [Help](docs/help.md#a-spool-ran-out) |
| See everything it does, and what was tested | [Details](docs/details.md) |

**Update:** in Fluidd, update **oc-plugin-ace2k**. Your settings stay.

## Go back to the original

1. In Fluidd, take all the filament out and stop the dryer, as in part 1 of the install.
2. In SSH, put the original firmware back. Read what it says, type `yes`, and wait for `DONE.`:

   ```sh
   oc-ace-firmware original
   ```

3. Remove the plugin:

   ```sh
   oc-plugin remove ace2k
   ```

## Licence

GPL-3.0. [NOTICE.md](NOTICE.md) says what comes from where.
