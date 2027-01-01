# Automatic spool detection with NFC tags and Spoolman

Every NFC tag has its own fixed number, the **UID**. Link it to a spool in Spoolman once. After that, put the
spool in the ACE and the slot shows the right spool by itself. Any brand of tag works, if the ACE can read it.

## 1. Set up Spoolman

1. Install [Spoolman](https://github.com/Donkie/Spoolman/wiki/Installation) **0.27 or newer** on a computer that
   is on while you print.
2. In Fluidd, open `moonraker.conf`, remove the `#` in front of these lines, and put in your address:

   ```ini
   [spoolman]
   server: http://SPOOLMAN_IP:7912
   ```

   If you use the OpenCreator Spoolman plugin, do this in `oc-spoolman.conf` instead.
3. Restart Moonraker, then Klipper.

## 2. Link your tags

Use any app that saves the UID in **Spoolman's native tags**. The ACE only looks there.

With [SpoolPainter](https://play.google.com/store/apps/details?id=com.spoolpainter.app) (Android, 2.5.0 or newer):

1. In **Settings**, enter your Spoolman address and tap **Save**.
2. Under **Spoolman tag storage**, select **Spoolman native tags**. The app starts on **Card UIDs**, and the ACE
   can't find those. Tags you linked before are copied over.

**Blank tag** (NTAG215 or NTAG216)

1. Pick the spool from the list. Is it new? Fill in the form and tap **Create filament and spool**.
2. Tap **Write tag** and hold the tag against the phone.

**Branded tag**, the one a spool came with (Bambu Lab, Snapmaker, QIDI, Anycubic, Elegoo, Creality)

1. Tap **Read tag** and hold the tag against the phone. The app fills in the brand, material and colour.
2. Is the spool in Spoolman already? Pick it from the list. If not, tap **Create filament and spool**.
3. Tap **Map tag**. This links the tag's UID to the spool. Nothing is written on the tag.

For Bambu Lab and Creality, first do the one-time setup in **Settings** under **Vendor tag support**.

Other apps are on the [community apps list](https://snapmakeru1-extended-firmware.pages.dev/spoolman.html#apps).
Check that they support native tags.

Put a tag on each side of the spool, so the ACE can see one in any slot.

## 3. Put the spool in

The ACE reads the tag while it pulls the filament in. If it missed the tag, press **Read tag** on the printer's
screen, in [Multi Load](../README.md#load-or-unload-several-heads) under **Loading Mode**. Or run the
**READ_TAG_AGAIN** macro with the slot number. The filament must be out of the head.

## If it doesn't work

| The console says | Do this |
|---|---|
| `isn't linked to a spool in Spoolman` | Check that your app uses native tags, and link the tag again |
| `needs version 0.27 or newer` | Update Spoolman |
| `Spoolman doesn't answer` | Check that it's on, and that the address is right |
| `no tag was read` | Put a tag on the other side too, and read again |

No Spoolman? Set the material in Fluidd when you put a spool in.
