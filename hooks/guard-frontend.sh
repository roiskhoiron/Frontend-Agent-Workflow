#!/bin/bash
# Moved to adapters/harness/hooks/guard-frontend.sh. Installed coding agents may still point here; forward to it.
exec "$(cd "$(dirname "$0")" && pwd -P)/../adapters/harness/hooks/guard-frontend.sh" "$@"
