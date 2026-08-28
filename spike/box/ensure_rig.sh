#!/usr/bin/env bash
# Idempotent launcher for the rig service (port 8078). cron: @reboot + */5 keepalive.
curl -sf -m 3 http://127.0.0.1:8078/health >/dev/null 2>&1 && exit 0
export CUDA_HOME=/usr/local/cuda
export PATH=/usr/local/cuda/bin:$PATH
export PYOPENGL_PLATFORM=egl
cd "$HOME/Projects/ml/grok3d/UniRig" || exit 1
nohup .venv/bin/python -m uvicorn rig_server:app --host 0.0.0.0 --port 8078 \
  >> "$HOME/Projects/ml/grok3d/rig_server.log" 2>&1 &
