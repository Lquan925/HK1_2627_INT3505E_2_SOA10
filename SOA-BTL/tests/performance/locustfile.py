"""Locust load test for AI Student Assistant (non-AI endpoints).

Tests real HTTP throughput, p50/p95 latency, and error rate against the
Waitress + PostgreSQL/pgvector backend without consuming external LLM quota.

Usage:
    locust -f tests/performance/locustfile.py --headless \
        --host http://127.0.0.1:8000 -u 20 -r 5 -t 30s \
        --csv tests/performance/results_20u
"""

from __future__ import annotations

from locust import HttpUser, between, task


class StudyMateUser(HttpUser):
    """Simulates a student Chrome Extension client using Bearer JWT auth."""

    wait_time = between(0.2, 0.8)

    def on_start(self) -> None:
        self.access_token: str | None = None
        self.session_token: str | None = None
        self.goal_id: str | None = None
        self.course_id = "INT3306"

        with self.client.post(
            "/api/v1/client-sessions",
            json={},
            name="POST /api/v1/client-sessions [setup]",
            catch_response=True,
        ) as resp:
            if resp.status_code != 201:
                resp.failure(f"Session creation failed: {resp.status_code}")
                return
            data = resp.json()
            self.access_token = data.get("access_token")
            self.session_token = data.get("session_token")
            resp.success()

        headers = self._auth_headers()
        for category, purpose in (
            ("COURSE_DOCUMENTS", "KNOWLEDGE_QA"),
            ("GRADE_BOOK", "GRADE_PLANNING"),
        ):
            self.client.put(
                "/api/v1/consents",
                headers=headers,
                json={
                    "data_category": category,
                    "purpose": purpose,
                    "is_granted": True,
                    "scope": {
                        "type": "SELECTED_COURSES",
                        "course_ids": [self.course_id],
                    },
                },
                name="PUT /api/v1/consents [setup]",
            )

        with self.client.post(
            "/api/v1/grade-goals",
            headers=headers,
            json={
                "course_id": self.course_id,
                "scope_type": "COURSE_FINAL",
                "target_score": 8.5,
                "max_scale": 10,
                "grading_rule": "WEIGHTED_AVERAGE",
                "data_source": "MANUAL",
            },
            name="POST /api/v1/grade-goals [setup]",
            catch_response=True,
        ) as resp:
            if resp.status_code == 201:
                self.goal_id = resp.json().get("id")
                resp.success()
            else:
                resp.failure(f"Goal creation failed: {resp.status_code}")

    def on_stop(self) -> None:
        if self.session_token:
            self.client.delete(
                "/api/v1/client-sessions/current",
                headers={"X-Session-Token": self.session_token},
                name="DELETE /api/v1/client-sessions/current [teardown]",
            )

    def _auth_headers(self) -> dict[str, str]:
        if self.access_token:
            return {"Authorization": f"Bearer {self.access_token}"}
        if self.session_token:
            return {"X-Session-Token": self.session_token}
        return {}

    @task(3)
    def list_consents(self) -> None:
        if not self.access_token and not self.session_token:
            return
        self.client.get(
            "/api/v1/consents",
            headers=self._auth_headers(),
            name="GET /api/v1/consents",
        )

    @task(3)
    def list_documents(self) -> None:
        if not self.access_token and not self.session_token:
            return
        self.client.get(
            f"/api/v1/documents?course_id={self.course_id}&limit=20&offset=0",
            headers=self._auth_headers(),
            name="GET /api/v1/documents",
        )

    @task(3)
    def calculate_grade_goal(self) -> None:
        if not self.goal_id:
            return
        self.client.post(
            f"/api/v1/grade-goals/{self.goal_id}/calculate",
            headers=self._auth_headers(),
            json={
                "data_source": "MANUAL",
                "components": [
                    {
                        "name": "Giữa kỳ",
                        "weight_percent": 40,
                        "earned_score": 8.0,
                        "max_score": 10,
                        "is_completed": True,
                        "data_source": "MANUAL",
                    },
                    {
                        "name": "Cuối kỳ",
                        "weight_percent": 60,
                        "earned_score": None,
                        "max_score": 10,
                        "is_completed": False,
                        "data_source": "MANUAL",
                    },
                ],
            },
            name="POST /api/v1/grade-goals/{id}/calculate",
        )

    @task(2)
    def list_grade_goals(self) -> None:
        if not self.access_token and not self.session_token:
            return
        self.client.get(
            f"/api/v1/grade-goals?course_id={self.course_id}&limit=20&offset=0",
            headers=self._auth_headers(),
            name="GET /api/v1/grade-goals",
        )

    @task(1)
    def update_consent(self) -> None:
        if not self.access_token and not self.session_token:
            return
        self.client.put(
            "/api/v1/consents",
            headers=self._auth_headers(),
            json={
                "data_category": "COURSE_DOCUMENTS",
                "purpose": "KNOWLEDGE_QA",
                "is_granted": True,
                "scope": {
                    "type": "SELECTED_COURSES",
                    "course_ids": [self.course_id],
                },
            },
            name="PUT /api/v1/consents",
        )

    @task(1)
    def refresh_jwt_or_read_goal(self) -> None:
        if self.access_token and self.session_token:
            with self.client.post(
                "/api/v1/client-sessions/current/token",
                headers={"X-Session-Token": self.session_token},
                name="POST /api/v1/client-sessions/current/token",
                catch_response=True,
            ) as resp:
                if resp.status_code == 200:
                    new_jwt = resp.json().get("access_token")
                    if new_jwt:
                        self.access_token = new_jwt
                    resp.success()
                else:
                    resp.failure(f"Refresh failed: {resp.status_code}")
        elif self.goal_id:
            self.client.patch(
                f"/api/v1/grade-goals/{self.goal_id}",
                headers=self._auth_headers(),
                json={"target_score": 8.5},
                name="PATCH /api/v1/grade-goals/{id}",
            )
