# DeepStream 7.1 — Python pipeline with Triton Inference Server support
# Requires NVIDIA Container Toolkit on the host (WSL2 or Linux).
#
# RTX 50xx (Blackwell) note:
#   7.1-gc-triton-devel was built Aug 2024, before Blackwell existed.
#   NVIDIA_DISABLE_REQUIRE=1 in docker-compose bypasses the startup SM check.
#   For full Blackwell TensorRT support, switch to a newer image when available:
#     nvcr.io/nvidia/deepstream:7.1-gc-triton-devel  ← current (Aug 2024, sm_90 max)
#   Check for newer images: https://catalog.ngc.nvidia.com/orgs/nvidia/containers/deepstream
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

# TensorRT 10.8 runtime — overrides the DS 7.1 bundled TRT 10.3 so the
# engine compiled on Blackwell (SM 12.0, TRT 10.8) can be loaded by nvinfer.
# The pip libs land in /usr/local/lib/python3.10/dist-packages/tensorrt_libs/
# and ldconfig wires libnvinfer.so.10 → TRT 10.8 for all downstream users.
RUN pip3 install --no-cache-dir \
        tensorrt-cu12-libs==10.8.0.43 \
        --extra-index-url https://pypi.nvidia.com \
    && echo "/usr/local/lib/python3.10/dist-packages/tensorrt_libs" \
       > /etc/ld.so.conf.d/tensorrt-cu12.conf \
    && ldconfig

# DeepStream Python bindings (pyds) are NOT pre-installed in the
# 7.1-gc-triton-devel image — install the wheel that matches the DeepStream
# version (DS 7.1 → pyds 1.2.0, cp310).  Verify the URL/version against:
#   https://github.com/NVIDIA-AI-IOT/deepstream_python_apps/releases
ARG PYDS_WHEEL=https://github.com/NVIDIA-AI-IOT/deepstream_python_apps/releases/download/v1.2.0/pyds-1.2.0-cp310-cp310-linux_x86_64.whl
RUN pip3 install --no-cache-dir "${PYDS_WHEEL}"

# Add the DeepStream lib dir to PYTHONPATH (pyds links shared libs from here).
ENV PYTHONPATH=/opt/nvidia/deepstream/deepstream/lib:$PYTHONPATH

WORKDIR /app

# Override the base image ENTRYPOINT, which contains an SM-version whitelist
# that rejects Blackwell (RTX 50xx / sm_120) in DeepStream 7.1 images built
# before Blackwell existed.  The entrypoint check is separate from the NVIDIA
# Container Runtime require= directive, so NVIDIA_DISABLE_REQUIRE does not help.
# Bypassing it is safe: all DeepStream paths and env vars are baked into the
# image layers — the entrypoint script only adds runtime GPU checks.
ENTRYPOINT []

# Keep the container alive so `docker exec` always works.
CMD ["tail", "-f", "/dev/null"]
