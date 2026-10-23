# Runner image for the ARC scale set trenchers-arm64-k8s (see ../ci-runners-arc.md).
# Same apt tool set as the VM runners (ci-runner-setup.sh) so jobs behave identically.
ARG RUNNER_VERSION=2.338.0
FROM ghcr.io/actions/actions-runner:${RUNNER_VERSION}

USER root
RUN apt-get update -q \
 && apt-get install -y -q --no-install-recommends \
      git jq curl ca-certificates gnupg unzip zip build-essential pkg-config libssl-dev clang cmake \
      protobuf-compiler python3 python3-venv python3-pip shellcheck zstd rsync xz-utils netcat-openbsd \
      sqlite3 parallel time file wget tree bc dnsutils gettext-base postgresql-client redis-tools yq lld \
 && mkdir -p -m 755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=arm64 signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update -q && apt-get install -y -q gh \
 && rm -rf /var/lib/apt/lists/* \
 && chgrp runner /usr/local/bin && chmod g+w /usr/local/bin
USER runner
