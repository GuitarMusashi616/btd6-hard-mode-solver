#!/bin/sh
set -eu
cd "$(dirname "$0")"
tools/cargo.sh build --lib --target wasm32-unknown-unknown --release --locked
cp target/wasm32-unknown-unknown/release/combat_web.wasm docs/engine.wasm
