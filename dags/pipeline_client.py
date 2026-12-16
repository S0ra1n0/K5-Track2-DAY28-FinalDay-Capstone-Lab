"""Gọi bước pipeline qua HTTP. 422 (vi phạm contract) -> AirflowFailException: KHÔNG retry."""
import os

import requests
from airflow.exceptions import AirflowFailException

URL = os.environ.get("PIPELINE_URL", "http://pipeline:8000")
TOKEN = os.environ["PIPELINE_TOKEN"]


def call_step(step, **context):
    run_id = context["run_id"] if "run_id" in context else "manual"
    r = requests.post(f"{URL}/steps/{step}", json={"airflow_run_id": run_id},
                      headers={"Authorization": f"Bearer {TOKEN}"}, timeout=600)
    if r.status_code == 422:
        raise AirflowFailException(f"contract vi phạm ở {step}: {r.text[:1500]}")
    r.raise_for_status()  # 5xx -> task fail -> retry theo retries
    return r.json()
