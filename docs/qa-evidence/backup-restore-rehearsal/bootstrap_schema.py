from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as c:
    print("health", c.get("/health").status_code)
