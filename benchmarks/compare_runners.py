"""Compare the pre-migration subprocess runner with the cuprum adapter.

This is the harness behind the numbers in
`docs/postmortems/cuprum-v0-2-0-beta3-adoption.md`. It runs the same
workloads through two implementations:

- **baseline**: a faithful copy of the pre-migration runner at commit
  ``174cf183`` -- ``subprocess.Popen``, one daemon relay thread per stream, and
  a blocking wait. It lives here rather than in the package because the real
  backend it reproduces has since been deleted.
- **cuprum**: the adopted ``lading.runtime.subprocess_runner``.

Run it from the repository root:

```bash
uv run --locked python benchmarks/compare_runners.py
```

It reports per-workload medians and, in isolation, peak Python allocation for
one large capture. The figures are single-host and uncontended; treat them as a
relative comparison, not an absolute benchmark.
"""

import codecs
import collections.abc as cabc
import statistics
import subprocess
import sys
import threading
import time
import tracemalloc
import typing as typ

from lading.runtime import CaptureControls, subprocess_runner

#: Repetitions per workload. Odd, so the median is an observed value.
REPETITIONS: typ.Final[int] = 7

#: Byte size the relay threads read per chunk, matching the old runner.
_STREAM_CHUNK_SIZE: typ.Final[int] = 4096

#: Echo off, full capture: the shape every measured workload uses.
_CONTROLS = CaptureControls(echo_stdout=False, echo_stderr=False)


def _relay(source: typ.IO[bytes], captured: list[str]) -> None:
    """Drain ``source`` into ``captured`` as decoded text, as the old relay did."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    try:
        while chunk := source.read(_STREAM_CHUNK_SIZE):
            text = decoder.decode(chunk)
            if text:
                captured.append(text)
        tail = decoder.decode(b"", final=True)
        if tail:
            captured.append(tail)
    finally:
        source.close()


def baseline_runner(command: cabc.Sequence[str]) -> tuple[int, str, str]:
    """Run ``command`` through a copy of the pre-migration runner.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments to execute.

    Returns
    -------
    tuple[int, str, str]
        Exit code, captured stdout, and captured stderr.

    Raises
    ------
    RuntimeError
        If the spawned process did not expose the piped streams it was asked
        for, which cannot happen with ``stdout=PIPE`` but keeps the types
        honest.
    """
    # Fixed argv and no shell: this reproduces the old runner's spawn exactly.
    # The pipes belong to the relay threads, not a ``with`` block, so the
    # process is waited for and its streams closed by those threads.
    process = subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true]  # pylint: disable=consider-using-with
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if process.stdout is None or process.stderr is None:  # pragma: no cover
        message = "Popen with PIPE streams must expose them"
        raise RuntimeError(message)
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    threads = [
        threading.Thread(
            target=_relay, args=(process.stdout, stdout_chunks), daemon=True
        ),
        threading.Thread(
            target=_relay, args=(process.stderr, stderr_chunks), daemon=True
        ),
    ]
    for thread in threads:
        thread.start()
    exit_code = process.wait()
    for thread in threads:
        thread.join()
    return exit_code, "".join(stdout_chunks), "".join(stderr_chunks)


def cuprum_runner(command: cabc.Sequence[str]) -> tuple[int, str, str]:
    """Run ``command`` through the adopted cuprum adapter.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments to execute.

    Returns
    -------
    tuple[int, str, str]
        Exit code, captured stdout, and captured stderr.
    """
    return subprocess_runner(command, controls=_CONTROLS)


def _median_seconds(
    runner: cabc.Callable[[cabc.Sequence[str]], object], command: cabc.Sequence[str]
) -> float:
    """Return the median wall time, in milliseconds, of ``runner(command)``."""
    samples: list[float] = []
    for _ in range(REPETITIONS):
        started = time.perf_counter()
        runner(command)
        samples.append(time.perf_counter() - started)
    return statistics.median(samples) * 1000


def _peak_megabytes(
    runner: cabc.Callable[[cabc.Sequence[str]], object], command: cabc.Sequence[str]
) -> float:
    """Return peak traced Python allocation, in MB, for one isolated run."""
    tracemalloc.start()
    try:
        runner(command)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return peak / 1e6


_CASES: typ.Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("tiny /bin/true", ("/bin/true",)),
    ("seq 200000", ("seq", "200000")),
    ("1MiB single line", ("python3", "-c", "print('x' * 1048576)")),
    ("seq 500000", ("seq", "500000")),
)


def main() -> None:
    """Run every workload through both runners and print the comparison."""
    print(f"{'case':22} {'baseline ms':>12} {'cuprum ms':>12} {'ratio':>7}")
    for label, command in _CASES:
        baseline = _median_seconds(baseline_runner, command)
        cuprum = _median_seconds(cuprum_runner, command)
        print(f"{label:22} {baseline:12.2f} {cuprum:12.2f} {cuprum / baseline:7.2f}")

    big = ("seq", "500000")
    baseline_peak = _peak_megabytes(baseline_runner, big)
    cuprum_peak = _peak_megabytes(cuprum_runner, big)
    print(f"peak seq 500000 baseline MB: {baseline_peak:.1f}")
    print(f"peak seq 500000 cuprum   MB: {cuprum_peak:.1f}")


if __name__ == "__main__":
    sys.exit(main())
