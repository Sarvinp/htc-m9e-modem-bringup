<p align="center">
  <img src="assets/hero.png" width="100%" alt="From crash loop to phone call: eight flashes in six days. 1 LTE radio check stops the modem after 1.1 s. 2 3G radio check stops it. 3 SIM security check stops it. 4 SIM READY. 5 First outgoing calls. 6 All calls and mobile data. 7 The same with every fix in the source. 8 LTE, 3G and 2G all work.">
</p>

# HTC One M9e modem firmware: from crash loop to phone call

**A modem (baseband) firmware, built from source and running on the real phone.**

The modem of a phone is a computer of its own. It runs its own operating system next to Android and does everything that has to do
with the mobile network. This project builds the modem firmware of the **HTC One M9e** (MediaTek Helio X10, MT6795) from MediaTek's
source code.

The first image stopped 1.1 seconds after its start, again and again: 191 starts in 30 minutes. Six days and eight flashes later the
phone registered on LTE, 3G and 2G, made and received calls, and used mobile data.

This repository shows how: every cause, the source changes as patches, and the analysis tools. One recording from the phone is
included, so [you can check the most interesting result yourself](#the-hardest-bug-a-table-with-ten-places).

**Contents:** [Result](#result) · [What was wrong](#what-was-wrong) · [Eight flashes](#eight-flashes-one-change-each) ·
[The hardest bug](#the-hardest-bug-a-table-with-ten-places) · [How the work was done](#how-the-work-was-done) ·
[What is in this repository](#what-is-in-this-repository) · [Use the patches](#use-the-patches) ·
[What is not here](#what-is-not-here-and-why) · [Known limits](#known-limits) · [Skills](#what-this-project-covers) ·
[Legal](#credits-and-legal)

## Result

Test of 23 December 2026, 35 minutes recorded. The image comes straight from the build; no byte was changed afterwards.

| Function | Status | Measured |
|---|---|---|
| SIM card | ✅ works | ready 30.5 s after the start of the phone |
| Networks | ✅ LTE, 3G, 2G | LTE right after the boot; 2G (EDGE) 5.7 s after "2G only" was chosen |
| Voice calls | ✅ work | 10 calls connected, outgoing and incoming, sound both ways, in automatic, "3G only" and "2G only" mode |
| Mobile data | ✅ works | in automatic mode, on 3G and on 2G |
| Stability | ✅ stable | one start of the modem, no crash, no command without an answer |
| VoLTE | ⚪ not possible on this phone | the modem has the code, but the phone's Android 5 has no IMS service; calls use 3G or 2G |

All numbers: [docs/test-results.md](docs/test-results.md)

## What was wrong

| # | What the phone showed | Cause | Fix |
|---|---|---|---|
| 1 | The modem stopped 1.1 s after its start | LTE tables for another board, in another band order | HTC's tables ([0001](patches/0001-lte-front-end-tables-for-the-htc-board.patch)) and record versions ([0004](patches/0004-nvram-record-versions.patch)) |
| 2 | It stopped in the 3G transmit check | It read eight old 3G records that an earlier build had left on the phone | Version numbers of these records ([0004](patches/0004-nvram-record-versions.patch)) |
| 3 | It stopped in the SIM security check | The reference settings cannot read the phone's protected records, and one record was damaged | HTC's settings; the record came back from the phone's own backup ([not published](#what-is-not-here-and-why)) |
| 4 | SIM ready, but every call failed | The 3G antenna-switch record was read in the version of the reference board | One digit of a version number ([0004](patches/0004-nvram-record-versions.patch)) |
| 5 | Incoming calls got stuck, the modem restarted silently, no mobile data | Our own fault: six placeholder AT commands filled a table with ten places | The six commands are gone ([the story](docs/lost-answers.md)) |
| 6 | Web pages did not open | An old proxy in the phone's APN settings. Not the modem | The proxy is gone |
| 7 | No 2G network at all, and no error message | 2G data of the reference board, in the source **and** in the memory of the phone | HTC's data ([0003](patches/0003-2g-tables-and-power-data-for-the-htc-board.patch)); at its first boot the modem stored them itself ([the story](docs/2g.md)) |

**Most of these causes are one cause.** MediaTek's source describes MediaTek's reference board. HTC built its phone with other
switches, filters and amplifiers. The right values exist in two places: inside HTC's own modem image, and in records in the
memory of the phone. A version number in the build decides which record the modem reads:

<img src="assets/record-version.png" width="100%" alt="The version number decides which record the modem reads. An image that asks for MT2S version 001 reads the values of the reference board: no 3G cell found, calls fail. An image that asks for version 003 reads the values of HTC's board: first outgoing calls over 3G.">

More about every cause, and how it was found: [docs/root-causes.md](docs/root-causes.md)

## Eight flashes, one change each

| # | Date (2026) | Build | The one change | Result on the phone |
|---|---|---|---|---|
| 1 | 18 Dec | `rfrestore` | the 22 internal checks that an earlier phase had switched off are on again | ❌ stops at `ephy_rf_error_check.c:171` |
| 2 | 18 Dec | `rfport` | HTC's LTE tables and 36 record versions | LTE check passed, then ❌ stops at `wrevent_mipi.c:529` |
| 3 | 18 Dec | `rfport2` | versions of eight 3G records | 3G check passed, then ❌ stops in the SIM security check |
| 4 | 19 Dec, 04:02 | `rfport3c` | settings for the protected records | ✅ **SIM READY** |
| 5 | 20 Dec | `rfport3e` | version of the 3G antenna-switch record (one byte) | ✅ first outgoing calls |
| 6 | 20 Dec | `rfport3g` | six placeholder AT commands removed | ✅ all calls, mobile data, no restarts |
| 7 | 23 Dec | `src3g` | the same, but with every fix in the source instead of the image | ✅ the same |
| 8 | 23 Dec | `src2g` | HTC's 2G data | ✅ **LTE, 3G and 2G** |

Before this, an earlier phase of about five months had not reached SIM READY. It had switched off the checks that stopped the modem.
Each of these checks was reporting a real fault. So the first step here was to switch them on again and to read what they say.

## The hardest bug: a table with ten places

After flash 5 the phone could call, but incoming calls got stuck, and the modem restarted again and again without a crash.

- The modem keeps a table of its running AT commands. The table has **ten** entries. A final answer frees the entry.
- Months earlier, six placeholder commands had been added to the source. Their answers go out as "not final", so their entries are
  never freed. Android sends one of them at every network change and at every screen on or off.
- When all ten entries are used, the modem clears the table. If a real command is running at this moment, its answer is lost.
  Android waits for it, sends nothing more on that channel, and restarts the modem after 300 seconds.

<img src="assets/at-table.png" width="100%" alt="Number of AT transactions in use during one run of the modem, 27 minutes. The number grows step by step to ten, and falls to one when the table is cleared. This happened five times. Three times no command was running. At 22.5 minutes the answer for an incoming call was lost, at 25.4 minutes the answer for a change of the network mode. 300 seconds after the first lost answer Android restarted the modem.">

The proof came **before** the fix: a small model of this table, fed with 2,371 recorded commands, predicted seven lost answers. The log
showed exactly these seven, and no other. Without the six commands the table never fills.

You can repeat it with the largest of the four recordings. It is reduced to time, channel, length and request name:

```console
$ python tools/logs/replay_at_table.py tools/logs/example/at-traffic.tsv
commands: 1790   leaks: {'AT+CGREG=1 at start-up': 5, 'AT+CGREG=1/2': 19, 'AT+CGREG?': 80}   table full: 9 times
predicted and seen: 6
   modem start 1: SIM_IO_EX sent 0:17.265
   modem start 2: SET_CALL_INDICATION sent 27:55.858
   modem start 2: SET_PREFERRED_NETWORK_TYPE sent 30:46.297
   ...
only predicted:     0
only seen:          0
```

Add `--no-leak` to see the same traffic without the six commands. The full story: [docs/lost-answers.md](docs/lost-answers.md)

## How the work was done

1. **Keep the checks on.** A check that stops the modem is the best witness. It names a file, a line and the values.
2. **Record from the first second, and write down the hash of the running image.** A log without the image that made it proves nothing.
3. **Compare with the maker's firmware.** HTC's image has no symbols. [anchor_tables.py](tools/firmware/anchor_tables.py) finds HTC's
   tables in it through the code that uses them.
4. **Prove a cause on the PC first.** A replay of the boot with the settings files of the phone stopped at the same row of the same
   band as the phone. The fix that was planned then would have crashed two steps later; the replay showed it, and saved a flash.
5. **One change per flash.** Then every result has one reason.
6. **Explain every difference before a flash.** Between two builds 15,993 words differed. 15,970 were only moved addresses. The last
   23 were looked at one by one: 17 are the change itself, six are addresses and gaps at the edge of the moved part.
7. **Check the phone afterwards.** The 2G records were read back from the phone: all 76 values in which HTC and MediaTek differ are HTC's.

Two faulty builds and two wrong test images were found by these checks and never reached the phone. More: [docs/method.md](docs/method.md)

## What is in this repository

| Folder | What is in it |
|---|---|
| [patches/](patches/README.md) | the source changes against MediaTek's published source: 15 files in 7 patches |
| [tools/firmware/](tools/README.md) | compare builds, find tables in an image without symbols, replay the boot, run a function of the firmware on the PC |
| [tools/logs/](tools/README.md) | replay of the AT table with a real recording, call timeline, masking of personal data |
| [tools/capture/](tools/README.md) | records a boot of the phone and names the first failure |
| [tests/](tests/test_tools.py) | tests for the tools and the patches |
| docs/ | [root causes](docs/root-causes.md), [the lost answers](docs/lost-answers.md), [the 2G story](docs/2g.md), [the method](docs/method.md), [test results](docs/test-results.md) |

The tools need Python 3 and no other package (one needs `capstone`). The capture script needs PowerShell and a rooted phone.

```console
$ python -m unittest discover tests
.............
----------------------------------------------------------------------
Ran 13 tests in 0.113s

OK
```

## Use the patches

They fit MediaTek's source as it was published in
[gymgit/MediaTek-HelioX10-Baseband](https://github.com/gymgit/MediaTek-HelioX10-Baseband):

```sh
git clone https://github.com/Sarvinp/htc-m9e-modem-bringup.git
git clone -c core.autocrlf=false https://github.com/gymgit/MediaTek-HelioX10-Baseband.git
cd MediaTek-HelioX10-Baseband
git checkout f7ce8d79
git apply ../htc-m9e-modem-bringup/patches/*.patch
sha256sum -c ../htc-m9e-modem-bringup/patches/SHA256SUMS
```

The last command compares the 15 files with those that were built for the phone. How to build, and what each patch does:
[patches/README.md](patches/README.md)

> [!WARNING]
> The patches are here to be read. An image built from them alone is not complete and has never been tested. Do not flash it.
> A wrong modem image can cost a phone its network access.

## What is not here, and why

- **Firmware images.** They are built from code of MediaTek and HTC, and they contain settings for one phone.
- **The files for the protected records** (cause 3), and how the phone was made to accept a self-built modem. They concern the
  security of the phone. The test phone runs a modified kernel; HTC's own kernel accepts only modem images signed by HTC.
- **Raw logs and copies of the phone's memory.** They hold personal data.

## Known limits

- **LTE level.** In the last test LTE was about 10 dB weaker than the night before. The phone probably lay in another place, and
  the last change touches no LTE data, but this has not been measured again.
- **Slow call setup.** Three calls in "3G only" mode rang only after about 18 seconds. The next two were normal. The cause is not known.
- **Two older changes to review.** They let the modem go on after a bad settings record. That can hide a real error.
- **No TAS.** HTC's modem can choose the better antenna for 2G transmission. This build cannot. 2G works without it.
- **VoLTE** would be a project of its own: an IMS service for the phone's Android, voice libraries, and a test network.

## What this project covers

| Area | In this project |
|---|---|
| Firmware build | MediaTek's modem build (Perl, Make, GCC 4.6 for ARM) brought to a Linux host; reproducible comparison of builds |
| Reverse engineering | ARM Thumb-2 code, decompiled firmware, tables located in an image without symbols |
| Mobile radio | front-end configuration for LTE, 3G and 2G: MIPI events, switch control lines, band tables, power data |
| Embedded debugging | asserts, exception records, boot capture, buffer and table overflows |
| Telephony | Android radio interface (RIL), AT commands, network registration, circuit-switched fallback |
| Tools | Python and PowerShell, offline simulation, unit tests |

## Credits and legal

- The modem source is MediaTek's. It was published by [gymgit](https://github.com/gymgit/MediaTek-HelioX10-Baseband). This repository
  contains only the changes, not the source.
- The values for the radio tables were read from HTC's stock firmware for this phone.
- MediaTek, Helio, HTC and Android are names of their owners. This project is not connected to them.
- No licence has been chosen for the texts and tools yet. Please ask before you reuse them. See [NOTICE.md](NOTICE.md).
