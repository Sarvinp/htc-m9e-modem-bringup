# The tools

Small programs, each for one question. Python 3 with the standard library only; `run_at_lookup.py` also needs `capstone`. Each one prints its
help when it is started without arguments or names it at the top of the file.

No firmware image is included, so most of the tools in `firmware/` need your own files. **To try something at once:**

```sh
python tools/logs/replay_at_table.py tools/logs/example/at-traffic.tsv
python tools/logs/replay_at_table.py tools/logs/example/at-traffic.tsv --no-leak
python -m unittest discover tests
```

## firmware/ : questions to an image

| Tool | Question | Input |
|---|---|---|
| [anchor_tables.py](firmware/anchor_tables.py) | Where are the maker's tables in an image without symbols? | our ELF, the maker's image |
| [replay_lte_boot.py](firmware/replay_lte_boot.py) | Will the modem accept its LTE data at the next start? Where does it stop? | our ELF, the maker's image, settings files of the phone |
| [run_at_lookup.py](firmware/run_at_lookup.py) | Which AT commands does this image answer itself? Runs one function of the firmware on the PC | one or more images |
| [compare_builds.py](firmware/compare_builds.py) | What really changed between two builds? | two ELF files, two map files |
| [compare_maps.py](firmware/compare_maps.py) | Did a change move anything? | two map files |
| [check_2g_records.py](firmware/check_2g_records.py) | Are the right 2G values really stored on the phone? | copies of six records, the maker's image, our old ELF |

Shared code: [elf32.py](firmware/elf32.py) reads ELF files, [linkmap.py](firmware/linkmap.py) reads linker maps, [thumb.py](firmware/thumb.py) knows branches
and literals of ARM Thumb code, [cstruct.py](firmware/cstruct.py) computes the offsets in a C struct.

Some addresses in these tools belong to this firmware. They are named at the top of each file.

## logs/ : questions to a recording

| Tool | Question | Input |
|---|---|---|
| [replay_at_table.py](logs/replay_at_table.py) | Which AT commands lost their answer, and why? | a recording, or the example file |
| [call_timeline.py](logs/call_timeline.py) | Which calls were made, and on which network? | a recording |
| [mask.py](logs/mask.py) | Hides numbers, identifiers, addresses and cells before a line is shown | any text |

**The example file** [at-traffic.tsv](logs/example/at-traffic.tsv) is the traffic between Android and the modem in the call test after flash 5: 1,790 commands
in 44 minutes. It holds only the time from the start, the channel, the length and the name of the request. The original log stays private.

## capture/ : making a recording

| Tool | What it does |
|---|---|
| [boot-capture.ps1](capture/boot-capture.ps1) | Runs on the PC (PowerShell). Restarts the phone if asked, records Android's log from the first second, collects the kernel log, and writes down the hash of the running modem image |
| [dev-capture.sh](capture/dev-capture.sh) | Runs on the phone as root, started by the script above |
| [analyze_capture.py](capture/analyze_capture.py) | Splits the recording into the starts of the modem and names the first failure |

They were written for an HTC One M9e with root. A recording holds personal data. Do not publish it.

## How they were tested

- **On real data.** Each tool was compared with the version that was used in the project, on the same images and recordings. The results are the same: 122
  tables, 75 rows of the boot replay, four recordings with 1 to 191 starts of the modem, and all numbers of the build comparison.
- **With unit tests** ([tests/test_tools.py](../tests/test_tools.py)): 13 tests with small artificial files and with the example recording.
- **The capture script** was run completely against a simulated phone, with a cable drop in the middle. This tidied version has not been used on the real phone
  yet; the version before it recorded the tests that are described here.
