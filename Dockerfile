# ATS Monitor in control mode, on its own: no ATS checkout, no systemd, no Docker socket, not root. See docs/docker.md.
FROM python:3.13-slim-trixie AS version
COPY . /src
RUN python /src/docker/version.py /src > /build.json

FROM python:3.13-slim-trixie
# rclone uploads backups that go through the Monitor. (openssl, for its own encrypted registry backups, is in the Python image.)
COPY --from=rclone/rclone:1 /usr/local/bin/rclone /usr/local/bin/rclone
COPY docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore -r /tmp/requirements.txt && rm /tmp/requirements.txt

WORKDIR /app
COPY . /app
COPY --from=version /build.json /app/build.json
RUN rm -rf /app/.git \
 && python -m compileall -q /app \
 && useradd --uid 10001 --user-group --no-create-home --home-dir /tmp --shell /usr/sbin/nologin monitor \
 && install -d -o monitor -g monitor -m 0700 /data

# Everything the Monitor keeps is in /data: the server registry, sign-ins, tokens, settings and its own backups.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp \
    MONITOR_CONTROL_DB=/data/control.sqlite3 \
    ATS_SECURITY_DB=/data/security.sqlite3 \
    MONITOR_RCLONE_CONFIG=/data/rclone.conf \
    MONITOR_BACKUP_STAGING=/data/staging \
    MONITOR_RCLONE_SETUP="docker compose run --rm monitor rclone config" \
    MONITOR_BIND=0.0.0.0:9998 \
    MONITOR_HOOKS_BIND=0.0.0.0:9999 \
    MONITOR_TRUSTED_PROXIES=gateway
USER monitor
VOLUME /data
EXPOSE 9998 9999
ENTRYPOINT ["python", "/app/docker/start.py"]
CMD ["web"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 CMD ["python", "/app/docker/start.py", "check"]
