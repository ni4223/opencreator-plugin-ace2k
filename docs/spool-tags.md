# Spool tags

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
