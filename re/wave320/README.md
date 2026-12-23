# Playing a 320 MS/s file [measured 2026-12-23]

    export W1700K_COMPUTE=user@host        # where to encode, in Docker; leave it out to encode here
    RELOAD=1 re/wave320/tx320.sh FILE.cs16 60

plays FILE (complex int16, 320 MS/s, up to 0.59 s) round and round for 60 s on 5760 MHz, chain 0. **Into a dummy load, or as your licence allows:** it fills
306 MHz. RELOAD=1 is needed once after the unit starts. The encoding is kept in `~/.cache/w1700k-wave320`, so the next run of the same file starts at once.

It is not raw I/Q. The file travels inside EHT-320 frames, and the frame leaves its marks:

| | |
|---|---|
| own signal | ~93 % of the time: 4.4 ms on, then ~0.27 ms of pause and ~0.06 ms of preamble. The pause stretches the file, no sample is lost |
| cyclic prefix | the first 0.4 us of every 13.2 us repeat the end of it (it is in the figures below) |
| holes in the spectrum | the pilots' 64 tones are empty, and so are the gaps between the four 80 MHz blocks |
| error over the own signal | -11.2 dB for 300 MHz noise, -14.2 dB for a 305 MHz sweep every 12.8 us (`--scale 0.75`: at full level the transmitter compresses it); seen by the unit's own band 1 receiver, its coupling fitted |

What suits it best repeats every 12.8 us (codes, fast sweeps). A carrier or anything narrow suits it badly.

- `encode.py`, `encode.sh`, `frame2.py`, `gf2.c`: the samples into the bytes of two streams' A-MPDUs, LDPC parity and FCS included. About 30 s of one CPU and
  1.5 GB a transmission of 4.4 ms: 0.58 s took 4.5 minutes on 14 CPUs. The upload is 2 MB a transmission.
- `play.py`: the unit's side: quotas, beamforming profile, prefix, the WM's feeder (`firmware/stream/txa.h`). `--captures F.npz N` keeps what the receiver saw.
- `check.py`: those captures against the file (encode with `--check`). `order.py`: the order of the transmissions, from captures at 40 MS/s.

**A start with nothing on air.** Now and then the PHY takes the channel for busy without end (the MIB's primary CCA counter 0x830eda70 runs all the time), and the MAC waits.
It happens with older firmware too. PHY reset 0x83280014 bit 7, pulsed with the transmitter closed, frees it (2 of 2);
`play.py` does that by itself, and reloads the unit when it does not help.

Longest file played: 0.58 s, 132 transmissions, for 60 s: 12 695 sent, no MAC or PHY error, 96 changes from one to the next seen, none out of order. 26 starts of 26 went out.

How it was found: `re/hunt/README.md`. Needed on the unit: this tree's firmware and driver (`TX_MEM` of 64 chunks of 4 MiB).
