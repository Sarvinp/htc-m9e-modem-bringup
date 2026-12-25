# The seven causes, and how each one was found

The numbers are those of the table in the [README](../README.md#what-was-wrong).

## Some background

**Front end.** Between the antenna and the radio chip of a phone sit switches, filters and power amplifiers. Every phone maker chooses
other parts. The modem controls them with short commands over a bus called MIPI, a few microseconds before and after it
receives or sends. Tables in the firmware say which command goes to which part, when, and for which band.

**NVRAM records.** Many of these tables are also stored in the memory of the phone, one file per record. The file name has a version
number, for example `MT2S_003`. When the firmware asks for a version that does not exist yet, the modem writes a new file with the
values that are compiled into it. When the file exists, the modem uses the file. So a build can hold the right values and still
use wrong ones.

**Checks.** The modem checks its data while it starts. When something is wrong it stops on purpose (an *assert*) and names a source
file, a line and up to three values. Android then starts it again.

---

## 1. LTE: tables for another board, in another band order

**Symptom.** The modem stopped 1.1 s after its start, at `ephy_rf_error_check.c`, line 171, with the values (1, 5, 0). Android started
it again, 191 times in 30 minutes.

**What the values say.** Mode 1 = transmit, band 5, row 0: the first row of the table for band 5 does not hold the frequencies of band 5.

**Cause.** The tables have 14 slots, one per band. The band list of the phone is 1, 3, 5, 7, 8, 20, 28, 38, 39, 40, 41. The tables in
MediaTek's source follow the reference board: 1, 3, 7, 17, 38, 39, 40, 41, 8, 5. So slot 3, which the phone uses for band 5, held band 7.
From there on every slot was wrong or empty.

**Proof before the flash.** [replay_lte_boot.py](../tools/firmware/replay_lte_boot.py) does on the PC what the modem does with this data,
with the settings files of the real phone:

| Question | Result of the replay |
|---|---|
| A: the build as it was | stops with (1, 5, 0), exactly like the phone. So the model is right |
| B: only the version numbers of HTC's records | passes line 171, but stops soon after in line 85, because the buffers and size tables of the source are too small for HTC's records |
| C: HTC's versions, size tables and buffers | passes everything |

B was the fix that had been proposed at that time. The replay saved one flash and a wrong conclusion.

**Fix.** Patch [0001](../patches/0001-lte-front-end-tables-for-the-htc-board.patch) and the 36 LTE versions in
[0004](../patches/0004-nvram-record-versions.patch). On the phone the check passed at the next flash.

## 2. 3G: eight old records

**Symptom.** With LTE repaired, the modem stopped at `wrevent_mipi.c`, line 529: the 3G transmitter had events without valid data.

**Cause.** The 3G tables in the source were already those of HTC's board (patch
[0002](../patches/0002-3g-front-end-tables-for-the-htc-board.patch), from the earlier phase). But the phone still had files with version
000 that an older build had written, and the source still asked for version 000.

**Fix.** Version 001 for these eight records ([0004](../patches/0004-nvram-record-versions.patch)).

## 3. The protected records

**Symptom.** The modem stopped in its SIM security check.

**Cause.** The modem stores some records encrypted. The settings of the reference board cannot read the records of this phone, and one
record was damaged: an earlier build had written it with wrong settings.

**Fix.** The settings of HTC's modem. The damaged record came back from the phone's own backup. The check itself stayed on, before and
after. With this the card was ready for the first time, on 19 December at 04:02, 31.2 s after the start of the phone.

The files for this part are not published. They concern the security of the phone.

## 4. Calls: one digit

**Symptom.** The card was ready and LTE worked, but no call was possible. This phone has no VoLTE, so for a call the modem has to leave LTE
and find a 3G cell. It found none.

**Cause.** The record `MT2S` holds the control words for the 3G antenna switches. The phone has two files: `MT2S_001` with the values of the
reference board and `MT2S_003` from HTC's modem. The source asked for 001.

**Fix.** `"001"` became `"003"` ([0004](../patches/0004-nvram-record-versions.patch)). In the image this is one byte. At the next flash the
first outgoing calls connected over 3G.

## 5. Incoming calls, silent restarts, no mobile data: a table with ten places

Three problems with one cause, and the only one that was a fault of this project itself. It has its own page:
[lost-answers.md](lost-answers.md).

## 6. Web pages did not open: not the modem

**Symptom.** The data link was up, the phone had an address, small tests worked, but web pages did not open.

**Cause.** The access point settings of the phone still had an old HTTP proxy. It was deleted, and pages opened. No change in the modem was
needed: older recordings with HTC's own modem show the same failed connections. It is in this list because it would have been easy to look
for it in the wrong place.

## 7. No 2G: wrong values in two places

**Symptom.** In "2G only" mode the phone found no network. No check failed and no error was logged. A second phone with a card of the same
operator had 2G at the same place.

**Cause.** The 2G data were still those of the reference board. And the modem had already copied a part of them into the memory of the phone,
so a repair in the source alone would have changed nothing. It has its own page: [2g.md](2g.md).

---

## What the causes have in common

1. **The source is right, for another device.** Six of the seven problems were not faults in the code. They were data.
2. **There are two copies of the truth:** the build and the memory of the phone. Always ask which one the modem reads.
3. **The checks were right every time.** Each stop named the next real problem.
