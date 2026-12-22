FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    DATA_DIR=/data
WORKDIR /app
COPY app/ /app/
RUN mkdir -p /data && python -m py_compile /app/core.py /app/planner.py /app/store.py /app/server.py /app/versions.py
EXPOSE 8080
CMD ["python", "/app/server.py"]
