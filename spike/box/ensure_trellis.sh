#!/usr/bin/env bash
# Idempotent launcher for the TRELLIS service. Exits if already healthy; else starts it
# detached. Used by cron (@reboot for boot-persistence + */5 keepalive for crash-recovery).
curl -sf -m 3 http://127.0.0.1:8077/health >/dev/null 2>&1 && exit 0   # already up
export CUDA_HOME=/usr/local/cuda
export PATH=/usr/local/cuda/bin:$PATH
export ATTN_BACKEND=xformers
export SPCONV_ALGO=native
cd "$HOME/Projects/ml/grok3d/TRELLIS" || exit 1
nohup .venv/bin/python -m uvicorn trellis_server:app --host 0.0.0.0 --port 8077 \
  >> "$HOME/Projects/ml/grok3d/trellis_server.log" 2>&1 &
