# M7 — Plugin Sandboxing

Status: **implemented** (subprocess isolation for parsers,
processors, and exporters; `--sandbox` CLI flag).

## Scope

Opt-in resource isolation for plugin execution. UDR plugins are
Python callables; the strongest honest isolation available in pure
stdlib is a child process with wall-clock and memory limits.

## API

`udr_core.sandbox`:

- `SandboxPolicy` (`extra="forbid"`):
  - `enabled: bool = True`
  - `timeout_seconds: float = 30` (wall-clock; child terminated past it)
  - `max_memory_mb: int | None` — address-space allowance *above the
    child's baseline* `VmSize` (avoids false failures from interpreter
    overhead)
  - `max_result_bytes: int | None` — pickled result cap
- `run_sandboxed(fn, args, kwargs, *, policy)` — returns `fn`'s result;
  re-raises the callable's own exceptions unchanged; raises
  `SandboxError` for infrastructure failures.
- `SandboxError` codes: `sandbox-timeout`, `sandbox-memory`,
  `sandbox-crash`, `sandbox-result-too-large`, `sandbox-unavailable`.
- `coerce_policy(None | mapping | SandboxPolicy)` — `None` → disabled
  (sandboxing is strictly opt-in).

## Mechanism

`multiprocessing` child (`fork` preferred, default context
fallback). The child applies `RLIMIT_CPU` (timeout + grace) and
`RLIMIT_AS` (baseline `VmSize` + `max_memory_mb`, read from
`/proc/self/status`), invokes `fn`, and returns a pickled tagged
payload through a `Pipe`. The parent polls the pipe while joining;
expiry → `terminate()` → `sandbox-timeout`. `resource` limits are
skipped silently on platforms without it (e.g. Windows).

Under `spawn` (non-fork platforms), `fn` and args must be picklable —
documented limitation; built-in plugins are picklable.

## Registry integration

All three registries accept `sandbox=` (policy or mapping):

- `ParserRegistry.parse(..., sandbox=...)` — source is read into
  memory and parsed in the child via `_parse_bytes`. Sandbox errors
  map to `ParseError` with the sandbox code, `phase="parse"`.
- `ProcessorRegistry.process(..., sandbox=...)` —
  `processor.process` runs in the child; `SandboxError` maps to
  `ProcessorError` preserving the code.
- `ExporterRegistry.export(..., sandbox=...)` — the exporter writes
  to an in-memory buffer in the child (`_export_to_bytes`); the parent
  writes the returned bytes to the real destination, so
  `BinaryIO` destinations never cross the process boundary.

Plugin exceptions propagate unchanged through the pipe and keep the
existing error mapping (`processor-error`, `exporter-error`,
`parser-error`).

## CLI

- `udr-convert --sandbox '{"timeout_seconds": 30}'` — applies to both
  parsing and `--process`.
- `udr-export --sandbox ...` — applies to the export step.

Both accept `@path/to/file.json` like the other JSON options.

## Honest limitations

- **Not a security boundary.** A forked child shares the parent's
  address space snapshot and can still read files/env vars the parent
  can; there is no seccomp/netns/filesystem isolation. It bounds
  *resource exhaustion* (CPU, memory, wall-clock, result size), not
  malicious access.
- Parser sandboxing buffers the whole source in memory.
- Per-page/per-item sandboxing is not provided; the unit is one
  plugin invocation.
- Pickled results must round-trip; exotic return types may fail with
  `sandbox-crash`.

## Verification

- 21 tests in `tests/test_sandbox.py`: policy validation, passthrough,
  timeout (sleep loop → `sandbox-timeout`), real memory exhaustion
  (`RLIMIT_AS` → `sandbox-memory`), `os._exit` crash, plugin exception
  re-raise, oversized result, and registry integration for all three
  plugin types including the `pdf` exporter under sandbox.
- Suite: **498 tests pass**; `ruff check .` clean;
  `mypy src/udr_core` clean (94 files).
- CLI smoke: `udr-convert --sandbox` and `udr-export --sandbox`
  verified end-to-end.
