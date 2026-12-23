#!/bin/bash
set -eu
umask 077
cd -P -- "$(dirname -- "$0")/.."
exec /usr/bin/python3 -I -B modules/system.py install
