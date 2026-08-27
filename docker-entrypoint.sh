#!/bin/sh
set -e

# Dispatch to the MCP server when invoked with "mcp" / "elicznik-mcp",
# otherwise run the CLI.
case "${1:-}" in
  mcp|elicznik-mcp)
    exec elicznik-mcp
    ;;
  *)
    exec elicznik "$@"
    ;;
esac
