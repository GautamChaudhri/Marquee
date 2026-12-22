#!/bin/bash
# Build the model files for the image (the Dockerfile's `models` stage).
#
#   build-models <package source> <cache folder> <output folder>
#
# The cache folder is a BuildKit cache mount. Finished models are kept in it under a key made
# from every file that decides what they are: the pins and builders, the modules that export
# or load a model, and the lockfile (the export tools' versions). While none of those
# changed, `marquee models fetch` finds its own files, checks them against their manifest,
# and builds nothing. Downloads are cached apart from the key, so a changed pin downloads
# only what is new.
set -euo pipefail

src=$1 cache=$2 out=$3

key=$(cd "$src" && sha256sum \
	uv.lock marquee/model_fetch.py marquee/config/pipeline.py marquee/ml/aesthetic.py \
	marquee/ml/clip_export.py marquee/ml/dino.py marquee/ml/model_manifest.py \
	marquee/ml/zeroshot.py marquee/pipeline/ocr_filter.py | sha256sum | cut -c1-16)
built=$cache/built/$key
mkdir -p "$built" "$cache/home"

export DATA_DIR=$built MARQUEE_ENV_FILE='' PYTHONPATH=$src PYTHONDONTWRITEBYTECODE=1
export HF_HOME=$cache/huggingface TORCH_HOME=$cache/torch HOME=$cache/home
export UV_CACHE_DIR=/root/.cache/uv
echo "models: key $key"
python -c 'import sys; from marquee.cli import main; sys.exit(main(["models", "fetch"]))'

# What the engine loads, laid out as in the data folder. Downloaders' hidden files stay out.
mkdir -p "$out/ml"
cp -r "$built/models" "$out/models"
cp "$built"/ml/zeroshot_axes.*.npz "$out/ml/"
find "$out" -mindepth 1 -name '.*' -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX "$out"

# Models built under an older key are not kept.
find "$cache/built" -mindepth 1 -maxdepth 1 ! -name "$key" -exec rm -rf {} +
