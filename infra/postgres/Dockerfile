# Qualification only until all security and integration gates pass.
# Parent digest observed in the successful build, 17 Dec 2026.
FROM postgres:17.12-alpine3.25@sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428 AS patched
RUN set -eux; \
    apk upgrade --no-cache; \
    apk add --no-cache su-exec=0.3-r0; \
    helper="$(command -v su-exec)"; \
    rm /usr/local/bin/gosu; \
    ln -s "$helper" /usr/local/bin/gosu; \
    test "$(gosu postgres id -u)" = "$(id -u postgres)"; \
    test "$(gosu postgres id -g)" = "$(id -g postgres)"; \
    test "$(gosu postgres id -u)" != 0

# Publish the remediated filesystem, not the original layers containing gosu.
# Do not remove package databases, license files or scanner metadata.
# Restore upstream runtime configuration explicitly (Dockerfile 17/alpine3.25).
FROM scratch
COPY --from=patched / /
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    LANG=en_US.utf8 \
    PG_MAJOR=17 \
    PG_VERSION=17.12 \
    PG_SHA256=9cf136a703d8ee2f83465c43be4e9e8e7930c82b0bfba13be7e2537be769ac55 \
    PGDATA=/var/lib/postgresql/data
LABEL org.opencontainers.image.base.name="docker.io/library/postgres:17.12-alpine3.25" \
      org.opencontainers.image.base.digest="sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428" \
      org.opencontainers.image.description="CareerOps PostgreSQL qualification image with su-exec"
VOLUME ["/var/lib/postgresql/data"]
ENTRYPOINT ["docker-entrypoint.sh"]
STOPSIGNAL SIGINT
EXPOSE 5432
CMD ["postgres"]
