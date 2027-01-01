FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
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
