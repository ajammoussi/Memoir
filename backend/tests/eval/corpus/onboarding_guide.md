# Onboarding guide

## First day

Install Python 3.12 and Node 20. Start Postgres and Qdrant with docker compose. Run the Alembic
migrations, then start the worker and the API. Point the UI at http://localhost:8000/api.

## First task

Add a local folder as a source. Confirm that documents appear in the workspace status endpoint
within a few seconds. Open a document and check that its summary and topics were extracted.

## Conventions

- One API and one worker own all ingestion.
- Every answer must cite evidence.
- Read [architecture notes](architecture_notes.md) before changing the pipeline.

TODO: add a screenshot of the constellation graph to this guide by 2026-02-01.
