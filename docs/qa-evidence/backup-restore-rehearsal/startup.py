import time
from fastapi.testclient import TestClient
t0 = time.perf_counter()
from app.main import app
with TestClient(app) as c:
    t1 = time.perf_counter()
    for path in ("/health", "/health/ready"):
        r = c.get(path); print(path, r.status_code, r.text[:200])
    print("anon /auth/me", c.get("/auth/me").status_code)
print(f"startup_seconds {t1 - t0:.2f}")
