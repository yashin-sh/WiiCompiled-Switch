import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts/build-local-native-deko3d.sh").read_text()
LOOP = SCRIPT[
    SCRIPT.index("dawn_submodule_status=") : SCRIPT.index(
        "# The separate DriftDroid Abseil patch"
    )
]


class Submodules(unittest.TestCase):
    def run_fixture(self, status, dirty="", staged="", untracked=""):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            git = fixture / "git"
            git.write_text("""#!/bin/bash
set -eu
path="$2"
shift 2
case "$1" in
  submodule) printf '%s\\n' "$FIXTURE_STATUS" ;;
  diff)
    if [[ "$*" == *--cached* ]]; then
      [[ "$path" != "/dawn/$FIXTURE_STAGED" ]]
    else
      [[ "$path" != "/dawn/$FIXTURE_DIRTY" ]]
    fi ;;
  ls-files) [[ "$path" != "/dawn/$FIXTURE_UNTRACKED" ]] || echo unexpected.cpp ;;
  *) exit 98 ;;
esac
""")
            git.chmod(0o755)
            env = dict(
                os.environ,
                PATH=f"{fixture}:" + os.environ["PATH"],
                FIXTURE_STATUS=status,
                FIXTURE_DIRTY=dirty,
                FIXTURE_STAGED=staged,
                FIXTURE_UNTRACKED=untracked,
            )
            shell = (
                "set -euo pipefail\nDAWN_SOURCE_DIR=/dawn\nDAWN_EXCLUDE_ABSEIL=third_party/abseil-cpp\n"
                + LOOP
            )
            return subprocess.run(
                ["bash", "-c", shell],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

    def test_only_intentional_skips_allowed(self):
        for path in ("third_party/angle", "third_party/swiftshader"):
            with self.subTest(path=path):
                self.assertEqual(self.run_fixture(f"-{'a' * 40} {path}").returncode, 0)
        self.assertEqual(
            self.run_fixture(f"-{'a' * 40} third_party/zlib").returncode, 3
        )

    def test_moved_and_conflicted_skips_rejected(self):
        for prefix in "+U":
            for path in (
                "third_party/angle",
                "third_party/swiftshader",
                "third_party/zlib",
            ):
                with self.subTest(prefix=prefix, path=path):
                    self.assertEqual(
                        self.run_fixture(f"{prefix}{'a' * 40} {path}").returncode, 3
                    )

    def test_initialized_submodules_audited(self):
        for path in (
            "third_party/angle",
            "third_party/swiftshader",
            "third_party/zlib",
            "third_party/foo/nested",
        ):
            status = f" {'a' * 40} {path}"
            self.assertEqual(self.run_fixture(status).returncode, 0)
            for kind in ("dirty", "staged", "untracked"):
                with self.subTest(path=path, kind=kind):
                    self.assertEqual(
                        self.run_fixture(status, **{kind: path}).returncode, 3
                    )

    def test_audited_abseil_delta_allowed(self):
        path = "third_party/abseil-cpp"
        self.assertEqual(
            self.run_fixture(f" {'a' * 40} {path}", dirty=path).returncode, 0
        )

    def test_workspace_defaults_match_custom_deps(self):
        prepare = (ROOT / "scripts/prepare-local-native-deko3d-product.sh").read_text()
        for script in (prepare, SCRIPT):
            variables = "\n".join(
                line
                for line in script.splitlines()
                if line.startswith(("readonly DEPS_DIR=", "readonly WORK_DIR="))
            )
            for override in ("", "/custom/workspace"):
                env = dict(
                    os.environ,
                    MKW_DEKO3D_DEPS_DIR="/custom/deps",
                    MKW_DEKO3D_WORK_DIR=override,
                )
                result = subprocess.run(
                    [
                        "bash",
                        "-c",
                        "ROOT_DIR=/repo\n" + variables + '\nprintf "%s" "$WORK_DIR"',
                    ],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(result.stdout, override or "/custom/deps/driftdroid")


class ProvenanceAndPaths(unittest.TestCase):
    @staticmethod
    def block(script, marker):
        tail = script[script.index(marker) :]
        return tail.split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]

    def run_block(self, source, *args):
        return subprocess.run(
            ["python3", "-c", source, *map(str, args)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_forced_dependency_cleanup_validates_both_before_removal(self):
        deps = (ROOT / "scripts/prepare-native-deko3d-deps.sh").read_text()
        source = deps.split("<<'PY_CHECK'\n", 1)[1].split("\nPY_CHECK", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            uam, dawn = root / "uam", root / "dawn"
            ub, db = uam / "build-switch", root / "dawn-build"
            (ub / "meson-info").mkdir(parents=True)
            db.mkdir()
            args = (ub, db, uam, dawn)
            info = ub / "meson-info/meson-info.json"
            info.write_text(
                json.dumps({"directories": {"source": str(uam), "build": str(ub)}})
            )
            cache = db / "CMakeCache.txt"
            cache.write_text(
                f"CMAKE_HOME_DIRECTORY:INTERNAL={dawn}\nCMAKE_CACHEFILE_DIR:INTERNAL={root}\n"
            )
            self.assertNotEqual(self.run_block(source, *args).returncode, 0)
            self.assertTrue(info.is_file())
            self.assertTrue(cache.is_file())
            cache.write_text(
                f"CMAKE_HOME_DIRECTORY:INTERNAL={dawn}\nCMAKE_CACHEFILE_DIR:INTERNAL={db}\n"
            )
            self.assertEqual(self.run_block(source, *args).returncode, 0)
            self.assertFalse(ub.exists())
            self.assertFalse(db.exists())

    def test_dependency_receipt_requires_matching_unique_fields(self):
        source = self.block(SCRIPT, 'python3 - "$DEP_RECEIPT"')
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory) / "receipt"
            receipt.write_text("dawn_archive_sha256=expected\n")
            self.assertEqual(
                self.run_block(
                    source, receipt, "dawn_archive_sha256=expected"
                ).returncode,
                0,
            )
            self.assertNotEqual(
                self.run_block(
                    source, receipt, "dawn_archive_sha256=changed"
                ).returncode,
                0,
            )
            self.assertNotEqual(
                self.run_block(source, receipt, "uam_commit=missing").returncode, 0
            )
            receipt.write_text(
                "dawn_archive_sha256=expected\ndawn_archive_sha256=expected\n"
            )
            self.assertNotEqual(
                self.run_block(
                    source, receipt, "dawn_archive_sha256=expected"
                ).returncode,
                0,
            )


class TranslationWorkspace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
        self.assets = self.root / "local-product/Assets"
        self.assets.mkdir(parents=True)
        self.deps = self.root / ".deps/native-deko3d"
        self.reference = self.root / "third_party/DriftDroid"
        self.output = self.root / "local-product/native-deko3d"
        self.work = self.deps / "driftdroid"

    def helper(self, *args, ok=True):
        result = subprocess.run(
            ["python3", ROOT / "scripts/native_deko3d_workspace.py", *args],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)

    def init(self, work, ok=True):
        self.helper(
            "init",
            work,
            self.root,
            self.assets,
            self.reference,
            self.deps,
            self.output,
            ok=ok,
        )

    def test_cleanup_guards_protected_and_public_paths(self):
        for work in (
            self.root,
            self.root.parent,
            self.assets,
            self.assets / "generated",
            self.reference,
            self.reference / "generated",
            self.deps,
            self.output,
            self.output / "generated",
            self.root / "public-generated",
            self.root / "dumps",
            self.root / "game-data",
            self.root / "assets-local",
            self.root / "game",
            self.root / "generated-game",
            self.root / "dumps/backup",
        ):
            with self.subTest(work=work):
                work.mkdir(parents=True, exist_ok=True)
                self.init(work, ok=False)
        alias = self.root.parent / "workspace"
        alias.symlink_to(self.assets, target_is_directory=True)
        self.init(alias, ok=False)

    def test_reset_requires_matching_ownership(self):
        self.init(self.work)
        stale = self.work / "stale"
        stale.write_text("stale")
        marker = self.work / ".wcs-translation-workspace"
        other = self.root.parent / "existing"
        other.mkdir()
        keep = other / "keep"
        keep.write_text("private")
        self.init(other, ok=False)
        other_marker = other / marker.name
        other_marker.write_bytes(marker.read_bytes())
        self.init(other, ok=False)
        other_marker.unlink()
        other_marker.symlink_to(marker)
        self.init(other, ok=False)
        self.assertEqual(keep.read_text(), "private")
        self.init(self.work)
        self.assertFalse(stale.exists())
        self.assertTrue(marker.is_file())

    def prepare(self):
        self.init(self.work)
        copied = self.work / "Assets"
        copied.mkdir()
        for name in ("main.dol", "StaticR.rel"):
            for folder in (self.assets, copied):
                (folder / name).write_bytes(name.encode())
        self.graph = self.work / "generated/build_shards/shards.cmake"
        self.graph.parent.mkdir(parents=True)
        self.graph.write_text("# synthetic graph")
        self.shard = self.graph.with_name("unit.cpp")
        self.shard.write_text("// synthetic unit")
        self.helper("record", self.work, "pin", self.assets)
        self.helper("verify", self.work, "pin", self.assets)

    def test_translation_receipt_rejects_wrong_pin_or_inputs(self):
        self.prepare()
        self.helper("verify", self.work, "other", self.assets, ok=False)
        for folder in (self.assets, self.work / "Assets"):
            for name in ("main.dol", "StaticR.rel"):
                path = folder / name
                path.write_bytes(b"changed")
                self.helper("verify", self.work, "pin", self.assets, ok=False)
                path.write_bytes(name.encode())
        receipt = self.work / ".wcs-native-deko3d-provenance"
        receipt.write_text(receipt.read_text() + "reference_commit=pin\n")
        self.helper("verify", self.work, "pin", self.assets, ok=False)
        receipt.unlink()
        self.helper("verify", self.work, "pin", self.assets, ok=False)

    def test_graph_and_generated_files_must_match(self):
        self.prepare()
        for path in (self.graph, self.shard):
            original = path.read_bytes()
            path.write_bytes(b"changed")
            self.helper("verify", self.work, "pin", self.assets, ok=False)
            path.unlink()
            self.helper("verify", self.work, "pin", self.assets, ok=False)
            path.write_bytes(original)
        extra = self.work / "generated/extra.cpp"
        extra.write_text("extra")
        self.helper("verify", self.work, "pin", self.assets, ok=False)
        extra.unlink()
        self.helper("verify", self.work, "pin", self.assets)
        target = self.work / "outside.cpp"
        self.shard.rename(target)
        self.shard.symlink_to(target)
        self.helper("verify", self.work, "pin", self.assets, ok=False)


if __name__ == "__main__":
    unittest.main()
