# Image API SIG-District — contexte de build : racine du dépôt (requirements.txt partagé).
# Construire : docker build -f fandriana_urbain/Dockerfile .
# GDAL est fourni par l'image OSGeo (bindings Python système)
# afin d'éviter toute divergence entre libgdal et le paquet pip GDAL.
FROM ghcr.io/osgeo/gdal:ubuntu-small-3.13.3

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3-venv python3-dev gcc libpq-dev pkg-config libcairo2-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /tmp/requirements.txt
# GDAL est exclu de pip : on réutilise python3-gdal de l'image de base.
RUN python3 -m venv --system-site-packages "$VIRTUAL_ENV" \
    && grep -v '^GDAL==' /tmp/requirements.txt > /tmp/requirements-docker.txt \
    && pip install --no-cache-dir -r /tmp/requirements-docker.txt \
    && python -c "from osgeo import gdal; print('GDAL', gdal.__version__)"

RUN useradd --system --uid 10001 --home /app sig
COPY --chown=sig:sig fandriana_urbain/backend /app/backend
COPY --chown=sig:sig fandriana_urbain/alembic /app/alembic
COPY --chown=sig:sig fandriana_urbain/alembic.ini /app/alembic.ini
COPY --chown=sig:sig fandriana_urbain/frontend /app/frontend
RUN mkdir -p /app/storage/attachments /app/data && chown -R sig:sig /app/storage /app/data

USER sig
ENV PYTHONPATH=/app/backend
EXPOSE 8085
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8085/api/health', timeout=4).status == 200 else 1)"

# Les migrations sont appliquées explicitement : docker compose run --rm api alembic upgrade head
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8085", "--proxy-headers"]
