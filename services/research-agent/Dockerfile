# Build context = gốc repo: docker build -f services/research-agent/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "a2a-sdk==0.3.26" "mcp==1.30.0" "uvicorn==0.58.0" "httpx==0.29.0" "prometheus-client==0.27.0"
COPY libs/authz /tmp/authz
RUN pip install --no-cache-dir /tmp/authz && rm -rf /tmp/authz
COPY services/research-agent/app.py /app/app.py
USER 65534:65534
EXPOSE 8000
CMD ["python", "/app/app.py"]
