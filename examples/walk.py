#!/usr/bin/env python3

# -*- coding: utf-8 -*-

# Copyright 2025 (c) Vladislav Punko <iam.vlad.punko@gmail.com>

import asyncio

from pyftpfs import ConnectionParameters, FTPFileSystem


async def main() -> None:
    connection_parameters = ConnectionParameters(
        host="127.0.0.1",
        port=21,
        credentials={
            "username": "test",
            "password": "test",
        },
        # Seconds allowed for each blocking FTP operation.
        timeout=30,
        # Seconds between connection health checks.
        connection_ping_period=30.0,
        # Maximum number of simultaneous FTP connections.
        max_connections=10,
        # Maximum number of queued walk directories.
        max_queues_size=100_000,
        # Maximum number of worker threads for FTP operations.
        max_workers=20,
    )
    print(connection_parameters.model_dump_json(indent=2))

    async with FTPFileSystem(connection_parameters=connection_parameters) as ftpfs:
        # Keep `with_cwd=True` unless the server accepts absolute `LIST -a` paths.
        async for current_path, entry in ftpfs.walk("/", with_cwd=True):
            print(current_path, entry.entry_path, entry.entry_type)


if __name__ == "__main__":
    asyncio.run(main())
