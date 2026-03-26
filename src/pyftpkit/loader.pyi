# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2026-03-06

import os
import typing

from pyftpkit.loader_settings import LoaderSettings

__all__: list[str] = ["FTPLoader"]

class FTPLoader:
    def __init__(self, loader_settings: LoaderSettings) -> None: ...
    async def __aenter__(self) -> FTPLoader: ...
    async def __aexit__(self, *args: typing.Any, **kwargs: typing.Any) -> None: ...
    def __del__(self) -> None: ...
    def close(self) -> None: ...
    @typing.overload
    async def download(
        self,
        src: typing.Any,
        dst: typing.Any,
        /,
    ) -> list[tuple[str, Exception]]: ...
    @typing.overload
    async def download(
        self,
        src: str | os.PathLike,
        dst: str | os.PathLike,
        /,
    ) -> list[tuple[str, Exception]]: ...
    @typing.overload
    async def download(
        self,
        src: typing.Iterable[str | os.PathLike],
        dst: str | os.PathLike | typing.Iterable[str | os.PathLike],
        /,
    ) -> list[tuple[str, Exception]]: ...
    @typing.overload
    async def upload(
        self,
        src: typing.Any,
        dst: typing.Any,
        /,
    ) -> list[tuple[str, Exception]]: ...
    @typing.overload
    async def upload(
        self,
        src: str | os.PathLike,
        dst: str | os.PathLike,
        /,
    ) -> list[tuple[str, Exception]]: ...
    @typing.overload
    async def upload(
        self,
        src: typing.Iterable[str | os.PathLike],
        dst: str | os.PathLike | typing.Iterable[str | os.PathLike],
        /,
    ) -> list[tuple[str, Exception]]: ...
