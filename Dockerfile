FROM python:3.12-slim

WORKDIR /app

# Install build dependencies
RUN pip install --no-cache-dir hatchling

# Copy project definition and install dependencies first (layer caching)
COPY pyproject.toml README.md ./
COPY src/ ./src/

RUN pip install --no-cache-dir .

# Copy the rest of the application
COPY migrations/ ./migrations/
COPY alembic.ini ./
COPY shiny_app.py ./
COPY start.sh ./

RUN chmod +x start.sh

# API port and Shiny app port
EXPOSE 8008 8050

# Override the API host so it listens on all interfaces inside the container
ENV IPPOLIT_API_HOST=0.0.0.0
ENV IPPOLIT_API_DEBUG=false

CMD ["./start.sh"]
