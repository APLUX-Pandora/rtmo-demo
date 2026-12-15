#include <gst/gst.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int load_profile_var(const char *var_name, char *out, size_t out_sz) {
    const char *env = getenv(var_name);
    if (env && *env) {
        snprintf(out, out_sz, "%s", env);
        return 1;
    }
    const char *candidates[] = {
        "gstreamer/basics/profile.sh",
        "../../basics/profile.sh",
        "basics/profile.sh",
    };
    for (size_t i = 0; i < sizeof(candidates) / sizeof(candidates[0]); ++i) {
        FILE *probe = fopen(candidates[i], "r");
        if (!probe) continue;
        fclose(probe);
        char cmd[512];
        snprintf(cmd, sizeof(cmd), "bash -c \'. \"%s\" && printf \"%%s\" \"$%s\"\'", candidates[i], var_name);
        FILE *pp = popen(cmd, "r");
        if (!pp) continue;
        if (fgets(out, (int)out_sz, pp)) {
            size_t len = strlen(out);
            while (len > 0 && (out[len - 1] == '\n' || out[len - 1] == '\r')) out[--len] = '\0';
            pclose(pp);
            if (len > 0) return 1;
        } else {
            pclose(pp);
        }
    }
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Usage: %s <model_dir> <video.mp4>\n", argv[0]);
        return 1;
    }
    char dec[128] = {0};
    char hw_caps[256] = {0};
    if (!load_profile_var("H264_DEC", dec, sizeof(dec)) ||
        !load_profile_var("HW_CAPS", hw_caps, sizeof(hw_caps))) {
        fprintf(stderr, "Missing H264_DEC or HW_CAPS; source gstreamer/basics/profile.sh first.\n");
        return 1;
    }

    gst_init(&argc, &argv);
    char desc[1024];
    snprintf(desc, sizeof(desc),
             "filesrc location=\"%s\" ! qtdemux ! h264parse ! %s ! %s ! queue "
             "! pandorartmopreproc ! queue "
             "! pandorartmoinfer model=\"%s\" ! queue "
             "! pandorartmopost post-messages=true ! fakesink sync=false",
             argv[2], dec, hw_caps, argv[1]);

    GError *err = NULL;
    GstElement *pipe = gst_parse_launch(desc, &err);
    if (!pipe) {
        fprintf(stderr, "Pipeline error: %s\n", err ? err->message : "unknown");
        return 1;
    }
    gst_element_set_state(pipe, GST_STATE_PLAYING);
    GstBus *bus = gst_element_get_bus(pipe);
    int seen = 0;
    for (;;) {
        GstMessage *msg = gst_bus_timed_pop_filtered(
            bus, 5 * GST_SECOND, (GstMessageType)(GST_MESSAGE_ELEMENT | GST_MESSAGE_EOS | GST_MESSAGE_ERROR));
        if (!msg) break;
        if (GST_MESSAGE_TYPE(msg) == GST_MESSAGE_ELEMENT) {
            const GstStructure *s = gst_message_get_structure(msg);
            if (s && gst_structure_has_name(s, "pandora-poses")) {
                guint count = 0;
                gdouble ms = 0.0;
                gst_structure_get_uint(s, "count", &count);
                gst_structure_get_double(s, "inference-ms", &ms);
                printf("msg#%d: count=%u inference_ms=%.2f\n", ++seen, count, ms);
                if (seen >= 15) {
                    gst_message_unref(msg);
                    break;
                }
            }
        } else {
            gst_message_unref(msg);
            break;
        }
        gst_message_unref(msg);
    }
    gst_object_unref(bus);
    gst_element_set_state(pipe, GST_STATE_NULL);
    gst_object_unref(pipe);
    return seen > 0 ? 0 : 1;
}
