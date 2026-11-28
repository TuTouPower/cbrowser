FROM python:3.15-slim-trixie@sha256:8c13a3f37a6a5b71498228e902c4b9f51c1f7900d49fabf71f9a650c6120e0d0

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

ARG APT_MIRROR=deb.debian.org
RUN sed -i "s|^URIs: http://deb.debian.org/|URIs: http://$APT_MIRROR/|" /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends iptables nftables \
    && rm -rf /var/lib/apt/lists/*

COPY config/docker/network_policy_runtime/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && \
    rm -f /tmp/requirements.txt

COPY src/backend/cbrowser/__init__.py /app/cbrowser/__init__.py
COPY src/backend/cbrowser/supervisor/__init__.py /app/cbrowser/supervisor/__init__.py
COPY src/backend/cbrowser/supervisor/network_policy.py /app/cbrowser/supervisor/network_policy.py
COPY src/backend/cbrowser/supervisor/media_egress.py /app/cbrowser/supervisor/media_egress.py
COPY src/backend/cbrowser/supervisor/policy_agent_protocol.py /app/cbrowser/supervisor/policy_agent_protocol.py
COPY src/backend/cbrowser/supervisor/policy_agent.py /app/cbrowser/supervisor/policy_agent.py

ENV PYTHONPATH=/app

ENTRYPOINT ["python3", "-m", "cbrowser.supervisor.policy_agent"]
