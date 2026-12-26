# Ubuntu 22.04 on purpose: the package runs on systems with the same or a
# newer glibc than the one it is built on.
FROM ubuntu:22.04@sha256:f8094bc50f643efc04935a4bc01e4050c7e117cfaefc6653c8215aa876f7762f
COPY --from=ghcr.io/astral-sh/uv@sha256:2f2ccd27bbf953ec7a9e3153a4563705e41c852a5e1912b438fc44d88d6cb52c /uv /usr/local/bin/uv
RUN apt-get update -qq \
 && apt-get install -qq --yes --no-install-recommends \
      binutils ca-certificates file libegl1 libgl1 libgles2 libmtdev1 \
 && rm -rf /var/lib/apt/lists/*
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy
COPY requirements.txt /opt/requirements.txt
RUN uv venv --quiet --python 3.13.12 /opt/venv \
 && uv pip install --quiet --python /opt/venv/bin/python --require-hashes --no-deps \
      -r /opt/requirements.txt
ADD --checksum=sha256:ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0 \
  https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage /opt/appimagetool
ADD --checksum=sha256:2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d \
  https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64 /opt/runtime
RUN chmod 755 /opt/appimagetool && chmod 644 /opt/runtime
