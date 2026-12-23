# Only the QA application and backend library. No tests, bot, worker entry point or production config.
FROM mcr.microsoft.com/playwright/python:v1.51.0-noble@sha256:885e4d785085ec83d4dbfcd36c0870e076d926fc76bd52c7e424545782e98e73
USER root
RUN set -eux; mkdir -p /etc/postgresql-common; \
    echo 'create_main_cluster = false' > /etc/postgresql-common/createcluster.conf; \
    apt-get -o Acquire::Retries=2 update; \
    DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y postgresql-16 openssl; \
    rm -rf /var/lib/apt/lists/*; useradd -m -s /bin/bash guardianqa
WORKDIR /check/backend
COPY backend/requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY backend/app/ ./app/
COPY qa/e8-private/ ./signed/
RUN touch signed/__init__.py && test ! -e .env && test ! -e app/.env
USER guardianqa
ENTRYPOINT ["/usr/bin/timeout","--kill-after=20s","2400s","/bin/bash","/check/backend/signed/run.sh"]
