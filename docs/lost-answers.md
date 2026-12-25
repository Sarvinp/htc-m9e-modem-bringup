# Lost answers: a table with ten places

One fault, three problems: incoming calls got stuck, the modem restarted without any error, and there was no mobile data.

## What the phone did

After flash 5 (20 December) two outgoing calls worked. Then somebody called the phone. The times are those of the
[example recording](../tools/logs/example/at-traffic.tsv), in minutes and seconds:

| Time | What the log shows |
|---|---|
| 27:55.858 | A call comes in. Android approves it with the command `AT+EAIC`. The modem takes the approval, **but never sends the answer of this command** |
| from then on | The modem reports "ring" every four seconds. Android wants to ask "which calls are there?", but this question waits behind the command without an answer. So the phone stays dark |
| a minute later | The user tries to dial. The command waits in the same queue |
| 30:46.297 | A change of the network mode gets no answer either |
| 32:55.5 | 300 seconds after the first lost answer Android restarts the modem. Its log says `AT command pending too long,Silent Reset!!!` |

The modem did not crash, and no check failed. From outside it looked like a weak radio or an unstable modem.

## The mechanism

From the code of the modem (decompiled) and the log:

1. Every AT command and every answer passes through one task of the modem. It keeps a table of **ten** transactions.
2. A final answer (`OK`, `ERROR`) frees the entry.
3. A phone maker can add own commands in a *customer table*. The modem looks into this table first, before its own command handlers. The text of
   such a command goes out as "not final". Then **its entry is never freed**, unless the function of the command sends a final answer itself.
4. Months earlier six placeholders had been added to this table: `AT+CGREG`, `AT+CAPL`, `AT+EIMS`, `AT+ERLM`, `AT+HTCSBP` and `AT+HTCTEST`. All of them
   called a test function that prints an empty `OK`.
5. Android sends `AT+CGREG?` at every network change, and `AT+CGREG=1` or `=2` at every screen on or off. Each one leaked one entry.
6. When a new command finds no free entry, the modem clears the whole table. The answers of the commands that are running at that moment are
   thrown away.

So the fault shows only when the table is full **and** a command is running in the same milliseconds. That is why it looked random. In the
picture the table is full five times. Three times nothing was running, and nobody noticed.

![The table during the second start of the modem](../assets/at-table.png)

## The proof, before the fix

An explanation that fits is not yet a proof. So the mechanism became a small program,
[replay_at_table.py](../tools/logs/replay_at_table.py). It takes the recorded traffic, keeps the ten entries as the modem does, and predicts
which commands lose their answer. Then it looks into the log to see which commands really got no answer.

| Recording | Commands | Table full | Predicted | Seen |
|---|---|---|---|---|
| call test after flash 5 (the example file) | 1,790 | 9 times | 6 | the same 6 |
| short test before it | 187 | 1 time | 1 | the same 1 |
| first boot with SIM READY | 168 | never, 9 of 10 used | 0 | 0 |
| ten minutes with airplane mode | 226 | never | 0 | 0 |
| **all** | **2,371** | **10 times** | **7** | **the same 7** |

- The same traffic without the six placeholders: the table is never full.
- It also explains the restarts without any call. Four of the six lost answers in the example belong to commands in the first seconds after a
  start, when Android sends many at once. Nobody notices one missing answer, but 300 seconds later Android restarts the modem, the new
  start loses an answer again, and so on: at the end of the recording a restart every 310 seconds.
- The model also shows its limits: two rare groups of commands could leak as well without changing the result. They do not come from the
  customer table.

A second tool, [run_at_lookup.py](../tools/firmware/run_at_lookup.py), runs the lookup function of the modem on the PC, instruction by
instruction, once with the old image and once with the new one. It showed that `AT+CGREG?` now reaches the real handler, before the phone
was flashed.

## Why there was no mobile data

The empty answer to `AT+CGREG?` has one more effect. Android asks with this command whether the modem is registered for data. It got `OK`, but
never the line with the state, 80 times in this recording. So it believed that the phone was not registered for data, and never opened the
connection.

## The fix, and the result

The six placeholders are gone. The customer table is MediaTek's original again, so there is no patch for it in this repository.

| | Before (flash 5) | After (flash 6) |
|---|---|---|
| Recorded | 44 minutes | 45 minutes |
| Starts of the modem | 5 | 1 |
| Commands without an answer | 6 | 0 of 2,272 |
| Incoming calls | stuck | work |
| Mobile data | none | works |

## What I take from it

- **Restarts at regular intervals are a timer, not a fault of the radio.** The 300 seconds were the best clue in the log.
- **Look for the first failure.** The stuck call was the loudest problem, but the fault was already there 17 seconds after the start.
- **"It answers OK" is not the same as "it works".** The placeholders said `OK` to commands that they did not carry out. That is why
  nobody found them for three months.
- **A model that can be wrong is worth more than an explanation.** One lost answer that did not fit would have been enough to reject it.
