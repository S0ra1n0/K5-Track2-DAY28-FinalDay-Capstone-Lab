"""CDC -> Bronze -> Silver -> contract -> Gold -> publish, mỗi phút. cdc_to_bronze dừng sớm khi không có sự kiện mới
và không còn việc dở (changed = sự kiện mới OR pending do lỗi hạ tầng; contract 422 không tạo pending)."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from pipeline_client import call_step

with DAG(
    dag_id="day28_data",
    schedule="* * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(seconds=10), "execution_timeout": timedelta(minutes=5)},
    tags=["day28", "lakehouse"],
) as dag:
    bronze = ShortCircuitOperator(task_id="cdc_to_bronze",
                                  python_callable=lambda **c: bool(call_step("bronze", **c)["changed"]))

    def step(task_id, name):
        return PythonOperator(task_id=task_id, python_callable=lambda **c: call_step(name, **c))

    silver = step("bronze_to_silver", "silver")
    contract = step("contract_check", "contract")
    gold = step("silver_to_gold", "gold")
    publish = step("publish", "publish")
    bronze >> silver >> contract >> gold >> publish
