"""Verify Week 13 Grade Planning over HTTP and print a token-free JSON trace."""

import argparse
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


GOAL = {
    "course_id": "SOA",
    "scope_type": "COURSE_FINAL",
    "target_score": 8.0,
    "max_scale": 10,
    "grading_rule": "WEIGHTED_AVERAGE",
    "data_source": "MANUAL",
}
COMPONENTS = [
    {"name": "Giữa kỳ", "weight_percent": 50, "max_score": 10, "earned_score": 8,
     "is_completed": True, "data_source": "MANUAL"},
    {"name": "Cuối kỳ", "weight_percent": 50, "max_score": 10, "earned_score": None,
     "is_completed": False, "data_source": "MANUAL"},
]


def verify(base_url):
    trace = []

    def request(method, path, status, payload=None, token=None):
        headers = {"X-Session-Token": token} if token else {}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode() if payload is not None else None
        req = Request(base_url + path, data=data, headers=headers, method=method)
        try:
            response = urlopen(req, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read()
            if response.code != status:
                raise RuntimeError(f"{method} {path}: expected {status}, got {response.code}")
            body = json.loads(raw) if response.headers.get_content_type() == "application/json" else None
            recorded = {**body, "session_token": "[redacted]"} if isinstance(body, dict) and "session_token" in body else body
            trace.append({"method": method, "path": path, "status": response.code, "request": payload,
                          "response": recorded})
            return body

    root = "/api/v1/grade-goals"
    request("GET", "/docs/", 200)
    request("GET", "/openapi/openapi.yaml", 200)
    token = request("POST", "/api/v1/client-sessions", 201, {})["session_token"]
    goal = request("POST", root, 201, GOAL, token)
    path = f"{root}/{goal['id']}"
    goals = request("GET", root + "?course_id=SOA", 200, token=token)
    assert any(item["id"] == goal["id"] and item["target_score"] == 8.0 for item in goals)
    updated = request("PATCH", path, 200, {"target_score": 8.5}, token)
    assert updated["target_score"] == 8.5
    calculation = request("POST", path + "/calculate", 200, {"components": COMPONENTS}, token)
    assert calculation["is_feasible"] and calculation["required_avg_remaining_score"] == 9.0
    request("GET", root, 401)
    invalid = request("POST", path + "/calculate", 422, {"components": [COMPONENTS[0]]}, token)
    assert invalid["error_code"] == "INVALID_GRADE_WEIGHTS"
    request("POST", root, 403, dict(GOAL, course_id="SOA-PORTAL", data_source="PORTAL"), token)
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8002")
    args = parser.parse_args()
    print(json.dumps(verify(args.base_url.rstrip("/")), ensure_ascii=False, indent=2))
