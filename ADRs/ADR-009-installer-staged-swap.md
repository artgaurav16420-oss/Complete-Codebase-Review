# ADR-009: Staged Install Swap and Leftover Sweep

## Status

Accepted (unreleased; current release is v2.4.0)

## Context

`install.py` replaces a directory inside a config dir the user owns
(`~/.claude/skills/complete-codebase-review`, or the equivalent for other
tools). Two failures matter:

1. **A failed install must not destroy the working one.** Deleting the live
   tree before copying means an error mid-copy leaves the user with no skill.
   A copy straight into the live tree leaves a half-old, half-new mixture.
2. **Two installs at once must not delete each other's work.** Each run needs
   scratch space beside the destination, and a crashed run's scratch space
   must be cleaned up eventually. Age is the only liveness signal a later run
   can read without probing a pid (on Windows, `os.kill` would terminate the
   process, not inspect it).

## Decision

Every run builds its tree in a staging directory beside the destination and
swaps it in with two renames:

1. **Stage.** `copytree` into `<dest>/.complete-codebase-review.staging-<token>`,
   refreshing the staging tree's mtime before every file, between copy chunks
   and on every directory the filter visits. The name is
   `<pid>-<random hex>`, not the pid alone: after a crash the OS can reuse a
   pid, and clearing a name this run would reuse could delete a dead run's
   only backup.
2. **Park.** Move the existing install to
   `<dest>/.complete-codebase-review.old-<token>` with `os.replace`, after
   stamping the entry's mtime and before the swap. A link is parked as the
   entry itself (`follow_symlinks=False`), so the link's target is never
   touched and a failed swap can put the link back.
3. **Swap.** `os.replace(staging, skill_dest)`.
4. **Restore or discard.** The `finally` block restores the parked tree
   **only when this run's own swap did not land**. A missing live install is
   not evidence of failure: a concurrent run may have parked the tree this
   run installed, and restoring this run's older backup over that gap would
   put the stale version back. Otherwise the backup is redundant and removed.

A run holds an OS lock file, `<dest>/.complete-codebase-review.run-<token>.lock`,
for as long as it works. The kernel drops it when the process dies, so:

- a run that is still working keeps its staging tree and parked backup
  whatever their age, and an explicit uninstall leaves them alone;
- a crashed run's trees are removable, because no lock guards them.

The sweep that clears leftovers is therefore **lock first, age second**:
anything whose token has no live lock and is older than `LEFTOVER_MAX_AGE_SEC`
is stale; an explicit uninstall (`max_age=0`) clears every unlocked leftover.
A link-like leftover is never removed by the age sweep, because a link's own
timestamp cannot be refreshed on every platform and the entry may be the
user's configured link.

Containment: a link-like destination is refused before anything is resolved
or written, the check is repeated immediately before the final rename, a
destination inside the source tree is excluded from its own copy, and
installing into the source directory itself is refused.

## Consequences

- Every failure path leaves either the previous install or the new one in
  place. The exception is a double rename failure: if the swap and the
  restore both fail, the previous tree stays parked under `.old-*` and
  nothing is installed at the destination. The backup is not deleted, so
  it can be moved back by hand, and a later run's sweep removes it once it
  has been unlocked past the age limit. The code logs no warning for this
  path, so the parked name is the only record.
- Scratch trees can outlive a crash by up to an hour; the next run removes
  them.
- Refreshing the mtime is not free, but it is one `utime` per file and per
  chunk, far below the cost of the copy.
- A run paused for longer than the sweep age (a hibernated machine) can have
  its staging tree swept. The copy then fails with the sweep's error and the
  install is retried; the previous install is untouched.
