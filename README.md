# epb-bittensor-monitor

Open-source Bittensor miner and validator health monitor with ePanicButton alerting.

`epb-bt-monitor` watches subnet neurons for axon failures, stale validator weights, emission/incentive/trust drops, and deregistration risk. When a check stays failed, it sends an alert through the ePanicButton Public API so the operator gets a desktop pop-up, mobile push, and email.

This repository is the **Track 2 (Developer Tools & Infrastructure)** submission for the 2026 Bittensor Global Hackathon: monitoring and analytics for subnet health, emissions, rankings, and consensus anomalies.

## Disclosure

**ePanicButton is an existing commercial alerting platform.** The ePanicButton backend, portal, and delivery stack are pre-existing products.

**This repository is the new hackathon work:** the open-source Bittensor monitor, its checks, anti-noise controls, CLI, deployment templates, and the ePanicButton Public API integration.

## Why this exists

A miner or validator can go down, stop setting weights, or lose emission while the operator is away from Discord or Telegram. Those chat alerts are easy to mute or miss. This monitor pages through ePanicButton instead, with stable incident IDs and cooldowns so a flapping node does not create an alert storm.

## 5-minute quick-start

Python 3.10+ is required. The `bittensor` SDK is optional: demo and dry-run mode work without it.

```bash
git clone https://github.com/epanicbutton-Admin/epb-bittensor-monitor.git
cd epb-bittensor-monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Offline demo: mock metagraph, scripted failure, no API key required
epb-bt-monitor check --demo --dry-run --mock-failure

# Real config
epb-bt-monitor init
# edit config.yaml with your netuid / uid or hotkey
cp .env.example .env   # put EPB_API_KEY in the environment, never in git
export EPB_API_KEY=... # from the ePanicButton portal

epb-bt-monitor check-config --config config.yaml
epb-bt-monitor test-alert --config config.yaml --dry-run
epb-bt-monitor check --config config.yaml --dry-run
```

To read live Finney or testnet metagraphs:

```bash
pip install -e ".[chain]"
epb-bt-monitor once --config config.yaml --dry-run
epb-bt-monitor run --config config.yaml
```

`--dry-run` works without an ePanicButton key, so the checks can be tried first.

## CLI

| Command | Purpose |
|---|---|
| `epb-bt-monitor init` | Write `config.yaml` from the sample |
| `epb-bt-monitor check-config` | Validate config and print a summary |
| `epb-bt-monitor test-alert` | Send one test alert to confirm the key and Message IDs |
| `epb-bt-monitor check` / `once` | Run all checks once |
| `epb-bt-monitor run` | Keep running every `interval_seconds` |
| `--dry-run` | Print the Public API request; send nothing |
| `--demo` | Use the built-in mock metagraph |
| `--mock-failure` | With `--demo`, start the failure scenario immediately |
| `--cycles N` | Stop after N cycles (useful when recording a demo) |

`epb-monitor` is installed as an alias of `epb-bt-monitor`.

## Architecture

```
config.yaml + env
        │
        ▼
   CLI (init / check / run / test-alert)
        │
        ▼
   Monitor engine  ── consecutive failures, cooldowns, recovery
        │
        ├── Chain provider
        │     ├── bittensor SDK (Finney / test / local)   [optional extra]
        │     └── mock / --demo provider
        ├── Checks: axon, serving, weights, emissions,
        │           deregistration, missed_blocks, http, process
        ├── Local JSON state (incident ids, history)
        └── ePanicButton client  POST /public/v1/alerts
```

The monitor talks to ePanicButton only over HTTPS with an API key. Chain reads go through a provider interface, so unit tests and the hackathon demo run without the SDK.

## Checks and default thresholds

Each threshold fires only after `alerts.consecutive` failed checks (default 3). A recovered check sends one `info` alert when `notify_recovery: true`. Chain RPC failures are retried and logged; they raise a separate "cannot reach chain" warning and are not reported as a node failure.

| Check | Detects | Default trigger |
|---|---|---|
| `axon` | Missing or unreachable axon IP/port | Unreachable or timed out → critical |
| `serving` | Neuron no longer marked serving | Serving false → warning |
| `weights` | Stale validator `last_update` | Half the activity window → warning; full window → critical |
| `emissions` | Emission, incentive, trust, or consensus drop | Drop > 30% vs recent average → warning; emission 0 → critical |
| `deregistration` | Low pruning score / rank drop / UID lost | Bottom N and not immune → warning; unregistered → critical |
| `missed_blocks` | Local node behind chain head | Lag > N blocks → warning |
| `http` | Optional URL health | Non-2xx or timeout → warning |
| `process` | Optional host process | Not running → critical |

Immunity uses `(current_block - block_at_registration) < immunity_period`. The subnet owner hotkey is treated as immune.

## ePanicButton Public API

The client matches the built Public API contract:

```
POST {EPB_API_URL}/public/v1/alerts
X-EPB-Api-Key: <key>
Idempotency-Key: <stable incident id>
Content-Type: application/json

{
  "messageId": 102,
  "description": "CRITICAL: axon 1.2.3.4:8091 not responding (3 checks)",
  "location": "finney netuid 19 uid 42",
  "metadata": {
    "source": "miner-19-42:axon",
    "check": "axon",
    "severity": "critical",
    "netuid": 19,
    "uid": 42
  }
}
```

- Default base URL: `https://stag.epanicbutton.com`
- Only `X-EPB-Api-Key` is sent (`X-API-Key` and Bearer are not used)
- **202** = alert fired
- **200** = success without a new page (`suppressed` cool-down or `idempotentReplay`)
- **429** = wait for `Retry-After`, then retry
- **5xx / 502** = retry with backoff
- **400 / 401 / 403 / 422** = log and stop retrying that alert
- The API key is read from the environment or a file and is never written to logs

### Anti-noise controls

- Deterministic `Idempotency-Key`: `btm-{network}-{netuid}-{hotkey or uid}-{check}-{incident_start}`
- Per-check cooldowns (default 30 minutes warning, 15 minutes critical)
- Distinct `metadata.source` per neuron and check (for example `miner-19-42:axon`) so the server cool-down is scoped
- Client rate budget of 10 calls per minute; overflow is combined into one "N more warnings" alert
- One recovery notice when the check returns to normal

Severity maps to Message IDs in config. If no mapping is set, the key's default Message is used.

## Configuration reference

See [`config.example.yaml`](config.example.yaml). Environment variables override config:

| Variable | Overrides |
|---|---|
| `EPB_API_KEY` | API key (`epanicbutton.api_key_env` can rename this) |
| `EPB_API_URL` | `epanicbutton.url` |
| `BT_NETWORK` | `network` (`finney` \| `test` \| `local`) |

Main fields:

- `provider`: `bittensor` or `mock`
- `targets[]`: `name`, `netuid`, `uid` or `hotkey`, `role`, `checks`
- `http_checks[]` / `process_checks[]`: optional host checks
- `local_node`: optional missed-block comparison
- `epanicbutton.messages`: `critical` / `warning` / `info` Message IDs
- `alerts.consecutive`, `alerts.cooldown_minutes`, `alerts.notify_recovery`
- `thresholds.*`: per-check limits

## Demo video flow

```bash
epb-bt-monitor check --demo --dry-run --cycles 10
```

`--demo` loads a mock subnet 19 with miner UID 42 and validator UID 7, and starts from a fresh demo state file. `--mock-failure` marks the miner axon unreachable, drops serving and emission, and stalls validator weights so the consecutive-failure rule can fire during a short recording. Without `--mock-failure`, the first cycle is healthy, later cycles fail, and a recovery notice is printed after the mock recovers. `check` exits 1 when any critical finding is present.

To send a real STAG alert during the recording, set `EPB_API_KEY` and omit `--dry-run` after confirming the STAG account does not broadcast to production.

## Deployment

### Docker

```bash
cp config.example.yaml config.yaml
cp .env.example .env
docker compose up -d --build
```

Live chain reads need the SDK in the image:

```bash
docker build --build-arg INSTALL_CHAIN=1 -t epb-bittensor-monitor .
docker run -d --name epb-monitor -e EPB_API_KEY -v "$PWD/config.yaml:/app/config.yaml" epb-bittensor-monitor run --config /app/config.yaml
```

A demo container is available with `docker compose --profile demo up epb-monitor-demo`.

### systemd

```bash
sudo useradd --system --home /opt/epb-bittensor-monitor epb-monitor
sudo mkdir -p /etc/epb-bittensor-monitor
sudo cp deploy/epb-monitor.service /etc/systemd/system/
sudo cp deploy/environment.example /etc/epb-bittensor-monitor/environment
# edit the EnvironmentFile and config, then:
sudo systemctl enable --now epb-monitor
```

The unit runs `epb-bt-monitor run`, restarts on failure, and reads the key from `EnvironmentFile`.

## Development

```bash
pip install -e ".[dev]"
pytest --cov=epb_monitor --cov-report=term-missing
```

Tests use a fake chain and a fake Public API. They cover 202/200 suppressed/replay handling, 429/502 retries, 401/403/422 stop conditions, cooldown and idempotency, every check, and the CLI.

## License

MIT. See [LICENSE](LICENSE).
