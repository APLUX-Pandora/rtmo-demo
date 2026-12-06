# Reading `pandora-poses` Bus Messages

Run the Python reader (from the Demo root, after `source gstreamer/setup_env.sh`):

```bash
/usr/bin/python3 gstreamer/examples/04_read_results/read_results.py \
  --model models/rtmo_s \
  --image examples/assets/bus_stop.jpg
```

Build and run the C reader:

```bash
bash gstreamer/examples/04_read_results/build.sh
gstreamer/examples/04_read_results/read_results models/rtmo_s examples/assets/bus_stop.jpg
```
