import unittest

from fastapi.testclient import TestClient

from app.api.routes.projects import IN_MEMORY_PROJECTS
from app.main import app


class HealthAndCoreApiTests(unittest.TestCase):
    def setUp(self) -> None:
        IN_MEMORY_PROJECTS.clear()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        IN_MEMORY_PROJECTS.clear()

    def test_root_returns_api_metadata(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["name"], "Cliploom API")
        self.assertEqual(data["version"], "0.1.0")
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["docs_url"], "/docs")
        self.assertEqual(data["health_url"], "/api/v1/health")

    def test_health_endpoint_returns_ok(self) -> None:
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "Cliploom API")
        self.assertIn("timestamp", data)

    def test_docs_and_openapi_are_available(self) -> None:
        docs_response = self.client.get("/docs")
        openapi_response = self.client.get("/openapi.json")
        self.assertEqual(docs_response.status_code, 200)
        self.assertEqual(openapi_response.status_code, 200)
        self.assertIn("/api/v1/health", openapi_response.json()["paths"])
        self.assertIn("/api/v1/projects", openapi_response.json()["paths"])

    def test_projects_list_is_empty_initially(self) -> None:
        response = self.client.get("/api/v1/projects")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"projects": [], "total": 0})

    def test_create_project_returns_temporary_response(self) -> None:
        payload = {
            "title": "Founder Interview Highlights",
            "source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "clip_count": 5,
            "clip_duration_seconds": 45,
            "aspect_ratio": "9:16",
            "content_style": "Insights",
            "prompt": "Find key product strategy insights.",
        }
        create_response = self.client.post("/api/v1/projects", json=payload)
        self.assertEqual(create_response.status_code, 201)
        body = create_response.json()
        self.assertIn("project", body)
        self.assertEqual(body["project"]["title"], payload["title"])
        self.assertEqual(body["project"]["aspect_ratio"], "9:16")
        self.assertEqual(body["project"]["content_style"], "Insights")
        self.assertEqual(body["project"]["status"], "draft")

        list_response = self.client.get("/api/v1/projects")
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.json()["total"], 1)

    def test_create_project_validation_error_format(self) -> None:
        response = self.client.post(
            "/api/v1/projects",
            json={"title": "   ", "clip_count": 0},
        )
        self.assertEqual(response.status_code, 422)
        body = response.json()
        self.assertEqual(body["error"]["code"], "validation_error")
        self.assertTrue(len(body["error"]["details"]) >= 1)

    def test_cors_allows_nextjs_localhost_3000(self) -> None:
        response = self.client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("access-control-allow-origin"),
            "http://localhost:3000",
        )


if __name__ == "__main__":
    unittest.main()
