# Sinty Agent

Lets a model control Sinty OS: open apps, run what they expose, read what they
show. The model is the user's choice, local or remote, and connects over MCP.
The feature is off by default.

## Components

- `sinty-agentd/`: session daemon. Serves MCP on
  `$XDG_RUNTIME_DIR/sinty-agent/mcp.sock`, owns `dev.sinty.Agent` on the session bus,
  applies the mode, asks for confirmations and writes receipts.
- `sinty-agent/`: `sinty-agent mcp` bridges stdio to the daemon for MCP clients.
  The other commands change the mode, stop the agent and answer confirmations.
- `sinty/`: command-line client.
- `sinty-agent-bridge/`: transport between the daemon and a client running in
  a guest environment.

## Modes

- `plan`: reads only.
- `ask`: runs what can be undone, confirms the rest.
- `auto`: confirms what cannot be undone only after reading outside content.
- `autopilot`: never confirms.

Every call ends in `$XDG_STATE_HOME/sinty-agent/receipts.jsonl`. `sinty-agent stop`
refuses all calls until `resume`.

## Build

The Sinty OS recipe builds the native programs with Foundation SDK 1.0.1.
It links GLib, GIO, libsoup, libsecret and zlib.

Run the shared policy, MCP, search and journal tests with the SDK installed.

    foundationc-selfhost test core

## License

GPL-3.0-only.
