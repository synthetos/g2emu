# Runtime only; the approved job builds the pinned firmware outside this image.
FROM ubuntu:24.04
RUN apt-get update && apt-get install -y --no-install-recommends python3 libc6-i386 lib32stdc++6 && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1
