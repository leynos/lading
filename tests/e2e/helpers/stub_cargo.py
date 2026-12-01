"""A stand-in ``cargo`` for the ``publish --expect-digests`` end-to-end tests.

It is run as a script from a ``cargo`` file placed on ``PATH``. It records its
argv and working directory to the file named by ``STUB_CARGO_LOG``, answers
``cargo metadata`` from the workspace manifests it finds above its working
directory, and, for ``package`` and ``publish``, writes a ``.crate`` under the
build directory's ``package/tmp-crate`` as modern Cargo does. Packaging also
copies the archive to the target directory's ``package``. The archive's bytes are
``archive:<name>`` unless ``STUB_ARCHIVE_<NAME>`` overrides them.
"""

import json
import os
import sys
import tomllib
from pathlib import Path


def _workspace_root(start: Path) -> Path:
    """Return the nearest directory above ``start`` holding a workspace manifest."""
    for directory in (start, *start.parents):
        manifest = directory / "Cargo.toml"
        if manifest.exists() and "workspace" in tomllib.loads(
            manifest.read_text(encoding="utf-8")
        ):
            return directory
    message = f"no workspace above {start}"
    raise SystemExit(message)


def _packages(root: Path, members: list[str]) -> list[dict[str, object]]:
    """Describe each workspace member the way ``cargo metadata`` does."""
    packages: list[dict[str, object]] = []
    for member in members:
        manifest = root / member / "Cargo.toml"
        package = tomllib.loads(manifest.read_text(encoding="utf-8"))["package"]
        dependencies = [{"name": "alpha", "kind": None}] if member == "beta" else []
        packages.append({
            "name": package["name"],
            "version": package["version"],
            "id": f"{package['name']}-id",
            "publish": None,
            "manifest_path": str(manifest),
            "dependencies": dependencies,
        })
    return packages


def _write_archive(root: Path, args: list[str], *, packaging: bool) -> None:
    """Write the ``.crate`` for the crate in the current directory."""
    package = tomllib.loads(Path("Cargo.toml").read_text(encoding="utf-8"))["package"]
    name = package["name"]
    payload = os.environ.get(f"STUB_ARCHIVE_{name.upper()}", f"archive:{name}")
    output = root / "target"
    if "--target-dir" in args:
        output = Path(args[args.index("--target-dir") + 1])
    build = output
    if "--config" in args:
        build = Path(
            tomllib.loads(args[args.index("--config") + 1])["build"]["build-dir"]
        )
    filename = f"{name}-{package['version']}.crate"
    scratch = build / "package" / "tmp-crate" / filename
    scratch.parent.mkdir(parents=True, exist_ok=True)
    pending = scratch.with_suffix(".tmp")
    pending.write_bytes(payload.encode())
    pending.replace(scratch)
    if packaging:
        target = output / "package"
        target.mkdir(parents=True, exist_ok=True)
        (target / filename).write_bytes(payload.encode())


def main(args: list[str]) -> None:
    """Record ``args`` and behave as the Cargo subcommand they name."""
    entry = {"argv": args, "cwd": str(Path.cwd())}
    with Path(os.environ["STUB_CARGO_LOG"]).open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")
    root = _workspace_root(Path.cwd())
    match args[0]:
        case "metadata":
            members = tomllib.loads((root / "Cargo.toml").read_text(encoding="utf-8"))[
                "workspace"
            ]["members"]
            packages = _packages(root, members)
            print(
                json.dumps({
                    "workspace_root": str(root),
                    "target_directory": str(root / "target"),
                    "build_directory": str(root / "target"),
                    "packages": packages,
                    "workspace_members": [package["id"] for package in packages],
                })
            )
        case "package" | "publish":
            _write_archive(root, args, packaging=args[0] == "package")
        case _:
            pass


if __name__ == "__main__":
    main(sys.argv[1:])
