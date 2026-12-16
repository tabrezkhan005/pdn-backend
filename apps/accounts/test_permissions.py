import pytest
from django.urls import reverse
from rest_framework.test import APIClient


@pytest.mark.django_db
def test_sessions_list_scoping(permission_setup):
    client = APIClient()
    url = reverse("session-list")

    # Unauthenticated
    assert client.get(url).status_code in [401, 403]

    # Admin sees all
    client.force_authenticate(user=permission_setup["admin"])
    data = client.get(url).data
    results = data.get("results", data)
    assert len(results) == 2

    # Teacher sees only their own
    client.force_authenticate(user=permission_setup["teacher"])
    data = client.get(url).data
    results = data.get("results", data)
    assert len(results) == 1
    assert results[0]["id"] == str(permission_setup["session"].id)

    # Other teacher sees their own
    client.force_authenticate(user=permission_setup["other_teacher"])
    data = client.get(url).data
    results = data.get("results", data)
    assert len(results) == 1
    assert results[0]["id"] == str(permission_setup["other_session"].id)

    # Guardian sees their child's sessions
    client.force_authenticate(user=permission_setup["guardian"])
    data = client.get(url).data
    results = data.get("results", data)
    assert len(results) == 1
    assert results[0]["id"] == str(permission_setup["session"].id)

@pytest.mark.django_db
def test_leave_request_scoping(permission_setup):
    client = APIClient()
    url = reverse("leave-list")

    # Admin sees all
    client.force_authenticate(user=permission_setup["admin"])
    data = client.get(url).data
    results = data.get("results", data)
    assert len(results) == 2

    # Teacher sees leaves for students in their batches
    client.force_authenticate(user=permission_setup["teacher"])
    data = client.get(url).data
    results = data.get("results", data)
    assert len(results) == 1
    assert results[0]["id"] == str(permission_setup["leave"].id)

    # Guardian sees their child's leaves
    client.force_authenticate(user=permission_setup["guardian"])
    data = client.get(url).data
    results = data.get("results", data)
    assert len(results) == 1
    assert results[0]["id"] == str(permission_setup["leave"].id)

@pytest.mark.django_db
def test_attendance_summary_scoping(with_student_users):
    client = APIClient()
    url = reverse("attendance-summary")
    data = {"student_id": str(with_student_users["student"].id)}
    other_data = {"student_id": str(with_student_users["other_student"].id)}

    # Guardian querying own child
    client.force_authenticate(user=with_student_users["guardian"])
    assert client.get(url, data).status_code == 200
    # Guardian querying other child -> 404
    assert client.get(url, other_data).status_code == 404

    # Student querying self
    client.force_authenticate(user=with_student_users["student_user"])
    # Uses self if no id provided
    assert client.get(url).status_code == 200
    # Student querying other child -> 404
    assert client.get(url, other_data).status_code == 404

    # Teacher querying their student
    client.force_authenticate(user=with_student_users["teacher"])
    assert client.get(url, data).status_code == 200
    # Teacher querying other student -> 404
    assert client.get(url, other_data).status_code == 404

@pytest.mark.django_db
def test_join_session_scoping(with_student_users):
    client = APIClient()
    session = with_student_users["session"]
    other_session = with_student_users["other_session"]

    url = reverse("session-join", args=[session.id])
    other_url = reverse("session-join", args=[other_session.id])

    # Student joins own session
    client.force_authenticate(user=with_student_users["student_user"])
    assert client.post(url).status_code == 200

    # Student joins other session -> ValueError mapping to 400 because they aren't enrolled
    # But wait, we want 400 or 404. Let's see what happens.
    # The view gets session (200), gets student (200), then calls join_session which raises ValueError "Not enrolled".
    assert client.post(other_url).status_code == 400

    # Guardian tries to join for their child
    client.force_authenticate(user=with_student_users["guardian"])
    assert client.post(url, {"student_id": str(with_student_users["student"].id)}).status_code == 200

    # Guardian tries to join for OTHER child -> 404 (due to scope_students)
    assert client.post(url, {"student_id": str(with_student_users["other_student"].id)}).status_code == 404
