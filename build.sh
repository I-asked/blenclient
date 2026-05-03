#!/bin/sh
set -eu

cd -- "$(dirname -- "$0")"

pip download cbor2 \
	--dest ./wheels \
	--only-binary=:all: \
	--python-version=3.11 \
	--platform=manylinux_2_28_x86_64

blender --command extension build
