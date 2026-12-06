#include <gst/gst.h>
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Usage: %s <model_dir> <video.mp4>\n", argv[0]);
        return 1;
    }
    gst_init(&argc, &argv);
    char desc[1024];
    snprintf(desc, sizeof(desc),
             "filesrc location=\"%s\" ! qtdemux ! h264parse ! qtic2vdec ! "
             "video/x-raw(memory:GBM),format=NV12 ! "
             "pandorartmo model=\"%s\" post-messages=true analysis-fps=10 ! fakesink sync=false",
             argv[2], argv[1]);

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
