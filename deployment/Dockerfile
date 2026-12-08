FROM python:3.12-slim

WORKDIR /opt/vitalx

COPY server/requirements.txt /opt/vitalx/server/requirements.txt

RUN pip install --no-cache-dir -r /opt/vitalx/server/requirements.txt

COPY . /opt/vitalx

ENV PYTHONUNBUFFERED=1
ENV VITALX_ENV=production
ENV VITALX_DB_PATH=/tmp/ward_monitor.db

EXPOSE 10000

WORKDIR /opt/vitalx/server

CMD ["sh", "-c", "python -m uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]
