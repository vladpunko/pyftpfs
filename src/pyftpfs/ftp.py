# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2025-10-05

import ftplib
import logging
import socket
import typing

__all__ = ["FTP"]

logger = logging.getLogger("pyftpfs")

_BUFFER_SIZE: typing.Final[int] = 1024 * 1024  # 1 MiB


def _set_socket_options(sock: socket.socket) -> None:
    """Apply socket options to the FTP control socket.

    Parameters
    ----------
    sock : socket.socket
        FTP control socket to configure.
    """
    # Lower latency for small commands.
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    # Enable TCP keepalive probes managed by the operating system.
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)


class FTP(ftplib.FTP):
    """FTP client with socket tuning and absolute-listing support."""

    # Record whether this connection has switched to binary mode.
    _is_binary_mode_active: bool = False

    def _send_cmd_with_type_cache(
        self, cmd: str, func: typing.Callable[[str], str]
    ) -> str:
        """Send commands while reusing the confirmed binary mode."""
        command = cmd.upper().strip()
        if not command.startswith("TYPE "):
            return func(cmd)

        # Reuse the cached success instead of sending `TYPE I` again.
        if command == "TYPE I" and self._is_binary_mode_active:
            logger.debug("Reusing the cached binary transfer mode response.")
            return "200 Binary transfer mode is active"

        self._is_binary_mode_active = False
        res = func(cmd)
        self._is_binary_mode_active = command == "TYPE I" and res.startswith("2")
        if command == "TYPE I":
            logger.debug(
                "Binary transfer mode cache %s.",
                "enabled" if self._is_binary_mode_active else "not enabled",
            )

        return res

    def sendcmd(self, cmd: str) -> str:
        """Wrap the base command method with a speed optimization.

        Repeated `TYPE I` commands are skipped while binary mode remains active
        on this connection. Other `TYPE` commands clear the cached state before
        they are sent.

        Parameters
        ----------
        cmd : str
            FTP command to send.

        Returns
        -------
        str
            Server response or local success response if binary mode is active.
        """
        return self._send_cmd_with_type_cache(cmd, super().sendcmd)

    def voidcmd(self, cmd: str) -> str:
        """Wrap the base method to optimize repeated transfer mode commands.

        When binary mode is active, repeated `TYPE I` requests use the cached
        success response. Other transfer type requests invalidate the cache
        before they are sent.

        Parameters
        ----------
        cmd : str
            FTP command to send.

        Returns
        -------
        str
            Server response after a successful command, or cached success
            response when binary mode is active.
        """
        return self._send_cmd_with_type_cache(cmd, super().voidcmd)

    def listdir(
        self, path: str | None, callback: typing.Callable[[bytes], typing.Any]
    ) -> str:
        """Request a directory listing that includes hidden entries.

        If no path is provided, the current directory is listed. Otherwise, the
        supplied path is sent with the `LIST -a` command. Nearly all FTP servers
        support the `LIST` command. Adding `-a` to the `LIST` command requests
        hidden entries. Server settings may still exclude them. The callback
        receives each listing block as bytes without parsing.

        Parameters
        ----------
        path : str or None
            Remote directory to list, or `None` to list the current directory.

        callback : typing.Callable[[bytes], typing.Any]
            Function that receives each block of listing data.

        Returns
        -------
        str
            Final FTP response after the listing transfer completes.
        """
        command = "LIST -a"
        if path is not None:
            command += " {0!s}".format(path)

        logger.debug("Requesting an FTP directory listing for: %s", path)

        return self.retrbinary(command, callback)

    def transfercmd(
        self, cmd: str, rest: int | str | None = None
    ) -> socket.socket:
        """Open an FTP data connection for a transfer.

        The base method opens the data connection. For `LIST` commands, this
        method sets the configured receive buffer for large directory listings.
        Other commands retain their default buffer.

        Parameters
        ----------
        cmd : str
            FTP transfer command to send.

        rest : int or str, optional
            Marker sent with `REST` to resume a transfer.

        Returns
        -------
        socket.socket
            Connected data socket for the transfer.
        """
        connection = super().transfercmd(cmd, rest)
        if cmd.upper().startswith("LIST"):
            try:
                connection.setsockopt(
                    socket.SOL_SOCKET, socket.SO_RCVBUF, _BUFFER_SIZE
                )
                logger.debug("Configured the FTP listing socket receive buffer.")
            except OSError as err:
                # Keep the listing usable when the requested buffer is unavailable.
                logger.debug(
                    "Could not configure the FTP listing socket receive buffer: %s",
                    err,
                )

        return connection

    def connect(
        self,
        host: str = "",
        port: int = 0,
        timeout: float = -999,
        source_address: tuple[str, int] | None = None,
    ) -> str:
        """Establishes a new connection and applies the socket configuration.

        Parameters
        ----------
        host : str
            Host name for a connection.

        port : int, default=0 (no port is used)
            Port number for a connection.

        timeout : float, default=-999
            Connection timeout in seconds.

        source_address : tuple[str, int], optional
            Source address for the socket to bind to before connecting.

        Returns
        -------
        str
            Server welcome message.
        """
        self._is_binary_mode_active = False  # clear cached mode before reconnecting
        logger.debug("Connecting to FTP server %s:%s.", host, port)

        # Let the base class establish the connection and read the welcome message.
        welcome = super().connect(host, port, timeout, source_address)

        if hasattr(self, "sock") and self.sock:
            _set_socket_options(self.sock)
            logger.debug(
                "Configured the FTP control socket for low-latency commands and "
                "keepalive probes."
            )

        return welcome
