#!/usr/bin/env bash
# part-of-tests.sh N OF: the test files of part N, one a line. All parts together are every file once.
set -euo pipefail
cd "$(dirname "$0")/../.."
n="$1" of="$2"
((n >= 1 && n <= of)) || { echo "there is no part $n of $of" >&2; exit 1; }
printf '%s\n' tests/test_*.py | awk -v n="$n" -v of="$of" 'NR % of == n % of'
