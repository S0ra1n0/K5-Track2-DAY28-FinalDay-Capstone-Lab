-- Chay trong DB `capstone` (POSTGRES_DB) bang superuser, CHI khi volume rong (xem 10-roles-databases.sh).
-- Khong dat tran han muc theo phan khuc o day: gioi han do data contract (pipeline) kiem va quarantine,
-- giang vien can co the ghi du lieu vuot tran vao nguon de thu.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA crm;
CREATE SCHEMA erp;
CREATE SCHEMA serving;

-- updated_at tu cap nhat moi lan UPDATE (de CDC/pipeline thay thoi diem sua)
CREATE FUNCTION public.touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END $$;

CREATE TABLE crm.accounts (
  id           text PRIMARY KEY,                       -- C-1001 ...
  display_name text   NOT NULL,
  region       text   NOT NULL,
  segment      text   NOT NULL CHECK (segment IN ('sme','mid','enterprise')),
  status       text   NOT NULL CHECK (status IN ('active','paused','pending')),
  credit_vnd   bigint NOT NULL CHECK (credit_vnd >= 0),
  updated_at   timestamptz NOT NULL DEFAULT now()
);

-- Xoa khach -> don/yeu cau cua khach xoa theo (CASCADE), de thu "xoa 1 khach thi bien mat khoi Gold" khong vuong FK.
CREATE TABLE erp.orders (
  id          text PRIMARY KEY,                        -- O-...
  account_id  text   NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
  amount_vnd  bigint NOT NULL CHECK (amount_vnd >= 0),
  status      text   NOT NULL CHECK (status IN ('draft','confirmed','paid')),
  updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE SEQUENCE erp.credit_request_seq;                 -- id mac dinh R-<so>; bo sinh du lieu phai setval qua max hien co
CREATE TABLE erp.credit_requests (
  id              text PRIMARY KEY DEFAULT ('R-' || nextval('erp.credit_request_seq')),
  account_id      text   NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
  requested_vnd   bigint NOT NULL CHECK (requested_vnd > 0),
  reason          text   NOT NULL,
  status          text   NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted','approved','rejected')),
  idempotency_key text   NOT NULL UNIQUE,
  updated_at      timestamptz NOT NULL DEFAULT now()
);
ALTER SEQUENCE erp.credit_request_seq OWNED BY erp.credit_requests.id;

CREATE INDEX orders_account_idx ON erp.orders (account_id);
CREATE INDEX credit_requests_account_idx ON erp.credit_requests (account_id);

CREATE TRIGGER accounts_touch BEFORE UPDATE ON crm.accounts        FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();
CREATE TRIGGER orders_touch   BEFORE UPDATE ON erp.orders          FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();
CREATE TRIGGER requests_touch BEFORE UPDATE ON erp.credit_requests FOR EACH ROW EXECUTE FUNCTION public.touch_updated_at();

-- CDC: REPLICA IDENTITY FULL de DELETE/UPDATE mang day du ban ghi cu (bronze/silver xu ly op=d chac chan)
ALTER TABLE crm.accounts        REPLICA IDENTITY FULL;
ALTER TABLE erp.orders          REPLICA IDENTITY FULL;
ALTER TABLE erp.credit_requests REPLICA IDENTITY FULL;

-- Publication cho Debezium (connector dung publication.autocreate.mode=disabled vi cdc khong so huu bang)
CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;

-- Bang phuc vu (Gold da cong bo), pipeline `ingest` ghi trong 1 transaction
CREATE TABLE serving.account_features (
  account_id            text PRIMARY KEY,
  display_name          text   NOT NULL,
  region                text   NOT NULL,
  segment               text   NOT NULL,
  credit_vnd            bigint NOT NULL,
  confirmed_order_count integer NOT NULL DEFAULT 0,      -- don confirmed + paid (docs/DATA-DECISIONS.md)
  confirmed_total_vnd   bigint  NOT NULL DEFAULT 0,      -- tong amount_vnd cua don confirmed + paid
  open_request_count    integer NOT NULL DEFAULT 0,      -- yeu cau status = submitted
  gold_version          bigint  NOT NULL,
  published_at          timestamptz NOT NULL
);
