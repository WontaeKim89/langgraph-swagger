FROM python:3.12-slim AS base
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install uv && uv sync --frozen --no-dev
COPY travel_agent ./travel_agent
COPY migrations ./migrations
ENV PORT=8000
EXPOSE 8000
HEALTHCHECK CMD curl -f http://localhost:8000/health || exit 1
CMD ["uv", "run", "uvicorn", "travel_agent.api:app", "--host", "0.0.0.0", "--port", "8000"]
