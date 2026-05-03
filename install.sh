#!/usr/bin/env bash
# Gmail MCP Server — one-line installer
# From internet: curl -fsSL https://raw.githubusercontent.com/symunona/full-gmail-api-mcp/main/install.sh | bash
# Locally:       bash install.sh
set -euo pipefail

INSTALL_DIR="${GMAIL_MCP_DIR:-$HOME/.gmail-mcp}"
REPO_URL="${GMAIL_MCP_REPO:-https://github.com/symunona/full-gmail-api-mcp}"
SERVICE_NAME="gmail-mcp"
MCP_JSON="${CLAUDE_MCP_JSON:-$HOME/.claude/.mcp.json}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'
info()  { echo -e "${GREEN}[+]${NC} $*"; }
warn()  { echo -e "${YELLOW}[!]${NC} $*"; }
error() { echo -e "${RED}[✗]${NC} $*"; exit 1; }

# All user input must read from /dev/tty — stdin may be the curl pipe
TTY=/dev/tty
ask_enter() { echo -e "${YELLOW}[?]${NC} $*"; read -r </dev/tty; }
ask_yn()    { echo -e "${YELLOW}[?]${NC} $* [y/N]"; read -r _yn </dev/tty; [[ "$_yn" =~ ^[Yy]$ ]]; }

echo -e "\n${BOLD}Gmail MCP Server — Installer${NC}\n"

# ── Python ────────────────────────────────────────────────────────────────────
PYTHON=$(command -v python3.12 || command -v python3.11 || command -v python3.10 || command -v python3 || true)
[[ -z "$PYTHON" ]] && error "Python 3.10+ required.  sudo apt install python3"
PY_VER=$("$PYTHON" -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
info "Python $PY_VER at $PYTHON"

# ── Source location ───────────────────────────────────────────────────────────
# When run via curl | bash, BASH_SOURCE[0] is empty — detect and download.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-}")" 2>/dev/null && pwd || true)"
if [[ -f "${SCRIPT_DIR}/server.py" ]]; then
    info "Source found at: $SCRIPT_DIR"
    SRC_DIR="$SCRIPT_DIR"
else
    info "Downloading from $REPO_URL ..."
    if command -v git &>/dev/null; then
        if [[ -d "$INSTALL_DIR/.git" ]]; then
            info "Updating existing install at $INSTALL_DIR"
            git -C "$INSTALL_DIR" pull --ff-only
        else
            git clone "$REPO_URL" "$INSTALL_DIR"
        fi
    else
        mkdir -p "$INSTALL_DIR"
        warn "git not found — downloading archive..."
        curl -fsSL "$REPO_URL/archive/refs/heads/main.tar.gz" \
            | tar xz --strip-components=1 -C "$INSTALL_DIR"
    fi
    SRC_DIR="$INSTALL_DIR"
fi

# ── Venv + deps ───────────────────────────────────────────────────────────────
VENV="$SRC_DIR/venv"
if [[ ! -d "$VENV" ]]; then
    info "Creating virtualenv..."
    "$PYTHON" -m venv "$VENV"
fi
info "Installing Python packages..."
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$SRC_DIR/requirements.txt"
info "Packages installed."

# ── Auth wizard ───────────────────────────────────────────────────────────────
# setup_auth.py handles the entire Google Console walkthrough.
# We redirect its stdin from /dev/tty so it's interactive even when install.sh is piped.
info "Launching auth wizard..."
"$VENV/bin/python" "$SRC_DIR/setup_auth.py" </dev/tty

# ── Claude Code .mcp.json ─────────────────────────────────────────────────────
info "Configuring Claude Code MCP server..."
mkdir -p "$(dirname "$MCP_JSON")"

if [[ -f "$MCP_JSON" ]]; then
    "$VENV/bin/python" - </dev/null <<PYEOF
import json
path = "$MCP_JSON"
with open(path) as f:
    data = json.load(f)
data.setdefault("mcpServers", {})["gmail-full"] = {
    "command": "$VENV/bin/python",
    "args": ["$SRC_DIR/server.py"]
}
with open(path, "w") as f:
    json.dump(data, f, indent=2)
print("  Merged gmail-full into", path)
PYEOF
else
    cat > "$MCP_JSON" <<EOF
{
  "mcpServers": {
    "gmail-full": {
      "command": "$VENV/bin/python",
      "args": ["$SRC_DIR/server.py"]
    }
  }
}
EOF
    info "Created $MCP_JSON"
fi

# ── Systemd service (optional) ────────────────────────────────────────────────
echo ""
if ask_yn "Install as systemd user service? (HTTP mode, autostart on login)"; then
    SERVICE_DIR="$HOME/.config/systemd/user"
    mkdir -p "$SERVICE_DIR"
    cat > "$SERVICE_DIR/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=Gmail MCP Server (HTTP mode)
After=network.target

[Service]
Type=simple
ExecStart=$VENV/bin/python $SRC_DIR/server.py --http --port 8765
WorkingDirectory=$SRC_DIR
Restart=on-failure
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable "$SERVICE_NAME"
    systemctl --user start "$SERVICE_NAME"
    info "Service installed and started on port 8765."
    warn "Run once to survive logouts: loginctl enable-linger \$USER"
    warn "For HTTP mode, swap .mcp.json entry to: { \"url\": \"http://localhost:8765/mcp\" }"
else
    info "Skipping service. Claude Code will launch the server on demand."
fi

# ── Done ──────────────────────────────────────────────────────────────────────
echo ""
info "All done!"
echo -e "
  ${CYAN}Status:${NC}   $VENV/bin/python $SRC_DIR/server.py --status
  ${CYAN}Add acct:${NC} $VENV/bin/python $SRC_DIR/setup_auth.py
  ${CYAN}MCP JSON:${NC} $MCP_JSON
"
warn "Restart Claude Code to load the gmail-full MCP server."
