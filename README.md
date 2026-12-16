# PDN backend

Django REST API for **Perin Devi Natyalayam**. One service powers:

- the website (`pdnsite`) with session cookies + CSRF
- the mobile app (`pdnkuchipudi`) with JWT bearer tokens

## Stack

Python 3.12, Django 5.2, DRF, PostgreSQL 16, Redis, Celery.

## Quick start

### Docker

```powershell
docker compose up -d
docker compose exec backend python manage.py migrate
docker compose exec backend python manage.py seed_demo
# API: http://localhost:8000
```

### Local Python

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements/dev.txt
copy .env.example .env
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

The Android emulator reaches this machine at `http://10.0.2.2:8000`.

## Clients

| Client | Base URL | Auth |
| --- | --- | --- |
| Website | `BACKEND_URL` / `NEXT_PUBLIC_API_URL` | Session cookie + CSRF |
| Mobile app | `--dart-define=API_BASE=https://<host>/api/v1` | `Authorization: Bearer <access>` |

See [docs/API.md](docs/API.md) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Railway

Deploy this repository with **root directory left empty** (repo root). Use one Docker image for:

1. Web — `railway.toml` (migrate on release, Gunicorn, `/health/`)
2. Worker — `celery -A config worker --loglevel=info`
3. Beat — `celery -A config beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler` (**1 replica**)

Attach Postgres and Redis. Full checklist: [docs/RAILWAY_CHECKLIST.md](docs/RAILWAY_CHECKLIST.md).

## Tests

```powershell
ruff check .
pytest
```

## License

Private — all rights reserved.
