# Test results

## The last three builds

| | `rfport3g`, 20 Dec | `src3g`, 23 Dec, 01:28 | **`src2g`, 23 Dec, 14:18** |
|---|---|---|---|
| Made | build plus 4 changed bytes | from source only | **from source only** |
| SIM ready after | 32.5 s | 27.6 s | **30.5 s** |
| Recorded | 45 min | 57 min | **35 min** |
| Starts of the modem (1 = no restart) | 1 | 1 | **1** |
| Crashes of the modem | 0 | 0 | **0** |
| AT commands without an answer | 0 | 0 | **0** |
| Calls connected | 6 | 3 | **10**, three of them on 2G |
| Mobile data | works | works | **works, also on 2G** |
| 2G | no network | not tested | **works** |

54 minutes after the last boot, after the recording had ended, the card was still ready, the crash counter was zero and the data link was up.

## Calls with the final build

| Network mode | Outgoing | Incoming | Result |
|---|---|---|---|
| automatic | 1 | 2 | all connected |
| automatic, mobile data on | 1 | 1 | all connected |
| 3G only | 4 | 1 | the incoming call and the last outgoing call connected; the first three outgoing calls: see below |
| 2G only | 1 | 1 | all connected (13 and 30 seconds of talk) |
| 2G only, mobile data on | 1 | – | connected (13 seconds of talk) |

- I heard sound in both directions and a normal waiting tone in all modes.
- **Three outgoing calls in "3G only" mode did not connect.** The other phone rang late, after about 18 seconds, and I hung up before
  somebody answered. The next two calls in the same mode were normal. The log does not show the cause of the delay.
- In automatic mode calls leave LTE for 3G and return to LTE afterwards. That is normal for a phone without VoLTE and the same with HTC's own modem.

## Radio

| | |
|---|---|
| 2G | EDGE 5.7 s after "2G only" was chosen, −87 to −75 dBm |
| Data on 2G | three of three test packets came back, after 289 to 887 ms |
| LTE | works. About 10 dB weaker than in the test of the night before, probably because the phone lay in another place; not measured again |

## How it was measured

- [boot-capture.ps1](../tools/capture/boot-capture.ps1) recorded the boot and the test. The hash of the running modem image is part of the recording.
- [analyze_capture.py](../tools/capture/analyze_capture.py) counted starts and crashes, [call_timeline.py](../tools/logs/call_timeline.py) listed the calls,
  [replay_at_table.py](../tools/logs/replay_at_table.py) looked for commands without an answer.
- The calls were made by hand, with a second phone.
- One phone, one operator, one place. This is not a certification test.
