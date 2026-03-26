# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2026-03-06

import collections.abc
import contextlib
import functools
import logging
import os
import typing
from concurrent.futures import ThreadPoolExecutor

from pyftpkit.loader_settings import LoaderSettings

__all__ = ["FTPLoader"]

logger = logging.getLogger("pyftpkit")


class FTPLoader:
    """Asynchronous FTP loader for concurrent uploads and downloads."""

    def __init__(self, loader_settings: LoaderSettings) -> None:
        self._loader_settings = loader_settings

        # Thread pool executor shared across all related classes to ensure a single
        # pool of threads is used and prevent unexpected resource leaks.
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, self._loader_settings.connection_parameters.max_workers)
        )

    async def __aenter__(self) -> "FTPLoader":
        return self

    async def __aexit__(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        self.close()

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()

    def close(self) -> None:
        """Releases any resources utilized by this loader."""
        self._executor.shutdown(wait=True)

    async def _download(
        self,
        src: str | os.PathLike | typing.Iterable[str | os.PathLike],
        dst: str | os.PathLike | typing.Iterable[str | os.PathLike],
    ) -> None:
        pass

    async def _upload(
        self,
        src: str | os.PathLike | typing.Iterable[str | os.PathLike],
        dst: str | os.PathLike | typing.Iterable[str | os.PathLike],
    ) -> None:
        pass

    @functools.singledispatchmethod
    async def download(
        self,
        src: typing.Any,
        dst: typing.Any,
        /,
    ) -> list[tuple[str, Exception]]:
        """Downloads data from remote FTP paths to local destinations.

        Parameters
        ----------
        src : str or os.PathLike or Iterable[str] or Iterable[os.PathLike]
            Source path(s) on the remote FTP server.

        dst : str or os.PathLike or Iterable[str] or Iterable[os.PathLike]
            Local destination path(s).

        Returns
        -------
        list[tuple[str, Exception]]
            Transfer errors as (path, exception) tuples.

        Raises
        ------
        TypeError
            If unsupported argument types are provided.

        RuntimeError
            If resolver mapping rules are violated for the provided paths.
        """
        logger.error("Unsupported type passed to download.")
        raise TypeError(
            "Invalid type passed to download."
            "\nSource has type: {0!s}"
            "\nDestination has type: {1!s}".format(
                type(src).__name__,
                type(dst).__name__,
            )
        )

    @download.register(os.PathLike)
    @download.register(str)
    async def _(
        self,
        src: str | os.PathLike,
        dst: str | os.PathLike,
        /,
    ) -> list[tuple[str, Exception]]:
        """Downloads a single file from the FTP server."""
        return await self._download([src], [dst])

    @download.register(collections.abc.Iterable)
    async def _(
        self,
        src: typing.Iterable[str | os.PathLike],
        dst: str | os.PathLike | typing.Iterable[str | os.PathLike],
        /,
    ) -> list[tuple[str, Exception]]:
        """Downloads one or more files from the FTP server in batch mode."""
        return await self._download(src, dst)

    @functools.singledispatchmethod
    async def upload(
        self,
        src: typing.Any,
        dst: typing.Any,
        /,
    ) -> list[tuple[str, Exception]]:
        """Uploads local sources to remote FTP destinations.

        Parameters
        ----------
        src : str or os.PathLike or Iterable[str] or Iterable[os.PathLike]
            Source file(s) or directory(s) to upload.

        dst : str or os.PathLike or Iterable[str] or Iterable[os.PathLike]
            Destination path(s).

        Returns
        -------
        list[tuple[str, Exception]]
            Transfer errors as (path, exception) tuples.

        Raises
        ------
        TypeError
            If unsupported argument types are provided.

        RuntimeError
            If resolver mapping rules are violated for the provided paths.
        """
        logger.error("Unsupported type passed to upload.")
        raise TypeError(
            "Invalid type passed to upload."
            "\nSource has type: {0!s}"
            "\nDestination has type: {1!s}".format(
                type(src).__name__,
                type(dst).__name__,
            )
        )

    @upload.register(os.PathLike)
    @upload.register(str)
    async def _(
        self,
        src: str | os.PathLike,
        dst: str | os.PathLike,
        /,
    ) -> list[tuple[str, Exception]]:
        """Asynchronously uploads a single file to the specified destination."""
        return await self._upload([src], [dst])

    @upload.register(collections.abc.Iterable)
    async def _(
        self,
        src: typing.Iterable[str | os.PathLike],
        dst: str | os.PathLike | typing.Iterable[str | os.PathLike],
        /,
    ) -> list[tuple[str, Exception]]:
        """Asynchronously uploads multiple files or directories."""
        return await self._upload(src, dst)
