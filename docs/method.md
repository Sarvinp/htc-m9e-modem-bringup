# The method: how a modem without a debugger was repaired in eight flashes

A flash takes time and carries a risk, the modem has no debugger, and an error can look like bad reception. So most of the work was done on
the PC, before and after each flash.

## 1. Keep the checks on

In the phase before, 22 places had been changed so that the modem would not stop. It did not stop there any more; it failed later, in places
where nobody could see why. Each check had reported a real fault.

So the first flash only switched these 22 checks on again. The modem stopped earlier than before, and that was progress: it named the file, the
line and the band.

## 2. Record from the first second, and know what was recorded

[boot-capture.ps1](../tools/capture/boot-capture.ps1) starts to record before Android is up. It writes the hash of the modem image that is really
running into every recording, because without it nobody can say later which image made a log. In the earlier phase evidence was lost because the
recording had started too late.

A modem in a restart loop writes hundreds of errors. [analyze_capture.py](../tools/capture/analyze_capture.py) splits them into the starts of the modem and
prints the first failure of the first start, together with the record that the modem itself writes when it stops.

## 3. Compare with the maker's firmware

HTC's modem works on this phone, so it holds the right values. But its image has no symbols and no names. A byte search does not help either,
because the tables that matter are exactly those with other bytes.

The code around the tables is nearly the same in both images. [anchor_tables.py](../tools/firmware/anchor_tables.py) uses this: it takes a function of our build
that uses a table, replaces all addresses in it by wildcards, and looks for this pattern in HTC's image. Where it is found exactly once, the
address at the same place is the address of HTC's table.

## 4. Prove a cause on the PC first

| Tool | What it does | What it showed |
|---|---|---|
| [replay_lte_boot.py](../tools/firmware/replay_lte_boot.py) | does with the LTE data what the modem does while it starts | the same stop as on the phone; the planned fix would have crashed; the complete one passes |
| [replay_at_table.py](../tools/logs/replay_at_table.py) | keeps the modem's table of ten AT commands on recorded traffic | seven lost answers predicted, the same seven seen |
| [run_at_lookup.py](../tools/firmware/run_at_lookup.py) | runs one function of the image, instruction by instruction | which commands were answered by a placeholder, and that the fix ends this |

A model has to show first that it is right: it must reproduce a failure that was really seen. Only then is it asked about the fix.

## 5. One change per flash

Every flash changed one thing, and the expected result was written down before. When three things change at once, a good result says
little and a bad one nothing.

## 6. Explain every difference before the flash

A change of a few source lines moves everything behind it. Between the builds `rfport3c` and `src3g` 15,993 words of the image differ.
[compare_builds.py](../tools/firmware/compare_builds.py) sorts them with the help of the two linker maps:

| Kind | Words |
|---|---|
| pointers to something that moved | 15,003 |
| calls and jumps to something that moved | 507 |
| pointers to the same text in another place | 460 |
| **left over: the real change** | **23** |

These 23 were looked at one by one. 17 are the change itself: 14 in the table of the AT commands, one record version, and two for the date and
time of the build. The other six are addresses that point just before or behind a moved table, and gaps between two sections.

Checks like these found two faulty builds and two wrong test images before they reached the phone. Both wrong images had the same idea, and it
could not have worked: they repaired a function that was never called, because another table answered first.

## 7. Check the phone after the flash

The hash of the installed file, the number of starts of the modem, commands without an answer, and in the end the stored records. "It works" can
also be luck. [check_2g_records.py](../tools/firmware/check_2g_records.py) shows whether the right values are really on the phone.

## 8. Treat logs as private from the start

A radio log holds the numbers of all calls, the identifiers of the card, and the cells around the phone. The tools print only what a list of
harmless words allows, and [mask.py](../tools/logs/mask.py) covers the rest. The recording in this repository holds times, lengths and request
names, nothing else.

## What went wrong on the way

- A tool that asked for root access too early made Android hang in its boot logo. The modem was fine. Since then no root command is sent before
  Android has finished its boot; the reason is explained in [boot-capture.ps1](../tools/capture/boot-capture.ps1).
- The silent restarts were first read as "the first 21 minutes after a boot are unstable". That was only a symptom.
- 2G was tested late. LTE and 3G worked, and nobody had looked.
