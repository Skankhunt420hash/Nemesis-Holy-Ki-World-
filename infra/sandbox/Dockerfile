# NEMESIS sandbox image (Phase 03).
# Every sandbox command runs as an unprivileged user (uid 10001) in a container
# started by the backend with: --network none, --read-only root filesystem,
# --cap-drop ALL, no-new-privileges, CPU/memory/pids limits, a size-limited
# /tmp and ONLY the agent's own workspace mounted at /workspace.
# Tools are preinstalled because sandboxes have no network access.
FROM node:22-trixie-slim AS node

FROM python:3.13-trixie
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -sf ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -sf ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && pip install --no-cache-dir pytest==9.2.0 \
 && npm install -g --no-audit --no-fund typescript@7.0.2 \
 && useradd --uid 10001 --create-home --home-dir /home/sandbox --shell /usr/sbin/nologin sandbox \
 && git config --system init.defaultBranch main \
 && git config --system user.name "NEMESIS Agent" \
 && git config --system user.email "agent@nemesis.local" \
 && git config --system safe.directory /workspace
COPY runner.py /opt/nemesis/runner.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
WORKDIR /workspace
ENTRYPOINT ["python", "-I", "/opt/nemesis/runner.py"]
