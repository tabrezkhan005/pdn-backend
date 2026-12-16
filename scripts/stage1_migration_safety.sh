#!/usr/bin/env bash
# Scratch-DB migration safety for STAGE 1 verification.
set -euo pipefail
pip install -q -r requirements/dev.txt

echo "=== migrate forward ==="
python manage.py migrate --noinput

echo "=== seed ==="
python manage.py seed

echo "=== counts before reverse ==="
python manage.py shell <<'PY'
from apps.content.models import GalleryItem, Event, Testimonial
print("gallery_pub", GalleryItem.objects.filter(is_published=True).count())
print("event_pub", Event.objects.filter(is_published=True).count())
print("testimonial_pub", Testimonial.objects.filter(is_published=True).count())
for g in GalleryItem.objects.filter(is_published=True):
    print("G", g.id, g.title)
for t in Testimonial.objects.filter(is_published=True):
    print("T", t.id, t.display_name or "(no display_name)")
for e in Event.objects.filter(is_published=True):
    print("E", e.id, e.title, "image=", bool(e.image))
PY

echo "=== reverse public-site migrations (comms 0007/0006, academics 0008, content 0002) ==="
python manage.py migrate communications 0005 --noinput
python manage.py migrate academics 0007 --noinput
python manage.py migrate content 0001 --noinput

echo "=== re-apply public-site migrations ==="
python manage.py migrate content 0002 --noinput
python manage.py migrate academics 0008 --noinput
python manage.py migrate communications 0007 --noinput

echo "=== counts after re-apply ==="
python manage.py shell <<'PY'
from apps.content.models import GalleryItem, Event, Testimonial
print("gallery_pub", GalleryItem.objects.filter(is_published=True).count())
print("event_pub", Event.objects.filter(is_published=True).count())
print("testimonial_pub", Testimonial.objects.filter(is_published=True).count())
print("gallery_all", GalleryItem.objects.count())
print("testimonial_all", Testimonial.objects.count())
print("event_all", Event.objects.count())
PY

REPORT="${CONSENT_UNPUBLISH_REPORT_PATH:-docs/CONSENT_RECONFIRM_LIST.csv}"
echo "=== report at ${REPORT} ==="
if [[ -f "${REPORT}" ]]; then
  cat "${REPORT}"
else
  echo "MISSING report file"
  ls -la docs/ | head -n 40
fi
