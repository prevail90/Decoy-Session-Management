from fastapi.testclient import TestClient

from .main import app


def run() -> None:
    with TestClient(app) as client:
        health = client.get("/api/health")
        print("health", health.status_code, health.json())

        login = client.post("/api/auth/login", json={"email": "admin@dsms.local", "password": "ChangeMe!234"})
        print("login", login.status_code)
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        bootstrap = client.get("/api/bootstrap", headers=headers)
        print("bootstrap", bootstrap.status_code, len(bootstrap.json()["cases"]))
        bootstrap.raise_for_status()
        case = bootstrap.json()["cases"][0]
        persona = bootstrap.json()["personas"][0]

        session = client.post(
            "/api/android/sessions",
            headers=headers,
            json={"case_id": case["id"], "persona_id": persona["id"]},
        )
        print("start", session.status_code, session.json()["status"])
        session.raise_for_status()
        session_id = session.json()["id"]

        note = client.post(
            "/api/notes",
            headers=headers,
            json={"case_id": case["id"], "note_type": "observation", "body": "Runtime check note"},
        )
        print("note", note.status_code)
        note.raise_for_status()

        recording = client.post(f"/api/android/sessions/{session_id}/recording/start", headers=headers)
        print("record", recording.status_code, recording.json()["session"]["recording"])
        recording.raise_for_status()

        export = client.get(f"/api/evidence/export/{case['id']}", headers=headers)
        print("export", export.status_code, export.headers.get("content-type"), len(export.content))
        export.raise_for_status()


if __name__ == "__main__":
    run()

