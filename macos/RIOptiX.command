#!/bin/sh
set -eu
cd "$(dirname "$0")/../web"
exec /usr/bin/open -a Safari "$PWD/index.html"
