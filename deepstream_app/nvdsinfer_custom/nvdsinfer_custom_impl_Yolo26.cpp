/*
 * nvdsinfer_custom_impl_Yolo26.cpp
 *
 * Custom bounding-box parser for YOLO26 (Ultralytics) exported to ONNX/TRT.
 *
 * Supported export heads
 * ──────────────────────
 *  One-to-one (default, NMS-free)  →  output0  shape [batch, 300, 6]
 *  One-to-many (classic YOLO)      →  output0  shape [batch, nc+4, 8400]
 *
 * Coordinate convention
 * ─────────────────────
 *  Ultralytics exports pixel-space coordinates in the network input
 *  resolution (e.g. 640 × 640).  This parser returns pixel coords directly
 *  (not normalised); DeepStream scales them to the muxer resolution.
 *  inferDims after batch-dim strip:
 *    One-to-one   : numDims=2, d={300,  6}
 *    One-to-many  : numDims=2, d={nc+4, 8400}  — requires transpose
 *
 * Build (inside the DeepStream container)
 * ────────────────────────────────────────
 *  cd /app/nvdsinfer_custom && make
 *
 * DeepStream 7.1  |  TensorRT 8.6+  |  CUDA 12.x
 */

#include "nvdsinfer_custom_impl.h"

#include <algorithm>
#include <cassert>
#include <cstring>
#include <vector>

/* ──────────────────────────────────────────────────────────────────────────────
 * Internal helpers
 * ────────────────────────────────────────────────────────────────────────────*/

static inline float clampf(float v, float lo, float hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

/*
 * One-to-one head  [batch, 300, 6]
 *   det[0..3] = x1, y1, x2, y2  (pixel coords in network input space)
 *   det[4]    = confidence
 *   det[5]    = class id (float, cast to int)
 */
static bool parseOneToOne(
    const float*                              data,
    int                                       numDetections,   /* 300 */
    float                                     netW,
    float                                     netH,
    const NvDsInferParseDetectionParams&      detectionParams,
    std::vector<NvDsInferObjectDetectionInfo>& objectList)
{
    const int numClasses =
        static_cast<int>(detectionParams.perClassThreshold.size());

    for (int i = 0; i < numDetections; ++i) {
        const float* det = data + i * 6;

        const float x1   = det[0];
        const float y1   = det[1];
        const float x2   = det[2];
        const float y2   = det[3];
        const float conf = det[4];
        const int   cls  = static_cast<int>(det[5]);

        if (cls < 0 || cls >= numClasses)
            continue;
        if (conf < detectionParams.perClassThreshold[cls])
            continue;

        /* Pixel coords in network-input space — DS scales to frame resolution */
        const float left   = clampf(x1,      0.f, netW);
        const float top    = clampf(y1,      0.f, netH);
        const float right  = clampf(x2,      0.f, netW);
        const float bottom = clampf(y2,      0.f, netH);

        if (right <= left || bottom <= top)
            continue;

        NvDsInferObjectDetectionInfo obj;
        obj.classId             = cls;
        obj.detectionConfidence = conf;
        obj.left                = left;
        obj.top                 = top;
        obj.width               = right  - left;
        obj.height              = bottom - top;

        objectList.push_back(obj);
    }
    return true;
}

/*
 * One-to-many head  [batch, nc+4, 8400]
 *   Row layout (transposed vs typical YOLO):
 *     rows 0..3   = cx, cy, w, h  (pixel coords, centre-format)
 *     rows 4..end = per-class scores
 *
 *   Iterate over 8400 anchor columns; for each take argmax class score.
 */
static bool parseOneToMany(
    const float*                              data,
    int                                       numChannels,     /* nc + 4 */
    int                                       numAnchors,      /* 8400   */
    float                                     netW,
    float                                     netH,
    const NvDsInferParseDetectionParams&      detectionParams,
    std::vector<NvDsInferObjectDetectionInfo>& objectList)
{
    const int numClasses = numChannels - 4;
    if (numClasses <= 0) return false;

    const int nc = static_cast<int>(
        detectionParams.perClassThreshold.size());

    for (int a = 0; a < numAnchors; ++a) {
        /* Locate class-score block for this anchor */
        const float cx = data[0 * numAnchors + a];
        const float cy = data[1 * numAnchors + a];
        const float bw = data[2 * numAnchors + a];
        const float bh = data[3 * numAnchors + a];

        /* Argmax over class scores */
        int   bestCls  = -1;
        float bestConf = 0.f;
        for (int c = 0; c < numClasses; ++c) {
            const float score = data[(4 + c) * numAnchors + a];
            if (score > bestConf) {
                bestConf = score;
                bestCls  = c;
            }
        }

        if (bestCls < 0 || bestCls >= nc)
            continue;
        if (bestConf < detectionParams.perClassThreshold[bestCls])
            continue;

        const float left   = clampf(cx - bw * 0.5f, 0.f, netW);
        const float top    = clampf(cy - bh * 0.5f, 0.f, netH);
        const float right  = clampf(cx + bw * 0.5f, 0.f, netW);
        const float bottom = clampf(cy + bh * 0.5f, 0.f, netH);

        if (right <= left || bottom <= top)
            continue;

        NvDsInferObjectDetectionInfo obj;
        obj.classId             = bestCls;
        obj.detectionConfidence = bestConf;
        obj.left                = left;
        obj.top                 = top;
        obj.width               = right  - left;
        obj.height              = bottom - top;

        objectList.push_back(obj);
    }
    return true;
}

/* ──────────────────────────────────────────────────────────────────────────────
 * Public entry-points (loaded by nvinfer via dlopen)
 * ────────────────────────────────────────────────────────────────────────────*/

/*
 * NvDsInferParseCustomYolo26
 *
 * Primary entry-point.  Dispatches to the correct parser based on the
 * output tensor shape detected at runtime:
 *   numDims=2, d[1]==6     → one-to-one  (NMS-free, default export)
 *   numDims=2, d[1]!=6     → one-to-many (requires cluster-mode=2 in config)
 */
extern "C"
bool NvDsInferParseCustomYolo26(
    std::vector<NvDsInferLayerInfo> const&     outputLayersInfo,
    NvDsInferNetworkInfo            const&     networkInfo,
    NvDsInferParseDetectionParams   const&     detectionParams,
    std::vector<NvDsInferObjectDetectionInfo>& objectList)
{
    if (outputLayersInfo.empty())
        return false;

    /* Locate output0 — fall back to first layer if name is not "output0" */
    const NvDsInferLayerInfo* outLayer = nullptr;
    for (const auto& layer : outputLayersInfo) {
        if (std::string(layer.layerName) == "output0") {
            outLayer = &layer;
            break;
        }
    }
    if (!outLayer)
        outLayer = &outputLayersInfo[0];

    const auto&  dims = outLayer->inferDims;
    const float* buf  = static_cast<const float*>(outLayer->buffer);
    const float  netW = static_cast<float>(networkInfo.width);
    const float  netH = static_cast<float>(networkInfo.height);

    /* ── One-to-one head: [300, 6] ────────────────────────────────────────── */
    if (dims.numDims == 2 && dims.d[1] == 6) {
        return parseOneToOne(buf, dims.d[0], netW, netH,
                             detectionParams, objectList);
    }

    /* ── One-to-many head: [nc+4, 8400] ──────────────────────────────────── */
    if (dims.numDims == 2 && dims.d[1] > 6) {
        return parseOneToMany(buf, dims.d[0], dims.d[1], netW, netH,
                              detectionParams, objectList);
    }

    /* ── Batch dimension not stripped (numDims==3): handle gracefully ──────── */
    if (dims.numDims == 3) {
        /* Skip batch dim d[0] */
        if (dims.d[2] == 6)
            return parseOneToOne(buf, dims.d[1], netW, netH,
                                 detectionParams, objectList);
        else
            return parseOneToMany(buf, dims.d[1], dims.d[2], netW, netH,
                                  detectionParams, objectList);
    }

    return false;
}

/*
 * NvDsInferParseCustomRTDETR
 *
 * Ultralytics RT-DETR export — output0 shape [batch, 300, 6]:
 *   det[0..3] = cx, cy, w, h  (NORMALISED [0,1] centre-format — RT-DETR works
 *               in normalised space; ultralytics multiplies by imgsz only in
 *               its own predictor, so the raw ONNX output stays normalised)
 *   det[4]    = confidence (sigmoid)
 *   det[5]    = class id (float, cast to int)
 */
extern "C"
bool NvDsInferParseCustomRTDETR(
    std::vector<NvDsInferLayerInfo> const&     outputLayersInfo,
    NvDsInferNetworkInfo            const&     networkInfo,
    NvDsInferParseDetectionParams   const&     detectionParams,
    std::vector<NvDsInferObjectDetectionInfo>& objectList)
{
    if (outputLayersInfo.empty())
        return false;

    const NvDsInferLayerInfo* outLayer = nullptr;
    for (const auto& layer : outputLayersInfo) {
        if (std::string(layer.layerName) == "output0") {
            outLayer = &layer;
            break;
        }
    }
    if (!outLayer)
        outLayer = &outputLayersInfo[0];

    const auto&  dims = outLayer->inferDims;
    const float* data = static_cast<const float*>(outLayer->buffer);
    const float  netW = static_cast<float>(networkInfo.width);
    const float  netH = static_cast<float>(networkInfo.height);

    int numDetections = 0;
    if (dims.numDims == 2 && dims.d[1] == 6)
        numDetections = dims.d[0];
    else if (dims.numDims == 3 && dims.d[2] == 6)
        numDetections = dims.d[1];
    else
        return false;

    const int numClasses =
        static_cast<int>(detectionParams.perClassThreshold.size());

    for (int i = 0; i < numDetections; ++i) {
        const float* det = data + i * 6;

        const float cx   = det[0] * netW;
        const float cy   = det[1] * netH;
        const float bw   = det[2] * netW;
        const float bh   = det[3] * netH;
        const float conf = det[4];
        const int   cls  = static_cast<int>(det[5]);

        if (cls < 0 || cls >= numClasses)
            continue;
        if (conf < detectionParams.perClassThreshold[cls])
            continue;

        const float left   = clampf(cx - bw * 0.5f, 0.f, netW);
        const float top    = clampf(cy - bh * 0.5f, 0.f, netH);
        const float right  = clampf(cx + bw * 0.5f, 0.f, netW);
        const float bottom = clampf(cy + bh * 0.5f, 0.f, netH);

        if (right <= left || bottom <= top)
            continue;

        NvDsInferObjectDetectionInfo obj;
        obj.classId             = cls;
        obj.detectionConfidence = conf;
        obj.left                = left;
        obj.top                 = top;
        obj.width               = right  - left;
        obj.height              = bottom - top;

        objectList.push_back(obj);
    }
    return true;
}

/* CHECK_STATUS macro required by some DeepStream versions */
extern "C"
bool NvDsInferParseCustomYolo26_OneToOne(
    std::vector<NvDsInferLayerInfo> const&     outputLayersInfo,
    NvDsInferNetworkInfo            const&     networkInfo,
    NvDsInferParseDetectionParams   const&     detectionParams,
    std::vector<NvDsInferObjectDetectionInfo>& objectList)
{
    /* Explicit alias for one-to-one head — use when parse-bbox-func-name
     * needs to be unambiguous in the nvinfer config. */
    return NvDsInferParseCustomYolo26(outputLayersInfo, networkInfo,
                                      detectionParams, objectList);
}

extern "C"
bool NvDsInferParseCustomYolo26_OneToMany(
    std::vector<NvDsInferLayerInfo> const&     outputLayersInfo,
    NvDsInferNetworkInfo            const&     networkInfo,
    NvDsInferParseDetectionParams   const&     detectionParams,
    std::vector<NvDsInferObjectDetectionInfo>& objectList)
{
    if (outputLayersInfo.empty()) return false;
    const NvDsInferLayerInfo* outLayer = &outputLayersInfo[0];
    const auto&  dims = outLayer->inferDims;
    const float* buf  = static_cast<const float*>(outLayer->buffer);
    const float  netW = static_cast<float>(networkInfo.width);
    const float  netH = static_cast<float>(networkInfo.height);

    if (dims.numDims == 2)
        return parseOneToMany(buf, dims.d[0], dims.d[1],
                              netW, netH, detectionParams, objectList);
    if (dims.numDims == 3)
        return parseOneToMany(buf, dims.d[1], dims.d[2],
                              netW, netH, detectionParams, objectList);
    return false;
}
