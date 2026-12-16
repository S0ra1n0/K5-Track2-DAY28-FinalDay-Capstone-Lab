#!/bin/bash
# Tu kiem CP2 (Amy-Data): bo sinh xac dinh, nap Postgres, CDC Debezium -> Kafka. Chay tu goc repo, Git Bash.
# Luu y: sua 1 khach va xoa 1 don THAT trong DB (chon ngau nhien bang SQL, khong hardcode).
export MSYS_NO_PATHCONV=1
P=vin-day28-postgres-1; K=vin-day28-kafka-1
psql() { docker exec -i $P psql -U postgres -d capstone -At -F ' | ' "$@"; }
kt() { docker exec $K /opt/kafka/bin/"$@"; }
endoff() { kt kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic "$1" --time -1 2>/dev/null | cut -d: -f3; }
now() { date +%s%N; }

echo "== 1. Bo sinh xac dinh (hai lan chay, python:3.12-slim) =="
for n in 1 2; do
  docker run --rm -v "$(pwd -W)/data:/d:ro" python:3.12-slim python /d/generate.py --out /tmp/g$n | tee /tmp/gen$n.txt
  echo "-- lan $n xong"
done
if diff -q /tmp/gen1.txt /tmp/gen2.txt >/dev/null; then echo "KET QUA: hai lan chay cung sha256 (OK)"; else echo "KET QUA: SHA256 KHAC NHAU (LOI)"; fi

echo; echo "== 2. So dong trong Postgres (capstone) =="
psql -c "select 'crm.accounts', count(*) from crm.accounts union all select 'erp.orders', count(*) from erp.orders union all select 'erp.credit_requests', count(*) from erp.credit_requests"
echo "-- phan khuc / vung:"; psql -c "select segment, count(*) from crm.accounts group by 1 order by 1"; psql -c "select count(distinct region) as so_vung from crm.accounts"
echo "-- don theo trang thai:"; psql -c "select status, count(*) from erp.orders group by 1 order by 1"
echo "-- yeu cau theo trang thai:"; psql -c "select status, count(*) from erp.credit_requests group by 1 order by 1"

echo; echo "== 3. Tran han muc va boi so 1.000.000 =="
psql -c "select 'khach vuot tran', count(*) from crm.accounts where credit_vnd > case segment when 'sme' then 400000000 when 'mid' then 2000000000 else 10000000000 end"
psql -c "select 'yeu cau lam vuot tran (credit + requested)', count(*) from erp.credit_requests r join crm.accounts a on a.id=r.account_id where a.credit_vnd + r.requested_vnd > case a.segment when 'sme' then 400000000 when 'mid' then 2000000000 else 10000000000 end"
psql -c "select 'khong boi 1.000.000', (select count(*) from crm.accounts where credit_vnd % 1000000 <> 0) + (select count(*) from erp.orders where amount_vnd % 1000000 <> 0) + (select count(*) from erp.credit_requests where requested_vnd % 1000000 <> 0)"
echo "-- sequence erp.credit_request_seq vuot max id:"; psql -c "select last_value >= (select max(substr(id,3)::bigint) from erp.credit_requests) from erp.credit_request_seq"

echo; echo "== 4. Connector Debezium =="
curl -s http://127.0.0.1:28115/connectors; echo
curl -s http://127.0.0.1:28115/connectors/vin-postgres-cdc/status | python -c "import sys,json; d=json.load(sys.stdin); print('connector:', d['connector']['state'], '| tasks:', [t['state'] for t in d['tasks']])"
echo "-- publication / slot:"; psql -c "select pubname from pg_publication"; psql -c "select slot_name, plugin, active from pg_replication_slots"

echo; echo "== 5. Topic vin.* va so message snapshot (dem theo op tren toan bo topic) =="
kt kafka-topics.sh --bootstrap-server localhost:9092 --list | grep '^vin\.'
for topic in vin.crm.accounts vin.erp.orders vin.erp.credit_requests; do
  kt kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic $topic --from-beginning --timeout-ms 10000 --property print.key=true 2>/dev/null > /tmp/t.txt
  echo "$topic: snapshot(op=r)=$(grep -c '"op":"r"' /tmp/t.txt) c=$(grep -c '"op":"c"' /tmp/t.txt) u=$(grep -c '"op":"u"' /tmp/t.txt) d=$(grep -c '"op":"d"' /tmp/t.txt) tombstone=$(grep -c $'\tnull$' /tmp/t.txt) | end_offset=$(endoff $topic)"
done
echo "-- dong hien co trong DB: accounts=$(psql -c 'select count(*) from crm.accounts') orders=$(psql -c 'select count(*) from erp.orders') credit_requests=$(psql -c 'select count(*) from erp.credit_requests')"
echo "-- (neu chay lai script, op=u/d/tombstone cua lan truoc con trong topic; snapshot op=r phai bang so dong luc nap seed: 240/2400/320)"

echo "(Tu kiem co ghi vao DB: buoc 6 hoan lai credit_vnd cu; buoc 7 xoa mot don do chinh script INSERT.)"
echo; echo "== 6. UPDATE credit_vnd mot khach ngau nhien -> op=u =="
OFF=$(endoff vin.crm.accounts)
ROW=$(psql -c "select id, credit_vnd from crm.accounts where credit_vnd >= 2000000 order by random() limit 1")
ACC=${ROW%% *}; OLD=${ROW##* }
NEW=$((OLD - 1000000))
echo "Khach duoc chon: $ACC, credit_vnd $OLD -> $NEW (offset topic truoc: $OFF)"
T0=$(now)
psql -c "update crm.accounts set credit_vnd = $NEW where id = '$ACC'"
MSG=$(kt kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic vin.crm.accounts --partition 0 --offset $OFF --max-messages 1 --timeout-ms 30000 --property print.key=true 2>/dev/null)
T1=$(now)
echo "Do tre UPDATE -> thay tren topic: $(( (T1 - T0) / 1000000 )) ms (gom ca khoi dong consumer)"
echo "key: $(echo "$MSG" | cut -f1)"
echo "op : $(echo "$MSG" | grep -o '"op":"[a-z]"')"
echo "ts_ms (source = commit trong DB, ts_ms = connector): $(echo "$MSG" | grep -o '"ts_ms":[0-9]*' | tr '\n' ' ')"
echo "credit_vnd: $(echo "$MSG" | grep -o '"credit_vnd":[0-9]*' | tr '\n' ' ')  (truoc roi sau)"
psql -c "update crm.accounts set credit_vnd = $OLD where id = '$ACC'" >/dev/null && echo "Da hoan lai credit_vnd=$OLD cho $ACC (sinh them 1 su kien op=u)"

echo; echo "== 7. DELETE mot don (khong xoa khach) -> op=d + tombstone =="
OFF=$(endoff vin.erp.orders)
ACC2=$(psql -c "select id from crm.accounts order by random() limit 1")
ORD="O-VERIFY-$(date +%s)"
psql -c "insert into erp.orders (id, account_id, amount_vnd, status) values ('$ORD', '$ACC2', 1000000, 'draft')" >/dev/null
ROW="$ORD | $ACC2 (don do script vua INSERT)"
OFF=$(endoff vin.erp.orders)
echo "Don duoc chon: $ROW (offset topic truoc: $OFF)"
psql -c "delete from erp.orders where id = '$ORD'"
kt kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic vin.erp.orders --partition 0 --offset $OFF --max-messages 2 --timeout-ms 30000 --property print.key=true 2>/dev/null > /tmp/del.txt
n=0; while IFS=$'\t' read -r k v; do n=$((n+1)); if [ "$v" = "null" ]; then echo "msg $n: key=$k value=null  <- TOMBSTONE"; else echo "msg $n: key=$k $(echo "$v" | grep -o '"op":"[a-z]"')"; fi; done < /tmp/del.txt
echo "don con lai trong DB: $(psql -c "select count(*) from erp.orders")"
