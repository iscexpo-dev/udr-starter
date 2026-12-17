# Copyright (c) KhulnaSoft, Ltd. All rights reserved.
# Licensed under the MIT License.
"""Subprocess sandbox for plugin execution (M7).

``run_sandboxed`` executes a callable in a child process with:

- a wall-clock timeout (``join`` polling + ``terminate``),
- an optional address-space memory cap (``RLIMIT_AS`` set to the
  child's baseline ``VmSize`` + ``max_memory_mb`` allowance),
- result size capping before the pickled payload crosses the pipe.

The child applies limits then invokes ``fn(*args, **kwargs)``; the
result (or exception) is pickled back through a ``Pipe``. Plugin
exceptions are re-raised in the parent unchanged so registries keep
their existing error mapping; infrastructure failures raise
``SandboxError`` with structured codes.

Platform notes: POSIX ``fork`` is preferred (no pickling of ``fn``
needed); ``spawn`` works when ``fn`` and args are picklable. Memory
limits require ``resource`` (Unix); they are skipped silently on
platforms without it.

Security model: this is *resource isolation*, not a security boundary.
The child shares the parent's filesystem, network, and credentials —
a malicious callable is not contained. ``max_memory_mb`` is
best-effort (``RLIMIT_AS`` where supported). For untrusted code, use
OS-level isolation (container/VM/seccomp) around the whole process.
"""

from __future__ import annotations

import multiprocessing
import pickle
import time
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel, Field


class SandboxPolicy(BaseModel):
    """Resource limits for sandboxed plugin execution."""

    model_config = {"extra": "forbid"}

    enabled: bool = True
    """When false, ``run_sandboxed`` calls ``fn`` inline."""

    timeout_seconds: float = Field(default=30.0, gt=0, le=3600)
    """Wall-clock budget; the child is terminated past it."""

    max_memory_mb: int | None = Field(default=None, gt=0)
    """Address-space allowance *above the child's baseline*; ``None``
    disables the memory cap."""

    max_result_bytes: int | None = Field(default=None, gt=0)
    """Maximum pickled result size; larger results fail with
    ``sandbox-result-too-large``."""


class SandboxError(Exception):
    """Structured sandbox infrastructure failure."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def coerce_policy(
    policy: SandboxPolicy | Mapping[str, Any] | None,
) -> SandboxPolicy:
    """Normalize ``None``/mapping/``SandboxPolicy`` to a policy."""
    if policy is None:
        return SandboxPolicy(enabled=False)
    if isinstance(policy, SandboxPolicy):
        return policy
    return SandboxPolicy.model_validate(dict(policy))


def _vm_size_bytes() -> int | None:
    """Current process virtual size from ``/proc/self/status``."""
    try:
        with open("/proc/self/status", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("VmSize:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _apply_limits(policy: SandboxPolicy) -> None:
    """Child-side resource limits; best-effort, never fatal."""
    try:
        import resource
    except ImportError:
        return
    cpu = int(policy.timeout_seconds) + 10
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 5))
    except (OSError, ValueError):
        pass
    if policy.max_memory_mb is not None:
        baseline = _vm_size_bytes()
        if baseline is not None:
            limit = baseline + policy.max_memory_mb * 1024 * 1024
            try:
                resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
            except (OSError, ValueError):
                pass


def _send(conn: Any, payload: dict[str, Any]) -> None:
    try:
        blob = pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:
        blob = pickle.dumps(
            {"tag": "crash", "info": "result could not be pickled"}
        )
    try:
        conn.send(blob)
    except (OSError, EOFError):
        pass


def _child_main(
    conn: Any,
    fn: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    policy: SandboxPolicy,
) -> None:
    """Child entry point: apply limits, run ``fn``, report payload."""
    try:
        _apply_limits(policy)
        result = fn(*args, **kwargs)
        payload: dict[str, Any] = {"tag": "ok", "result": result}
        blob = pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL)
        if (
            policy.max_result_bytes is not None
            and len(blob) > policy.max_result_bytes
        ):
            payload = {"tag": "too-large", "size": len(blob)}
            blob = pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL)
        conn.send(blob)
    except MemoryError:
        _send(conn, {"tag": "memory"})
    except Exception as exc:  # plugin failure — re-raised in parent
        try:
            _send(conn, {"tag": "error", "exc": exc})
        except Exception:
            _send(conn, {"tag": "crash", "info": repr(exc)})
    finally:
        try:
            conn.close()
        except OSError:
            pass


def _context() -> Any:
    try:
        return multiprocessing.get_context("fork")
    except ValueError:
        return multiprocessing.get_context()


def run_sandboxed(
    fn: Callable[..., Any],
    args: tuple[Any, ...] = (),
    kwargs: dict[str, Any] | None = None,
    *,
    policy: SandboxPolicy | Mapping[str, Any] | None = None,
) -> Any:
    """Run ``fn(*args, **kwargs)`` in a child process.

    Returns the callable's result. Raises ``SandboxError`` for
    infrastructure failures (timeout, memory, crash, oversized result,
    unavailable sandbox) and re-raises the callable's own exception.
    """
    resolved = coerce_policy(policy)
    if not resolved.enabled:
        return fn(*args, **(kwargs or {}))

    ctx = _context()
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_child_main,
        args=(child_conn, fn, args, kwargs or {}, resolved),
        daemon=True,
    )
    try:
        proc.start()
    except Exception as exc:
        parent_conn.close()
        child_conn.close()
        raise SandboxError(
            "sandbox-unavailable",
            f"Could not start sandboxed process: {exc}",
        ) from exc
    child_conn.close()

    deadline = time.monotonic() + resolved.timeout_seconds
    blob: bytes | None = None
    crashed = False
    while True:
        if parent_conn.poll(0.05):
            try:
                blob = parent_conn.recv()
            except EOFError:
                crashed = True
            break
        if not proc.is_alive():
            # Process exited; drain any final payload.
            if parent_conn.poll(0):
                try:
                    blob = parent_conn.recv()
                except EOFError:
                    crashed = True
            elif blob is None:
                crashed = True
            break
        if time.monotonic() > deadline:
            proc.terminate()
            proc.join(5)
            parent_conn.close()
            raise SandboxError(
                "sandbox-timeout",
                f"Sandboxed call exceeded "
                f"{resolved.timeout_seconds}s and was terminated",
            )
    proc.join(5)
    parent_conn.close()

    if blob is None:
        raise SandboxError(
            "sandbox-crash",
            f"Sandboxed process exited without a result "
            f"(exitcode={proc.exitcode})",
        )
    if crashed and not isinstance(blob, (bytes, bytearray)):
        raise SandboxError("sandbox-crash", "Malformed sandbox payload")
    try:
        payload = pickle.loads(blob)
    except Exception as exc:
        raise SandboxError(
            "sandbox-crash", f"Undecodable sandbox payload: {exc}"
        ) from exc
    tag = payload.get("tag")
    if tag == "ok":
        return payload["result"]
    if tag == "memory":
        raise SandboxError(
            "sandbox-memory",
            "Sandboxed call exceeded its memory limit",
        )
    if tag == "error":
        raise payload["exc"]
    if tag == "too-large":
        raise SandboxError(
            "sandbox-result-too-large",
            f"Sandboxed result was {payload.get('size')} bytes, over the "
            f"{resolved.max_result_bytes}-byte limit",
        )
    raise SandboxError(
        "sandbox-crash",
        f"Sandboxed process failed: {payload.get('info', 'unknown')}",
    )
