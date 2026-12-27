#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
exec python3 -m http.server 8799 --bind 127.0.0.1 --directory demo/web
