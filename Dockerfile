FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    YAU_TOKEN_FILE=/data/tokens.json
WORKDIR /app
COPY pyproject.toml README.md ./
COPY yau_sync ./yau_sync
RUN pip install --no-cache-dir . \
 && useradd --uid 1000 --create-home yau \
 && mkdir /data && chown yau:yau /data
USER yau
VOLUME /data
ENTRYPOINT ["yau"]
CMD ["status"]

# docker build --target test .   runs the offline test suite
FROM base AS test
USER root
RUN pip install --no-cache-dir pytest
COPY tests ./tests
USER yau
ENTRYPOINT ["pytest", "-q", "-p", "no:cacheprovider"]
CMD []
