# ACE 2 Pro plugin for OpenCreator

Use an Anycubic ACE 2 Pro on a FlashForge Creator 5. It finds your spools in Spoolman by the tag's UID,
and checks every load and unload.

It has two parts:

1. **New firmware for the ACE**, called [ace2k](https://github.com/tobecwb/ace2k). It replaces Anycubic's.
2. **This plugin**, which lets OpenCreator talk to that firmware.

> **Early test version.** It has only run on one printer. Stay near the printer when you use it.
> Changing the ACE's firmware may void its warranty. You can go back at any time.

## Do I need it?

No. OpenCreator already works with the ACE 2 Pro as it is. This is for you if you want:

- **Tags by UID, with Spoolman:** every tag has its own fixed number, the UID. The ACE reads it and finds
  that exact spool in Spoolman. It doesn't matter what brand the tag is or what's written on it. Link a tag to
  a spool once, and after that you just put the spool in. [How to set it up](docs/spool-tags.md)
- **Checked loads and unloads:** it checks that the filament really went in or came out, and tries again if not
- **Less yo-yo:** the filament goes in without the original's back and forth
- **Clean filament tips:** it shapes and cools the tip before pulling it out, so it's less likely to get stuck
- **Two spools at once:** put in two new spools, and it handles both by itself
- **A pause instead of a failed print** when the ACE's cable comes loose

What you give up: only one ACE works, with one slot for each head.
[Full comparison](docs/details.md#what-you-gain-and-lose)

## You need

- A Creator 5 with the newest OpenCreator, with Klipper running on the printer itself. Tunneled setups
  (Klipper on a Raspberry Pi) aren't supported yet: we don't have one to test on, and the install stops there.
  You're free to try and adapt it. Tell us how it goes
- One ACE 2 Pro, plugged into the printer and working
- [AFC_ACE2PRO.bin](https://github.com/AFCProject/AFC-Klipper-Add-On/blob/main/firmwares/ACE2/AFC_ACE2PRO.bin),
  the original firmware. Download it now. It's your way back
- SSH, to type commands on the printer

## Install

**1. Install the plugin.** Log in to the printer and install. Use your printer's address for `PRINTER_IP`:

```sh
ssh opencreator@PRINTER_IP
oc-plugin install ace2k
```

Nothing changes on the ACE yet.

**2. Empty the ACE.** Unload every head, then eject all four slots. If the dryer was on, stop it and wait 10 minutes.

**3. Add the original firmware.** In Fluidd, open **Configuration**, make a folder called `ace_firmware`, and
upload `AFC_ACE2PRO.bin` into it.

**4. Change the ACE's firmware.** Type this, read what it says, then type `yes`:

```sh
oc-ace-firmware ace2k
```

It takes about 3 minutes. **Don't switch anything off and don't restart Klipper** until you see `DONE.`
If you see `STOPPED.`, do what it says after `Next:`.

**5. Try it with one spool.** Use PLA or PETG:

1. Push the filament into slot 1. The ACE pulls it in and stops by itself.
2. In Fluidd, set the material for that slot.
3. Home the printer, then press the slot's load button.
4. Print something small.

## Using it

- **Slot 1 feeds head T0**, slot 2 feeds T1, slot 3 feeds T2 and slot 4 feeds T3.
- **Load each head before you print with it.** Filament in the slot isn't in the head yet.
- **Take TPU out by hand.** It can't be unloaded automatically.
- **Stay near while it dries.** Drying goes on even with the printer off. The ACE's own power switch stops it.

## More

| I want to | Go to |
|---|---|
| Fix a problem | [Help](docs/help.md) |
| Use spool tags | [Spool tags](docs/spool-tags.md) |
| Know what to do when a spool runs out | [Help](docs/help.md#a-spool-ran-out) |
| See everything it does, and what was tested | [Details](docs/details.md) |

**Update:** in Fluidd, update **oc-plugin-ace2k**. Your settings stay.

## Go back to the original

1. Unload every head and eject all four slots. Stop the dryer and wait 10 minutes.
2. Put the original firmware back. Wait for `DONE.`:

   ```sh
   oc-ace-firmware original
   ```

3. Remove the plugin:

   ```sh
   oc-plugin remove ace2k
   ```

## Licence

GPL-3.0. [NOTICE.md](NOTICE.md) says what comes from where.
