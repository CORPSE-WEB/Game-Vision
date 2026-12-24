FROM debian:trixie-slim AS base
ENV OPENBLAS_NUM_THREADS=1 OPENCV_FOR_THREADS_NUM=2 PATH="/opt/venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates python3 python3-tk libglib2.0-0 libgl1 libgomp1 && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home player && install -d -o player -g player /app
WORKDIR /app

FROM base AS deps
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv && python3 -m venv /opt/venv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM base AS runtime
COPY --from=deps /opt/venv /opt/venv
COPY agent.py LICENSE ./
COPY gamesight/ gamesight/
USER player
CMD ["python","agent.py","--help"]

FROM deps AS dev
RUN apt-get install -y --no-install-recommends xvfb xauth xdotool libsdl2-2.0-0 fonts-dejavu-core xfonts-base procps && rm -rf /var/lib/apt/lists/*
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY --chown=player:player . .
USER player
CMD ["watchfiles","--filter","python","python -m pytest -q","gamesight"]

FROM runtime AS default
