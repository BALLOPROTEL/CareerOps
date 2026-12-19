# Qualification candidate only: the CI builder supplies an exact registry digest.
# No default usable FROM: a direct build without the verified digest must fail.
ARG BASE_IMAGE=invalid.invalid/qualification-required:never
FROM ${BASE_IMAGE} AS runtime
ARG BASE_IMAGE
RUN set -eux; apk upgrade --no-cache; apk add --no-cache python3 py3-psycopg2; \
    addgroup -S -g 10001 bridge; adduser -S -D -H -u 10001 -G bridge bridge; \
    python3 -c 'import ssl, psycopg2; print(ssl.OPENSSL_VERSION, psycopg2.__version__)'; \
    mkdir -p /opt/careerops /run/careerops-bridge
LABEL org.opencontainers.image.base.name="${BASE_IMAGE}" \
      org.opencontainers.image.description="CareerOps isolated read-only status reader candidate"
COPY careerops/ /opt/careerops/careerops/
USER 10001:10001
WORKDIR /opt/careerops
ENTRYPOINT ["/usr/bin/python3","-I","-B","-c","import sys; sys.path.insert(0,'/opt/careerops'); from careerops.n8n_status_bridge_service import main; main()"]
