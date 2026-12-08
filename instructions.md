# Adding the datasets

The datasets are not in git or in the Docker image (they are several GB). The container reads them from the `./data` folder of your checkout, which is mounted at `/app/data`.

## Option A: copy already-processed data (fastest)

Ask the teammate who has the datasets for their `data/processed/` and `data/cache/` folders and copy them into your `LogPulse/data/` folder. Then run:

```bash
docker compose up --build
```

## Option B: start from raw logs

1. Download from [Loghub](https://github.com/logpai/loghub) (or copy from the teammate) and place the files exactly like this:

   ```
   data/raw/openstack/openstack_abnormal.log
   data/raw/openstack/openstack_normal1.log
   data/raw/openstack/openstack_normal2.log
   data/raw/openstack/anomaly_labels.txt

   data/raw/bgl/BGL.log

   data/raw/hdfs/HDFS.log
   data/raw/hdfs/preprocessed/anomaly_label.csv
   ```

2. Ingest each dataset into Parquet:

   ```bash
   docker compose run --rm app python -m backend.ingest openstack
   docker compose run --rm app python -m backend.ingest bgl
   docker compose run --rm app python -m backend.ingest hdfs
   ```

3. Start the app with `docker compose up --build`, open http://localhost:8000 and run the pipeline from the dashboard, or:

   ```bash
   docker compose run --rm app python -m backend.pipeline openstack
   ```

You only need to ingest the datasets you want to show.

## Docker test status

- **Tested:** the image builds, and the API, dashboard and live connection (`/ws`) work inside the container. `./data` is mounted correctly.
- **Not yet tested: the LLM side.** The `ollama` and `model-pull` services and the model download (~6 GB for `qwen3.5:9b`) have not been run in Docker, so annotation, briefing, Skeptic and Advisor calls are unverified. Smoke test it on a machine that has the datasets: run `docker compose up --build`, start a pipeline run from the dashboard and check that the Live run screen streams model output.
