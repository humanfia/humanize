# The clean machine that coganchor's tests run on (in-container.sh). It has no Rust: what it runs is
# built outside, so its Ubuntu is no older than the one CI builds on, or no executable would start.
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd

# Said here and not by each executable, which would not start.
ARG GLIBC
RUN dpkg --compare-versions "$(getconf GNU_LIBC_VERSION | cut -d' ' -f2)" ge "$GLIBC" \
 || { echo "This Ubuntu has a glibc before $GLIBC, which the tests are built with: raise it in FROM"; exit 1; }

# What the tests run, and would pass without: they skip what a machine has not (preflight.py).
RUN echo 'Acquire::Retries "3";' >/etc/apt/apt.conf.d/80-retries \
 && apt-get update -qq \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
      bubblewrap ca-certificates ksh nodejs openssh-client procps python3 sqlite3 tcsh tzdata zsh \
 && rm -rf /var/lib/apt/lists/*

ENV LANG=C.UTF-8

# Whoever runs the tests, who writes into the checkout, and under a name, which ssh asks for.
ARG UID
RUN userdel --remove ubuntu \
 && useradd --create-home --shell /bin/bash --uid "$UID" tests \
 && install --directory --owner tests /homes
USER tests
