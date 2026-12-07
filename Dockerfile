FROM python:3.12-slim

LABEL io.modelcontextprotocol.server.name="io.github.vstiago/atlas-risco-br"
LABEL org.opencontainers.image.source="https://github.com/vstiago/atlas-risco-br"
LABEL org.opencontainers.image.license="MIT"
LABEL org.opencontainers.image.description="Local-first Brazilian Climate & Disaster Risk Engine MCP server"

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY data/pilot /home/atlas/.local/share/atlas-risco-br/pilot

RUN pip install --no-cache-dir . \
    && useradd --create-home --home-dir /home/atlas atlas \
    && chown -R atlas:atlas /home/atlas

USER atlas
ENV ATLAS_RISCO_DATA_DIR=/home/atlas/.local/share/atlas-risco-br/pilot

ENTRYPOINT ["atlas-risco-mcp"]
