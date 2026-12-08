"""
Tests for task API endpoints (used by the Tasks modal).
"""
import pytest

import main


@pytest.fixture(autouse=True)
def isolated_tasks():
    """Give each test an empty task list; clear in place since main holds the reference."""
    saved = list(main.tasks)
    main.tasks.clear()
    yield
    main.tasks.clear()
    main.tasks.extend(saved)


NEW_TASK = {"title": "Count stock in Tokyo", "priority": "high", "dueDate": "2026-12-15"}


class TestTaskEndpoints:
    """Test suite for task endpoints."""

    def test_get_tasks_empty(self, client):
        """Test that the task list starts empty."""
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        """Test creating a task returns it as pending with a string ID."""
        response = client.post("/api/tasks", json=NEW_TASK)
        assert response.status_code == 201

        task = response.json()
        assert task["id"].startswith("TASK-")
        assert task["title"] == NEW_TASK["title"]
        assert task["priority"] == "high"
        assert task["dueDate"] == "2026-12-15"
        assert task["status"] == "pending"

    def test_created_task_is_listed_newest_first(self, client):
        """Test that GET lists created tasks, newest first."""
        first = client.post("/api/tasks", json=NEW_TASK).json()
        second = client.post("/api/tasks", json={**NEW_TASK, "title": "Second"}).json()

        ids = [t["id"] for t in client.get("/api/tasks").json()]
        assert ids == [second["id"], first["id"]]

    def test_toggle_task(self, client):
        """Test that PATCH toggles pending -> completed -> pending."""
        task_id = client.post("/api/tasks", json=NEW_TASK).json()["id"]

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.json()["status"] == "pending"

    def test_delete_task(self, client):
        """Test deleting a task removes it from the list."""
        task_id = client.post("/api/tasks", json=NEW_TASK).json()["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert client.get("/api/tasks").json() == []

    def test_ids_not_reused_after_delete(self, client):
        """Test that a deleted task's ID is never handed out again."""
        task_id = client.post("/api/tasks", json=NEW_TASK).json()["id"]
        client.delete(f"/api/tasks/{task_id}")

        new_id = client.post("/api/tasks", json=NEW_TASK).json()["id"]
        assert new_id != task_id

    def test_toggle_nonexistent_task(self, client):
        """Test toggling a task that doesn't exist."""
        response = client.patch("/api/tasks/TASK-9999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_delete_nonexistent_task(self, client):
        """Test deleting a task that doesn't exist."""
        response = client.delete("/api/tasks/TASK-9999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    @pytest.mark.parametrize("payload", [
        {**NEW_TASK, "title": ""},
        {**NEW_TASK, "priority": "urgent"},
        {**NEW_TASK, "dueDate": "2026-13-45"},
        {"title": "No due date"},
    ])
    def test_create_task_invalid(self, client, payload):
        """Test that invalid task payloads are rejected."""
        response = client.post("/api/tasks", json=payload)
        assert response.status_code == 422
