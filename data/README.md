# data/

Datasets are not committed (see `.gitignore`). Expected layout:

```
data/
  raw/
    openstack/     Loghub OpenStack (logs + anomaly label file)
    bgl/           Loghub BGL (BGL.log, per-line alert labels)
    hdfs/          Loghub HDFS_v1 (HDFS.log + anomaly_label.csv)
    bosch/         the dataset Bosch shares at the event
  processed/       canonical Parquet written by backend/ingest
  cache/           cached LLM template annotations
```

Sources:
- Loghub: https://github.com/logpai/loghub (full datasets are linked from its README; the `*_2k` samples in the repo are good for a first run)
- AIT preprocessing scripts: https://github.com/ait-aecid/anomaly-detection-log-datasets
