# Qualification candidate only; base digest observed in initial CI 19 Dec 2026.
FROM docker.io/library/alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN set -eux; apk upgrade --no-cache; apk add --no-cache python3 py3-psycopg2; \
    addgroup -S -g 10001 bridge; adduser -S -D -H -u 10001 -G bridge bridge; \
    python3 -c 'import ssl, psycopg2; print(ssl.OPENSSL_VERSION, psycopg2.__version__)'; \
    mkdir -p /opt/careerops /run/careerops-bridge
LABEL org.opencontainers.image.base.name="docker.io/library/alpine:3.25.1" \
      org.opencontainers.image.base.digest="sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e" \
      org.opencontainers.image.description="CareerOps isolated read-only status reader candidate"
COPY careerops/ /opt/careerops/careerops/
USER 10001:10001
WORKDIR /opt/careerops
ENTRYPOINT ["/usr/bin/python3","-I","-B","-c","import sys; sys.path.insert(0,'/opt/careerops'); from careerops.n8n_status_bridge_service import main; main()"]
