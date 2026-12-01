# btmgr

**btmgr** = "BitTorrent Manager"

A Python CronJob that manages Torrenting.com private tracker torrents through their full lifecycle on Deluge:

1. **Identify candidates** — torrents in Deluge carrying the `completed` label, whose tracker host is `jumbohostpro.eu` or `connecting.center`, and whose `time_added` is ≥3 days ago.
2. **Check the tracker** — fetch the Torrenting.com peers list (cookie from `TORRENTING_COOKIE` env), match candidates by name, and verify the **Requirement met** badge.
3. **Relabel** — candidates with requirement met remain running in Deluge and are relabeled `completed` → `completed-cooldown`.
4. **Delete** — after ≥24h in cooldown, the torrent **and its data** are removed from Deluge. No tracker interaction needed for deletion.

---

## 📦 Quick start

### 1. Clone & enter the project

```bash
git clone https://github.com/nforceroh/btmgr.git
cd btmgr
```

### 2. Set up the Python environment

Using [uv](https://docs.astral.sh/uv/) is recommended:

```bash
# Install uv first if it is not already available:
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create and activate the project environment
uv venv .venv
source .venv/bin/activate

# Install btmgr and its dependencies in editable mode
uv pip install -e .
```

Alternatively, use Python's built-in `venv` and pip:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 3. Configure your `.env`

Copy the template and fill in your values:

```bash
cp .env.example .env
# Then edit .env with your values (see below)
```

**.env variables:**

| Variable | Required? | Example | Description |
|----------|-----------|---------|-------------|
| `DELUGE_URL` | yes | `https://deluge.k3s.nf.lab/json` | Deluge endpoint — include `/json` for Web UI JSON-RPC mode, or omit for daemon RPC mode (port 58846) |
| `DELUGE_PASSWORD` | yes | `your_deluge_password` | Password for Deluge authentication (Web UI or daemon, depending on mode) |
| `TORRENTING_COOKIE` | yes | `f3ab64; tt_du=1795886006` | Cookie string for `https://torrenting.com/peers` (your private tracker session) |
| `MINIMUM_SEED_TIME` | no | `72` | Minimum seed age before a candidate can be relabeled, in whole hours (default: 72) |
| `DELETE_COOLDOWN_TIME` | no | `24` | Time a relabeled torrent remains before deletion, in whole hours (default: 24) |
| `SMTP_HOST` | no | `smtp.example.com` | SMTP server hostname; when set, sends email on Torrenting.com Hit & Run / seed-back alerts |
| `SMTP_PORT` | no | `587` | SMTP server port (default: `587`) |
| `SMTP_TLS` | no | `starttls` | TLS mode: `starttls` (default for 587), `ssl` (default for 465), or `none` (default for 25) |
| `SMTP_VERIFY_TLS` | no | `true` | Verify SMTP TLS certificates (`false` allows self-signed internal relays) |
| `SMTP_USER` | no | `alerts@example.com` | Optional SMTP username (if unset, skips `AUTH`) |
| `SMTP_PASSWORD` | no | `your_smtp_password` | SMTP password (required when `SMTP_USER` is set) |
| `SMTP_FROM` | no | `btmgr@example.com` | Sender address (defaults to `SMTP_USER` when set) |
| `SMTP_TO` | no | `you@example.com` | Comma-separated recipient address(es) (required when `SMTP_HOST` is set) |
| `ALERT_RESEND_HOURS` | no | `24` | Minimum hours before re-sending an unchanged Hit & Run alert (`0` = every run) |

### 4. Run the tests

```bash
# Build and run the container smoke tests:
make test

# Verify Deluge connectivity (will fail outside the k8s cluster — expected)
python tests/test_deluge_access.py

# Verify Torrenting.com peers list access
python tests/test_torrenting_peers.py

# Send a test Hit & Run alert email using your SMTP_* variables in .env
python tests/test_smtp_notify.py

# Run offline unit tests
python -m unittest tests/test_btmgr.py -v
```

### 5. Run locally during development

With `.env` configured and the virtual environment activated, run the manager
locally in dry-run mode first. This connects to Deluge and checks the tracker,
but does not relabel or delete any torrents:

```bash
btmgr --dry-run --verbose
```

To apply relabeling and deletion locally after reviewing the dry-run output,
omit `--dry-run`:

```bash
btmgr --verbose
```

The local SQLite state file defaults to `/data/btmgr.db`. Override it with a
path writable by your development user:

```bash
btmgr --dry-run --state-db ./data/btmgr.db
```

### 6. Run the CronJob (inside the k8s cluster)

The main entry point is `btmgr/app.py`. Build the image and deploy the CronJob to your k8s cluster:

```bash
make build TAG=0.1.0
kubectl apply -f k8s/btmgr-cronjob.yaml
```

Pushes to `main`, version tags, pull requests, and the weekly schedule build
and test the image through the shared
[nforceroh/.github](https://github.com/nforceroh/.github) workflow. Publishes
from `main` and version tags go to `ghcr.io/nforceroh/btmgr`; the workflow is
the only publisher.

The CronJob runs hourly by default (overridable via `.spec.schedule`). Each run:

1. Connects to Deluge via the configured `DELUGE_URL`/`DELUGE_PASSWORD`
2. Lists all torrents, filters candidates (label `completed` + tracker host + `time_added` ≥3 days)
3. Fetches `https://torrenting.com/peers` with `TORRENTING_COOKIE`
4. Matches candidates by name, checks the **Requirement met** badge
5. Relabels candidates with requirement met while leaving them running (`completed` → `completed-cooldown`)
6. Deletes torrents in `completed-cooldown` for ≥24h (removes torrent + data from Deluge)
7. Logs results and exits

---

## 🛠 Development (for contributors)

### Project layout

```
btmgr/
├── .env                  # runtime secrets (gitignored)
├ .venv/                  # Python venv (gitignored)
├── tests/                     # connectivity test scripts
│   ├── test_deluge_access.py
│   └── test_torrenting_peers.py
├── btmgr/                  # Python package
│   ├── __init__.py
│   ├── app.py                  # main entry point (state machine)
├── Dockerfile              # production image
├── k8s/                    # Kubernetes manifests
│   ├── deluge.py          # Deluge RPC client wrapper
│   ├── tracker.py          # Torrenting.com peers fetcher + badge parser
│   └── state.py            # cooldown state machine (label-encoded, per ADR-0001)
├── docs/
│   ├── adr/                # Architecture Decision Records
│   │   └── 0001-label-encoded-cooldown-state.md
│   └── context.md          # Glossary of key terms
└── README.md               # you are here
```

### Adding the CronJob module

```bash
# Create the package skeleton
mkdir -p btmgr/docs/adr
# Then create btmgr/__init__.py, btmgr/app.py, etc.
# See the design decisions captured in the grill-with-docs sessions:
# - Q1–Q23 answered, all "yes"
# - Cooldown state encoded in Deluge label (ADR-0001)
# - Candidate gate: label `completed` + added ≥3 days + tracker host
# - Cooldown trigger: both local rule AND tracker badge
# - State: Deluge labels plus the SQLite cooldown clock
```

### Running tests locally

```bash
# From the project root, with venv active:
pytest -v
```

Tests currently include:

- `tests/test_deluge_access.py` — verifies Deluge RPC connection (structure; expected to fail with `No route to host` outside the cluster)
- `tests/test_torrenting_peers.py` — verifies Torrenting.com peers list fetch (connectivity confirmed; badge parsing is JS-rendered)

### Local testing without a cluster

If you don't have a reachable Deluge daemon, you can still run the Torrenting.com test:

```bash
python tests/test_torrenting_peers.py
```

It fetches `https://torrenting.com/peers` with your cookie and confirms 200 response.

For Deluge logic testing without a real daemon, the script uses `deluge-client` with configurable URL/mode. Point `DELUGE_URL` at `http://127.0.0.1:58846` after starting a local `deluged -d`, or mock the client (see `tests/test_deluge_access.py` for the entry point).

---

## 📜 Design decisions (from grill-with-docs)

All 23 questions were answered. Highlights:

| Decision | Detail |
|----------|--------|
| **Transport** | Deluge daemon RPC via `deluge-client`; URL mode: `/json` → Web UI JSON-RPC (port 8112), otherwise daemon RPC (port 58846) |
| **Candidate gate** | Label `completed` **+** `time_added` ≥3 days **+** tracker host in (`jumbohostpro.eu`, `connecting.center`) |
| **Cooldown trigger** | Local rule **and** tracker "Requirement met" badge — relabel while leaving the torrent running |
| **Cooldown state** | Encoded in Deluge label: `completed` → `completed-cooldown` ([ADR-0001](/home/sylvain/gitdev/btmgr/docs/adr/0001-label-encoded-cooldown-state.md)) |
| **Deletion** | After ≥24h cooldown, `remove()` + data; no tracker interaction needed |
| **State store** | No separate PVC/DB/SQLite — state lives in Deluge labels; survives pod restarts |
| **Cron cadence** | Hourly default, overridable via k8s `schedule`; strictly idempotent per run |
| **Safety** | Strictly candidates only; log-and-skip on anomalies; idempotent per run |
| **Language/stack** | Python 3, `deluge-client`, `python-dotenv`, pytest |

---

## 📄 License

MIT — feel free to fork, modify, and use. Please retain attribution.

---

## 🙏 Acknowledgments

- Design driven by [grill-with-docs] and [domain-modeling] skills
- Issue tracker setup via [setup-matt-pocock-skills]
- Cookie management and Torrenting.com API patterns inspired by private tracker conventions