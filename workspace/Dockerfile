FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/srv/agent:/srv PORT=8011
WORKDIR /srv
COPY agent/requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt \
    && useradd --system --uid 10001 gaadidesk \
    && mkdir /srv/data && chown gaadidesk /srv/data
COPY agent/app /srv/agent/app
COPY agent/alembic /srv/agent/alembic
COPY agent/alembic.ini /srv/agent/alembic.ini
COPY workspace/*.py /srv/workspace/
COPY web/src/lib/catalog.json /srv/web/src/lib/catalog.json
USER gaadidesk
EXPOSE 8011
CMD ["sh", "-c", "exec uvicorn workspace.api:app --host 0.0.0.0 --port \"${PORT}\" --workers 1"]
