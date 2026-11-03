# Owned storage mechanisms

`alphacore.storage` supplies descriptor-based bounded regular-file reads and
atomic finite-JSON writes. Both are independent of application packages and
optional scientific/model dependencies. The implementation uses POSIX directory
descriptors, `O_NOFOLLOW`, atomic replacement and file/directory synchronization;
the declared validation profile is macOS/Linux, not Windows.

Applications select and authorize roots, file names, byte limits, JSON schemas,
record limits, access and retention. Resolve an explicitly authorized root once
before handing it to this mechanism. Later symlink substitutions are refused.
The reader requires an explicit positive byte limit, bounds the actual read even
if a file grows after inspection, and refuses FIFOs and directory/file links.
Core lexical FileSource uses this same reader for its existing per-file ceiling.
Apollo retains its two-MiB evidence ceiling, 128-record limit and JSON error
semantics in its workbench facade.

The previous workbench writer reused `state.tmp` with truncation and followed a
preexisting symlink. A reproduction against Apollo `018b0540` modified a separate
task-owned file through that link. Core fixes this inherited defect using a
unique exclusively-created mode-0600 file inside the opened parent directory.
It writes and syncs before replacing the destination and syncing the directory.
Concurrent writers cannot share the temporary inode. Invalid JSON and failures
before replacement preserve the previous state and clean up only the owned
temporary file. A directory-sync failure after replacement is reported; callers
must inspect/reconcile state because the new complete record is already visible.
Atomic replacement is not an application transaction or compare-and-swap.

Focused tests cover historical symlink exploitation, substitution at open,
oversized/growing files, special files, malformed limits, concurrent writers,
serialization and replacement failures, and visible post-replacement durability
failure. Apollo conversation, permission, recovery and service regressions must
pass before accepting the consumer switch.
