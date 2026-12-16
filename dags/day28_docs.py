"""Tài liệu chính sách -> Qdrant `docs`, mỗi 10 phút. Mọi bước idempotent nên chạy đủ chuỗi mỗi lần (không ShortCircuit):
nếu embed lỗi lần trước thì lần sau tự bù."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

from pipeline_client import call_step

with DAG(
    dag_id="day28_docs",
    schedule="*/10 * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(seconds=15), "execution_timeout": timedelta(minutes=10)},
    tags=["day28", "documents"],
) as dag:
    tasks = [PythonOperator(task_id=t, python_callable=(lambda n: lambda **c: call_step(n, **c))(t))
             for t in ("docs_bronze", "docs_silver", "docs_contract", "docs_embed")]
    for a, b in zip(tasks, tasks[1:]):
        a >> b
