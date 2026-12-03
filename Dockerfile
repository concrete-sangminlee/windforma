FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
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
