# pyftpfs

![hooks](https://github.com/vladpunko/pyftpfs/actions/workflows/hooks.yml/badge.svg)
![tests](https://github.com/vladpunko/pyftpfs/actions/workflows/tests.yml/badge.svg)

Asynchronous library for FTP filesystem operations.

<p align="center">
  <a href="https://github.com/vladpunko/pyftpfs">
    <img
      src="https://raw.githubusercontent.com/vladpunko/pyftpfs/master/.github/pyftpfs.webp"
      alt="pyftpfs"
      width="720"
    >
  </a>
</p>

## Installation

```bash
python -m pip install pyftpfs
```

## Usage

- If you want to list all files and directories for one path, use
  [listdir](https://github.com/vladpunko/pyftpfs/blob/master/examples/listdir.py)
  to **read** its contents.
- If you want to traverse a directory tree quickly, use
  [walk](https://github.com/vladpunko/pyftpfs/blob/master/examples/walk.py)
  to **visit** its entries.
- If you want to create one or more directory trees, use
  [makedirs](https://github.com/vladpunko/pyftpfs/blob/master/examples/makedirs.py)
  to **create** their missing parents.
- If you want to remove one file, use
  [rm](https://github.com/vladpunko/pyftpfs/blob/master/examples/rm.py)
  to **delete** it.
- If you want to remove a directory tree, use
  [rmtree](https://github.com/vladpunko/pyftpfs/blob/master/examples/rmtree.py)
  to **delete** it recursively.
- If you want to remove a large directory tree faster, use
  [rmtree2](https://github.com/vladpunko/pyftpfs/blob/master/examples/rmtree.py)
  for concurrent traversal.

Copy the [dotenv](https://github.com/vladpunko/pyftpfs/blob/master/examples/.env) file
and fill in the server credentials before running these commands.

> WARNING: It is important to note that FTP paths must be absolute and start
> from the root. Include a trailing slash for directory paths to distinguish
> them from file paths. Filesystem methods also accept path-like values.

Keep `FTPFileSystem` inside an asynchronous context manager so its connections and
worker threads are released after the operation. Close a `listdir` or `walk` iterator
with `aclose` when you stop consuming it early.

## Connection pool

Keep the connection pool size reasonable. Each FTP session opens a control
socket, and each directory listing opens a data socket. After closing, the
operating system keeps sockets in `TIME_WAIT` before reusing their ports. A large
pool or rapid reconnects can therefore **exhaust ephemeral** ports.
The `connection_ping_period` setting controls how often the pool checks session
liveness. Set it to `None` to disable these checks.

## Removing trees

The `rmtree` method uses one connection and keeps memory usage low.
The `rmtree2` method traverses concurrently and can be faster for large trees, but uses
more memory. Both methods check path components for symbolic links by default.
Set `check_symlinks` to `False` only for trusted paths.

## Listing mode

The default listing mode changes the FTP working directory before requesting
the listing. Use direct listing mode only when the server supports
the FTP `LIST` command with absolute paths:

```python
async for entry in filesystem.listdir("/data", with_cwd=False):
    print(entry.entry_path)
```

Check the server with several directories before enabling it:

```text
LIST -a /
LIST -a /data
LIST -a /data/archive
```

Direct listing does not fall back to the default mode when it fails. The parser
expects Unix-style listings, and server settings may still hide entries.

## Benchmark

These results come from one recursive walk of the *Debian* `/pub/linux/debian/debian/dists/bookworm/contrib` tree on the anonymous `ftp.gwdg.de` server.
Every implementation found **410** entries and **96** directories.
The primary `pyftpfs` run used four connections and direct listing mode.

The main comparison measures recursive traversal available **out of the box**, without application-level schedulers, pools, or wrapper code.

| Implementation | Time | Traversal |
| --- | ---: | --- |
| `pyftpfs` | 4.59 s | Four-connection direct `LIST -a` walk |
| `pyftpfs` | 16.28 s | One-connection direct `LIST -a` walk |
| `pycurl.CurlMulti` | 17.43 s | Four-handle recursive `LIST -a` walker |
| `ftplib` | 20.23 s | One-connection recursive `LIST -a` walk |
| `aioftp` | 40.26 s | One-client recursive `Client.list` traversal |
| `fsspec` | 40.82 s | Recursive `ls` calls through one FTP session |
| `pycurl` | 87.87 s | Custom serial recursive `LIST -a` walker |

These measurements describe one server and one network path, so they **do not establish** *a universal ranking*.
The `pycurl` rows use custom recursive walkers because the library does not provide built-in filesystem traversal.
The main comparison covers ready-to-use traversal APIs.
Each implementation was measured **in 10 runs**, and the table reports the arithmetic mean.
The benchmark focuses on **deeply nested directory trees**, the primary workload targeted by the `pyftpfs` package.
The times depend on the server and network conditions, so this is one reproducible snapshot rather than an absolute ranking.

## For coding agents

Read [llms.txt](https://github.com/vladpunko/pyftpfs/blob/master/src/pyftpfs/llms.txt) before using this package.

## Contributing

Pull requests are welcome.
Please open an issue first to discuss what should be changed.

Please make sure to update tests as appropriate.

```bash
# Step -- 1.
python3 -m venv .venv && source ./.venv/bin/activate && pip install pre-commit tox

# Step -- 2.
pre-commit install --config .githooks.yml

# Step -- 3.
tox && tox -e lint
```

## License

[MIT](https://choosealicense.com/licenses/mit/)
