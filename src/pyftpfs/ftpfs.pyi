# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2025-10-25

import dataclasses
import enum
import os
import typing
from concurrent.futures import ThreadPoolExecutor

from pyftpfs.connection_parameters import ConnectionParameters

__all__: list[str] = ["FTPEntryType", "FTPPath", "FTPFileSystem"]

class FTPEntryType(int, enum.Enum):
    DIRECTORY = 0
    FILE = 1
    SYMLINK = 2

@dataclasses.dataclass(frozen=True, slots=True)
class FTPPath(os.PathLike[str]):
    entry_path: str
    entry_type: FTPEntryType
    size_bytes: int = 0
    def __fspath__(self) -> str: ...
    def __str__(self) -> str: ...
    def __repr__(self) -> str: ...
    @property
    def name(self) -> str: ...
    def is_dir(self) -> bool: ...
    def is_file(self) -> bool: ...
    def is_symlink(self) -> bool: ...

class FTPFileSystem:
    def __init__(
        self,
        connection_parameters: ConnectionParameters,
        *,
        executor: ThreadPoolExecutor | None = None,
    ) -> None: ...
    async def __aenter__(self) -> FTPFileSystem: ...
    async def __aexit__(self, *args: typing.Any, **kwargs: typing.Any) -> None: ...
    def listdir(
        self, path: str | os.PathLike[str], *, with_cwd: bool = True
    ) -> typing.AsyncGenerator[FTPPath, None]: ...
    def walk(
        self, path: str | os.PathLike[str], *, with_cwd: bool = True
    ) -> typing.AsyncGenerator[tuple[str, FTPPath], None]: ...
    @typing.overload
    async def makedirs(self, path: str | os.PathLike[str]) -> None: ...
    @typing.overload
    async def makedirs(
        self, paths: typing.Iterable[str | os.PathLike[str]]
    ) -> None: ...
    async def rm(self, path: str | os.PathLike[str]) -> None: ...
    async def rmtree(
        self, path: str | os.PathLike[str], *, check_symlinks: bool = True
    ) -> None: ...
    async def rmtree2(
        self, path: str | os.PathLike[str], *, check_symlinks: bool = True
    ) -> None: ...
