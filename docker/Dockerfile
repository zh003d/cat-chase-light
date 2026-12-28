# Build from the repository root so the game page has a single source:
#   docker build -f docker/Dockerfile -t cat-reward .
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE} AS builder
ARG PIP_INDEX=https://pypi.org/simple
RUN apt-get update && apt-get install -y --no-install-recommends gcc python3-dev \
    && rm -rf /var/lib/apt/lists/*
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir -i ${PIP_INDEX} --retries 10 --timeout 120 \
    python-miio zeroconf requests micloud

FROM ${BASE_IMAGE}
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY docker/server.py ./
COPY index.html ./game.html
EXPOSE 8765
CMD ["python", "server.py"]
