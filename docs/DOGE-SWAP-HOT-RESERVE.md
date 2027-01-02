# FF7 hot reserve allocation (experimental, default off)

FF7 Remake #977 (A18 Pro, 2027-01-02): the log names reserve-only guest
allocations `0x7204830000+0xfd0000` (#10, released/parked) and
`0x7205800000+0xfd0000` (#11, next reserve). The latter contains sampled
decommits at `0x72060e0000` and `0x72061b0000`, both recorded as in-place
file holes. Many iOS-xrem samples revisit those ranges. The same file offset
344178688 was punched at lengths 384 and 256 KiB; the 256 KiB call took
2109 ms and a Metal residency commit waited 2093 ms. These measurements
identify the file-reclamation stall, not the specific cause of process exit.
The slow-punch trace records a file offset, not a guest VA; close-in-time
address samples suggest, but do not prove, that every slow call was in #11.

Set `env.MADEIRA_SWAP_HOT_RESV_ANON=1` to experimentally leave up to two
fresh, otherwise eligible, writable reserve-only allocations of exactly
0xfd0000 bytes (15.8125 MiB) anonymous. It is restricted to the game process
and the lower guest band. No fixed address or thread ID is assumed.
Cumulative budget is at most 31.625 MiB (no refill, even on release);
room/pressure admission uses the existing bulk-anonymous guard. The policy
does not migrate live mappings, does not touch file contents, and does not
change existing F_PUNCHHOLE/Metal residency serialization.
Once admitted, an intact selected view stays anonymous through recommits
even under later pressure; the small fixed budget bounds the extra
potential app footprint. Ordinary decommit-as-zero semantics are unchanged.
A changed or deleted view loses its identity. Other allocations retain the
old selection rules. Default/off/invalid switch values retain old behavior.

Host tests compile the actual patched reserve/commit selection and check
no mappings for repeated eligible commits in the two selected reserves,
pressure and room admission, invalid/mismatched requests, pointer/view
lifetime, exact cumulative cap and unchanged default policy. Production
build additionally verifies both policy markers reach the app executable.
Real iOS APFS/Metal behavior and FF7 performance remain device-test results,
not claims from the host tests. Do not disable the wire gate, change the
global swap floor, or re-enable the global churn filter for this experiment.
