# syntax=docker/dockerfile:1

FROM python:3.13-slim

WORKDIR /app

# Install the package (with the MCP extra) from source.
COPY pyproject.toml README.md LICENSE ./
COPY elicznik ./elicznik
RUN pip install --no-cache-dir ".[mcp]"

# Containers are ephemeral, so point the session cache at /tmp. Credentials are
# read from the ELICZNIK_USERNAME / ELICZNIK_PASSWORD environment variables.
ENV PYTHONUNBUFFERED=1 \
    ELICZNIK_SESSION_FILE=/tmp/elicznik_session.json

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# Default to the CLI. Run the MCP server with:
#   docker run -i --rm -e ELICZNIK_USERNAME -e ELICZNIK_PASSWORD \
#     ghcr.io/paszymaja/elicznik-tauron mcp
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["--help"]
