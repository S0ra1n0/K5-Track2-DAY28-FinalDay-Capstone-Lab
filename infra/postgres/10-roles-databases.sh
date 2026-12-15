#!/bin/bash
# LUU Y: moi file trong /docker-entrypoint-initdb.d CHI chay khi volume du lieu RONG (lan khoi tao dau tien).
# Doi schema/vai tro sau do = viet migration hoac xoa volume `postgres-data` roi `up` lai.
# Buoc 1/3: vai tro + CSDL phu. DB mac dinh `capstone` do POSTGRES_DB tao; mat khau doc tu bien moi truong (.env).
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v cdc_pw="$CDC_PASSWORD" -v ingest_pw="$INGEST_DB_PASSWORD" -v app_pw="$APP_DB_PASSWORD" \
  -v airflow_pw="$AIRFLOW_DB_PASSWORD" -v litellm_pw="$LITELLM_DB_PASSWORD" \
  -v langfuse_pw="$LANGFUSE_DB_PASSWORD" -v agent_pw="$AGENT_DB_PASSWORD" <<'SQL'
-- Vai tro toi thieu quyen: khong SUPERUSER, khong CREATEDB, khong CREATEROLE.
CREATE ROLE cdc         LOGIN REPLICATION PASSWORD :'cdc_pw';     -- Debezium: doc nguon + replication slot
CREATE ROLE ingest      LOGIN PASSWORD :'ingest_pw';              -- pipeline: ghi serving.*
CREATE ROLE agent_app   LOGIN PASSWORD :'app_pw';                 -- agent/MCP: doc, chi INSERT credit_requests
CREATE ROLE airflow     LOGIN PASSWORD :'airflow_pw';
CREATE ROLE litellm     LOGIN PASSWORD :'litellm_pw';
CREATE ROLE langfuse    LOGIN PASSWORD :'langfuse_pw';
CREATE ROLE agent_state LOGIN PASSWORD :'agent_pw';               -- LangGraph checkpoint

CREATE DATABASE airflow  OWNER airflow;
CREATE DATABASE litellm  OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent    OWNER agent_state;

-- Thu hoi CONNECT mac dinh cua PUBLIC: moi DB chi cho vai tro cua no (+ superuser).
REVOKE ALL ON DATABASE capstone FROM PUBLIC;
REVOKE ALL ON DATABASE airflow  FROM PUBLIC;
REVOKE ALL ON DATABASE litellm  FROM PUBLIC;
REVOKE ALL ON DATABASE langfuse FROM PUBLIC;
REVOKE ALL ON DATABASE agent    FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;
SQL
