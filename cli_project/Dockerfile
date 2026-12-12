# Standalone document MCP server (no chat CLI, no Anthropic API key).
#
# Build from the repo root, then run:
#   docker build -t mcp-docs cli_project
#   docker run --rm -p 8000:8000 mcp-docs
#
# The server speaks Streamable HTTP at http://localhost:8000/mcp.
# Serve your own documents by mounting them over /app/docs:
#   docker run --rm -p 8000:8000 -v "$PWD/my-docs:/app/docs" mcp-docs
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DOCS_DIR=/app/docs \
    MCP_TRANSPORT=http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000

WORKDIR /app

# Only the server's runtime deps (kept in step with pyproject.toml);
# the chat CLI's anthropic/prompt-toolkit deps are not needed here.
RUN pip install "fastmcp>=4.0" "pypdf>=4.0.0" "python-docx>=1.1.0"

COPY mcp_server.py ./
COPY docs/ ./docs/

# Run unprivileged; /app/docs stays writable for edit/append/create tools.
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import socket; socket.create_connection(('127.0.0.1', 8000), 3).close()"

CMD ["python", "mcp_server.py", "--transport", "http", "--host", "0.0.0.0", "--port", "8000"]
