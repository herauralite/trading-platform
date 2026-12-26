FROM postgres:18-trixie
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/* && python3 -m venv /opt/qa && useradd -m guardianqa
WORKDIR /check/backend
COPY backend/requirements.txt ./
RUN /opt/qa/bin/pip install --no-cache-dir -r requirements.txt pytest==8.4.2 pytest-asyncio==0.26.0 aiosqlite
COPY backend/app/ ./app/
COPY backend/tests/ ./tests/
COPY backend/scripts/ ./scripts/
COPY frontend/qa/guardian_extension.py /check/frontend/qa/
COPY extension/ /check/extension/
COPY qa/guardian-offline/rehearsal.py ./
COPY qa/guardian-offline/boot.sh /check/
USER guardianqa
ENTRYPOINT ["/bin/bash", "/check/boot.sh"]
