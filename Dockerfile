FROM python:3.12-slim

# git for the mirrors, Lua and LuaJIT for the addons' tests, lupa for the Python-driven ones.
# zlib1g-dev and libssl3: Shortest Path Forever's map tools load libz.so and libcrypto.so.3 via LuaJIT's FFI.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git lua5.1 luajit zlib1g-dev libssl3 ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir lupa==2.* \
 && luajit -e 'local ffi=require("ffi"); ffi.load("z"); ffi.load("libcrypto.so.3")' 

WORKDIR /srv
COPY app ./app

ENV DATA_DIR=/data PORT=8790 TZ=Europe/Berlin PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8790
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8790\")}/health',timeout=4)"
CMD ["python", "-m", "app.server"]
