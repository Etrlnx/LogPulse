# LogPulse

**Predictive incident intelligence.** A LangGraph multi-agent system that replays historical application and infrastructure logs as if they were live, detects abnormal behaviour, correlates it across services, predicts failures before they happen, and recommends what to do, with every claim tied to the log lines behind it. It runs locally on an Ollama model.

Built at the Bosch hackathon.

> Status: planning. No code yet.

- [docs/PROBLEM.md](docs/PROBLEM.md): the brief, transcribed from the event slides
- [docs/APPROACH.md](docs/APPROACH.md): architecture, agents, data plan, two-day plan and demo script

## Agents

| # | Agent | Job |
|---|---|---|
| I | Scout | Learns an unknown log format and writes its parser |
| II | Cartographer | Mines log templates; annotates each once with the LLM |
| III | Sentinel | Statistical and ML anomaly detection on every window |
| IV | Skeptic | Argues each anomaly is benign; only survivors become incidents |
| V | Correlator | Groups anomalies into incidents, finds the root-cause component |
| VI | Oracle | Predicts failure risk and time to failure from precursor signatures |
| VII | Advisor | Recommends actions and answers questions, with citations |
| — | Verifier | Rejects any LLM claim that doesn't cite real evidence |

## Stack

FastAPI · LangGraph · Ollama (`qwen3.5:9b`) · Drain3 · DuckDB + Parquet · scikit-learn · React 19 + Vite + Tailwind v4

## Datasets

- [Loghub](https://github.com/logpai/loghub): OpenStack, BGL, HDFS
- [AIT anomaly-detection log datasets](https://github.com/ait-aecid/anomaly-detection-log-datasets)
- The Bosch dataset, shared during the event

Datasets live in `data/` and are not committed. See [data/README.md](data/README.md).
