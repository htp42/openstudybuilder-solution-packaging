# syntax=docker/dockerfile:1
# Requires BuildKit for `ADD <git url>` and `RUN --mount` in the extensionsapi-stage.

# Set the build target (either "dev" or "prod") with a default of "dev"
ARG TARGET=dev
ARG PYTHON_IMAGE=python:3.14-slim

# Start with a slim default Python base image, creating a shared base stage
FROM $PYTHON_IMAGE AS common-stage

# Update package lists, upgrade installed packages and install required system packages
RUN apt-get update \
    && apt-get -y upgrade \
    && apt-get -y install curl git libpango-1.0-0 libpangoft2-1.0-0 libffi-dev zlib1g-dev libxml2-dev libxslt-dev build-essential \
    && pip install --upgrade pip uv wheel \
    && apt-get clean && rm -rf /var/lib/apt/lists && rm -rf ~/.cache

# Define a non-root user ID and name
ARG UID=1000
ARG USER=appuser
ENV USER=$USER
# Create the non-root user with the specified UID and home directory
RUN useradd --home-dir /home/"$USER" --user-group --create-home --uid "$UID" "$USER"

USER $USER

# Set the working directory to /app for the project files
WORKDIR /app

# Copy all files from the build context (current directory) into the container's /app directory,
# owned by the non-root user: uv creates its virtualenv at ./.venv (inside /app), unlike Pipenv
# which stored venvs outside the project directory, so /app must be writable by $USER.
COPY --chown=$USER:$USER ./ ./

# Begin the production stage
FROM common-stage AS prod-stage

# Remove test directories and byte-code compile application
RUN echo "Compile prod-stage" 1>&2 \
    && rm -r clinical_mdr_api/tests consumer_api/tests \
    && python -m compileall -f -j 0 .

# Install only production dependencies with uv
RUN echo "Building prod-stage" 1>&2 \
    && uv sync --locked --no-dev \
    && rm -rf ~/.cache

# Begin the development stage
FROM common-stage AS dev-stage
USER $USER
# Install all dependencies with uv
RUN echo "Building dev-stage" 1>&2 && uv sync --locked --group dev && rm -rf ~/.cache

# Select either the production or development stage to build the final image based on TARGET
FROM ${TARGET}-stage AS final-stage

# Set environment variables for the Uvicorn server configuration and health check path
ENV UVICORN_APP="clinical_mdr_api.main:app" \
    UVICORN_HOST="0.0.0.0" \
    UVICORN_PORT="8000" \
    UVICORN_ROOT_PATH="/" \
    HEALTHCHECK_PATH="system/healthcheck"

# Build metadata for version tracking
ARG BUILD_NUMBER
ARG BUILD_BRANCH
ARG BUILD_COMMIT
ENV BUILD_NUMBER="$BUILD_NUMBER" \
    BUILD_BRANCH="$BUILD_BRANCH" \
    BUILD_COMMIT="$BUILD_COMMIT"

# Optionally bake the semantic-search embedding model into the image, so the first request
# does not have to download it from the Hugging Face Hub. Enable with
# --build-arg PRELOAD_EMBEDDING_MODEL=true. Keep EMBEDDING_MODEL_NAME equal to the runtime
# setting (common/config.py), otherwise the baked model is not the one that gets loaded.
ARG PRELOAD_EMBEDDING_MODEL=false
ARG EMBEDDING_MODEL_NAME=NeuML/pubmedbert-base-embeddings-matryoshka
ENV HF_HOME="/home/$USER/.cache/huggingface"
RUN if [ "$PRELOAD_EMBEDDING_MODEL" = "true" ]; then \
        echo "Downloading embedding model $EMBEDDING_MODEL_NAME" 1>&2 \
        && uv run --no-sync python -c \
            "import os; from sentence_transformers import SentenceTransformer; SentenceTransformer(os.environ['EMBEDDING_MODEL_NAME'])" \
        ; \
    fi

# Expose port 8000 for the Uvicorn application
EXPOSE $UVICORN_PORT

# Define a health check to verify that the application is responding at the health check endpoint
HEALTHCHECK --start-period=60s --timeout=3s --interval=10s --retries=2 CMD \
    curl --fail --silent --show-error --max-time 2 \
    "http://localhost:$UVICORN_PORT/$HEALTHCHECK_PATH" > /dev/null || exit 1

# Run the application using Uvicorn
CMD ["uv", "run", "uvicorn"]

# Third-party ELOBS Word Updater extension (https://github.com/KatjaGlassConsulting/elobs-word-updater),
# fetched at build time. BuildKit resolves ELOBS_WORD_UPDATER_REF to a commit on every build,
# so a new commit on that branch invalidates the cache. Set it to a tag or SHA to pin a version.
FROM scratch AS elobs-word-updater
ARG ELOBS_WORD_UPDATER_REF=main
ADD https://github.com/KatjaGlassConsulting/elobs-word-updater.git#${ELOBS_WORD_UPDATER_REF} /

# Third-party ODM Transform Export extension (https://github.com/htp42/odm-transform-export),
# fetched the same way. Set ODM_TRANSFORM_EXPORT_REF to a tag or SHA to pin a version.
FROM scratch AS odm-transform-export
ARG ODM_TRANSFORM_EXPORT_REF=main
ADD https://github.com/htp42/odm-transform-export.git#${ODM_TRANSFORM_EXPORT_REF} /

# Extensions API image: final-stage plus the third-party extensions and their core libraries
FROM final-stage AS extensionsapi-stage
COPY --from=elobs-word-updater /osb-api-extension/elobs_word_updater_ext ./extensions/elobs_word_updater_ext
# Constrain to the already-installed versions so the plugin can never change a package locked
# by uv.lock; a plugin needing a newer version fails the build instead. `uv pip` targets the
# project's ./.venv, which uv creates without pip.
RUN --mount=type=bind,from=elobs-word-updater,source=/core,target=/tmp/elobs-core \
    uv pip freeze > /tmp/installed.txt \
    && uv pip install --no-cache --constraint /tmp/installed.txt /tmp/elobs-core \
    && rm /tmp/installed.txt && rm -rf ~/.cache
COPY --from=odm-transform-export /osb-api-extension/odm_transform_export_ext ./extensions/odm_transform_export_ext
RUN --mount=type=bind,from=odm-transform-export,source=/core,target=/tmp/odm-transform-export-core \
    uv pip freeze > /tmp/installed.txt \
    && uv pip install --no-cache --constraint /tmp/installed.txt /tmp/odm-transform-export-core \
    && rm /tmp/installed.txt && rm -rf ~/.cache

# Default stage for untargeted builds (api, consumerapi): identical to final-stage
FROM final-stage
