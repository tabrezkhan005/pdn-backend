# ===========================================================================
# Stage 1: Builder — install Python dependencies
# ===========================================================================
FROM python:3.12-slim AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libgdk-pixbuf-2.0-0 \
    libffi-dev \
    libcairo2 \
    libglib2.0-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

COPY requirements/ requirements/
RUN pip install --no-cache-dir --prefix=/install -r requirements/base.txt

# ===========================================================================
# Stage 2: Runtime — lean image with only what's needed
# ===========================================================================
FROM python:3.12-slim AS runtime

# System deps for WeasyPrint (Pango/Cairo/GLib) and psycopg
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libgdk-pixbuf-2.0-0 \
    libcairo2 \
    libffi8 \
    libglib2.0-0 \
    shared-mime-info \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Copy installed Python packages from builder
COPY --from=builder /install /usr/local

# Create non-root user
RUN groupadd -r pdn && useradd -r -g pdn -d /app -s /sbin/nologin pdn

WORKDIR /app

# Copy application code
COPY . .

# Collect static files (whitenoise). Fail the image build if this fails.
RUN DJANGO_SETTINGS_MODULE=config.settings.production \
    PDN_SKIP_PRODUCTION_CHECKS=1 \
    DJANGO_SECRET_KEY=collectstatic-placeholder-at-least-32-chars \
    IP_HASH_KEY=collectstatic-ip-hash-key-at-least-32-ch \
    DATABASE_URL=sqlite:///tmp/collectstatic.sqlite3 \
    REDIS_URL=redis://127.0.0.1:6379/0 \
    python manage.py collectstatic --noinput

# Create media directory (ephemeral on Railway — use S3/R2 in staging/prod)
RUN mkdir -p /app/media && chown -R pdn:pdn /app

USER pdn

EXPOSE 8000

# Health check (DB + Redis via /health/)
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health/')" || exit 1

# Run gunicorn
CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "3", \
     "--timeout", "120", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
