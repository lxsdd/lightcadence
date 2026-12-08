FROM python:3.13.18-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY engine/requirements.txt /app/requirements.txt
RUN python -m pip install --no-cache-dir -r /app/requirements.txt
COPY engine /app/engine
# A protected NAS archive may have root-only directory modes (umask 077).
# Only public engine source in the image is made readable/traversable.
RUN chmod -R a+rX /app/engine
USER 10001:10001
CMD ["python", "-m", "engine.lightcadence_engine.server"]
