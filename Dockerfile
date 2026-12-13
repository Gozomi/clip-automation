# Clip Automation Dockerfile
# Multi-stage build for smaller final image

# Build stage
FROM python:3.11-slim AS builder

# Install system dependencies for building
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    ffmpeg \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies
COPY pyproject.toml .
RUN pip install --no-cache-dir --prefix=/install -e .

# Runtime stage
FROM python:3.11-slim AS runtime

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash appuser

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application code
COPY --chown=appuser:appuser src/ ./src/
COPY --chown=appuser:appuser config/ ./config/
COPY --chown=appuser:appuser .env.example ./.env.example

# Create data directories
RUN mkdir -p /app/data/videos /app/logs /app/assets \
    && chown -R appuser:appuser /app/data /app/logs /app/assets

# Switch to non-root user
USER appuser

# Environment
ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    CONFIG_PATH=/app/config/settings.yaml

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD clip-auto status || exit 1

# Entry point
ENTRYPOINT ["clip-auto"]
CMD ["run", "--daemon"]