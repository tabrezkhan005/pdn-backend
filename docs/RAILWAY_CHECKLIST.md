# Railway checklist (demo / staging)

Root directory for **all** backend services: repository root (leave empty). `Dockerfile` and `railway.toml` live at the root of this repo.

Use **one Docker image**, three services. Beat must stay at **1 replica**.

| Service | Root | Start command | Replicas | Notes |
| --- | --- | --- | --- | --- |
| **Web** | `.` | `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120` (from `railway.toml`) | 1+ | `releaseCommand`: `python manage.py migrate --noinput`. Health: `GET /health/` (DB + Redis). |
| **Worker** | `.` | `celery -A config worker --loglevel=info` | 1+ | Same image/env as web. |
| **Beat** | `.` | `celery -A config beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler` | **exactly 1** | Do not scale. Money tasks also take Redis locks (`common.locks` / `apps.fees.test_locks`). |

## Settings

```text
DJANGO_SETTINGS_MODULE=config.settings.staging
```

Required secrets: `DJANGO_SECRET_KEY`, `IP_HASH_KEY`, `DATABASE_URL`, `REDIS_URL`, `FRONTEND_URL`, `CSRF_TRUSTED_ORIGINS` (site origin).  
Also set `DJANGO_ALLOWED_HOSTS` to the Railway public domain (and custom API domain if any).  
Demo fakes: `USE_FAKE_PAYMENT_GATEWAY=true`, `USE_FAKE_COMMUNICATIONS=true`.  
Media: set AWS/R2 vars — **local `/app/media` is lost on every redeploy**.

Clients after deploy:

- Website: `BACKEND_URL=https://YOUR.up.railway.app`
- Flutter release: `--dart-define=API_BASE=https://YOUR.up.railway.app/api/v1`

## After first web deploy

```bash
python manage.py seed_demo
```

Then point the site at this API (`BACKEND_URL`, and `NEXT_PUBLIC_API_SAME_ORIGIN=true` when using the Next rewrite).

## Smoke

```bash
python scripts/verify_demo_auth_proxy.py --frontend-url https://YOUR.vercel.app
python scripts/post_deploy_smoke.py --frontend-url https://YOUR.vercel.app --backend-url https://YOUR.up.railway.app --via-proxy
```
