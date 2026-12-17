# The Row Key: lab repository

The labs for the book *The Row Key: Design, build and run Google Cloud Bigtable*. One folder per chapter under
`labs/`, each with a `run.sh` you can run and the output it produced when it was recorded (`run.out.txt`).

Work in progress: the labs are added chapter by chapter.

## Before you start

1. A Google Cloud project with a Bigtable instance (a free trial instance is enough for most labs).
2. The Google Cloud CLI (`gcloud` and `cbt`), signed in, and Python 3.12.
3. Your settings: `cp .env.example .env` and fill it in. `.env` is never committed.
4. A Python environment: `python -m venv .venv` and `.venv/bin/pip install -r requirements.txt`
   (on Windows: `.venv\Scripts\pip`).

## Run a lab

From the repository root, for example: `bash labs/ch03/run.sh 2>&1 | tee my-ch03.txt`

## Layout

| Path | What it holds |
|---|---|
| `labs/chNN/` | The lab for chapter NN: `run.sh`, its Python files, and the recorded `run.out.txt` |
| `rowkey/` | Shared Python: settings and client helpers |
| `scripts/` | Shared shell helpers, and `check_outputs.sh` (run before every commit) |
