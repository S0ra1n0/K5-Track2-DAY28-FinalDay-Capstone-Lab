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
    # Máy trống: LiteLLM/embedding có thể chưa sẵn khi chạy lần đầu -> docs_embed retry đủ dài (10 x 30 s) để Qdrant có đủ point sau ~5 phút.
    default_args={"retries": 10, "retry_delay": timedelta(seconds=30), "execution_timeout": timedelta(minutes=10)},
    tags=["day28", "documents"],
) as dag:
    tasks = [PythonOperator(task_id=t, python_callable=(lambda n: lambda **c: call_step(n, **c))(t))
             for t in ("docs_bronze", "docs_silver", "docs_contract", "docs_embed")]
    for a, b in zip(tasks, tasks[1:]):
        a >> b
