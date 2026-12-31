# Guide for coding agents: implementing or auditing AX.25

You have been pointed here because you are writing, reviewing or fixing software that speaks AX.25, probably over KISS. This file tells you which sources to use, in what order to trust them, and where following them literally will give you a bug.

It is mainly about using these repositories to work on **another** project. If you are changing this repository instead, read [README.md](README.md) for how the figures, transcriptions and draft are generated and checked.

> **For humans:** give your agent this prompt.
>
> *Read https://github.com/packethacking/ax25spec/blob/main/AGENTS.md and follow it to audit this project's AX.25 and KISS code. Report what you find, with spec references, before changing anything.*

## Rules

1. **Don't implement AX.25 from memory.** Look up each behaviour here and cite the section, figure or issue you relied on. Much of what is written about AX.25 elsewhere is incomplete or describes one implementation.
2. **Work from the v2.3 draft, not from any release of v2.2.** An active working group maintains it. It is v2.2 plus the errata and the fixes made so far, so it is ahead of every published v2.2 (1998, 2017 and 2025). If the project cites v2.2, or was written from it, check it against the draft.
3. **The remaining defects are known and listed.** The work is not finished: some defects inherited from v2.2 are still in the draft's state machine figures, and the generated state tables reproduce the figures exactly, defects included. They are recorded in the [issue tracker](https://github.com/packethacking/ax25spec/issues). Going back to v2.2 does not avoid them. Read [Known traps](#known-traps) before you implement or compare against them.
4. **When text and figure disagree, don't pick one silently.** Search the issues, follow the reasoning there, and leave a comment in the code naming the issue.
5. **Don't key a transmitter without the operator's agreement.** Test against a simulated link first. Transmitting needs a licensed operator in control.

## Get the sources

Clone the repositories; don't rely on fetching pages. The draft is about 275 KB of Markdown, and web fetch tools tend to truncate or summarise it.

```sh
git clone --depth 1 https://github.com/packethacking/ax25spec   # the specification, about 165 MB
git clone --depth 1 https://github.com/packet-net/ax25sdl       # state tables as code and JSON, test scenarios
```

Don't read the draft end to end. List its headings with `grep -nE '^#{1,6} ' doc/ax.25.2.3-draft.md`, then read the sections you need.

## Where to look

Paths are in this repository unless marked `ax25sdl`.

| You need | Go to |
|---|---|
| The current specification | [doc/ax.25.2.3-draft.md](doc/ax.25.2.3-draft.md). People may prefer the [web version](https://packethacking.github.io/ax25spec/), built from the same file |
| A quick start: worked frames, one connection traced, timers and defaults | The draft, Appendix E.1 |
| Address, control and PID encoding | The draft, §3.12, §4.2, §4.3, §3.4 |
| What to do on event X in state Y | The draft, Appendix E.2 (tables); the figures in Appendix C4 govern |
| Poll/final rules, connecting, data transfer, recovery | The draft, §6.2, §6.3, §6.4 |
| KISS framing and commands | [doc/kiss-tnc-protocol.md](doc/kiss-tnc-protocol.md) |
| ACKMODE, multi-drop, polling and checksum extensions to KISS | [doc/multi-drop-kiss-operation.md](doc/multi-drop-kiss-operation.md) |
| Known defects and open questions | [Issues](https://github.com/packethacking/ax25spec/issues), label `figure-defect` for the figures |
| State tables as data | `ax25sdl`: `spec/json/` (start with `index.json` and `schema.json`) |
| State tables as code | `ax25sdl`: `spec/` has C, C#, Dart, Go, Python, Rust and TypeScript |
| Step-by-step protocol scenarios with expected results | `ax25sdl`: `traces/*.trace.yaml`, format in `docs/golden-traces.md` |
| How to execute the tables where the figures leave gaps | `ax25sdl`: `docs/golden-traces.md` ("Interpretation policies") and `docs/explorer.md` ("Pinned delegated semantics") |
| What the published v2.2 said | [doc/ax.25.2.2.4_Oct_25.md](doc/ax.25.2.2.4_Oct_25.md), for comparison only |

This guide describes the repositories at the end of 2026. Before relying on an issue mentioned below, check whether it is still open:

```sh
gh issue view 181 -R packethacking/ax25spec --comments
gh issue list -R packethacking/ax25spec --state open --label figure-defect --limit 200
```

## Choose an approach

**What a KISS host has to implement.** The TNC handles flags, bit stuffing, the FCS, keying and channel access. The host needs KISS framing, frame encoding and decoding, and, for connected mode, the Data Link machine (Appendix C4). It does not need the Physical (C2a, C2b) machines. It can replace the Link Multiplexer (C3) with a transmit queue. An application that sends and receives only UI frames needs no state machine.

**Start with modulo 8, SABM and REJ.** That is a complete, useful implementation. Treat SABME (modulo 128), SREJ, XID negotiation and segmentation as separate later features, because they have the most open issues. If you add SREJ, keep k below half the modulus ([#13](https://github.com/packethacking/ax25spec/issues/13)).

**For the state machine, pick one:**

- *Use an existing library.* [ax25-ts](https://github.com/packet-net/ax25-ts), [ax25-dart](https://github.com/packet-net/ax25-dart) and [packet.net](https://github.com/packet-net/packet.net) (C#) run on these tables. Check each licence against the project's before linking or copying: some are AGPL.
- *Drive the generated tables.* `ax25sdl` supplies data, not a runtime: you write the code that evaluates guards and performs actions, and you must handle the traps below. Published packages can lag its `main` branch.
- *Write it by hand from E.2.* Reasonable for a small project. Keep the state and event names from the figures so the code can be checked against them.

If a working implementation already exists, audit it and fix what is wrong. Don't replace it with a table-driven one unless asked.

## Known traps

These defects come from the published v2.2 and are not yet fixed in the draft, so code written from v2.2 is exposed to them too. (A few, such as #167, #170, #171 and #178, entered with the 2017 revision and are not in the 1998 one.) In each case the figures, and so the tables and Appendix E.2, say something you should not implement.

Code written from v2.2 can also have defects that the draft has **already** fixed. Check for these as well:

- A duplicate I frame from outside the receive window draws a REJ or SREJ ([#40](https://github.com/packethacking/ax25spec/issues/40)). It should be discarded (§4.4.2).
- An SREJ received in Timer Recovery causes everything after the requested frame to be resent ([#38](https://github.com/packethacking/ax25spec/issues/38)). Only the requested frame should be (§6.4.11).
- Delivering stored frames in Timer Recovery steps V(R) backwards, so data is delivered twice ([#47](https://github.com/packethacking/ax25spec/issues/47)).

### Any connected-mode implementation

| Case | As drawn | Do this | Issue |
|---|---|---|---|
| Retransmitting after REJ, SREJ or a timeout | Old I frames go back on the queue and are sent with **new** N(S) values | Keep a copy of every unacknowledged I frame. Resend it with its **original** N(S), the current V(R) as N(R), and no window check. Don't advance V(S) for it | [#181](https://github.com/packethacking/ax25spec/issues/181) |
| An I frame taken off the queue can't be sent (peer busy or window full) | "Push" it back on a first-in, first-out queue | Return it to the **head**, or don't take it off until it can be sent. Otherwise data is reordered | [#182](https://github.com/packethacking/ax25spec/issues/182) |
| REJ with N(R) = V(S) in Connected | Retransmits a whole modulus of frames | Nothing is outstanding, so retransmit nothing | [#179](https://github.com/packethacking/ax25spec/issues/179) |
| The last acknowledgement arrives on an I frame in Timer Recovery | Stays in Timer Recovery with T1 stopped and no way out | Return to Connected when nothing is outstanding, start T3 and clear RC (a judgement: read the issue) | [#91](https://github.com/packethacking/ax25spec/issues/91) |
| Peer answers polls with RNR while frames are outstanding | Each answered poll still counts as a retry, so a long busy period drops the link | Don't count an answered poll as a failed attempt (§6.4.11) | [#168](https://github.com/packethacking/ax25spec/issues/168) |
| Round trip measurement for T1 | Samples even after a timeout, so T1 grows without limit | Take a sample only when the acknowledged frame was not retransmitted (Karn's algorithm), and cap T1 | [#41](https://github.com/packethacking/ax25spec/issues/41) |
| Receiver becomes busy (DL-FLOW-OFF) | A station that isn't busy ignores the request | Enter the busy condition and send RNR (§6.4.10) | [#43](https://github.com/packethacking/ax25spec/issues/43) |
| Polled while busy | Some cases answer RR | Answer RNR with F = 1 (§6.4.10) | [#171](https://github.com/packethacking/ax25spec/issues/171), [#178](https://github.com/packethacking/ax25spec/issues/178) |
| Reconnect requested in Timer Recovery | Sends SABM or SABME but stays in Timer Recovery | Go to the matching Awaiting Connection state | [#167](https://github.com/packethacking/ax25spec/issues/167) |
| Default window at modulo 8 | k = 8 | k must be 1 to 7. The text gives both 4 and 7 as the default | [#54](https://github.com/packethacking/ax25spec/issues/54) |

### Only with SABME, SREJ or XID

| Case | As drawn | Do this | Issue |
|---|---|---|---|
| Connecting with SABME | Waits in Awaiting Connection, where retries send SABM | Wait in Awaiting V2.2 Connection | [#44](https://github.com/packethacking/ax25spec/issues/44) |
| SABME answered with FRMR | Sends another SABME, then switches to version 2.0 | Switch to version 2.0 first, then send SABM | [#45](https://github.com/packethacking/ax25spec/issues/45) |
| SABME answered with DM | Gives up, or waits having sent nothing | Fall back to version 2.0 and SABM, as for FRMR | [#48](https://github.com/packethacking/ax25spec/issues/48) |
| UI received while awaiting a version 2.2 connection | Answers ordinary UI with DM, ignores polled UI | The reverse: DM with F = 1 only if P = 1 | [#170](https://github.com/packethacking/ax25spec/issues/170) |
| Another out-of-sequence I frame while an SREJ is pending | Requests the frame that just arrived | Request the missing frames | [#42](https://github.com/packethacking/ax25spec/issues/42) |
| XID negotiation (Appendix C5 figures) | Several defects in retries, replies and parameter handling | Don't transcribe the C5 figures. The octet order of XID bit fields is also undecided, and implementations differ | [#126](https://github.com/packethacking/ax25spec/issues/126) to [#132](https://github.com/packethacking/ax25spec/issues/132), [#213](https://github.com/packethacking/ax25spec/issues/213) |
| Segmentation (Appendix C6 figures) | The reassembler discards every message of two or more segments | Read the issues before implementing | [#136](https://github.com/packethacking/ax25spec/issues/136) to [#138](https://github.com/packethacking/ax25spec/issues/138) |

These are the ones most likely to matter, not all of them. Search the tracker for each figure you use.

## Audit checklist

Check these in order. Each one affects everything after it.

### KISS

- [ ] The receiver is a byte-at-a-time state machine. A serial or TCP read may hold part of a frame, or several.
- [ ] Escaping works in both directions: `C0` ↔ `DB DC`, `DB` ↔ `DB DD`. Escape in one pass, or do `DB` first.
- [ ] Repeated `C0` bytes don't produce empty frames, and one `C0` may both end a frame and start the next.
- [ ] The first byte is split into port (high nibble) and command (low nibble). It is not compared with `00` as a whole, except where only port 0 is supported by design. It is escaped like any other byte: a data frame for port 12 starts `C0 DB DC`.
- [ ] Received frames with an unknown command are ignored, not parsed as AX.25.
- [ ] No flags or FCS are sent to the TNC, and none are expected from it.
- [ ] TXDELAY and SlotTime are sent in units of 10 ms.

### Frames

- [ ] Call sign characters are upper case, padded with spaces to six, and shifted left one bit. The extension bit is set only on the last address octet.
- [ ] The SSID is `(octet >> 1) & 0x0F`. Reserved bits (`0x60`) are sent as 1 and ignored on receipt.
- [ ] C bits are set on **every** frame. Command: destination 1, source 0. Response: destination 0, source 1. Both equal means a pre-2.0 peer (§6.1.2).
- [ ] Command or response is decoded from the C bits, not guessed from the frame type. RR, RNR and REJ can be either, and that decides whether bit 4 is P or F.
- [ ] Frame types are matched with the P/F bit (`0x10`) masked off.
- [ ] A PID is present only in I and UI frames.
- [ ] Up to eight repeater addresses are parsed. A frame is acted on only when every repeater's H bit is set. Replies use the reversed path with the H bits cleared.
- [ ] At modulo 128, I and S frames have two control octets and U frames still have one. The width depends on the connection, so a monitor can't work it out from one frame.
- [ ] Short or malformed frames are discarded without a crash.

| Frame | P/F = 0 | P/F = 1 | | Frame | Control octet, modulo 8 |
|---|---|---|---|---|---|
| SABM | `2F` | `3F` | | I | `N(R)<<5 \| P<<4 \| N(S)<<1` |
| SABME | `6F` | `7F` | | RR | `N(R)<<5 \| PF<<4 \| 01` |
| DISC | `43` | `53` | | RNR | `N(R)<<5 \| PF<<4 \| 05` |
| UA | `63` | `73` | | REJ | `N(R)<<5 \| PF<<4 \| 09` |
| DM | `0F` | `1F` | | SREJ | `N(R)<<5 \| PF<<4 \| 0D` |
| FRMR | `87` | `97` | | | |
| UI | `03` | `13` | | | |
| XID | `AF` | `BF` | | | |
| TEST | `E3` | `F3` | | | |

### Connections

- [ ] State is kept per link: local address, remote address and port. Frames for other stations are shown in a monitor at most, never answered.
- [ ] SABM and DISC are sent with P = 1, and a UA or DM sent in reply copies its F bit from P.
- [ ] V(S), V(R) and V(A) are zeroed when the link comes up **and** when it is reset by a SABM received while connected.
- [ ] All sequence arithmetic is modular, including the check V(A) ≤ N(R) ≤ V(S).
- [ ] The number of unacknowledged I frames never exceeds k. Data waiting to be sent is queued, not dropped.
- [ ] N(R) is processed on every I, RR, RNR and REJ frame, including I frames whose data is discarded.
- [ ] An out-of-sequence I frame draws one REJ, not one per frame. A duplicate outside the receive window draws no REJ (§4.4.2).
- [ ] Every command with P = 1 gets a response with F = 1.
- [ ] When T1 expires with I frames outstanding, the station polls (RR or RNR command, P = 1) and retransmits according to the answer (§6.4.11).
- [ ] Retries stop after N2. The user is told that the link failed.
- [ ] T3 polls an idle link, so a peer that has vanished is noticed.
- [ ] A command other than SABM, SABME or UI, received with P = 1 while disconnected, draws DM with F = 1 (§6.3.5).

### Timing over KISS

KISS doesn't tell the host when a frame has actually been transmitted. This is a common cause of needless retries.

- [ ] T1 allows for airtime. A 256-octet I frame takes about 1.8 seconds at 1200 bit/s, so four take over 7 seconds, before key-up delay, a busy channel, the reply and any repeaters. A fixed 3 second T1 will expire while the frames are still in the TNC.
- [ ] If the TNC supports ACKMODE, T1 can start when the TNC reports the frame sent. Not every TNC does, so make it optional.
- [ ] Acknowledgements wait briefly so that one RR covers several I frames. The figures do this by waiting for the channel (LM-SEIZE), which has no KISS equivalent, so a short delay stands in for it.

### Terminal behaviour

These are packet radio conventions, not part of AX.25.

- [ ] Lines end with CR (`0D`), not LF or CR LF. Accept any of them on receipt.
- [ ] PID is `F0` for plain text.
- [ ] An I frame is not a line. Received data is treated as a byte stream, and long input is split at N1 octets.
- [ ] Bytes that are not valid UTF-8 don't cause an error, and control sequences from the remote station can't take over the user's terminal.

## Test vectors

Complete KISS frames on port 0, in hexadecimal. The first and fourth are the worked examples of the draft's Appendix E.1.1, without flags and FCS.

| Frame | Bytes |
|---|---|
| UI command, M0LTE to M0PYL via GB7RDG-1, "Hello" | `C0 00 9A 60 A0 B2 98 40 E0 9A 60 98 A8 8A 40 60 8E 84 6E A4 88 8E 63 03 F0 48 65 6C 6C 6F C0` |
| SABM, P = 1, M0LTE to M0PYL | `C0 00 9A 60 A0 B2 98 40 E0 9A 60 98 A8 8A 40 61 3F C0` |
| UA, F = 1, M0PYL to M0LTE | `C0 00 9A 60 98 A8 8A 40 60 9A 60 A0 B2 98 40 E1 73 C0` |
| I, N(S) = 0, N(R) = 0, P = 0, M0LTE to M0PYL, "Hi" | `C0 00 9A 60 A0 B2 98 40 E0 9A 60 98 A8 8A 40 61 00 F0 48 69 C0` |
| RR response, N(R) = 2, F = 1, M0PYL to M0LTE | `C0 00 9A 60 98 A8 8A 40 60 9A 60 A0 B2 98 40 E1 51 C0` |
| I, as above, with data `C0 DB DC` (tests escaping) | `C0 00 9A 60 A0 B2 98 40 E0 9A 60 98 A8 8A 40 61 00 F0 DB DC DB DD DC C0` |

At modulo 128, an I frame with N(S) = 5, N(R) = 9, P = 0 has control octets `0A 12`. An RR with N(R) = 9 and P/F = 1 has `01 13`.

If your code computes the FCS, the I frame's is `2E 65` in transmission order. Only software modems and HDLC drivers need it.

## Test the protocol

1. Test the codecs with the vectors above, then with random input: decoding must never crash, and decoding an encoded frame must return the original.
2. Connect two instances through an in-memory link with a fake clock. Connect, send in both directions, disconnect.
3. Make the link drop, duplicate and delay frames, using a fixed random seed. Every octet must arrive once and in order, or the link must report failure. Drop each frame of a short session in turn, including UA and the last acknowledgement.
4. Replay the scenarios in `ax25sdl/traces/`. Those marked `expected_failure` state the **correct** behaviour that the tables currently fail, so your code should pass them. The exception is `seeded-replay-undeclared`, which tests the test runner.
5. Test against an independent implementation, such as Dire Wolf or LinBPQ, before going on air. Two copies of the same code will agree on the same mistake.

## Report

For each finding give the file and line, what happens on air or to the user, the section or issue that says otherwise, and a test that shows it. Separate three kinds:

- **Bugs**: the code contradicts the specification.
- **Choices**: the specification is silent, contradictory or has an open issue. Say which reading the code takes.
- **Not implemented**: optional features, such as SREJ. These are not bugs.

If you find a problem in the specification that isn't in the tracker, tell the person you are working for. Don't open an issue or pull request here unless they ask you to.
