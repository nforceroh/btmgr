# btmgr

**btmgr** = "BitTorrent Manager"

A Python CronJob that manages Torrenting.com private tracker torrents through their full lifecycle on Deluge:

1. **Identify candidates** — torrents in Deluge carrying the `completed` label, whose tracker host is `jumbohostpro.eu` or `connecting.center`, and whose `time_added` is ≥3 days ago.
2. **Check the tracker** — fetch the Torrenting.com peers list (cookie from `TORRENTING_COOKIE` env), match candidates by name, and verify the **Requirement met** badge.
3. **Pause** — candidates with requirement met are paused in Deluge and relabeled `completed` → `completed-cooldown`.
4. **Delete** — after ≥24h in cooldown, the torrent **and its data** are removed from Deluge. No tracker interaction needed for deletion.

---

## 📦 Quick start

### 1. Clone & enter the project

```bash
git clone https://github.com/sylvain/btmgr.git
cd btmgr
```

### 2. Set up the Python environment

```bash
# Create and activate the uv-managed venv
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies (uv is bundled; pip works too)
pip install -U pip
pip install deluge-client python-dotenv pytest
```

### 2b. Faster: use the pre-built venv

```bash
source .venv/bin/activate   # already has deluge-client, python-dotenv, pytest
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

### 4. Run the tests

```bash
# Verify Deluge connectivity (will fail outside the k8s cluster — expected)
python tests/test_deluge_access.py

# Verify Torrenting.com peers list access
python tests/test_torrenting_peers.py
```

### 5. Run the CronJob (inside the k8s cluster)

The main entry point is `btmgr/app.py`. Build the image and deploy the CronJob to your k8s cluster:

```bash
docker build -f docker/Dockerfile -t ghcr.io/sylvain/btmgr:0.1.0 .
docker push ghcr.io/sylvain/btmgr:0.1.0
kubectl apply -f manifests/btmgr-cronjob.yaml
```

The CronJob runs hourly by default (overridable via `.spec.schedule`). Each run:

1. Connects to Deluge via the configured `DELUGE_URL`/`DELUGE_PASSWORD`
2. Lists all torrents, filters candidates (label `completed` + tracker host + `time_added` ≥3 days)
3. Fetches `https://torrenting.com/peers` with `TORRENTING_COOKIE`
4. Matches candidates by name, checks the **Requirement met** badge
5. Pauses + relabels candidates with requirement met (`completed` → `completed-cooldown`)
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
├── btmgr/                    # actual package (to be created)
│   ├── __init__.py
│   ├── app.py                  # main entry point (state machine)
├── docker/                 # Dockerfile + .dockerignore
├── manifests/              # k8s manifests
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
# - Pause trigger: both local rule AND tracker badge
# - State: no separate store; inferred from labels each run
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
| **Pause trigger** | **Both** (local rule **and** tracker "Requirement met" badge) — belt and braces |
| **Cooldown state** | Encoded in Deluge label: `completed` → `completed-cooldown` when paused ([ADR-0001](/home/sylvain/gitdev/btmgr/docs/adr/0001-label-encoded-cooldown-state.md)) |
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