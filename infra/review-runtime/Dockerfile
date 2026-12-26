# Private review candidate only. Same qualified base as the status bridge.
FROM docker.io/library/alpine:3.25.1@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
RUN set -eux; apk upgrade --no-cache; apk add --no-cache python3 py3-psycopg2 py3-reportlab font-dejavu age tzdata; \
    addgroup -S -g 10002 review; adduser -S -D -H -u 10002 -G review review; \
    mkdir -p /opt/careerops /run/careerops-portal /feeds /requests /vault /run/careerops-review/runtime /run/careerops-review/input /run/careerops-review/approval /usr/share/fonts/truetype/dejavu; \
    for font in DejaVuSans.ttf DejaVuSans-Bold.ttf; do \
      target="/usr/share/fonts/truetype/dejavu/$font"; \
      if [ ! -s "$target" ]; then \
        source="$(find /usr/share/fonts -type f -name "$font")"; test -f "$source"; ln -s "$source" "$target"; \
      fi; test -s "$target"; \
    done; \
    chmod 0555 /run/careerops-review; \
    chown 10002:10002 /run/careerops-review/runtime /run/careerops-review/input /run/careerops-review/approval; \
    chmod 0500 /run/careerops-review/runtime /run/careerops-review/input /run/careerops-review/approval; \
    python3 -c 'import ssl, sqlite3, psycopg2, reportlab; from zoneinfo import ZoneInfo; ZoneInfo(\"Europe/Paris\"); print(ssl.OPENSSL_VERSION, psycopg2.__version__, reportlab.Version)'
LABEL org.opencontainers.image.base.name="docker.io/library/alpine:3.25.1" \
      org.opencontainers.image.base.digest="sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e" \
      org.opencontainers.image.description="CareerOps isolated document review candidate"
COPY careerops/ /opt/careerops/careerops/
COPY scripts/ /opt/careerops/scripts/
USER 10002:10002
WORKDIR /opt/careerops
ENTRYPOINT ["/usr/bin/python3","-I","-B","-c","import sys; sys.path.insert(0,'/opt/careerops'); from careerops.review_runtime import main; main()"]
