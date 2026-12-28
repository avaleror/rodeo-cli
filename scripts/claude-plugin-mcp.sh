#!/bin/sh
# Start `rodeo mcp` for the Claude Code plugin (.claude-plugin/plugin.json).
#
# RODEO_MCP_ACCESS picks what the server offers: read (default), write or
# destroy. It comes from the plugin option mcp_access.
set -eu

# die MESSAGE [EXIT_CODE]: print MESSAGE on stderr and exit.
die() {
    echo "rodeo-cli plugin: $1" >&2
    exit "${2:-1}"
}

# mcp_flag ACCESS: print the `rodeo mcp` flag for an access level.
# read prints nothing. An unknown level returns 2.
mcp_flag() {
    case "$1" in
        read) ;;
        write) echo "--allow-write" ;;
        destroy) echo "--allow-destroy" ;;
        *) return 2 ;;
    esac
}

command -v rodeo >/dev/null 2>&1 ||
    die "'rodeo' is not on PATH. Install it: https://avaleror.github.io/rodeo-cli/install/" 127

access="${RODEO_MCP_ACCESS:-read}"
# An option that was never set reaches us unexpanded: stay read-only.
case "$access" in '' | *'${'*) access="read" ;; esac

flag="$(mcp_flag "$access")" ||
    die "unknown access level '$access' (use read, write or destroy)" 2

# $flag is empty for read and one word otherwise: leave it unquoted.
# shellcheck disable=SC2086
exec rodeo mcp $flag
