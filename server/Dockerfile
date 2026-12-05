FROM python:3.14-slim
WORKDIR /app
RUN useradd --uid 10001 --create-home tracker && mkdir /data && chown tracker /data
COPY minuttreker/__init__.py minuttreker/sync_server.py minuttreker/sync_store.py /app/minuttreker/
USER tracker
EXPOSE 48124
CMD ["python", "-m", "minuttreker.sync_server", "--host", "0.0.0.0", "--db", "/data/sync.db"]
