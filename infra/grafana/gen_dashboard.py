#!/usr/bin/env python3
"""Sinh infra/grafana/dashboards/day28-overview.json (chạy lại khi sửa panel: python3 infra/grafana/gen_dashboard.py)."""
import json, os

DS = {"type": "prometheus", "uid": "prometheus"}
panels = []
_id = [0]


def add(kind, title, exprs, x, y, w, h, unit=None, legends=None, desc=None, extra=None):
    _id[0] += 1
    p = {
        "id": _id[0], "type": kind, "title": title, "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [
            {"refId": chr(65 + i), "datasource": DS, "expr": e, "legendFormat": (legends or [""] * 9)[i],
             "range": True, "instant": kind in ("stat", "gauge", "table")}
            for i, e in enumerate(exprs)
        ],
        "fieldConfig": {"defaults": {"unit": unit or "short"}, "overrides": []},
    }
    if desc:
        p["description"] = desc
    if extra:
        p.update(extra)
    panels.append(p)


stat_opts = {"options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", "graphMode": "area"}}

# Hàng 1: sức khỏe tổng
add("stat", "Target up / tổng", ["sum(up)"], 0, 0, 4, 4,
    extra=dict(stat_opts), desc="Số target đang up (mục tiêu 10/10)")
panels[-1]["targets"][0]["legendFormat"] = "up"
add("stat", "Tổng số target", ["count(up)"], 4, 0, 3, 4, extra=dict(stat_opts))
add("stat", "Phiên bản Gold đã công bố", ["max(day28_pipeline_gold_version)"], 7, 0, 4, 4, extra=dict(stat_opts))
add("stat", "Chi phí LLM (USD, tích lũy)", ["sum(litellm_spend_metric_total)"], 11, 0, 4, 4, unit="currencyUSD", extra=dict(stat_opts))
add("stat", "Tỷ lệ chat thành công 1h", ["day28:chat_availability:ratio_1h"], 15, 0, 4, 4, unit="percentunit", extra=dict(stat_opts))
add("stat", "Nhịp tim bronze / 15 phút", ["day28:pipeline_bronze_heartbeat:increase15m"], 19, 0, 5, 4, extra=dict(stat_opts),
    desc="0 kéo dài = PipelineStalled (không phải 'từ lần publish cuối')")

# Hàng 2
add("table", "Target up/down theo job", ["up"], 0, 4, 8, 8, desc="1 = up, 0 = down",
    extra={"transformations": [{"id": "organize", "options": {"excludeByName": {"Time": True, "__name__": True}}}]})
add("timeseries", "Độ trễ p95: agent-api vs LiteLLM (giây)",
    ["day28:chat_latency_p95:5m", "day28:litellm_latency_p95:5m"], 8, 4, 8, 8, unit="s", legends=["agent-api chat p95", "LiteLLM request p95"])
add("timeseries", "Token vào/ra (token/giây)",
    ["sum(rate(litellm_input_tokens_metric_total[5m]))", "sum(rate(litellm_output_tokens_metric_total[5m]))"],
    16, 4, 8, 8, legends=["vào", "ra"])

# Hàng 3
add("timeseries", "Chi phí LLM theo model (USD/giờ)", ["sum by (model) (increase(litellm_spend_metric_total[1h]))"], 0, 12, 8, 8,
    unit="currencyUSD", legends=["{{model}}"])
add("timeseries", "Chat theo outcome (/phút)", ["sum by (outcome) (rate(day28_agent_chats_total[5m])) * 60"], 8, 12, 8, 8, legends=["{{outcome}}"])
add("timeseries", "Gọi tool theo tên (/phút)", ["sum by (tool) (rate(day28_agent_tool_calls_total[5m])) * 60"], 16, 12, 8, 8, legends=["{{tool}}"],
    desc="Metric day28_agent_tool_calls_total{tool} do agent-api phát (thêm ngoài danh sách bắt buộc)")

# Hàng 4
add("timeseries", "Tool bị từ chối theo vai trò (tăng 15 phút)", ["sum by (tool, role) (increase(day28_agent_tool_denied_total[15m]))"], 0, 20, 8, 8,
    legends=["{{tool}} / {{role}}"])
add("timeseries", "Độ tươi: tuổi bản công bố & độ trễ CDC (giây)",
    ["max(day28_pipeline_published_seconds)", "max(day28_pipeline_cdc_delay_seconds)"], 8, 20, 8, 8, unit="s",
    legends=["tuổi bản công bố", "CDC delay"], desc="Chỉ để xem; cảnh báo độ tươi dựa nhịp tim bronze, không dựa tuổi bản công bố")
add("timeseries", "Bước pipeline theo step/outcome (tăng 15 phút)", ["sum by (step, outcome) (increase(day28_pipeline_steps_total[15m]))"], 16, 20, 8, 8,
    legends=["{{step}} / {{outcome}}"])

# Hàng 5
add("timeseries", "Sandbox: lần chạy theo outcome (/phút)", ["sum by (outcome) (rate(day28_sandbox_runs_total[5m])) * 60"], 0, 28, 8, 8, legends=["{{outcome}}"])
add("timeseries", "A2A: tác vụ theo outcome (/phút)", ["sum by (outcome) (rate(day28_a2a_tasks_total[5m])) * 60"], 8, 28, 8, 8, legends=["{{outcome}}"])
add("timeseries", "LiteLLM: yêu cầu & lỗi (/phút)",
    ["sum(rate(litellm_proxy_total_requests_metric_total[5m])) * 60", "sum(rate(litellm_proxy_failed_requests_metric_total[5m])) * 60"],
    16, 28, 8, 8, legends=["yêu cầu", "lỗi"])

dash = {
    "uid": "day28-overview", "title": "Day28 · Tổng quan trợ lý dữ liệu", "tags": ["day28"],
    "timezone": "browser", "schemaVersion": 41, "version": 1, "refresh": "10s",
    "time": {"from": "now-1h", "to": "now"}, "panels": panels, "editable": False,
}
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboards", "day28-overview.json")
with open(out, "w", encoding="utf-8", newline="\n") as f:
    json.dump(dash, f, ensure_ascii=False, indent=1)
    f.write("\n")
print(out, len(panels), "panels")
