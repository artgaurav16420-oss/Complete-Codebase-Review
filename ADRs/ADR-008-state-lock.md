# ADR-008: One OS Lock Around `ccr-state.json`

## Status

Accepted (unreleased; current release is v2.4.0)

## Context

`ccr-state.json` is the run's ground truth: the planned roster, the completed
agents, the phase gates and the re-review counter. Several commands update it,
and a host that runs `record` and `synthesize` from two shells can have both
reading one value and each writing its own increment, so one update is lost.

The obvious guard is a lock file that is created on entry and deleted on exit.
It does not work: a process that dies between the two steps leaves the file
behind, so every later run needs a staleness rule, and that rule races with
itself. Two contenders judge the same file stale, the first replaces it, the
second then removes the replacement, and both enter the protected section.

## Decision

`ccr.state.StateLock` takes an **exclusive OS file lock** on
`<state>.lock`: `fcntl.flock(LOCK_EX | LOCK_NB)` on POSIX and
`msvcrt.locking(LK_NBLCK)` on Windows. The lock belongs to the open handle, so
the kernel releases it when the process ends. A crashed holder therefore needs
no staleness rule, and the lock file is **never deleted** by the lock holder:
removing a locked file is exactly what splits one lock into two.

The wait is bounded (`LOCK_WAIT_SEC`), and the result is reported as one of
three states, because the caller's next move differs:

| State | Meaning | Reader | Writer |
|---|---|---|---|
| `held` | the section is protected | proceed | proceed |
| `unavailable` | this build has no locking primitive, so no run can hold a lock | proceed | refuse: it cannot protect what it writes |
| neither | another run holds the lock, or the lock file cannot be opened | refuse | refuse: another run may be changing what the section reads |

A single "not held" flag would force the caller to guess between the last two,
and guessing "proceed" reads a cache another run is changing underneath it.

The lock covers the whole **read-modify-write**, not just `save`: the state
file is loaded inside the lock, so the roster a report uses is the one the lock
protects. `State.save` still writes atomically (temp file plus `os.replace`),
because the lock protects against other `ccr` runs, not against a crash.

Windows needs one extra step: `msvcrt.locking` locks a byte range, so the file
must carry at least one byte and the file pointer must sit at its start.

## Consequences

- `record` and `synthesize` take the same lock, so neither can move a result
  between the other's scan and load.
- A build without `fcntl` or `msvcrt` keeps working for readers and refuses
  writers with exit code 2, instead of running unguarded.
- Lock files accumulate one per cache and are inert; they are part of the
  cache directory, not a per-run artifact.
- The lock is advisory and per-path: two caches have two locks, which is
  correct because they protect different state.
