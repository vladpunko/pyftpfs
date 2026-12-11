# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2025-10-16

import asyncio
import contextlib
import ftplib
import logging
import time
import typing
from concurrent.futures import Future, ThreadPoolExecutor

from pyftpfs.connection_parameters import ConnectionParameters
from pyftpfs.exceptions import FTPError
from pyftpfs.ftp import FTP

__all__ = ["FTPPoolExecutor"]

logger = logging.getLogger("pyftpfs")

# Errors that can be raised when an FTP connection is already closing or closed.
_FTP_CLOSE_ERRORS = ftplib.all_errors + (OSError, ValueError)

# Errors that mark a connection as unusable after a failed `NOOP` health check.
_FTP_CONNECTION_ERRORS = ftplib.all_errors + (UnicodeError,)


def _format_endpoint(host: str, port: int | str | None) -> str:
    """Formats a server endpoint without adding a separator for an empty port."""
    return f"{host!s}:{port!s}" if port else host


class FTPPoolExecutor:
    """Asynchronous FTP connection pool executor.

    This class manages a pool of active FTP connections that can be reused
    across multiple asynchronous tasks. Although the FTP protocol is
    command-oriented and not inherently asynchronous, pooling allows the
    application to efficiently handle multiple concurrent FTP operations
    without blocking the event loop.
    """

    def __init__(
        self,
        connection_parameters: ConnectionParameters,
        *,
        executor: ThreadPoolExecutor | None = None,
    ) -> None:
        self._connection_parameters = connection_parameters

        # We need to track all connections for proper cleanup.
        self._connections: set[FTP] = set()

        # Stores when each connection was last confirmed live so the pool can
        # skip checks until the configured period expires.
        self._connection_check_times: dict[FTP, float] = {}

        # Track queued connections so duplicate `release()` calls cannot hand one
        # connection to two `get()` calls.
        self._queued_connections: set[FTP] = set()

        # Track tasks waiting on the pool so shutdown can cancel their queue waits.
        self._tasks_waiting_for_connection: set[asyncio.Task[typing.Any]] = set()

        # We need to ensure that all asynchronous objects are created during
        # pool initialization so they are bound to the correct event loop.
        self._lock: asyncio.Lock
        self._pool: asyncio.Queue[FTP]

        self._closed: bool = True

        # Use the supplied executor or create one for blocking FTP operations.
        if executor is None:
            self._executor = ThreadPoolExecutor(
                max_workers=max(1, self._connection_parameters.max_workers)
            )
        else:
            self._executor = executor
        self._executor_shutdown = False

        # Only shut down the executor when this pool created it.
        self._owns_executor = executor is None

    @property
    def executor(self) -> ThreadPoolExecutor:
        return self._executor

    async def __aenter__(self) -> "FTPPoolExecutor":
        try:
            await self.open()
        except (asyncio.CancelledError, Exception):
            try:
                async with self._lock:
                    if self._closed:
                        self._shutdown_executor_without_waiting()
            except Exception:
                logger.exception(
                    "Failed to shut down the executor after pool initialization failed."
                )

            raise

        return self

    async def __aexit__(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        await self.close()

        logger.info("The FTP connection pool is now closed.")

    def _ensure_lock(self) -> None:
        """Makes sure the pool lock is created."""
        try:
            asyncio.get_running_loop()
        except RuntimeError as err:
            logger.exception("No running event loop was detected.")
            raise RuntimeError(
                f"{type(self).__name__!s} requires an active event loop to open."
            ) from err

        try:
            self._lock  # noqa: B018
        except AttributeError:
            self._lock = asyncio.Lock()
            logger.debug(
                "A new pool lock has been created and bound to the current event loop."
            )

    def _ensure_executor(self) -> None:
        """Recreates the owned executor after shutdown so the pool can reopen."""
        if self._owns_executor and self._executor_shutdown:
            logger.debug("Recreating the FTP worker executor after shutdown.")
            self._executor = ThreadPoolExecutor(
                max_workers=max(1, self._connection_parameters.max_workers)
            )
            self._executor_shutdown = False

    def _shutdown_executor_without_waiting(self) -> None:
        """Cancels queued work and stops the owned executor without waiting."""
        if not self._owns_executor or self._executor_shutdown:
            return None

        logger.debug("Stopping the FTP worker executor without waiting.")
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._executor_shutdown = True

    async def _shutdown_executor(self) -> None:
        """Shuts down the owned executor without blocking the event loop.

        It waits for shutdown to finish before propagating cancellation.
        """
        if not self._owns_executor or self._executor_shutdown:
            return None

        executor = self._executor
        logger.debug("Waiting for the FTP worker executor to shut down.")

        def _shutdown_executor_and_mark_complete() -> None:
            """Records shutdown in the worker even if the wait is cancelled."""
            executor.shutdown()

            self._executor_shutdown = True

        # Run shutdown in a worker because it waits for executor threads to finish
        # and would otherwise block the event loop.
        executor_shutdown_completion = asyncio.get_running_loop().run_in_executor(
            None, _shutdown_executor_and_mark_complete
        )
        # Finish shutdown before re-raising cancellation received during the wait.
        wait_cancelled = False
        while not executor_shutdown_completion.done():
            try:
                await asyncio.shield(executor_shutdown_completion)
            except asyncio.CancelledError:
                wait_cancelled = True

        # Propagate any error raised by the shutdown worker.
        executor_shutdown_completion.result()

        # Let `open()` replace the shut-down executor if the pool is reopened.
        self._executor_shutdown = True
        logger.debug("The FTP worker executor has shut down.")

        # Re-raise cancellation only after shutdown has completed.
        if wait_cancelled:
            raise asyncio.CancelledError()

    def _connect(self) -> FTP:
        """Opens a new FTP session using the provided connection parameters.

        Passive mode is enabled by default.

        Returns
        -------
        FTP
            A ready-to-use FTP client with an active authenticated connection.

        Raises
        ------
        FTPError
            If the connection or login fails due to network or authentication issues.
        """
        host = self._connection_parameters.host
        port = self._connection_parameters.port
        endpoint = _format_endpoint(host, port)

        ftp: FTP | None = None
        try:
            logger.debug("Opening an FTP connection to: %s", endpoint)
            ftp = FTP()
            ftp.connect(
                host,
                port,
                timeout=self._connection_parameters.timeout,
            )
            ftp.login(
                self._connection_parameters.credentials.username,
                self._connection_parameters.credentials.password.get_secret_value(),
            )
            ftp.set_pasv(True)
            logger.debug("FTP connection has been created: %s", endpoint)

            return typing.cast(FTP, ftp)
        except Exception as err:
            if ftp is not None:
                # Use guarded cleanup because setup may leave a partial session.
                try:
                    self._close_connection(ftp, send_quit=False)
                except Exception:
                    logger.exception(
                        "Unable to close an FTP connection after setup failed."
                    )

            if not isinstance(err, _FTP_CONNECTION_ERRORS):
                raise

            logger.exception("Unable to create a new connection.")
            raise FTPError(
                f"Could not open an FTP connection to: {endpoint!s}"
            ) from err

    async def _open_connections(self) -> None:
        """Creates and populates an FTP connection pool with active connections."""
        loop = asyncio.get_running_loop()

        # Track attempts so queued work can be cancelled and late connections closed.
        pending_connections: list[Future[FTP]] = []

        def _close_abandoned_connection(pending_connection: Future[FTP]) -> None:
            """Closes a connection returned after pool initialization was abandoned."""
            try:
                connection = pending_connection.result()
            except Exception:
                return None

            if not isinstance(connection, FTP):
                return None

            try:
                self._close_connection(connection, send_quit=False)
            except Exception:
                logger.exception(
                    "Failed to close an FTP connection returned after pool "
                    "initialization timed out or was cancelled."
                )

        def _abandon_connection_attempts() -> None:
            """Cancels queued attempts and registers cleanup for late connections."""
            for pending_connection in pending_connections:
                pending_connection.add_done_callback(_close_abandoned_connection)
                pending_connection.cancel()

        try:
            connection_count = max(1, self._connection_parameters.max_connections)
            logger.debug("Opening %d FTP pool connections.", connection_count)
            for _ in range(connection_count):
                pending_connections.append(self._executor.submit(self._connect))

            # Wrap concurrent futures so `asyncio.gather()` can await each attempt.
            connection_tasks = [
                asyncio.wrap_future(pending_connection, loop=loop)
                for pending_connection in pending_connections
            ]
        except Exception as err:
            # Clean up earlier attempts because submission stopped partway through.
            _abandon_connection_attempts()

            logger.exception("Unable to create the FTP connection pool.")
            raise FTPError(
                "Error occurred while initializing the FTP connection pool."
            ) from err

        connections: list[FTP] = []
        try:
            # Shielding the gather preserves late results after timeout or cancellation.
            results = await asyncio.wait_for(
                asyncio.shield(
                    asyncio.gather(*connection_tasks, return_exceptions=True)
                ),
                timeout=self._connection_parameters.timeout,
            )

            # Treat cancelled attempts as errors because `CancelledError` bypasses
            # the `Exception` check.
            errors = [
                result
                for result in results
                if isinstance(result, (asyncio.CancelledError, Exception))
            ]

            if errors:
                # If an error occurs, any connections that were successfully opened must
                # be closed to prevent resource leaks before propagating the exception.
                for result in results:
                    if isinstance(result, FTP):
                        try:
                            self._close_connection(result, send_quit=False)
                        except Exception:
                            logger.exception(
                                "Failed to close an FTP connection after pool "
                                "initialization failed."
                            )

                logger.error("Unable to initialize the connection pool.")
                error = errors[0]
                if isinstance(error, FTPError):
                    raise error

                raise FTPError(
                    "Error occurred while initializing the FTP connection pool."
                ) from error

            connections = typing.cast(list[FTP], results)
        except asyncio.CancelledError:
            # This registration cleans up connections returned by worker threads after
            # cancellation.
            _abandon_connection_attempts()

            raise

        except asyncio.TimeoutError as err:
            # This helper closes late connections to prevent timeout-related leaks.
            _abandon_connection_attempts()

            logger.exception(
                "FTP connection pool failed to initialize within the timeout period."
            )
            raise FTPError("FTP connection pool initialization timed out.") from err

        except Exception as err:
            if not isinstance(err, FTPError):
                logger.exception("Unable to create the FTP connection pool.")
                raise FTPError(
                    "Error occurred while initializing the FTP connection pool."
                ) from err

            raise

        # The pool tracks each connection for `close()` and records queue membership
        # to prevent duplicate `release()` calls.
        for connection in connections:
            self._connections.add(connection)
            self._pool.put_nowait(connection)
            self._queued_connections.add(connection)

        logger.info(
            "FTP connection pool has been initialized with %d connections.",
            len(self._connections),
        )

        self._closed = False

    async def open(self) -> None:
        """Initializes the FTP connection pool.

        Ensures that the pool lock exists and prevents concurrent initializations.

        Raises
        ------
        FTPError
            If the pool cannot be initialized.
        """
        if not self._closed:
            return None

        # Make sure the lock is created after there is an event loop.
        self._ensure_lock()

        async with self._lock:
            if not self._closed:
                return None

            # This call recreates an owned executor after `close()` so `open()` can
            # submit new connection attempts.
            self._ensure_executor()

            self._pool = asyncio.Queue(
                maxsize=max(1, self._connection_parameters.max_connections)
            )

            try:
                await self._open_connections()
            except (asyncio.CancelledError, Exception):
                try:
                    self._shutdown_executor_without_waiting()
                except Exception:
                    logger.exception(
                        "Failed to shut down the executor after pool "
                        "initialization failed."
                    )

                raise

    async def get(self) -> FTP:
        """Acquires an FTP connection from the pool.

        Returns
        -------
        FTP
            An active FTP connection from the pool.

        Raises
        ------
        RuntimeError
            If the connection pool has not been initialized.
        """
        if self._closed or getattr(self, "_pool", None) is None:
            logger.error(
                "There is no active connection pool to acquire an FTP connection from."
            )
            raise RuntimeError("Connection pool is not initialized or is closed.")

        try:
            ftp = self._pool.get_nowait()
        except asyncio.QueueEmpty:
            # A task reference is needed only when the queue may block.
            current_task = asyncio.current_task()
            if current_task is None:
                raise RuntimeError(
                    "An active task is required to acquire a connection."
                ) from None

            logger.debug("Waiting for an FTP connection from the pool.")
            # Track this task only while it blocks so `close()` can cancel its wait.
            self._tasks_waiting_for_connection.add(current_task)
            try:
                ftp = await self._pool.get()
            except asyncio.CancelledError:
                if self._closed:
                    # Treat cancellation from `close()` as a closed-pool error.
                    raise RuntimeError(
                        "Connection pool is not initialized or is closed."
                    ) from None

                raise
            finally:
                # Stop tracking the task once its queue wait ends.
                self._tasks_waiting_for_connection.discard(current_task)

        # Clear the queued marker so the next release can return this connection.
        self._queued_connections.discard(ftp)
        logger.debug(
            "Acquired an FTP connection from the pool. Queued connections "
            "remaining: %d",
            self._pool.qsize(),
        )

        if await self._check_connection(ftp):
            return ftp

        logger.warning(
            "The pooled FTP connection was inactive. Attempting to reconnect."
        )

        return await self._reconnect_connection(ftp)

    def _ensure_connection_can_be_reused(self, ftp: FTP) -> None:
        """Raises if the pool is closed or no longer tracks the connection."""
        if self._closed or ftp not in self._connections:
            raise RuntimeError("Connection pool is not initialized or is closed.")

    async def _check_connection(self, ftp: FTP) -> bool:
        """Checks whether the FTP connection responds to the `NOOP` command."""
        if (
            ftp.sock is None
            or ftp.file is None
            or getattr(ftp.file, "closed", False) is True
        ):
            # A missing socket or stream makes any cached liveness result stale.
            self._connection_check_times.pop(ftp, None)
            logger.debug("FTP liveness check failed because the socket is closed.")

            return False

        ping_period = self._connection_parameters.connection_ping_period
        if ping_period is None:
            # Re-enabling checks must not reuse a success from before they were
            # disabled.
            self._connection_check_times.pop(ftp, None)
            # Disabled checks still require an open pool and a tracked connection.
            self._ensure_connection_can_be_reused(ftp)

            # Reuse the connection because liveness checks are disabled.
            logger.debug("FTP liveness checks are disabled for this pool.")
            return True

        if ping_period > 0:
            last_check_time = self._connection_check_times.get(ftp)
            if (
                last_check_time is not None
                and time.monotonic() - last_check_time < ping_period
            ):
                # The cached check does not confirm the pool still tracks this
                # connection.
                self._ensure_connection_can_be_reused(ftp)
                logger.debug("Reusing the cached FTP liveness result.")

                return True

        # A failed `NOOP` must not leave the previous success cached.
        self._connection_check_times.pop(ftp, None)

        connection_check = asyncio.get_running_loop().run_in_executor(
            self._executor, lambda: ftp.voidcmd("NOOP")
        )
        logger.debug("Checking whether the FTP connection is still alive.")
        try:
            # Verify the connection without blocking the event loop.
            await asyncio.shield(connection_check)
        except asyncio.CancelledError:
            # Keep the connection unavailable while its check is still running.
            def _return_connection_after_check(
                check_result: asyncio.Future[typing.Any],
            ) -> None:
                """Queues the connection after its health check finishes."""
                if not check_result.cancelled():
                    # Retrieve the check error so asyncio does not report it as
                    # unhandled.
                    check_result.exception()

                if not self._closed:
                    self._return_connection_to_pool(ftp)

            connection_check.add_done_callback(_return_connection_after_check)

            raise
        except _FTP_CONNECTION_ERRORS as err:
            connection_is_alive = False
            logger.warning("FTP connection liveness check failed: %s", err)

        except Exception:
            if not self._closed:
                self._return_connection_to_pool(ftp)

            logger.exception("Unexpected error during FTP connection liveness check.")
            raise
        else:
            connection_is_alive = True
            logger.debug("FTP connection liveness check succeeded.")

        # The pool may close or drop this connection while the `NOOP` is running.
        self._ensure_connection_can_be_reused(ftp)

        if connection_is_alive and ping_period > 0:
            # Let the next checkout reuse this successful check until the period
            # expires.
            self._connection_check_times[ftp] = time.monotonic()

        return connection_is_alive

    async def _reconnect_connection(self, ftp: FTP) -> FTP:
        """Replaces an inactive FTP connection and preserves its pool slot."""
        loop = asyncio.get_running_loop()
        logger.debug("Replacing an inactive FTP connection.")

        try:
            self._close_connection(ftp, send_quit=False)
        except Exception:
            if not self._closed:
                self._return_connection_to_pool(ftp)

            raise

        # Keep the stale connection tracked until its replacement is ready.
        replacement_attempt = loop.run_in_executor(self._executor, self._connect)
        try:
            replacement = await asyncio.shield(replacement_attempt)
        except asyncio.CancelledError:
            replacement_attempt.add_done_callback(self._close_replacement_after_connect)

            if not self._closed:
                # Return the closed connection so the failed attempt keeps its slot.
                self._return_connection_to_pool(ftp)

            raise
        except Exception:
            if not self._closed:
                self._return_connection_to_pool(ftp)

            raise

        # Close the replacement if pool shutdown won the race with reconnection.
        if self._closed or ftp not in self._connections:
            self._close_connection(replacement, send_quit=False)

            raise RuntimeError("Connection pool is not initialized or is closed.")

        self._connections.add(replacement)
        self._connections.discard(ftp)
        self._connection_check_times.pop(ftp, None)
        if self._connection_parameters.connection_ping_period:
            # The new connection is live, so defer its first `NOOP` until the
            # period expires.
            self._connection_check_times[replacement] = time.monotonic()

        logger.debug("A stale FTP connection was replaced successfully.")

        return replacement

    def _close_replacement_after_connect(
        self,
        replacement_result: asyncio.Future[FTP],
    ) -> None:
        """Closes a replacement created after its acquisition is cancelled."""
        # The worker may finish connecting after the acquisition task is cancelled.
        if replacement_result.cancelled():
            return None

        try:
            replacement = replacement_result.result()
        except asyncio.CancelledError:
            return None

        except Exception:
            return None

        try:
            # Run blocking cleanup in a worker so it does not block the event loop.
            cleanup = self._executor.submit(
                self._close_connection, replacement, send_quit=False
            )
        except RuntimeError:
            # The executor may be shut down, so close the late result directly.
            try:
                self._close_connection(replacement, send_quit=False)
            except Exception:
                logger.exception(
                    "Failed to close an FTP connection created after cancellation."
                )

            return None

        def _report_replacement_cleanup_error(cleanup_result: Future[None]) -> None:
            """Logs errors from closing an unclaimed replacement."""
            # Report failures because the cancelled task cannot await cleanup.
            try:
                cleanup_result.result()
            except Exception:
                logger.exception(
                    "Failed to close an FTP connection created after cancellation."
                )

        cleanup.add_done_callback(_report_replacement_cleanup_error)

    def _return_connection_to_pool(self, ftp: FTP) -> None:
        """Returns a tracked connection to the pool if it is not already queued."""
        if self._closed:
            return None

        if ftp not in self._connections or ftp in self._queued_connections:
            return None

        self._pool.put_nowait(ftp)
        self._queued_connections.add(ftp)

    async def release(self, ftp: FTP) -> None:
        """Returns an FTP connection back to the pool for reuse.

        Parameters
        ----------
        ftp : FTP
            The FTP connection to be returned to the pool.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.warning(
                "The FTP connection will be closed due to a missing event loop."
            )
            self._close_connection(ftp, send_quit=False)

            return None

        if loop.is_closed():
            logger.warning(
                "The FTP connection will close because the event loop is not running."
            )
            self._close_connection(ftp, send_quit=False)

            return None

        if self._closed or getattr(self, "_pool", None) is None:
            logger.warning(
                "No active connection pool available to release the FTP connection."
            )
            self._close_connection(ftp, send_quit=False)

            return None

        if ftp not in self._connections:
            logger.warning(
                "Released FTP connection was not tracked. It will be closed."
            )
            self._close_connection(ftp, send_quit=False)

            return None

        if ftp in self._queued_connections:
            logger.warning("FTP connection was already returned to the pool.")

            return None

        try:
            await self._pool.put(ftp)
        except RuntimeError:
            if loop.is_closed() or self._closed:
                logger.warning(
                    "FTP connection closed due to event loop closing during release."
                )
                self._close_connection(ftp, send_quit=False)

                return None

            raise
        else:
            self._queued_connections.add(ftp)
            logger.debug(
                "Returned an FTP connection to the pool. The queue contains %d "
                "connections.",
                self._pool.qsize(),
            )

    @contextlib.asynccontextmanager
    async def acquire(self) -> typing.AsyncGenerator[FTP, None]:
        """Acquires an FTP connection from the pool and releases it automatically.

        Yields
        ------
        FTP
            An active FTP connection from the pool.
        """
        ftp = await self.get()
        try:
            yield ftp
        finally:
            await self.release(ftp)

    def _close_connection(self, ftp: FTP, *, send_quit: bool = True) -> None:
        """Closes an FTP connection and releases its socket resources.

        Attempts `QUIT` when enabled and possible, then closes the connection.
        Falls back to direct closure if `QUIT` fails and tolerates partial or
        already closed connections.
        """
        # This lookup tolerates `ftp.file` being absent during partial setup.
        socket_stream = getattr(ftp, "file", None)

        # This lookup tolerates `ftp.sock` being absent if `connect()` fails early.
        socket = getattr(ftp, "sock", None)

        if socket is None and socket_stream is None:
            return None

        # Attempt `QUIT` only when the FTP stream and control socket are available.
        has_active_ftp_stream = (
            socket_stream is not None
            and not getattr(socket_stream, "closed", False)
            and getattr(ftp, "file", None) is not None
        )
        should_send_quit = send_quit and socket is not None and has_active_ftp_stream

        try:
            if should_send_quit:
                logger.debug("Closing an FTP connection gracefully.")
                try:
                    ftp.quit()
                except _FTP_CLOSE_ERRORS:
                    # Fall back to closing the socket if `QUIT` cannot finish.
                    ftp.close()
            else:
                # Close directly when graceful shutdown is disabled or unavailable.
                logger.debug("Closing an FTP connection directly.")
                ftp.close()
        except _FTP_CLOSE_ERRORS as err:
            logger.exception("Unable to close the FTP connection safely.")
            endpoint = _format_endpoint(
                self._connection_parameters.host,
                self._connection_parameters.port,
            )
            raise FTPError(
                f"Failed to safely close the FTP connection to: {endpoint!s}"
            ) from err

    async def close(self) -> None:
        """Safely closes all FTP connections in the pool."""
        logger.debug("Closing the FTP connection pool.")
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # Best-effort fallback for late shutdown when the loop is already gone.
            self._closed = True

            connections: set[FTP] = set()
            pool: asyncio.Queue | None = getattr(self, "_pool", None)
            if pool is not None:
                while True:
                    try:
                        connections.add(pool.get_nowait())
                    except asyncio.QueueEmpty:
                        break

                    except Exception:
                        break

            connections.update(self._connections)
            logger.debug(
                "Closing %d FTP connections after the event loop stopped.",
                len(connections),
            )
            # Clear pool tracking after collecting its connections for cleanup.
            self._connections.clear()
            self._connection_check_times.clear()
            self._queued_connections.clear()

            for connection in connections:
                try:
                    self._close_connection(connection, send_quit=False)
                except Exception:
                    logger.exception("Failed to close an FTP connection.")

            if self._owns_executor:
                self._executor.shutdown()
                self._executor_shutdown = True

            return None

        self._ensure_lock()

        if getattr(self, "_pool", None) is None:
            logger.error("There is no active connection pool available to close.")
            raise RuntimeError(
                "The connection pool is either inactive or previously closed."
            )

        async with self._lock:
            if self._closed:
                await self._shutdown_executor()

                return None

            # Mark closed immediately to stop new gets.
            self._closed = True
            for task in self._tasks_waiting_for_connection:
                task.cancel()

            # Empty the pool to retrieve all currently idle connections.
            connections = set()
            while True:
                try:
                    connections.add(self._pool.get_nowait())
                except asyncio.QueueEmpty:
                    break

            # Include checked-out connections so shutdown closes them too.
            connections.update(self._connections)
            logger.debug("Closing %d FTP connections in the pool.", len(connections))

            # Clear pool tracking after collecting its connections for cleanup.
            self._connections.clear()
            self._connection_check_times.clear()
            self._queued_connections.clear()

            # Provide a resilient close wrapper that absorbs errors so cleanup
            # continues uninterrupted.
            def _close(ftp: FTP) -> None:
                try:
                    self._close_connection(ftp, send_quit=False)
                except Exception:
                    logger.exception("Failed to close an FTP connection.")

            try:
                if connections:
                    # Run blocking connection closes in executor threads.
                    tasks = [
                        loop.run_in_executor(self._executor, _close, connection)
                        for connection in connections
                    ]
                    close_task = asyncio.gather(*tasks)
                    try:
                        # Shield the close operation so cancellation does not stop the
                        # cleanup.
                        await asyncio.shield(close_task)
                    except asyncio.CancelledError:
                        # Finish closing every connection before propagating
                        # cancellation.
                        await close_task

                        raise

                logger.debug(
                    "All FTP connections in the pool and tracked set have been closed."
                )
            finally:
                await self._shutdown_executor()
