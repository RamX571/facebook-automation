FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

COPY scripts/requirements.txt ./scripts/requirements.txt
COPY mcp_server/requirements.txt ./mcp_server/requirements.txt
RUN pip install --no-cache-dir -r mcp_server/requirements.txt

COPY config ./config
COPY state ./state
COPY scripts ./scripts
COPY mcp_server ./mcp_server

RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin mcpuser && chown -R mcpuser:mcpuser /app
USER mcpuser

EXPOSE 8080

CMD ["python", "-m", "mcp_server", "--transport", "streamable-http", "--host", "0.0.0.0"]
