# -*- coding: utf-8 -*-

# Created by: Vladislav Punko <iam.vlad.punko@gmail.com>
# Created date: 2025-10-05

from pyftpfs import logger_wrapper

# Connection settings used to configure FTP server access.
from pyftpfs.connection_parameters import ConnectionParameters, Credentials

# Exceptions callers can catch when FTP operations or paths fail.
from pyftpfs.exceptions import FTPError, FTPPathError, FTPPathNotAbsoluteError

# Core filesystem client, remote paths, and entry types.
from pyftpfs.ftpfs import FTPEntryType, FTPFileSystem, FTPPath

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
]

# Configure package logging when pyftpfs is imported.
logger_wrapper.setup()
