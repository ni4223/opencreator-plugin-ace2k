# Licences

This repository as a whole is under the GNU GPL version 3, see [LICENSE](LICENSE).

| Files | From | Licence |
|---|---|---|
| `klipper/ace2k*.py`, `klipper/ace2k_tags/` | [ace2k](https://github.com/tobecwb/ace2k) v0.17.1, `klippy/extras`, by tobecwb. Its sources are named in its [credits](https://github.com/tobecwb/ace2k/blob/main/docs/credits.md) | GPL-3.0 |
| `klipper/AFC_ACE2K*.py`, `klipper/AFC_tag_spoolman.py`, `tests/driver/` | This project. They work inside AFC, by Armored Turtle | GPL-3.0 |
| `oc-ace-firmware/`, `scripts/`, `sections/`, the other tests | This project | GPL-3.0 |
| Parts of `config/ace2k.cfg` | [opencreator-fs](https://github.com/FlashForge-C5-Modding-Group/opencreator-fs) | MIT, below |

**Changed in ace2k's modules, December 2026:** the ACE can be absent when Klipper starts, drop
out, and come back. `ace2k_reconnect.py` and `oc-ace-firmware/ace2k_mips_baud.py` are new. Changed: `ace2k.py` and
`ace2k_*.py` for `dryer`, `dryer_mode`, `dryer_print`, `encoder_cal`, `env`, `feed`, `feed_base`, `feed_connect`,
`feed_motion`, `feed_proto`, `feed_settings`, `ff`, `follow`, `health`, `klipper_types`, `link`,
`rfid`, `rfid_attrib`, `rfid_kept` and `units`. The other files are as released.

**Not in this repository:** ace2k's firmware and flasher (GPL-3.0). The plugin downloads them
from ace2k's own release and checks them. The original ACE firmware isn't here and isn't
downloaded.

## opencreator-fs

MIT License

Copyright (c) 2026 FlashForge Creator 5 Modding Group

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
