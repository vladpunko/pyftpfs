# Changelog

## [Version: 0.0.0] - 2025-04-12

### Added

- Established the initial implementation.

### Changed

- No changes in this release.

### Fixed

- No bug fixes in this release.

---

## Version 0.1.0 - 2026-12-11

### Added

- Initial asynchronous release of `pyftpfs` package.
- Public package API for filesystem operations.
- Connection pooling with configurable liveness checks and worker limits.
- Direct FTP operations through the FTP pool executor.
- Directory listing and recursive traversal.
- Directory creation, file removal, and recursive tree removal.
- Support for POSIX paths.
- Support for Unix-style listings, hidden entries, and symbolic-link checks.
- Support for path-like filesystem arguments.
- Memory-bounded traversal with temporary-file spillover for large directory trees.
- Bounded traversal queues with backpressure.
- Iterative trie operations for deep directory trees.

### Changed

- Focused the package on remote filesystem operations.
- Optional direct listing without changing the working directory.
- Cached successful `TYPE I` commands to avoid repeated mode changes.
- Tuned FTP sockets for large directory listings.

### Fixed

- Prevented traversal hangs when workers cannot acquire connections.
- Prevented hangs during cancellation, worker failures, or queue shutdown.
- Propagated worker failures during directory traversal.
- Preserved pool slots after failed or cancelled reconnection.
- Reconnected safely after stale FTP sessions.
- Shut down the pool safely during cancellation.
- Closed partial or already-closed FTP sessions safely.
- Kept cancelled commands reserved until worker completion.
- Prevented stack overflow while destroying deep tries.
