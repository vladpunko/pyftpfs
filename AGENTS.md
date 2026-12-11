# Rules

- Treat `pyftpfs` as an asynchronous FTP filesystem library and prioritize correctness.
- Aim for maximum safe performance with robust behavior and code that is easy to read and understand.
- Prevent hangs, leaked FTP connections, leaked sockets, and unfinished worker tasks.
- Read `.agents/skills/python/SKILL.md` before changing Python package code.
- Read `.agents/skills/python-tests-authoring/SKILL.md` before changing tests.
- Apply every relevant rule from the selected skill during the task.
- Preserve public behavior, exact log messages, exception types, and path validation rules.
- Preserve default behavior unless the user explicitly requests a change.
- Follow the existing project style in code, tests, comments, and documentation.
- Add concise comments where control flow, ownership, failure handling, or invariants are not obvious.
- Follow TDD for bug fixes by adding a failing regression test before changing implementation code.
- Test cancellation, server disconnects, failed connection acquisition, worker errors, queue saturation, and shutdown paths.
- Do not weaken tests, coverage checks, or timeout assertions to make a change pass.
- Update `.pyi` stubs when a public Python API changes.
- Keep changes focused and preserve the existing project style.
- Do not commit or push changes unless the user explicitly requests it.

# Workflow

- Before non-trivial work, create a checkpoint plan and show it to the user.
- Execute the plan in order and mark completed checkpoints with `[x]` in progress updates.
- Strike through completed checkpoints with `~~` so progress remains easy to scan.
- Report the current checkpoint and status before each step, then update the checklist when it completes.
- Revisit the plan when new findings change the scope or priority.

# Skills

- Use `.agents/skills/python/SKILL.md` for Python implementation and refactoring work.
- Use `.agents/skills/python-tests-authoring/SKILL.md` for pytest test authoring and maintenance.
- When a change affects both implementation and tests, read and follow both skills.

# Checks

- Run `black` and `isort` on touched Python files.
- Run focused tests before the full suite when debugging a change.
- Run `make tests` when tests are requested or shared FTP, pool, or filesystem behavior changes.
- Run `make lint` before handing off Python or test changes.
- Run `git diff --check` before committing.
- Keep commits atomic and include only the files requested by the user.
