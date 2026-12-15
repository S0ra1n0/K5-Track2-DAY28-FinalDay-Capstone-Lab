-- Quyen toi thieu cho cac vai tro (chay trong DB capstone, chi khi volume rong).
REVOKE ALL ON SCHEMA public FROM PUBLIC;

-- cdc: doc bang nguon (snapshot Debezium). REPLICATION da cap o CREATE ROLE.
GRANT USAGE ON SCHEMA crm, erp TO cdc;
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp TO cdc;
ALTER DEFAULT PRIVILEGES IN SCHEMA crm, erp GRANT SELECT ON TABLES TO cdc;

-- ingest: chi ghi serving.*
GRANT USAGE ON SCHEMA serving TO ingest;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA serving TO ingest;
ALTER DEFAULT PRIVILEGES IN SCHEMA serving GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON TABLES TO ingest;

-- agent_app: doc CRM/ERP/serving; chi INSERT erp.credit_requests (+ sequence de sinh id R-<so>)
GRANT USAGE ON SCHEMA crm, erp, serving TO agent_app;
GRANT SELECT ON ALL TABLES IN SCHEMA crm, erp, serving TO agent_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA crm, erp, serving GRANT SELECT ON TABLES TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
GRANT USAGE ON SEQUENCE erp.credit_request_seq TO agent_app;
