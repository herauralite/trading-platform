# One-shot, synthetic acceptance. No public listener or persistent volume.
FROM mcr.microsoft.com/playwright/python:v1.51.0-noble@sha256:885e4d785085ec83d4dbfcd36c0870e076d926fc76bd52c7e424545782e98e73
USER root
RUN set -eux; mkdir -p /etc/postgresql-common; \
    echo 'create_main_cluster = false' > /etc/postgresql-common/createcluster.conf; \
    apt-get -o Acquire::Retries=2 update; \
    DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y postgresql-16 openssl; \
    rm -rf /var/lib/apt/lists/*; useradd -m -s /bin/bash guardianqa
WORKDIR /check/backend
COPY backend/requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt pytest==8.4.2 pytest-asyncio==0.26.0 playwright==1.51.0
COPY backend/app/ ./app/
COPY backend/tests/ ./tests/
COPY backend/scripts/__init__.py backend/scripts/guardian_telemetry_report.py ./scripts/
COPY frontend/revision-2-1/ /check/frontend/revision-2-1/
COPY frontend/qa/ /check/frontend/qa/
COPY extension/ /check/extension/
COPY qa/guardian-private/run.sh /check/run.sh
RUN test ! -e .env && test ! -e app/.env && test ! -e tests/.env
USER guardianqa
ENTRYPOINT ["/usr/bin/timeout","--kill-after=20s","600s","/bin/bash","/check/run.sh"]
