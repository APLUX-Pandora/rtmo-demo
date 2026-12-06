#include "pandora_rtmo.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Minimal binary PPM (P6) loader so the C example has zero third-party image dependencies. */
static unsigned char *load_ppm(const char *path, uint32_t *w, uint32_t *h) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    char magic[3] = {0};
    int maxv = 0;
    if (fscanf(f, "%2s %u %u %d", magic, w, h, &maxv) != 4 || strcmp(magic, "P6") != 0 || maxv != 255) {
        fclose(f);
        return NULL;
    }
    fgetc(f);
    size_t n = (size_t)(*w) * (*h) * 3u;
    unsigned char *buf = (unsigned char *)malloc(n);
    if (!buf || fread(buf, 1, n, f) != n) {
        free(buf);
        fclose(f);
        return NULL;
    }
    fclose(f);
    return buf;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Usage: %s <model_dir> <image.ppm>\n", argv[0]);
        return 1;
    }
    uint32_t w = 0, h = 0;
    unsigned char *rgb = load_ppm(argv[2], &w, &h);
    if (!rgb) {
        fprintf(stderr, "Failed to read binary PPM (P6): %s\n", argv[2]);
        return 1;
    }

    prtmo_model_t *model = NULL;
    if (prtmo_open(argv[1], NULL, NULL, &model) != PRTMO_OK) {
        fprintf(stderr, "prtmo_open failed: %s\n", prtmo_last_error());
        free(rgb);
        return 1;
    }

    prtmo_model_info_t info;
    prtmo_model_info(model, &info);
    printf("Loaded %s (%s, %s, %ux%u, %u keypoints)\n",
           info.name, info.precision, info.target, info.input_width, info.input_height, info.num_keypoints);

    prtmo_image_t img;
    memset(&img, 0, sizeof(img));
    img.format = PRTMO_FORMAT_RGB;
    img.width = w;
    img.height = h;
    img.data = rgb;
    img.stride = w * 3u;

    prtmo_pose_t poses[32];
    prtmo_pose_list_t list = {poses, 32u, 0u};
    if (prtmo_estimate(model, &img, 0.0f, -1.0f, 32u, &list) != PRTMO_OK) {
        fprintf(stderr, "prtmo_estimate failed: %s\n", prtmo_last_error());
        prtmo_close(model);
        free(rgb);
        return 1;
    }
    printf("Detected %u person(s) in %.2f ms (NPU)\n", list.count, prtmo_last_inference_ms());
    for (uint32_t i = 0; i < list.count; ++i) {
        printf("  [%u] score=%.3f bbox=[%.1f, %.1f, %.1f, %.1f] nose=(%.1f, %.1f)\n",
               i, poses[i].score, poses[i].x1, poses[i].y1, poses[i].x2, poses[i].y2,
               poses[i].keypoints[0], poses[i].keypoints[1]);
    }

    prtmo_close(model);
    free(rgb);
    return 0;
}
