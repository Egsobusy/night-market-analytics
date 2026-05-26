# Makefile — libnvdsinfer_custom_impl_Yolo26.so
# Run inside the DeepStream container: docker exec -it deepstream bash
# then: cd /app/nvdsinfer_custom && make

CC      := g++
CFLAGS  := -std=c++14 -Wall -Wextra -shared -fPIC -O2

DS_ROOT := /opt/nvidia/deepstream/deepstream
CUDA_ROOT := /usr/local/cuda

INCLUDES := \
    -I$(DS_ROOT)/sources/includes \
    -I$(CUDA_ROOT)/include

LIBS := \
    -L$(CUDA_ROOT)/lib64 \
    -lcudart

TARGET := libnvdsinfer_custom_impl_Yolo26.so
SRC    := nvdsinfer_custom_impl_Yolo26.cpp

.PHONY: all clean

all: $(TARGET)

$(TARGET): $(SRC)
	$(CC) $(CFLAGS) $(INCLUDES) -o $@ $^ $(LIBS)
	@echo "Built: $(TARGET)"

clean:
	rm -f $(TARGET)
