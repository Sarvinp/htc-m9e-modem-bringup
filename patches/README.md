# The source changes, as patches

Seven patches, 15 files, against MediaTek's modem source as it was published in
[gymgit/MediaTek-HelioX10-Baseband](https://github.com/gymgit/MediaTek-HelioX10-Baseband) (commit `f7ce8d79`; the newest commit `591772a0`
has the same files). Every patch starts with a short explanation.

| Patch | What it does | Files | Lines |
|---|---|---|---|
| [0001](0001-lte-front-end-tables-for-the-htc-board.patch) | LTE: MIPI events, data rows, power sections, size tables and buffers for the eleven bands of the HTC board | 2 | +2440 −949 |
| [0002](0002-3g-front-end-tables-for-the-htc-board.patch) | 3G: the same for the 3G bands, with the antenna switch that the reference board does not have | 1 | +313 −266 |
| [0003](0003-2g-tables-and-power-data-for-the-htc-board.patch) | 2G: switch tables, receiver inputs, control words, timing and power steps, in the default values and in all three sets | 3 | +535 −532 |
| [0004](0004-nvram-record-versions.patch) | NVRAM: the version numbers that decide which record the modem reads | 2 | +50 −50 |
| [0005](0005-build-on-a-linux-host.patch) | Build tools: run on a current Linux host | 5 | +86 −42 |
| [0006](0006-end-the-sim-status-loop.patch) | SIM driver: end a loop that had no limit | 1 | +7 −0 |
| [0007](0007-version-text.patch) | Version text, to see on the phone which modem is running | 1 | +1 −1 |

Most of it is data, not code. If you want to read only one, read [0004](0004-nvram-record-versions.patch): 50 lines, and four of the seven
[causes](../docs/root-causes.md) have a part of their fix there.

## Apply

```sh
git clone https://github.com/Sarvinp/htc-m9e-modem-bringup.git
git clone -c core.autocrlf=false https://github.com/gymgit/MediaTek-HelioX10-Baseband.git
cd MediaTek-HelioX10-Baseband
git checkout f7ce8d79
git apply ../htc-m9e-modem-bringup/patches/*.patch
sha256sum -c ../htc-m9e-modem-bringup/patches/SHA256SUMS
```

- `core.autocrlf=false` keeps the line ends of MediaTek's files. With other line ends the patches do not fit.
- git warns about spaces at line ends. They are in MediaTek's files, too.
- The last command must say `OK` 15 times. Then the 15 files are the same, byte for byte, as those of the build `src2g` that runs on the phone.

## Build

The build ran on Linux with Perl, GNU Make and `gcc-arm-none-eabi` 4.6 (2012q4). In the folder
`(FDD)MT6795.MOLY.LR9.W1423.MD.LWTG.MP.V24`:

1. Make a link `tools/GCC/4.6.2/linux` to the compiler.
2. Make a link `driver/devdrv/cirq` to `./cirq_v2`.
3. Copy `tools/pack_dep_gen.pm` to `tools/tools/`.
4. Build:

```sh
PERL5LIB=.:$PWD/tools/perl perl make.sh "LCSH6795_LWT_L(LWG).mak" new
```

Before you build again after a change in `custom/`, delete the old `libcustom.a` below `build/`. The build does not always notice the change.

> [!WARNING]
> **An image made from these patches alone is not complete and has never been tested.** The files for the protected records of the phone are
> not published, and some libraries of the published source were replaced in our build. Do not flash it.

## About the comments in the patches

- **"stock"** means HTC's own modem firmware; "stock row" is a row of one of its tables.
- **"MTK ref"** is the value of MediaTek's reference board that was there before.
- **`gen_port2.py`, `gen_port3.py`, `check_port.py`, `check_custom.py`, `make_src2g.py`** are the scripts that wrote these tables from HTC's firmware
  or checked them. They are not needed to use the result.
- **"R39", "R50"** and similar are numbers of our work steps.
