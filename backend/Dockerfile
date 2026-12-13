FROM node:22-bookworm-slim AS node

FROM python:3.12-slim

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -sf /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -sf /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

WORKDIR /app

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Pre-install MCP servers so the container does not download them at runtime.
RUN npm install -g @modelcontextprotocol/server-filesystem mcp-memory-libsql

COPY backend /app/backend
COPY runbooks /app/runbooks

ENV PYTHONPATH=/app/backend/src
ENV OPS_DESK_DB=/app/data/opsdesk.db
RUN mkdir -p /app/data /app/memory

WORKDIR /app/backend
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "opsdesk.api:app", "--host", "0.0.0.0", "--port", "8000"]
