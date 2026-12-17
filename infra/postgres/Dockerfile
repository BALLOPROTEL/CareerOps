# Qualification candidate; no production deployment before successful scans and image freeze.
FROM postgres:17.12-alpine3.25
# Use Alpine's maintained privilege-drop helper rather than the bundled Go 1.24.6 gosu.
# The upstream entrypoint only invokes: exec gosu postgres "$BASH_SOURCE" "$@".
# Replace the executable itself, not its metadata; scan the entire resulting image.
RUN set -eux; \
    apk upgrade --no-cache; \
    apk add --no-cache su-exec; \
    helper="$(command -v su-exec)"; \
    rm /usr/local/bin/gosu; \
    ln -s "$helper" /usr/local/bin/gosu; \
    test "$(gosu postgres id -u)" = "$(id -u postgres)"; \
    test "$(gosu postgres id -g)" = "$(id -g postgres)"; \
    test "$(gosu postgres id -u)" != 0
