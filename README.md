# LogPulse

**Predictive incident intelligence.** A LangGraph multi-agent system that reads historical application and infrastructure logs, detects abnormal behaviour, correlates it across services, predicts failures before they happen and recommends what to do, with every claim tied to the log lines behind it. It runs locally on an Ollama model.

> Status: phase 1 in progress (ingest, baselines, anomaly detection, evidence-cited briefing).

## How it works

```
scout → baseline → 8 detectors in parallel → triage → annotate → brief ⇄ verify
```

- **Statistics finds, the LLM explains.** Detectors scan every line; the LLM never reads raw lines. It reads message *templates* (tens to hundreds per dataset, cached) and a compact evidence pack.
- **No claim without a citation.** Every statement in the briefing cites evidence ids (`A-0003` anomaly, `T41` template, `M2` metric). A deterministic Verifier rejects uncited statements and numbers that are not in the evidence; the Sentinel gets one retry with the reasons, then failures are dropped.
- **Early signals without labels.** An anomaly that ends shortly before a high-severity one is marked as a precursor, with the lead time an operator would have had.

Run the whole graph on a dataset:

```bash
.venv/Scripts/python -m backend.pipeline openstack
```

## Agents

| # | Agent | Job |
|---|---|---|
| I | Scout | Parses raw logs into one structured table; mines message templates |
| II | Cartographer | Learns baselines; mines metrics from log parameters; annotates templates with the LLM |
| III | Sentinel | Statistical and ML anomaly detection on every window, with evidence |
| IV | Skeptic | Argues each anomaly is benign; only survivors become incidents |
| V | Correlator | Groups anomalies into incidents, finds the root-cause component |
| VI | Oracle | Predicts failure risk and time to failure from precursor signatures |
| VII | Advisor | Recommends actions and answers questions, with citations |
| — | Verifier | Rejects any LLM claim that doesn't cite real evidence |

## Datasets

From [Loghub](https://github.com/logpai/loghub) (see [data/README.md](data/README.md)):

| Dataset | System | Lines | Labels |
|---|---|---|---|
| OpenStack | Cloud infrastructure (Nova) | 207,820 | 4 VM instances with injected failures |
| BGL | Blue Gene/L supercomputer, 215 days | 4,747,963 | Alert category per line |
| HDFS | Hadoop file system, 38.7 hours | 11,175,629 | Normal / anomaly per block |

Labels are used only to score the detectors. No detector reads them.

### Adding a new log

The three datasets above have hand-written adapters. Any other log can be added without code: the Scout learns its format (`backend/learn.py`).

1. **Code first.** It tries known timestamp layouts near the start of each line (ISO, syslog, Apache, epoch and others), then classifies the header columns that follow: level words, low-cardinality component names, hosts, numbers. The rest of the line is the message. JSON-lines logs are read by key.
2. **Model second.** If code cannot explain the lines, the local model proposes a regular expression with named groups and a timestamp format.
3. **Checked by code.** Either proposal is tested on held-out lines from the middle and end of the file, which the proposer never saw. It is accepted only if at least 95% parse.

A recurring identifier (block id, container id, job id, UUID, request id) becomes the session, so the per-session detectors run too. If there is no level column, the level is inferred from words like *error*, *exception* or *timeout*. The window size is chosen from the file's time span. Added logs have no labels, so their detections are reported but not scored.

## Run with Docker

The image packs the API and the built dashboard; Compose also starts Ollama and pulls the model. No local Python, Node or Ollama needed.

```bash
docker compose up --build        # then open http://localhost:8000
```

- **Smaller machine:** pick a lighter model, e.g. `LOGPULSE_MODEL=qwen3:4b docker compose up --build` (PowerShell: `$env:LOGPULSE_MODEL="qwen3:4b"` first).
- **NVIDIA GPU:** `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build`.
- **Pipeline commands** run in the same container: `docker compose run --rm app python -m backend.pipeline openstack`.
- `./data` is mounted into the container, so processed data and caches persist between runs. Datasets are not in the image: see [instructions.md](instructions.md).

## Setup (without Docker)

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # Windows (use .venv/bin/python on macOS/Linux)
ollama pull qwen3.5:9b
```

Ingest a dataset into Parquet (after placing raw files under `data/raw/`):

```bash
.venv/Scripts/python -m backend.ingest openstack
```

## Dashboard

```bash
cd frontend && npm install    # first time
start.bat                     # Windows: API on :8000, dashboard on :5173
```

The home page tells the story on a 3D "log terrain" built from a real dataset (time x component, height = log volume): as you scroll, the agents read the logs, learn baselines, sweep for anomalies, link early signals and pin the evidence.

The dashboard is a live view of the event stream: the verified briefing with citation chips that link to their evidence, the scoreboard against labels, and a Live run screen that shows which agent is working, every handoff and decision, the model's output token by token, token use and cost, and a button to stop the run.

The Analysis screen draws every metric for a dataset from the saved run: the log trace with found anomalies against labels, a scoreboard (recall, precision, F1), per-detector performance, a component x time heatmap, anomalies by detector and severity, early-signal lead times, anomaly strength over time, the most frequent templates with the model's meanings, and metrics mined from log text. Charts are hand-drawn SVG with hover readouts.

If port 8000 is taken, run the API on another port and point the dashboard at it: `LOGPULSE_API=http://127.0.0.1:8001 npx vite`.

## API

```bash
.venv/Scripts/python -m uvicorn backend.main:app --port 8000
```

| Endpoint | What it returns |
|---|---|
| `GET /api/datasets` | Each dataset's status, profile and headline score |
| `POST /api/datasets/{ds}/run` | Starts the agent graph in the background |
| `POST /api/datasets/{ds}/stop` | Human stop: cancels a live run at once (an open model stream is closed) |
| `GET /api/datasets/{ds}/windows` | Per-window volume, errors, warnings and mined metrics |
| `GET /api/datasets/{ds}/templates` | Message templates with LLM annotations and metric slots |
| `GET /api/datasets/{ds}/anomalies[/{id}]` | Ranked anomalies; one anomaly with its raw evidence lines |
| `GET /api/datasets/{ds}/brief` | The verified Sentinel briefing |
| `GET /api/datasets/{ds}/terrain` | Time x component log-volume grid with anomalies and early-signal links (home page) |
| `GET /api/datasets/{ds}/incidents` | Incidents from the Correlator: grouped anomalies, root cause, chain, lead time |
| `GET /api/datasets/{ds}/evaluation` | Scores against labels (per instance, block or alert episode) |
| `GET /api/datasets/{ds}/lines` | Raw log lines by id, time range, template or session |
| `GET /api/audit` | Hash-chained event ledger and a chain check |
| `WS /ws` | Recent events, then live agent steps, handoffs, decisions, the model's token stream and heartbeats |

## Stack

FastAPI · LangGraph · Ollama (`qwen3.5:9b`) · Drain3 · DuckDB + Parquet · scikit-learn · React + Vite + Tailwind · three.js (react-three-fiber) · Lenis
