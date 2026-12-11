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
    )
    print(connection_parameters.model_dump_json(indent=2))

    async with FTPFileSystem(connection_parameters=connection_parameters) as ftpfs:
        await ftpfs.rmtree("/1")
        await ftpfs.rmtree("/2")

        # Concurrent traversal can reduce the time required to remove a large
        # directory tree.
        await ftpfs.rmtree2("/3")


if __name__ == "__main__":
    asyncio.run(main())
