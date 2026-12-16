#!/usr/bin/env python3
"""Job mot lan `data-seed`: sinh du lieu (DATA_SEED) roi nap vao Postgres `capstone` bang vai tro admin.
Idempotent: neu crm.accounts da co dong thi bo qua (khong xoa, khong ghi de)."""
import csv
import io
import os
import sys
import time

import psycopg

import generate

seed = int(os.environ.get("DATA_SEED", "28"))
dsn = "host=postgres port=5432 dbname=capstone user=postgres password=%s" % os.environ["PG_ADMIN_PASSWORD"]

tables = generate.gen(seed)
sums = generate.write("/tmp/gen", tables)
print("seed=%d" % seed)
for k, (n, h) in sums.items():
    print("%-16s rows=%-5d sha256=%s" % (k, n, h))

def connect():
    # healthcheck postgres di qua unix socket, TCP co the chua san sang: thu lai 30 lan x 2 giay
    for i in range(30):
        try:
            return psycopg.connect(dsn)
        except psycopg.OperationalError as e:
            print("postgres chua san sang (%d/30): %s" % (i + 1, str(e).splitlines()[0]))
            time.sleep(2)
    sys.exit("khong ket noi duoc postgres")


with connect() as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM crm.accounts")
        if cur.fetchone()[0] > 0:
            print("crm.accounts da co du lieu -> bo qua (idempotent)")
            sys.exit(0)
        schema = {"accounts": "crm", "orders": "erp", "credit_requests": "erp"}
        for name in ("accounts", "orders", "credit_requests"):  # dung thu tu FK
            cols, rows = tables[name]
            with cur.copy("COPY %s.%s (%s) FROM STDIN WITH (FORMAT csv, HEADER true)" % (schema[name], name, ",".join(cols))) as cp:
                with open("/tmp/gen/%s.csv" % name, "rb") as f:
                    while chunk := f.read(65536):
                        cp.write(chunk)
        # id yeu cau mau la R-<8 chu so>; dat sequence vuot max de id mac dinh khong dung hang
        cur.execute("SELECT setval('erp.credit_request_seq', GREATEST(1, (SELECT coalesce(max(substr(id, 3)::bigint), 0) FROM erp.credit_requests)))")
        for t in ("crm.accounts", "erp.orders", "erp.credit_requests"):
            cur.execute("SELECT count(*) FROM %s" % t)
            print("%s rows=%d" % (t, cur.fetchone()[0]))
    conn.commit()
print("seed xong")
