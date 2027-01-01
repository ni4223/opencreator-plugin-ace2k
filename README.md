# ACE 2 Pro plugin for OpenCreator

**Put a spool in your ACE 2 Pro, and the Creator 5 knows which one it is.**

The ACE reads the tag's UID, finds the spool in Spoolman, and feeds it to the printer.

To do that, the ACE needs a different firmware, called [ace2k](https://github.com/tobecwb/ace2k). This plugin
puts it on the ACE and makes it work with OpenCreator.

> **Use this at your own risk.** It puts new firmware on your ACE, controls its heater, and has only run on one
> printer so far. Stay near it while it prints or dries. If something breaks, we're not responsible.
>
> Changing the firmware may void your warranty. You can go back to the original at any time.

## Do I need it?

No. OpenCreator already works with the ACE 2 Pro as it is. This is for you if you want:

- **Tags by UID, with Spoolman:** every tag has its own fixed number, the UID. The ACE reads it and finds
  that exact spool in Spoolman. It doesn't matter what brand the tag is or what's written on it. Link a tag to
  a spool once, and after that you just put the spool in. [How to set it up](docs/spool-tags.md)
- **Checked loads and unloads:** it checks that the filament really went in or came out, and tries again if not
- **Less yo-yo:** the filament goes in without the original's back and forth
- **Clean filament tips:** it shapes and cools the tip before pulling it out, so it's less likely to get stuck
- **Two spools at once:** put in two new spools, and it handles both by itself
- **Several heads in one go:** on HappyScreen, select the spools, and it loads, unloads or ejects them one after
  the other. [How to turn it on](#load-or-unload-several-heads)
- **Drying from Fluidd:** dry your spools now, or automatically while you print. It picks a safe temperature for
  the filament you have loaded. [How it works](docs/drying.md)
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

## Load or unload several heads

This is a page on the printer's screen, called **Multi Load**. It needs HappyScreen. Turn it on once:

1. On the printer's screen, open **Settings**, then **HappyPlugins**.
2. Switch on **Multi Load**, and press **Turn on**.
3. Go to Home and hold any widget until you can edit the page. Press a **+**, and choose **Multi Load**.

To use it, take the last print off the bed and home the printer. Then open **Multi Load**, press **Loading Mode** or
**Unloading Mode**, select the spools and press the button on the right.

- **Unload** takes the filament out of the head. It stays in the ACE.
- **Eject** takes it out of the ACE too.
- **Read tag** is in Loading Mode, on a spool that says "Not set". Press it if the tag was missed when you put the
  spool in.
- It only works when nothing is printing. Using it while a print is paused will be enabled when
  [this Kalico fix](https://github.com/FlashForge-C5-Modding-Group/kalico/pull/38) is merged.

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
