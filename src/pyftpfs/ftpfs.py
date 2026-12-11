# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2025-10-05

import asyncio
import collections
import collections.abc
import contextlib
import dataclasses
import enum
import ftplib
import functools
import logging
import os
import pickle
import posixpath
import re
import sys
import tempfile
import typing
from concurrent.futures import ThreadPoolExecutor

from pyftpfs._ftp import FTP
from pyftpfs._pathtrie import PathTrie
from pyftpfs._pool import FTPPoolExecutor
from pyftpfs.connection_parameters import ConnectionParameters
from pyftpfs.exceptions import (
    FTPError,
    FTPPathError,
    FTPPathNotAbsoluteError,
)

__all__ = ["FTPEntryType", "FTPPath", "FTPFileSystem"]

logger = logging.getLogger("pyftpfs")


def _has_prohibited_segments(path: str) -> bool:
    """Validates whether the path contains prohibited traversal segments.

    These segments enable directory traversal and can be used to escape
    a constrained root directory when paths are joined or resolved.
    """
    prohibited = {posixpath.curdir, posixpath.pardir}
    return any(
        segment in prohibited for segment in path.split(posixpath.sep) if segment
    )


@dataclasses.dataclass(init=False, slots=True)
class _OutstandingDirectoryTracker:
    """Tracks directories discovered but not yet fully processed."""

    _count: int

    def __init__(self, initial: int = 0) -> None:
        if initial < 0:
            raise ValueError("Initial must be non-negative.")

        self._count = initial

    @property
    def complete(self) -> bool:
        """Whether all outstanding directories have been processed."""
        return self._count == 0

    def increment(self) -> None:
        """Registers a newly discovered directory."""
        self._count += 1

    def decrement(self) -> None:
        """Marks a directory as fully processed."""
        if self._count == 0:
            raise RuntimeError("Outstanding directory counter underflow.")

        self._count -= 1


class _PendingDirectories:
    """Keeps discovered paths in order until the scheduler can process them.

    Paths spill to a temporary file when the memory limit is reached. Later
    paths also go to that file so the oldest paths are always read first.
    """

    _MEMORY_LIMIT_BYTES: typing.Final[int] = 100 * 1024 * 1024  # 100 MiB

    def __init__(self) -> None:
        self._paths: collections.deque[str] = collections.deque()

        # Track the size of buffered paths to enforce the memory limit.
        self._in_memory_bytes = 0

        # Hold a temporary file when pending paths exceed the memory limit.
        self._spill: typing.IO[bytes] | None = None

        # Byte offsets delimit the unread paths in the spill file.
        self._read_offset = 0
        self._write_offset = 0

    def __del__(self) -> None:
        if hasattr(self, "_spill"):
            self.close()

    def __bool__(self) -> bool:
        return bool(self._paths) or self._read_offset < self._write_offset

    def add(self, path: str) -> None:
        """Stores a path for later scheduling in arrival order.

        Parameters
        ----------
        path : str
            Path of the discovered directory on the FTP server.
        """
        path_size = sys.getsizeof(path)

        # Once spilling starts, keep writing to disk to preserve arrival order.
        if self._spill is None and (
            self._in_memory_bytes + path_size <= self._MEMORY_LIMIT_BYTES
        ):
            self._paths.append(path)
            self._in_memory_bytes += path_size

            return None

        # Create the temporary file only when a path would exceed the memory limit.
        if self._spill is None:
            self._spill = tempfile.TemporaryFile(mode="w+b")
            logger.info("Pending directory paths are spilling to disk.")

        # Reading moves the cursor, so resume writing at the end of stored paths.
        self._spill.seek(self._write_offset)
        pickle.dump(path, self._spill, protocol=pickle.HIGHEST_PROTOCOL)
        self._write_offset = self._spill.tell()

    def popleft(self) -> str:
        """Removes and returns the oldest pending directory path.

        Returns
        -------
        str
            Next remote directory path to schedule.

        Raises
        ------
        IndexError
            If no pending directory remains.
        """
        # Paths in memory were discovered before any paths written to the file.
        if self._paths:
            path = self._paths.popleft()
            self._in_memory_bytes -= sys.getsizeof(path)  # exclude the consumed path

            return path

        if self._spill is None or self._read_offset == self._write_offset:
            raise IndexError("No pending directories remain.")

        # Writing moves the cursor, so resume reading at the next unread path.
        self._spill.seek(self._read_offset)
        path = pickle.load(self._spill)
        self._read_offset = self._spill.tell()

        return path

    def close(self) -> None:
        """Closes the temporary file if directory paths were spilled to disk."""
        if self._spill is not None:
            self._spill.close()


# Preserves the return type of FTP commands executed in the thread pool.
_FTPResponseT = typing.TypeVar("_FTPResponseT")


class FTPEntryType(int, enum.Enum):
    DIRECTORY = 0
    FILE = 1
    SYMLINK = 2


@dataclasses.dataclass(frozen=True, slots=True)
class FTPPath(os.PathLike[str]):
    """Represents a single entry returned from an FTP `LIST` operation."""

    entry_path: str
    entry_type: FTPEntryType
    size_bytes: int = 0

    def __fspath__(self) -> str:
        return self.entry_path

    def __str__(self) -> str:
        return self.entry_path

    def __repr__(self) -> str:
        """Returns string representation of an instance for debugging."""

        return (
            "{0!s}(entry_path={1!r}, entry_type={2!s}.{3!s}, size_bytes={4!s})"
        ).format(
            self.__class__.__name__,
            self.entry_path,
            self.entry_type.__class__.__name__,
            self.entry_type.name,
            self.size_bytes,
        )

    @property
    def name(self) -> str:
        return posixpath.basename(self.entry_path)

    def is_dir(self) -> bool:
        """Indicates whether this entry represents a directory."""
        return self.entry_type == FTPEntryType.DIRECTORY

    def is_file(self) -> bool:
        """Checks whether the entry corresponds to a file on the server."""
        return self.entry_type == FTPEntryType.FILE

    def is_symlink(self) -> bool:
        """Checks if the entry denotes a symlink."""
        return self.entry_type == FTPEntryType.SYMLINK


class FTPFileSystem:
    """Provides an FTP-backed virtual file system interface.

    This class emulates standard file system operations for files
    stored on a remote FTP server.
    """

    _SYMLINK_SEP: typing.Final[str] = " -> "

    # Use a regular expression instead of naive string splitting to ensure
    # robust parsing of `LIST` output.
    _LIST_ENTRY_REGEX: typing.Final[re.Pattern[str]] = re.compile(
        r"^(?P<perms>.{10})\s+"
        r"\S+\s+\S+\s+\S+\s+"
        r"(?P<size>\S+)\s+\S+\s+\S+\s+\S+\s"
        r"(?P<name>.*)$"
    )

    def __init__(
        self,
        connection_parameters: ConnectionParameters,
        *,
        executor: ThreadPoolExecutor | None = None,
    ) -> None:
        self._connection_parameters = connection_parameters

        # Initialize a managed pool of pre-authenticated FTP connections. This design
        # drastically reduces the overhead of repeated handshakes and logins.
        self._pool = FTPPoolExecutor(
            connection_parameters=connection_parameters, executor=executor
        )

    async def __aenter__(self) -> "FTPFileSystem":
        await self._pool.open()

        return self

    async def __aexit__(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        await self._pool.close()

    async def _run_ftp_command(
        self, command: typing.Callable[..., _FTPResponseT], *args: typing.Any
    ) -> _FTPResponseT:
        """Keeps the FTP connection reserved until the worker finishes the command."""
        loop = asyncio.get_running_loop()

        operation = loop.run_in_executor(self._pool.executor, command, *args)
        try:
            return await asyncio.shield(operation)
        except asyncio.CancelledError:
            # The worker thread cannot be cancelled. Wait before the caller can
            # return this connection to the pool.
            while not operation.done():
                try:
                    await asyncio.shield(operation)
                except asyncio.CancelledError:
                    continue

                except Exception:
                    break

            if not operation.cancelled():
                try:
                    operation.result()
                except Exception:
                    pass

            raise

    async def _listdir(
        self,
        path: str | os.PathLike,
        ftp: FTP,
        *,
        with_cwd: bool = True,
    ) -> typing.AsyncGenerator[FTPPath, None]:
        """Retrieves the directory contents from the remote FTP server.

        Notes
        -----
        This method parses the `LIST` command output using Unix-style formatting
        assumptions. FTP servers that do not follow Unix conventions may produce
        responses that are not compatible with this parser.
        """
        if isinstance(path, os.PathLike):
            path = os.fspath(path)

        if not isinstance(path, str):
            logger.error("The remote path must be a string.")
            raise FTPPathError(
                "Only string values are permitted for the remote path."
                "\nThe remote path {0!r} has type: {1!s}".format(
                    path, type(path).__name__
                )
            )

        if not path or not path.strip():
            logger.error(
                "The remote path must include at least one non-whitespace character."
            )
            raise FTPPathError("The remote path must not be empty or whitespace.")

        if _has_prohibited_segments(path):
            logger.error(
                "The remote path must not include relative navigation components."
            )
            raise FTPPathError(
                "The remote path {0!r} cannot include {1!r} or {2!r} segments.".format(
                    path, posixpath.curdir, posixpath.pardir
                )
            )

        if not path.startswith(posixpath.sep):
            logger.error(
                "The remote path is not absolute and does not start from the root."
            )
            raise FTPPathNotAbsoluteError(f"Ambiguous remote path: {path!s}")

        logger.debug("Listing remote directory: %s", path)

        # Keep raw bytes so decoding can fall back for atypical server encodings.
        raw_payload = bytearray()
        requested_path: str | None = path
        if with_cwd:
            await self._run_ftp_command(ftp.cwd, path)
            # The FTP session is already in this directory, so no path is needed.
            requested_path = None

        await self._run_ftp_command(ftp.listdir, requested_path, raw_payload.extend)
        logger.debug(
            "Downloaded %d bytes while listing remote directory: %s",
            len(raw_payload),
            path,
        )

        entries: list[str] = []
        if raw_payload:
            encoding = getattr(ftp, "encoding", "utf-8")
            try:
                decoded = raw_payload.decode(encoding)
            except UnicodeDecodeError:
                # Use `Latin-1` because it can decode every byte value.
                fallback_encoding = "latin-1"
                logger.warning(
                    "Failed to decode FTP using %r for: %s\n"
                    "Message decoded with: %r",
                    encoding,
                    path,
                    fallback_encoding,
                )
                decoded = raw_payload.decode(fallback_encoding)

            # Release the raw listing before creating the split line list.
            del raw_payload
            entries = decoded.splitlines()
        logger.debug("Received %d FTP listing lines.", len(entries))

        for entry in entries:
            line = entry.rstrip("\r\n")
            # Skip empty or malformed lines.
            # A valid line begins with a 10-character permission field.
            if not line or len(line) < 10:
                logger.debug("Skipping malformed entry: %r", line)

                continue

            match = self._LIST_ENTRY_REGEX.match(line)
            if not match:
                logger.debug("Skipping entry with no fields: %r", entry)
                continue

            size_bytes = 0
            size_raw = match.group("size")
            if size_raw:
                try:
                    size_bytes = int(size_raw)
                except ValueError:
                    logger.debug(
                        "Skipping size parse for entry with non-numeric size: %r",
                        line,
                    )

            name = match.group("name")
            if name in (posixpath.curdir, posixpath.pardir):
                continue

            # Infer entry type from `LIST` permission prefix.
            is_dir = line.startswith("d")
            is_symlink = line.startswith("l")

            symlink_target: str | None = None
            if is_symlink:
                # Unix `LIST` output cannot distinguish this delimiter in a link
                # name from the delimiter before its target.
                if name.count(self._SYMLINK_SEP) > 1:
                    raise FTPError(f"Ambiguous symlink listing entry: {name!r}")

                try:
                    name, symlink_target = name.split(self._SYMLINK_SEP, maxsplit=1)
                except ValueError:
                    logger.debug("Skipping bad symlink: %r", entry)
                    continue

                symlink_target = symlink_target.strip()
                if not symlink_target:
                    logger.debug("Skipping bad symlink with empty target: %r", entry)
                    continue

            if not name:
                logger.debug("Skipping entry with empty name: %r", entry)
                continue

            if name.startswith(posixpath.sep):
                logger.debug("Skipping absolute entry: %r", entry)
                continue

            if posixpath.sep in name or "\\" in name:
                logger.debug("Skipping entry containing path separators: %r", entry)
                continue

            abspath = posixpath.join(path, name)

            entry_type = FTPEntryType.FILE
            if is_dir:
                entry_type = FTPEntryType.DIRECTORY
            elif is_symlink:
                entry_type = FTPEntryType.SYMLINK

            yield FTPPath(
                entry_path=abspath,
                entry_type=entry_type,
                size_bytes=size_bytes,
            )

    async def listdir(
        self, path: str | os.PathLike, *, with_cwd: bool = True
    ) -> typing.AsyncIterator[FTPPath]:
        """Lists the contents of a remote FTP directory.

        Parameters
        ----------
        path : str or os.PathLike
            Remote directory path to list.

        with_cwd : bool
            Whether to change the FTP working directory to the requested path.
            The default is `True` for broader server compatibility.

        Yields
        -------
        FTPPath
            A parsed entry describing the type and absolute remote path.

        Raises
        ------
        FTPPathError
            If the provided path is invalid, not a string, or contains prohibited
            traversal segments.

        FTPPathNotAbsoluteError
            If the source path is not absolute and does not start from the root.

        FTPError
            If an FTP-related error occurs during listing.
        """
        entries_iterator: typing.AsyncGenerator[FTPPath, None] | None = None
        try:
            async with self._pool.acquire() as ftp:
                entries_iterator = self._listdir(path, ftp=ftp, with_cwd=with_cwd)
                # Fetch the first entry while holding the connection, then release
                # it before yielding results to the caller.
                initial_entry = await anext(entries_iterator, None)

            if initial_entry is not None:
                yield initial_entry
                async for entry in entries_iterator:
                    yield entry
        # Preserve library and path errors so callers receive their original types.
        except (FTPError, FTPPathError, FTPPathNotAbsoluteError):
            raise

        except ftplib.all_errors as err:
            logger.exception(
                "The FTP server returned an error during directory listing."
            )
            raise FTPError(f"Failed to list this directory: {path!s}") from err

        except Exception as err:
            logger.exception(
                "Failed to parse directory listing from the FTP server."
            )
            raise FTPError(
                f"Failed to parse directory listing for: {path!s}"
            ) from err
        finally:
            if entries_iterator is not None:
                await entries_iterator.aclose()

    async def walk(
        self, path: str | os.PathLike, *, with_cwd: bool = True
    ) -> typing.AsyncGenerator[tuple[str, FTPPath], None]:
        """Asynchronously traverses a remote FTP directory tree.

        - Uses worker coroutines to parallelize listing operations across
          multiple FTP connections managed by the connection pool.

        - Traversal stops when all directories have been processed or when
          an explicit stop signal is triggered.

        Parameters
        ----------
        path : str or os.PathLike
            Root directory path on the remote FTP server to begin traversal.

        with_cwd : bool
            Whether to change the FTP working directory before listing each path.
            The default is `True` for broader server compatibility.

        Yields
        ------
        tuple[str, FTPPath]
            - The directory being traversed.
            - The parsed entry describing the type and absolute remote path.

        Raises
        ------
        FTPPathError
            If the provided path is not a string, is empty or whitespace-only, or
            contains prohibited traversal segments.

        FTPPathNotAbsoluteError
            If the path is not absolute.

        RuntimeError
            If an FTP worker encounters a critical error or if the output queue
            fills and traversal aborts. The original exception is attached as the cause.

        Notes
        -----
        The traversal bounds outstanding directories (queued + in-flight) using
        a semaphore tied to `max_queues_size` and tracks discovery with an
        outstanding-directory counter. Workers report discovered child directories
        back to the scheduler to avoid deadlocks when the bound is 1, while the
        output queue remains bounded to apply backpressure. Discovered paths
        spill to a temporary file when the memory buffer fills.
        Close the iterator with `aclose()` if traversal ends before exhaustion
        so worker connections return to the pool promptly.
        """
        loop = asyncio.get_running_loop()

        if isinstance(path, os.PathLike):
            path = os.fspath(path)

        if not isinstance(path, str):
            logger.error("The remote path must be a string.")
            raise FTPPathError(
                "Only string values are permitted for the remote path."
                "\nThe remote path {0!r} has type: {1!s}".format(
                    path, type(path).__name__
                )
            )

        if not path or not path.strip():
            logger.error(
                "The remote path must include at least one non-whitespace character."
            )
            raise FTPPathError("The remote path must not be empty or whitespace.")

        if _has_prohibited_segments(path):
            logger.error(
                "The remote path must not contain directory traversal segments."
            )
            raise FTPPathError(
                "The remote path {0!r} must not reference {1!r} or {2!r}.".format(
                    path, posixpath.curdir, posixpath.pardir
                )
            )

        if not path.startswith(posixpath.sep):
            logger.error(
                "The remote path is not absolute and does not start from the root."
            )
            raise FTPPathNotAbsoluteError(f"Ambiguous remote path: {path!s}")

        logger.debug("Starting remote directory walk: %s", path)
        stop_event = asyncio.Event()
        worker_error = loop.create_future()

        # Work queue for directories scheduled for discovery.
        queue: asyncio.Queue[str] = asyncio.Queue()

        # Bounded output queue: applies backpressure to the consumer.
        output_queue: asyncio.Queue[tuple[str, FTPPath] | Exception] = asyncio.Queue(
            maxsize=max(1, self._connection_parameters.max_queues_size)
        )

        # Bound for outstanding directories.
        outstanding_semaphore = asyncio.Semaphore(
            max(1, self._connection_parameters.max_queues_size)
        )

        # Centralize scheduling so the semaphore bounds outstanding directories
        # without blocking workers on child discovery.
        async def _schedule_directory(dirpath: str) -> None:
            await outstanding_semaphore.acquire()
            await queue.put(dirpath)

        # Root directory counts as the first outstanding unit of work.
        tracker = _OutstandingDirectoryTracker(initial=1)
        await _schedule_directory(path)

        # Spill excess discoveries so workers can finish listing without
        # waiting for scheduling capacity.
        pending_directories = _PendingDirectories()

        async def _worker() -> None:
            """Worker coroutine that retrieves directories from the task queue.

            This coroutine is defined as an inner function to simplify binding
            to the correct event loop.
            """
            try:
                ftp = await self._pool.get()
            except asyncio.CancelledError:
                raise

            except Exception as err:
                logger.exception("Failed to acquire an FTP connection for traversal.")
                # Stop traversal so other workers and the scheduler can clean up.
                stop_event.set()
                # Preserve the first failure for the scheduler to propagate.
                if not worker_error.done():
                    worker_error.set_exception(err)

                return

            try:
                while True:
                    try:
                        dirpath = await queue.get()
                        logger.debug("Processing directory from queue: %s", dirpath)
                    except asyncio.CancelledError:
                        break
                    try:
                        async for entry in self._listdir(
                            dirpath,
                            ftp=ftp,
                            with_cwd=with_cwd,
                        ):
                            await output_queue.put((dirpath, entry))
                            # Schedule only real directories so symlinks cannot
                            # create traversal cycles.
                            if entry.is_dir():
                                tracker.increment()
                                pending_directories.add(entry.entry_path)
                    except asyncio.CancelledError:
                        raise
                    except Exception as err:
                        logger.exception(
                            "An unexpected error occurred at this program runtime. "
                            "Directory listing failed for: %s",
                            dirpath,
                        )
                        stop_event.set()
                        if not worker_error.done():
                            worker_error.set_exception(err)
                        try:
                            output_queue.put_nowait(err)
                        except asyncio.QueueFull:
                            # Emit a best-effort error notification while ensuring the
                            # worker does not become blocked.
                            pass

                        break
                    finally:
                        queue.task_done()
                        # Release the outstanding slot so the scheduler can enqueue
                        # the next pending directory.
                        outstanding_semaphore.release()
                        tracker.decrement()

                    if stop_event.is_set():
                        break
            finally:
                # Keep one release operation alive if this worker is cancelled.
                release_task = asyncio.create_task(self._pool.release(ftp))
                try:
                    await asyncio.shield(release_task)
                except asyncio.CancelledError:
                    # Wait for the same operation instead of returning twice.
                    await asyncio.shield(release_task)

                    raise

        # Spawn worker tasks.
        workers = [
            asyncio.create_task(_worker())
            for _ in range(self._connection_parameters.max_workers)
        ]

        cancelled = False
        join_task: asyncio.Task[None] | None = None
        output_exception: Exception | None = None
        try:
            # Create a task to wait for all directories to be processed.
            join_task = asyncio.create_task(queue.join())

            # Main loop: drain output, read discoveries, and schedule work
            # until traversal is complete or a stop signal occurs.
            while True:
                if stop_event.is_set():
                    break

                if worker_error.done() and not worker_error.cancelled():
                    stop_event.set()
                    break

                output_timed_out = False
                try:
                    output = await asyncio.wait_for(
                        output_queue.get(),
                        timeout=0.1,  # recheck shutdown signals promptly
                    )

                    if isinstance(output, Exception):
                        # Capture worker exceptions, signal shutdown, and exit the
                        # loop to prevent hangs while teardown runs.
                        output_exception = output
                        output_queue.task_done()
                        stop_event.set()
                        break

                    yield output

                    output_queue.task_done()
                except asyncio.TimeoutError:
                    # Re-enter the loop to inspect the stop event.
                    output_timed_out = True

                scheduled_count = 0
                if not stop_event.is_set():
                    # Read only paths that can be scheduled immediately.
                    while pending_directories and not outstanding_semaphore.locked():
                        await _schedule_directory(pending_directories.popleft())
                        scheduled_count += 1

                if scheduled_count and join_task is not None and join_task.done():
                    join_task = asyncio.create_task(queue.join())

                # Exit when all directories have been fully processed.
                if output_timed_out and tracker.complete:
                    break

            if stop_event.is_set():
                # Prevent a deadlock when a worker fails with
                # unprocessed items still in the queue.
                join_task.cancel()
                await asyncio.gather(join_task, return_exceptions=True)
                while True:
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    else:
                        queue.task_done()
                        # Release any outstanding slot for a queued item
                        # that will not be processed due to shutdown.
                        outstanding_semaphore.release()
            else:
                await join_task

            if worker_error.done() and not worker_error.cancelled():
                raise RuntimeError("Walk worker error.") from worker_error.exception()

            if output_exception is not None:
                raise RuntimeError("Walk worker error.") from output_exception

            if not stop_event.is_set():
                while not output_queue.empty():
                    output = await output_queue.get()

                    if isinstance(output, Exception):
                        output_queue.task_done()
                        raise RuntimeError("Walk worker error.") from output

                    yield output

                    output_queue.task_done()

                logger.debug("Finished remote directory walk: %s", path)
        except asyncio.CancelledError:
            cancelled = True

            raise
        except GeneratorExit:
            cancelled = True

            raise
        finally:
            try:
                aborting = cancelled or (
                    worker_error.done() and not worker_error.cancelled()
                )
                stop_event.set()  # signal all workers to stop

                for worker in workers:
                    worker.cancel()

                worker_results = asyncio.gather(*workers, return_exceptions=True)
                if aborting:
                    # A timed wait returns even if a cancelled worker still has
                    # an FTP command running in the executor.
                    done, _ = await asyncio.wait(
                        {worker_results}, timeout=0.1
                    )
                    if not done:
                        if cancelled:
                            logger.warning("The walk operation was cancelled.")
                        else:
                            logger.warning("The walk operation was aborted.")
                else:
                    await worker_results

                if join_task is not None and not join_task.done():
                    join_task.cancel()
                    if aborting:
                        try:
                            await asyncio.wait_for(
                                asyncio.gather(join_task, return_exceptions=True),
                                timeout=0.1,  # bound queue cleanup during abort
                            )
                        except asyncio.TimeoutError:
                            if cancelled:
                                logger.warning("The walk operation was cancelled.")
                            else:
                                logger.warning("The walk operation was aborted.")
                    else:
                        await asyncio.gather(join_task, return_exceptions=True)
                # Drain any remaining items that might have been
                # placed onto the output queue before the workers were signaled to stop.
                while not output_queue.empty():
                    output_queue.get_nowait()
                    output_queue.task_done()
            finally:
                # Read a worker failure even if iteration ended before it was raised.
                if worker_error.done() and not worker_error.cancelled():
                    worker_error.exception()
                pending_directories.close()

    @functools.singledispatchmethod
    async def makedirs(self, paths: typing.Iterable[str | os.PathLike]) -> None:
        """Recursively creates multiple directories on the remote FTP server."""
        if not isinstance(paths, collections.abc.Iterable) or isinstance(
            paths, (os.PathLike, bytes, bytearray, str)
        ):
            logger.debug(repr(paths))
            logger.error("Expected paths to be a collection of strings.")
            raise TypeError(
                "Invalid type for paths: expected an iterable of path strings."
                "\nAn unsupported type was provided for paths: {0!s}".format(
                    type(paths).__name__
                )
            )

        pathtrie = PathTrie()
        async with self._pool.acquire() as ftp:
            for path in paths:
                if isinstance(path, os.PathLike):
                    path = os.fspath(path)

                if not isinstance(path, str):
                    logger.error("The path must be provided as a string value.")
                    raise FTPPathError(
                        "The path must be defined using string data."
                        "\nThe path {0!r} has type: {1!s}".format(
                            path, type(path).__name__
                        )
                    )

                if not path or not path.strip():
                    logger.error(
                        "The path must contain at least one non-blank character."
                    )
                    raise FTPPathError("The path cannot be blank or whitespace-only.")

                if _has_prohibited_segments(path):
                    logger.error(
                        "The remote path must not include relative traversal markers."
                    )
                    raise FTPPathError(
                        "The path {0!r} must not reference {1!r} or {2!r}.".format(
                            path, posixpath.curdir, posixpath.pardir
                        )
                    )

                if not path.startswith(posixpath.sep):
                    logger.error(
                        "The path is relative rather than starting at the root."
                    )
                    raise FTPPathNotAbsoluteError(f"Ambiguous path: {path!s}")

                # Parse path using the trie.
                pathtrie.insert(path)

            for dirpath in pathtrie:
                if dirpath == posixpath.sep:
                    continue

                try:
                    await self._run_ftp_command(ftp.cwd, dirpath)
                except ftplib.all_errors as err:
                    if not isinstance(err, ftplib.error_perm):
                        logger.exception("Failed to validate the remote directory.")
                        raise FTPError(
                            f"Failed to access remote directory: {dirpath!s}"
                        ) from err

                    try:
                        logger.debug("Creating a new directory: %s", dirpath)
                        # Attempt to create the required directory.
                        await self._run_ftp_command(ftp.mkd, dirpath)
                        logger.debug(
                            "Successfully created a new remote directory: %s", dirpath
                        )
                    except ftplib.error_perm as err:
                        # This accommodates servers that block `MKD` for existing
                        # directories without depending on server response messages.
                        try:
                            await self._run_ftp_command(ftp.cwd, dirpath)
                        except ftplib.all_errors:
                            logger.exception(
                                "Creation of the remote directory did not succeed."
                            )
                            raise FTPError(
                                f"Remote directory setup failed: {dirpath!s}"
                            ) from err

                    except ftplib.all_errors as err:
                        # Even on non-permission FTP errors, verify whether the
                        # directory was created before failing hard.
                        try:
                            await self._run_ftp_command(ftp.cwd, dirpath)
                        except ftplib.all_errors:
                            logger.exception(
                                "The remote directory could not be initialized."
                            )
                            raise FTPError(
                                f"FTP server directory creation failed: {dirpath!s}"
                            ) from err

    @makedirs.register(os.PathLike)
    @makedirs.register(str)
    async def _(self, path: str | os.PathLike) -> None:
        """Recursively creates a single directory on the remote FTP server.

        The given path must be absolute and use POSIX-style separators. Each directory
        in the hierarchy is created if it does not already exist.

        Parameters
        ----------
        path : str or os.PathLike
            Absolute remote path to ensure exists on the FTP server.

        Raises
        ------
        FTPPathError
            If the path is invalid, empty, or contains prohibited traversal segments.

        FTPPathNotAbsoluteError
            If the path is not absolute and does not start from the root.

        FTPError
            If any directory cannot be created due to permission or FTP errors.
        """
        await self.makedirs([path])

    async def _rm(self, path: str | os.PathLike, ftp: FTP) -> None:
        """Remove a single remote path using the provided FTP connection."""
        if isinstance(path, os.PathLike):
            path = os.fspath(path)

        if not isinstance(path, str):
            logger.error("The remote path cannot be of any type other than string.")
            raise FTPPathError(
                "The remote path must consist of string data."
                "\nThe remote path {0!r} has type: {1!s}".format(
                    path, type(path).__name__
                )
            )

        if not path or not path.strip():
            logger.error("The remote path cannot consist entirely of spaces or tabs.")
            raise FTPPathError(
                "The remote path must contain at least one non-blank character."
            )

        if _has_prohibited_segments(path):
            logger.error("The remote path must not contain directory escape sequences.")
            raise FTPPathError(
                "The remote path {0!r} must exclude {1!r} and {2!r} elements.".format(
                    path, posixpath.curdir, posixpath.pardir
                )
            )

        if not path.startswith(posixpath.sep):
            logger.error(
                "The remote path must be absolute and start from the root directory."
            )
            raise FTPPathNotAbsoluteError(f"Ambiguous remote path: {path!s}")

        if posixpath.normpath(path) in (posixpath.sep, posixpath.sep * 2):
            logger.error("The system does not allow deletion of the root directory.")
            raise ValueError(
                f"An attempt to delete the FTP root directory was prevented: {path!s}"
            )

        try:
            logger.debug("Attempting to delete: %s", path)
            await self._run_ftp_command(ftp.delete, path)
            logger.debug("File deletion succeeded: %s", path)
        except ftplib.all_errors as err:
            logger.exception(
                "Could not delete file due to an unexpected FTP server response."
            )
            raise FTPError(f"FTP server refused to delete file: {path!s}") from err

    async def rm(self, path: str | os.PathLike) -> None:
        """Deletes a single file from the remote FTP server.

        Parameters
        ----------
        path : str or os.PathLike
            Absolute path to the file on the FTP server that should be removed.

        Raises
        ------
        FTPPathError
            If the provided path is not a string, is empty or whitespace-only, or
            contains prohibited traversal segments.

        FTPPathNotAbsoluteError
            If the path is not absolute.

        ValueError
            If the path resolves to the root directory.

        FTPError
            If the FTP server refuses the deletion or an unexpected FTP error occurs.
        """
        async with self._pool.acquire() as ftp:
            await self._rm(path, ftp=ftp)

    async def _check_directory_path(self, path: str, ftp: FTP) -> None:
        """Verifies every target path component before recursive removal.

        Each parent directory is listed before checking the next component.
        Files and symbolic links are rejected so deletion cannot traverse
        through a non-directory entry. The FTP account must be allowed to list
        each parent directory in the target path.
        """
        path = posixpath.normpath(path)
        # Preserve a double-slash root while extracting path segments.
        parent = posixpath.sep * (2 if path.startswith("//") else 1)

        for segment in path[len(parent) :].split(posixpath.sep):
            segment_path = posixpath.join(parent, segment)
            logger.debug(
                "Checking directory component %r from parent %r before listing "
                "entries.",
                segment_path,
                parent,
            )
            try:
                async for entry in self._listdir(parent, ftp=ftp):
                    if entry.name != segment:
                        continue

                    if not entry.is_dir():
                        raise FTPPathError(
                            f"Cannot remove through link or file: {segment_path!s}"
                        )

                    break
                else:
                    raise FTPPathError(
                        f"Cannot verify the directory path: {segment_path!s}"
                    )
            except ftplib.all_errors as err:
                raise FTPError(
                    f"Failed to inspect the parent directory: {parent!s}"
                ) from err

            # Use the verified segment as the parent for the next component.
            parent = segment_path
            logger.debug("Verified directory component: %s", parent)

    async def rmtree(
        self, path: str | os.PathLike, *, check_symlinks: bool = True
    ) -> None:
        """Recursively removes a directory tree from the remote FTP server.

        Parameters
        ----------
        path : str or os.PathLike
            Absolute path to the directory tree root on the FTP server to remove.

        check_symlinks : bool
            Checks every path component before deletion. The check is enabled
            by default and uses entry types reported by the FTP server. Set it
            to `False` only for trusted paths.

        Raises
        ------
        FTPPathError
            If the provided path is not a string, is empty or whitespace-only, or
            contains prohibited traversal segments.

        FTPPathNotAbsoluteError
            If the path is not absolute.

        ValueError
            If the path resolves to the root directory.

        FTPError
            Raised when the FTP server returns an error while processing directory
            entries or when a directory listing cannot be parsed.

        Notes
        -----
        This implementation uses a depth-first traversal (DFS) with a single
        FTP connection. Using the same connection avoids potential deadlocks
        with the connection pool that can occur if directory walking and file
        deletion contend for pooled connections. The algorithm is memory-safe.
        """
        if isinstance(path, os.PathLike):
            path = os.fspath(path)

        if not isinstance(path, str):
            logger.error("The remote path cannot be of any type other than string.")
            raise FTPPathError(
                "The remote path must consist of string data."
                "\nThe remote path {0!r} has type: {1!s}".format(
                    path, type(path).__name__
                )
            )

        if not path or not path.strip():
            logger.error(
                "The remote path cannot be empty or consist solely of whitespace."
            )
            raise FTPPathError(
                "The remote path cannot consist entirely of spaces or tabs."
            )

        if _has_prohibited_segments(path):
            logger.error(
                "The remote path must not contain upward or self-referencing segments."
            )
            raise FTPPathError(
                "The remote path {0!r} must exclude {1!r} and {2!r} elements.".format(
                    path, posixpath.curdir, posixpath.pardir
                )
            )

        if not path.startswith(posixpath.sep):
            logger.error(
                "The remote path must be absolute and start from the root directory."
            )
            raise FTPPathNotAbsoluteError(f"Ambiguous remote path: {path!s}")

        if posixpath.normpath(path) in (posixpath.sep, posixpath.sep * 2):
            logger.error(
                "The root directory cannot be deleted under any circumstances."
            )
            raise ValueError(f"Prevented deletion of the FTP root directory: {path!s}")

        stack: list[tuple[str, bool]] = [(path, False)]
        async with self._pool.acquire() as ftp:
            if check_symlinks:
                # Verify each target component before recursive deletion.
                await self._check_directory_path(path, ftp)

            while stack:
                dirpath, is_visited = stack.pop()

                if is_visited:
                    if dirpath == posixpath.sep:
                        continue

                    try:
                        logger.debug("Attempting to remove directory: %s", dirpath)
                        # Some servers reject removal of the current directory.
                        parent = posixpath.dirname(dirpath.rstrip(posixpath.sep))
                        await self._run_ftp_command(ftp.cwd, parent or posixpath.sep)
                        await self._run_ftp_command(ftp.rmd, dirpath)
                        logger.debug("Remote directory has been removed: %s", dirpath)
                    except ftplib.all_errors as err:
                        logger.exception("The directory could not be removed.")
                        raise FTPError(
                            f"Failed to remove {dirpath!r} from the FTP server."
                        ) from err

                    continue

                stack.append((dirpath, True))

                try:
                    async for entry in self._listdir(dirpath, ftp=ftp):
                        if entry.is_dir():
                            stack.append((entry.entry_path, False))

                            continue

                        logger.debug("Attempting to remove: %s", entry.entry_path)
                        await self._run_ftp_command(ftp.delete, entry.entry_path)
                        logger.debug("File has been removed: %s", entry.entry_path)
                except ftplib.all_errors as err:
                    logger.exception(
                        "An FTP error occurred while processing directory entries."
                    )
                    raise FTPError(
                        f"Failed to process directory entries for: {dirpath!s}"
                    ) from err

                except Exception as err:
                    logger.exception(
                        "An unexpected issue arose during directory entry processing."
                    )
                    raise FTPError(f"Unable to process directory: {dirpath!s}") from err

    async def rmtree2(
        self, path: str | os.PathLike, *, check_symlinks: bool = True
    ) -> None:
        """Recursively removes a directory tree using concurrent traversal.

        Parameters
        ----------
        path : str or os.PathLike
            Absolute path to the directory tree root on the FTP server to remove.

        check_symlinks : bool
            Checks every path component before deletion. The check is enabled
            by default and uses entry types reported by the FTP server. Set it
            to `False` only for trusted paths.

        Raises
        ------
        FTPPathError
            If the provided path is not a string, is empty or whitespace-only, or
            contains prohibited traversal segments.

        FTPPathNotAbsoluteError
            If the path is not absolute.

        ValueError
            If the path resolves to the root directory.

        FTPError
            Raised when the FTP server returns an error while processing directory
            entries, when a directory listing cannot be parsed, or when walk yields
            a path outside the requested root directory.

        RuntimeError
            Raised if a walk worker encounters a critical error. The original
            exception is attached as the cause.

        Notes
        -----
        This method reserves one FTP connection up front to avoid deadlocks with the
        walk workers. Directory paths are stored in a trie and removed in post-order
        after files are deleted. This uses additional memory proportional to the
        number of directories, so the single-connection `rmtree` remains the safest
        option for extremely deep or massive trees.
        """
        if isinstance(path, os.PathLike):
            path = os.fspath(path)

        if not isinstance(path, str):
            logger.error("The remote path cannot be anything other than a string.")
            raise FTPPathError(
                "The remote path may consist exclusively of string data."
                "\nThe remote path {0!r} has type: {1!s}".format(
                    path, type(path).__name__
                )
            )

        if not path or not path.strip():
            logger.error("The remote path must include non-whitespace characters.")
            raise FTPPathError(
                "The remote path requires at least one non-whitespace character."
            )

        if _has_prohibited_segments(path):
            logger.error(
                "The remote path must not include relative navigation components."
            )
            raise FTPPathError(
                "The remote path {0!r} must exclude {1!r} and {2!r} elements.".format(
                    path, posixpath.curdir, posixpath.pardir
                )
            )

        if not path.startswith(posixpath.sep):
            logger.error(
                "An absolute path beginning at the root directory is mandatory."
            )
            raise FTPPathNotAbsoluteError(f"Ambiguous remote path: {path!s}")

        if posixpath.normpath(path) in (posixpath.sep, posixpath.sep * 2):
            logger.error("The root directory is protected against deletion.")
            raise ValueError(
                f"The FTP root directory is protected and cannot be removed: {path!s}"
            )

        # A backup option when the pool is too small.
        capacity = max(1, self._connection_parameters.max_connections)
        if capacity <= 1:
            logger.debug("Using sequential tree removal with one FTP connection.")
            await self.rmtree(path, check_symlinks=check_symlinks)

            return None

        pathtrie = PathTrie()
        root_prefix = path if path.endswith(posixpath.sep) else path + posixpath.sep

        # Reserve one connection up front so walk workers do not exhaust the pool
        # and deadlock when we need a connection for deletions.
        ftp = await self._pool.get()
        try:
            if check_symlinks:
                # Verify each target component before recursive deletion.
                await self._check_directory_path(path, ftp)
            else:
                # Move outside the target before deleting anything. Some
                # servers reject removal of the session's current directory.
                parent = posixpath.dirname(path.rstrip(posixpath.sep))
                try:
                    await self._run_ftp_command(ftp.cwd, parent or posixpath.sep)
                except ftplib.all_errors as err:
                    raise FTPError(
                        f"Failed to access the target's parent directory: {parent!s}"
                    ) from err

            async with contextlib.aclosing(self.walk(path)) as entries:
                async for _, entry in entries:
                    entry_path = entry.entry_path
                    if not entry_path.startswith(root_prefix):
                        logger.error("Walk found a path outside the root.")
                        raise FTPError(
                            "Walk yielded a path outside the target root: {0!s}".format(
                                entry_path
                            )
                        )
                    if entry.is_dir():
                        if path == posixpath.sep:
                            relative_path = entry_path.lstrip(posixpath.sep)
                        else:
                            relative_path = entry_path[len(root_prefix) :]

                        if relative_path:
                            pathtrie.insert(relative_path)

                        continue

                    # Try to remove an entry.
                    await self._rm(entry_path, ftp=ftp)

            for relative_path in reversed(pathtrie):
                if not relative_path:
                    continue

                dirpath = posixpath.join(path, relative_path)
                if dirpath == posixpath.sep:
                    continue

                try:
                    logger.debug("Attempting to remove directory: %s", dirpath)
                    await self._run_ftp_command(ftp.rmd, dirpath)
                    logger.debug("Remote directory has been removed: %s", dirpath)
                except ftplib.all_errors as err:
                    logger.exception("The directory could not be removed.")
                    raise FTPError(
                        f"Failed to remove {dirpath!r} from the FTP server."
                    ) from err

            if path != posixpath.sep:
                try:
                    logger.debug("Attempting to remove target directory: %s", path)
                    await self._run_ftp_command(ftp.rmd, path)
                    logger.debug(
                        "The specified target directory no longer exists: %s", path
                    )
                except ftplib.all_errors as err:
                    logger.exception("The target directory could not be removed.")
                    raise FTPError(
                        "Could not delete directory {0!r} on the FTP server.".format(
                            path
                        )
                    ) from err
        finally:
            await self._pool.release(ftp)
