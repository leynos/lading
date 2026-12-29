# Historical runner benchmark

The original comparison[^1] includes the retired process launcher as its
baseline. In a checkout of `6cc0fda3`, run
`uv run --locked python benchmarks/compare_runners.py` from the repository
root. The adoption report[^2] records the workloads and results.

[^1]: [original comparison](https://github.com/leynos/lading/blob/6cc0fda35106bb495c1f3eb15e4a6e9c53f54703/benchmarks/compare_runners.py)

[^2]: [adoption report](../docs/postmortems/cuprum-v0-2-0-beta3-adoption.md)
