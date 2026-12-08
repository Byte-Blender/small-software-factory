# Locked-down sandbox for the coder agent.
# No network at run time, non-root user, slim image with test tooling baked in.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Core shell utilities + git for basic inspection; test tooling preinstalled so
# the sandbox never needs the network.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        git \
        ca-certificates \
        coreutils \
        bash \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pytest pytest-cov

# Non-root user with a fixed uid for stable file ownership on bind mounts.
RUN useradd --create-home --uid 1000 appuser
WORKDIR /workspace
USER appuser

# Keep the container alive; commands are injected with `docker exec`.
CMD ["sleep", "infinity"]
