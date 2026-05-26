# DeepStream 7.1 — Python pipeline with Triton Inference Server support
# Requires NVIDIA Container Toolkit on the host (WSL2 or Linux).
FROM nvcr.io/nvidia/deepstream:7.1-gc-triton-devel

# Avoid interactive prompts during apt installs
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3-pip \
        python3-dev \
        python3-gi \
        python3-gst-1.0 \
        gstreamer1.0-tools \
        gstreamer1.0-plugins-good \
        gstreamer1.0-plugins-bad \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies for the analytics pipeline
RUN pip3 install --no-cache-dir \
        paho-mqtt==1.6.1 \
        numpy==1.24.4 \
        opencv-python-headless==4.8.1.78 \
        psycopg2-binary==2.9.9

# DeepStream Python bindings (pyds) are pre-installed in this base image at:
#   /opt/nvidia/deepstream/deepstream/lib/pyds.so
# Add to PYTHONPATH so import pyds works from any working directory.
ENV PYTHONPATH=/opt/nvidia/deepstream/deepstream/lib:$PYTHONPATH

WORKDIR /app

# Default: drop into a bash shell so the container stays alive during development.
# Override CMD in docker-compose or at runtime: `docker exec deepstream python3 pipeline.py`
CMD ["bash"]
