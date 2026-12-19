"""Manage the disposable Switch translation tree and its local receipt."""

import argparse
import hashlib
import os
import shutil
import subprocess
from pathlib import Path


def initialize(work, root, assets, reference, deps, output):
    if work.is_symlink() or ".." in work.parts:
        raise ValueError(f"unsafe workspace path: {work}")
    work, root, assets, reference, deps, output = (
        path.resolve() for path in (work, root, assets, reference, deps, output)
    )
    protected = (
        assets,
        reference,
        output,
        root / "third_party",
        root / "local-product",
        root / "game",
        root / "game-data",
        root / "generated-game",
        root / "generated",
        root / "dumps",
        root / "assets-local",
    )
    protected = tuple(path.resolve() for path in protected)
    for path in (root, deps, *protected):
        if work == path or work in path.parents:
            raise ValueError(f"workspace cleanup would remove protected path: {path}")
    for path in protected:
        if path in work.parents:
            raise ValueError(f"workspace inside protected path: {path}")
    if root in work.parents:
        ignored = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", str(work)], check=False
        )
        if ignored.returncode != 0:
            raise ValueError("workspace in repository must be Git-ignored")

    # Being ignored by Git does not imply ownership. Bind the marker to
    # both paths so a copied or renamed directory cannot authorize cleanup.
    marker = work / ".wcs-translation-workspace"
    identity = f"WiiCompiled-Switch v1\n{root}\n{work}\n"
    if work.exists() and any(work.iterdir()):
        if (
            marker.is_symlink()
            or not marker.is_file()
            or marker.read_text() != identity
        ):
            raise ValueError(
                f"unmanaged workspace: {work}; choose a new empty directory"
            )
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    with marker.open("x") as stream:
        stream.write(identity)


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def generated_digest(folder):
    graph = folder / "build_shards" / "shards.cmake"
    if folder.is_symlink() or not graph.is_file() or graph.stat().st_size == 0:
        raise ValueError("missing or invalid generated shard graph")
    result = hashlib.sha256()

    def fail(error):
        raise error

    for directory, dirs, files in os.walk(folder, onerror=fail):
        dirs.sort()
        for name in dirs + sorted(files):
            path = Path(directory) / name
            if path.is_symlink():
                raise ValueError(f"unexpected generated symlink: {path}")
            if path.is_dir():
                continue
            if not path.is_file():
                raise ValueError(f"unexpected generated file type: {path}")
            result.update(os.fsencode(path.relative_to(folder)) + b"\0")
            result.update(bytes.fromhex(digest(path)))
    return result.hexdigest()


def translation(action, work, pin, assets):
    receipt = work / ".wcs-native-deko3d-provenance"
    fields = {"reference_commit": pin}
    for name, key in (
        ("main.dol", "main_dol_sha256"),
        ("StaticR.rel", "staticr_rel_sha256"),
    ):
        fields[key] = digest(assets / name)
        if digest(work / "Assets" / name) != fields[key]:
            raise ValueError(f"{name} differs from copied input")
    fields["generated_sha256"] = generated_digest(work / "generated")
    expected = "".join(f"{key}={value}\n" for key, value in fields.items())
    if action == "record":
        with receipt.open("x") as stream:
            stream.write(expected)
    elif receipt.is_symlink() or receipt.read_text() != expected:
        raise ValueError(
            "translation receipt mismatch; retranslate in a managed workspace"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init")
    for arg in ("work", "root", "assets", "reference", "deps", "output"):
        init.add_argument(arg, type=Path)
    for action in ("record", "verify"):
        command = commands.add_parser(action)
        command.add_argument("work", type=Path)
        command.add_argument("pin")
        command.add_argument("assets", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "init":
            initialize(
                args.work,
                args.root,
                args.assets,
                args.reference,
                args.deps,
                args.output,
            )
        else:
            translation(args.action, args.work, args.pin, args.assets)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
