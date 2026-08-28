#!/usr/bin/env bash
# Launch the TRELLIS image-to-3D HTTP service. Used by systemd/cron for persistence.
export CUDA_HOME=/usr/local/cuda
export PATH=/usr/local/cuda/bin:$PATH
export ATTN_BACKEND=xformers
export SPCONV_ALGO=native
cd "$HOME/Projects/ml/grok3d/TRELLIS" || exit 1
exec .venv/bin/python -m uvicorn trellis_server:app --host 0.0.0.0 --port 8077
