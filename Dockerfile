# ── Stage 1: builder ─────────────────────────────────────────
FROM almalinux:9 AS builder

RUN dnf update -y --nobest \
 && dnf install -y \
        python3.11 \
        python3.11-devel \
        python3.11-pip \
        gcc \
        gcc-c++ \
        make \
        libffi-devel \
        openssl-devel \
 && dnf clean all \
 && rm -rf /var/cache/dnf

WORKDIR /build

# ── App Python dependencies ───────────────────────────────────
COPY requirements.txt .
RUN python3.11 -m pip install --no-cache-dir --upgrade pip "setuptools>=82.0.1" \
 && python3.11 -m pip install --no-cache-dir \
        --prefix=/install \
        -r requirements.txt

# ── Cloud Custodian venv ──────────────────────────────────────
# Built at /app/custodian so the shebang inside the venv is
# #!/app/custodian/bin/python3.11 — exactly the same path
# that exists in the final stage after COPY. No broken shebangs.
RUN python3.11 -m venv /app/custodian \
 && /app/custodian/bin/pip install --no-cache-dir --upgrade pip "setuptools>=82.0.1" \
 && /app/custodian/bin/pip install --no-cache-dir c7n==0.9.43 \
 && /app/custodian/bin/pip install --no-cache-dir --upgrade \
        "urllib3==2.7.0" \
        "cryptography==49.0.0" \
 && echo "=== shebang ===" \
 && head -1 /app/custodian/bin/custodian \
 && /app/custodian/bin/custodian version


# ── Stage 2: final runtime image ─────────────────────────────
FROM almalinux:9

LABEL maintainer="pi-by-3"
LABEL app="tagsense-compliance"
LABEL description="AWS Tag Compliance Tool using Cloud Custodian"

RUN dnf update -y --nobest \
 && dnf install -y \
        --allowerasing \
        --setopt=install_weak_deps=False \
        python3.11 \
        bash \
        curl \
        openssl \
        ca-certificates \
 && dnf clean all \
 && rm -rf /var/cache/dnf /tmp/* /var/tmp/*

# ── Copy built artifacts from builder ────────────────────────
# /app/custodian copied to /app/custodian — path identical, shebang valid
COPY --from=builder /install       /usr/local
COPY --from=builder /app/custodian /app/custodian

# ── Verify custodian works in final image ─────────────────────
RUN /app/custodian/bin/custodian version

# ── python / python3 symlinks ─────────────────────────────────
RUN ln -sf /usr/bin/python3.11 /usr/local/bin/python3 \
 && ln -sf /usr/bin/python3.11 /usr/local/bin/python

# ── App user (never run as root) ─────────────────────────────
RUN groupadd --gid 1001 appuser \
 && useradd  --uid 1001 --gid appuser \
             --no-create-home --shell /bin/bash appuser

WORKDIR /app

COPY backend/   /app/backend/
COPY frontend/  /app/frontend/

RUN mkdir -p /app/db \
             /app/policies/generated \
             /app/custodian-output \
 && chown -R appuser:appuser /app

USER appuser

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FLASK_DEBUG=false \
    PORT=5000

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -fs http://localhost:5000/tagsense/health || exit 1

CMD ["gunicorn", \
     "--bind", "0.0.0.0:5000", \
     "--workers", "1", \
     "--threads", "4", \
     "--worker-class", "gthread", \
     "--timeout", "120", \
     "--keep-alive", "5", \
     "--log-level", "info", \
     "backend.app:application"]
