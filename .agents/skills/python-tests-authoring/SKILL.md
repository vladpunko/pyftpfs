---
name: python-tests-authoring
description: Write, rename, or update pytest tests for the `pyftpfs` codebase.
compatibility: universal
---

# Python Tests Authoring

## Overview
Create and maintain pytest coverage for the `pyftpfs` codebase, following project conventions for test naming, logging assertions, and error messages.
When active, work **only within the `tests/` directory**. Do **not modify application or source code** outside the test suite.

## Agent Interface
- Display name: Python Tests Authoring
- Short description: Python pytest test authoring guide
- Default prompt: Use this skill when creating, renaming, or updating `pyftpfs` tests. Follow project-specific conventions for naming, caplog usage, mock naming, and error messages, and run `make tests` when requested.

## Workflow
1. Inspect the implementation paths in `src/pyftpfs` that the tests should cover.
2. Enumerate branches and error paths, then design tests for each branch.
3. Apply project conventions (naming, caplog, mocks, error messages).
4. Run `black` and `isort` on the `tests/` folder after writing or updating tests.
5. Run `make tests` when requested and fix any failures.

## Conventions
- Structure tests using AAA (Arrange, Act, Assert).
- Use descriptive test names with no abbreviations.
- Keep tests easy to understand and human-readable: use clear variable names and avoid abbreviations.
- Use clear, descriptive exception messages in tests (avoid "boom", "error", etc.).
- For exceptions, assert both the raised error message and the logged message through the `caplog` fixture.
- When using `caplog` in a test, call its `at_level` method with the logger name `pyftpfs` as the final argument.
- When asserting `caplog` messages, assign `message = "..."` and put the `assert` on the next line (no blank line between them).
- Treat each `message` + `assert message` pair as a block.
- Separate each message block from the code above and below with a blank line.
- For formatted messages, store the original format string in the `message` variable, then call `.format(...)` when constructing the expected value.
- Pattern example:
```python
message = "Unsupported value: {0!r}".format(value)
assert expected in str(error.value)
```
or
```python
message = "Unsupported value: {0!r}"
message.format(value)
assert expected in str(error.value)
```
- All mock variables must use the `_mock` suffix.
- Prefer pytest's `tmp_path` fixture for temporary directories.
- Use `pathlib` for path construction and manipulation.
- Use `pathlib.Path` for local paths and POSIX strings or supported `os.PathLike[str]` values for remote FTP paths.
- Pass `encoding="utf-8"` whenever tests call the `write_text` or `read_text` methods.
- Keep tests free of typing annotations.
- Keep lines within 88 characters.
- Follow all Python best practices in test code.
- Match path formatting to source logs by using `%s` or `!s` after a final colon, and `%r` or `!r` when a path is embedded in a sentence.
- Keep backtick-wrapped words away from sentence boundaries, adjacent punctuation, and line breaks because they reduce readability.
- Enclose technical terms, identifiers, symbols, and commands in backticks in code comments.

## Patterns
- Align expected strings with actual logger messages in source code.
- Mark asynchronous tests with `@pytest.mark.asyncio` when using pytest-asyncio.
- Use `mocker.AsyncMock` for async methods and async attribute patches.
- Use helper async iterator drainers when testing async generators.
- If a test exercises FTP operations, consider using the `ftp_server` fixture.
- If a test exercises filesystem operations, consider using the `filesystem_without_root` fixture.
- Test `FTPPoolExecutor` connection acquisition, release, health checks, reconnection, and shutdown independently from filesystem traversal.
- Connection-liveness tests should cover disabled, zero, and positive values for the `connection_ping_period` option, with bounded waits that expose hangs.
- Listing-mode tests should cover the default working-directory mode and direct mode with `with_cwd` disabled, using bounded waits for failed listings.

## Failure and Hang Coverage
- Hang detection has priority around connection acquisition, directory listing, worker coordination, cancellation, and shutdown.
- Test server disconnects during listing and walking.
- Test failed connection acquisition before a worker starts directory processing.
- Test worker exceptions while the output queue is full.
- Test queue waits, pool close, executor shutdown, and iterator cancellation with explicit timeouts.
- Test cancellation while a health check or replacement connection is in flight.
- Ensure failed or cancelled operations return or close every FTP connection and never leave a task waiting forever.

## Quality Checks
- Keep tests deterministic and minimal: avoid unnecessary filesystem work.
- When a test expects logging, assert the exact message substring in the `caplog.text` value.
- When a test should not log, assert that the `caplog.text` value is empty.
- Run focused tests first, then run `make tests` for changes that affect shared pool, FTP, or filesystem behavior.
