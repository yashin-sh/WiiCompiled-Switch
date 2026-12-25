#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly ROOT_DIR
readonly REF_DIR="$ROOT_DIR/third_party/DriftDroid"
readonly REF_PIN="8b33d31016a8b8735fe35b4fb633c491d33774c6"
readonly DEPS_DIR="${MKW_DEKO3D_DEPS_DIR:-$ROOT_DIR/.deps/native-deko3d}"
readonly WORK_DIR="${MKW_DEKO3D_WORK_DIR:-$DEPS_DIR/driftdroid}"
readonly ASSET_DIR="${MKW_LOCAL_ASSET_DIR:-$ROOT_DIR/local-product/Assets}"
readonly JOBS="${MKW_JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 4)}"

need() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "error: missing required command: $1" >&2
        exit 1
    fi
}

need git
need tar
need dotnet
need python3

"$ROOT_DIR/scripts/prepare-native-deko3d-reference.sh"

for name in main.dol StaticR.rel; do
    if [[ ! -f "$ASSET_DIR/$name" ]]; then
        echo "error: missing user-owned game input: $ASSET_DIR/$name" >&2
        exit 2
    fi
done

# Work from a clean archive of the exact public pin. Never translate inside the
# git submodule: generated sources and user-owned bytes must remain outside Git.
python3 "$ROOT_DIR/scripts/native_deko3d_workspace.py" init \
    "$WORK_DIR" "$ROOT_DIR" "$ASSET_DIR" "$REF_DIR" "$DEPS_DIR" \
    "${MKW_DEKO3D_OUTPUT_DIR:-$ROOT_DIR/local-product/native-deko3d}"
git -C "$REF_DIR" archive --format=tar "$REF_PIN" | tar -xf - -C "$WORK_DIR"
mkdir -p "$WORK_DIR/Assets"
cp "$ASSET_DIR/main.dol" "$WORK_DIR/Assets/main.dol"
cp "$ASSET_DIR/StaticR.rel" "$WORK_DIR/Assets/StaticR.rel"

project="$WORK_DIR/projects/mkwii/recomp.yml"
translator_project="$WORK_DIR/translator/src/Translator.Cli/Translator.Cli.csproj"
translator="$WORK_DIR/translator/src/Translator.Cli/bin/Release/net8.0/Translator.Cli.dll"
generated="$WORK_DIR/generated"
functions="$generated/functions"
metadata="$generated/base_translation_output.json"
base_manifest_dir="$WORK_DIR/build/base"
shards="$generated/build_shards"

mkdir -p "$generated" "$functions" "$base_manifest_dir" "$shards"

echo "==> Building pinned static translator"
dotnet build "$translator_project" -c Release --nologo
if [[ ! -f "$translator" ]]; then
    echo "error: translator output not found: $translator" >&2
    exit 3
fi

pushd "$WORK_DIR" >/dev/null

echo "==> Translating PAL RMCP01 PowerPC code to the native build graph"
dotnet "$translator" translate-recursive 0x800060A4 \
    --project "$project" \
    --outdir "$functions" \
    --output-metadata "$metadata" \
    --production-source-bundle "$generated/base_translation_sources.bin" \
    --no-function-files \
    --prune-stale \
    --threads "$JOBS"

echo "==> Emitting base manifest"
dotnet "$translator" emit-base-manifest \
    --project "$project" \
    --out "$base_manifest_dir" \
    --functions-dir "$functions" \
    --translation-output-metadata "$metadata" \
    --region P

echo "==> Generating guest data initialization"
dotnet "$translator" generate-data-init --project "$project"

echo "==> Emitting content-addressed native build shards"
dotnet "$translator" emit-build-shards \
    --project "$project" \
    --base-metadata "$metadata" \
    --base-functions-dir "$functions" \
    --native-source-dir "$WORK_DIR/runtime/src" \
    --out "$shards"

popd >/dev/null

python3 "$ROOT_DIR/scripts/native_deko3d_workspace.py" record "$WORK_DIR" "$REF_PIN" "$ASSET_DIR"

cat <<EOF
Native Deko3D translation workspace prepared.
  workspace : $WORK_DIR
  reference : $REF_PIN
  project   : $project

No game data or generated translation was written into the Git worktree.
Next: scripts/build-local-native-deko3d.sh
EOF
