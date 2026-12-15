#ifndef PANDORA_RTMO_H
#define PANDORA_RTMO_H

#include <stddef.h>
#include <stdint.h>

#include "pandora_runtime.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PRTMO_API __attribute__((visibility("default")))
#define PRTMO_VERSION "1.1.0"

/* Largest number of frames in one native NPU batch call. */
#define PRTMO_MAX_BATCH 32u
#define PRTMO_NUM_KEYPOINTS 17u

typedef struct prtmo_model prtmo_model_t;

enum {
    PRTMO_OK = 0,
    PRTMO_INVALID_ARGUMENT = -1,
    PRTMO_MODEL_ERROR = -2,
    PRTMO_BACKEND_ERROR = -3,
    PRTMO_STATE_ERROR = -4,
    PRTMO_INTERNAL_ERROR = -5
};

typedef enum {
    PRTMO_FORMAT_RGB = 0,  /* packed uint8 R,G,B */
    PRTMO_FORMAT_BGR = 1,  /* packed uint8 B,G,R */
    PRTMO_FORMAT_NV12 = 2  /* semi-planar Y (data, stride) + interleaved UV (uv, uv_stride) */
} prtmo_format_t;

typedef enum {
    PRTMO_COLOR_BT601 = 0, /* limited-range BT.601 (SD) */
    PRTMO_COLOR_BT709 = 1  /* limited-range BT.709 (HD/FHD) */
} prtmo_color_t;

/* Borrowed image buffer.
 * - RGB/BGR: stride is in bytes and >= width * 3; uv, uv_stride, color are ignored.
 * - NV12: width and height must be even; data is the Y plane with stride >= width;
 *   uv is the interleaved UV plane (NULL means data + stride * height) with uv_stride
 *   (0 means stride; otherwise >= width). */
typedef struct {
    prtmo_format_t format;
    uint32_t width;
    uint32_t height;
    const uint8_t *data;
    uint32_t stride;
    const uint8_t *uv;
    uint32_t uv_stride;
    prtmo_color_t color;
} prtmo_image_t;

/* One detected person with bounding box and 17 COCO keypoints in source-image pixels. */
typedef struct {
    float x1;
    float y1;
    float x2;
    float y2;
    float score;
    float keypoints[PRTMO_NUM_KEYPOINTS * 2]; /* (x, y) in source pixels */
    float kpt_scores[PRTMO_NUM_KEYPOINTS];    /* per-keypoint visibility score in [0, 1] */
    uint32_t num_keypoints;
} prtmo_pose_t;

/* Caller-owned output list for one image. */
typedef struct {
    prtmo_pose_t *poses;
    uint32_t capacity;
    uint32_t count;
} prtmo_pose_list_t;

typedef struct {
    uint32_t input_width;
    uint32_t input_height;
    uint32_t num_keypoints;
    float default_score_threshold;
    float default_iou_threshold;
    const char *name;
    const char *precision;
    const char *target;
} prtmo_model_info_t;

PRTMO_API const char *prtmo_version(void);
PRTMO_API const char *prtmo_last_error(void);
/* Thread-local: milliseconds of NPU execution (QNN graphExecute) in the caller's last successful
 * estimate call (excluding pre- and post-processing). */
PRTMO_API double prtmo_last_inference_ms(void);

/* One-stage multi-person pose estimator lifecycle & inference. */
PRTMO_API int prtmo_open(const char *model_dir, const char *precision,
                         const pandora_runtime_t *runtime, prtmo_model_t **out);
PRTMO_API int prtmo_model_info(const prtmo_model_t *model, prtmo_model_info_t *info);
PRTMO_API const char *prtmo_keypoint_name(const prtmo_model_t *model, uint32_t index);
/* Pass score_threshold <= 0 or iou_threshold < 0 to use model defaults. */
PRTMO_API int prtmo_estimate(prtmo_model_t *model, const prtmo_image_t *image,
                             float score_threshold, float iou_threshold,
                             uint32_t max_detections, prtmo_pose_list_t *out);
PRTMO_API int prtmo_estimate_batch(prtmo_model_t *model, const prtmo_image_t *images, size_t count,
                                   float score_threshold, float iou_threshold,
                                   uint32_t max_detections, prtmo_pose_list_t *out);
PRTMO_API int prtmo_close(prtmo_model_t *model);

typedef enum {
    PRTMO_ELEM_U8 = 0,
    PRTMO_ELEM_U16 = 1,
    PRTMO_ELEM_F32 = 2
} prtmo_element_type_t;

typedef struct {
    uint32_t input_width;
    uint32_t input_height;
    prtmo_element_type_t input_element;
    float input_scale;
    int32_t input_offset;
    size_t input_bytes;
    uint8_t to_bgr;
    uint8_t pad_value;
    size_t output_bytes_per_frame;
} prtmo_tensor_info_t;

/* Low-level stage API for pipelined zero-copy / GPU-preprocessed integration. */
PRTMO_API int prtmo_tensor_info(const prtmo_model_t *model, prtmo_tensor_info_t *info);
PRTMO_API int prtmo_infer_raw_batch(prtmo_model_t *model, const uint8_t *input_tensor, size_t count,
                                    uint8_t *output_packed, size_t output_packed_bytes,
                                    double *inference_ms_out);
PRTMO_API int prtmo_decode_raw(const prtmo_model_t *model, const uint8_t *output_packed,
                               size_t batch_count, size_t batch_idx,
                               uint32_t src_w, uint32_t src_h, float letterbox_ratio,
                               float score_threshold, float iou_threshold,
                               uint32_t max_detections, prtmo_pose_list_t *out);


#ifdef __cplusplus
}
#endif

#endif /* PANDORA_RTMO_H */
