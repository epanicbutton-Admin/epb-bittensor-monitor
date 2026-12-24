# Same image as the repository root Dockerfile. Build from the repo root:
#   docker build -f deploy/Dockerfile -t epb-bittensor-monitor .
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml README.md LICENSE ./
COPY epb_monitor ./epb_monitor
COPY config.example.yaml /app/config.example.yaml

ARG INSTALL_CHAIN=0
RUN pip install --no-cache-dir . \
    && if [ "$INSTALL_CHAIN" = "1" ]; then pip install --no-cache-dir ".[chain]"; fi

RUN useradd --create-home --uid 10001 monitor \
    && chown -R monitor:monitor /app
USER monitor

ENTRYPOINT ["epb-bt-monitor"]
CMD ["run", "--config", "/app/config.yaml"]
