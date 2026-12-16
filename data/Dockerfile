FROM python:3.12-slim
RUN pip install --no-cache-dir "psycopg[binary]==3.2.3"
WORKDIR /app
COPY generate.py seed_load.py /app/
ENTRYPOINT ["python", "/app/seed_load.py"]
