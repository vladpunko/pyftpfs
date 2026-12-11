# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2025-10-05

"""Asynchronous FTP filesystem library.

Before using this package, coding agents should read the bundled `llms.txt` guide.
The guide is included in the installed package as the `pyftpfs/llms.txt` resource file.
"""

from pyftpfs import logger_wrapper

# Connection settings used to configure FTP server access.
from pyftpfs.connection_parameters import ConnectionParameters, Credentials

# Exceptions callers can catch when FTP operations or paths fail.
from pyftpfs.exceptions import FTPError, FTPPathError, FTPPathNotAbsoluteError

# Core filesystem client, remote paths, and entry types.
from pyftpfs.ftpfs import FTPEntryType, FTPFileSystem, FTPPath

# Reusable FTP connection pool for managing concurrent sessions.
from pyftpfs.pool import FTPPoolExecutor

__version__ = "0.1.0"

__all__ = [
    "ConnectionParameters",
    "Credentials",
    "FTPEntryType",
    "FTPError",
    "FTPFileSystem",
    "FTPPath",
    "FTPPathError",
    "FTPPathNotAbsoluteError",
    # ---
    "FTPPoolExecutor",
]

logger_wrapper.setup()
