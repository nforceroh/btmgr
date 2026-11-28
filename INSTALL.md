# Installing btmgr with uv

## Quick install

```bash
# 1. Clone the repo
git clone https://github.com/sylvain/btmgr.git
cd btmgr

# 2. Create the uv-managed venv and install
uv venv .venv
source .venv/bin/activate

# 3. Install the package + dependencies
uv pip install -e .

# 4. Configure your .env (see CONFIGURATION below)
cp .env.example .env
# Edit .env with your DELUGE_URL, DELUGE_PASSWORD, TORRENTING_COOKIE
```

## Development install (editable)

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e .
```

This installs `btmgr` as a command (defined in `pyproject.toml` as `btmgr.app:main`) and installs all dependencies into the venv.

## From scratch (no existing venv)

```bash
# Install uv first (if not already installed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create a project directory and init
mkdir btmgr && cd btmgr
uv init

# This creates pyproject.toml and .gitignore automatically.
# Replace the generated pyproject.toml with the one from this repo,
# or copy it over:

cp /path/to/btmgr/pyproject.toml .

# Create the venv and install
uv venv
source .venv/bin/activate
uv pip install -e .
```

## Configuration

Copy `.env.example` to `.env` and set these variables:

| Variable | Required | Example | Description |
|----------|----------|---------|-------------|
| `DELUGE_URL` | yes | `https://deluge.k3s.nf.lab/json` | Deluge endpoint — include `/json` for Web UI JSON-RPC mode, or omit for daemon RPC mode (port 58846) |
| `DELUGE_PASSWORD` | yes | `your_deluge_password` | Password for Deluge authentication |
| `TORRENTING_COOKIE` | yes | `f3ab64; tt_du=1795886006` | Cookie string for `https://torrenting.com/peers` |

## Local testing with the state DB

The cooldown clock is a SQLite file at `$BTMGR_STATE_DB` (default `/data/btmgr.db`).
In k8s the `btmgr-state` PVC is mounted at `/data`. For local testing, point the
env var at the repo's `data/` directory (same basename, gitignored):

```bash
BTMGR_STATE_DB=$PWD/data/btmgr.db python -m btmgr.app --dry-run
```

## Verifying the install

```bash
# Test Deluge connectivity (will fail outside the k8s cluster — expected)
btmgr test-deluge  # or: python tests/test_deluge_access.py

# Test Torrenting.com peers list
btmgr test-peers  # or: python tests/test_torrenting_peers.py
```

> **Note**: The `btmgr` CLI command (`btmgr.app:main`) is the CronJob entry point. It will be deployed as a k8s CronJob separately. The `test-*` scripts are for local verification.

## Updating dependencies

```bash
# Add a new dependency
uv pip add <package-name>

# Upgrade all dependencies
uv pip sync
```

## Uninstalling

```bash
uv pip uninstall btmgr
deactivate  # exit the venv
rm -rf .venv  # remove the venv
```
