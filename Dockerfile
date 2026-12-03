FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e
LABEL org.opencontainers.image.source="https://github.com/concrete-sangminlee/windforma"
LABEL org.opencontainers.image.title="Windforma"
LABEL org.opencontainers.image.description="Python workbench for building wind engineering with bundled OpenFOAM results"
LABEL org.opencontainers.image.licenses="Apache-2.0"
COPY dist/*.whl /tmp/wheels/
RUN python -m pip install --no-index --no-deps /tmp/wheels/*.whl && rm -r /tmp/wheels
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /tmp
USER 65532:65532
ENTRYPOINT ["windforma"]
CMD ["--help"]
