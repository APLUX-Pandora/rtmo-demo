#!/usr/bin/env python3
"""Standalone multi-stream GStreamer Web Demo for RTMO.

Runs a single GStreamer pipeline (pandorartmo + pandoraoverlay) for up to 16 streams
and serves /overview and /zoom over RTSP.
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parent.parent
VIDEOS = DEMO / "samples" / "videos"
SAMPLE_SCRIPT = DEMO / "gstreamer" / "examples" / "_sample_video.sh"
MAX_STREAMS = 16
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

SOCS = {
    603: ("qcs8550",),
    702: ("qcs8625",),
    675: ("qcs8275", "qcs8625"),
    676: ("qcs9075",),
    497: ("qcs6490",),
    498: ("qcs6490",),
}
POSE_ORDER = [
    "rtmo_t",
    "rtmo_s",
    "rtmo_m",
    "rtmo_l",
]
PRECISIONS = ("w8a16", "w8a8", "fp16")
SAMPLE_VIDEO_ORDER = ("bus_stop.mp4",)


def discover_models(root: Path):
    """Discover installed single-stage RTMO pose models for this SoC."""
    root = Path(root)
    try:
        socs = SOCS.get(int(Path("/sys/devices/soc0/soc_id").read_text()))
    except (OSError, ValueError):
        socs = None
    if not socs:
        return {}
    folders = [root] if (root / "model.json").is_file() else sorted(p.parent for p in root.glob("*/model.json"))
    poses = {}
    for folder in folders:
        try:
            manifest = json.loads((folder / "model.json").read_text())
            if manifest.get("family") != "rtmo" or manifest.get("task") != "pose_estimation":
                continue
            targets = manifest["targets"]
            mname = manifest["name"]
            precisions = [
                p for p in PRECISIONS
                if any(p in targets.get(soc, ()) and (folder / soc / p / f"{mname}.bin.aidem").is_file() for soc in socs)
            ]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not precisions:
            continue
        default = manifest.get("default_precision")
        poses[folder.resolve().name] = {
            "path": folder,
            "precisions": precisions,
            "default": default if default in precisions else precisions[0],
        }
    return {
        k: poses[k]
        for k in sorted(poses, key=lambda n: (POSE_ORDER.index(n) if n in POSE_ORDER else len(POSE_ORDER), n))
    }


class Video:
    """Runs demo/gstreamer/video_worker.py (system Python, GStreamer) for one multi-stream session at a time."""

    def __init__(self, models, default, python, rtsp_port):
        self.models = models
        self.default = default
        self.python = python
        self.rtsp_port = rtsp_port
        self.work = Path(tempfile.mkdtemp(prefix="rtmo-gst-demo-"))
        self.uploads = {}
        self.cache = {}
        self.process, self.port = None, None
        self.lock = threading.Lock()
        self._sample_lock = threading.Lock()
        self.reason = self._check()
        if self.reason is None:
            self._ensure_sample_video()
        atexit.register(self.close)

    def _env(self):
        env = dict(os.environ)
        plugins = str(DEMO / "gstreamer" / "plugins")
        env["GST_PLUGIN_PATH"] = plugins + (":" + env["GST_PLUGIN_PATH"] if env.get("GST_PLUGIN_PATH") else "")
        try:
            import pandora_runtime
            runtime = str(Path(pandora_runtime.__file__).resolve().parent)
            env["LD_LIBRARY_PATH"] = runtime + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        except ImportError:
            pass
        return env

    def _check(self):
        probe_cmd = [
            self.python, "-c",
            "import gi; gi.require_version('Gst', '1.0'); from gi.repository import Gst; Gst.init(None); "
            "print(all(Gst.ElementFactory.find(e) for e in ('pandorartmo', 'pandoraoverlay')))",
        ]
        probe = subprocess.run(probe_cmd, capture_output=True, text=True, env=self._env())
        if probe.returncode != 0:
            return f"The video page needs the GStreamer Python bindings in {self.python} (package python3-gi)."
        if probe.stdout.strip() != "True":
            return "The GStreamer elements in gstreamer/plugins cannot be loaded; run source gstreamer/setup_env.sh."
        return None

    def _ensure_sample_video(self):
        if VIDEOS.is_dir() and any(p.is_file() for p in VIDEOS.glob("*.mp4")):
            return
        if not SAMPLE_SCRIPT.is_file():
            return
        with self._sample_lock:
            if VIDEOS.is_dir() and any(p.is_file() for p in VIDEOS.glob("*.mp4")):
                return
            VIDEOS.mkdir(parents=True, exist_ok=True)
            target = VIDEOS / "bus_stop.mp4"
            tmp = VIDEOS / f".bus_stop.{uuid.uuid4().hex}.tmp"
            try:
                res = subprocess.run(
                    ["bash", str(SAMPLE_SCRIPT), str(tmp)],
                    capture_output=True, text=True, env=self._env(), cwd=str(DEMO), timeout=120,
                )
                if res.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
                    tmp.replace(target)
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                tmp.unlink(missing_ok=True)

    def samples(self):
        if not VIDEOS.is_dir() or not any(p.is_file() for p in VIDEOS.glob("*.mp4")):
            self._ensure_sample_video()
        if not VIDEOS.is_dir():
            return []
        found = sorted(p.name for p in VIDEOS.glob("*.mp4") if p.is_file())
        return sorted(
            found,
            key=lambda n: (SAMPLE_VIDEO_ORDER.index(n) if n in SAMPLE_VIDEO_ORDER else len(SAMPLE_VIDEO_ORDER), n),
        )

    def convert(self, source, name):
        target = self.work / f"{uuid.uuid4().hex}.h264"
        out = subprocess.run([self.python, str(ROOT / "video_worker.py"), "--probe", str(source), str(target)],
                             capture_output=True, text=True, env=self._env(), timeout=180)
        try:
            info = json.loads(out.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            raise ValueError("Could not read this video") from None
        if "error" in info:
            raise ValueError(info["error"])
        return dict(info, name=name, path=str(target))

    def sample(self, name):
        if name not in self.samples():
            raise ValueError(
                f"Sample video {name} not found in samples/videos/. Generate the default sample with: "
                "bash gstreamer/examples/_sample_video.sh samples/videos/bus_stop.mp4"
            )
        if name not in self.cache:
            self.cache[name] = self.convert(VIDEOS / name, name)
        return self.cache[name]

    def upload(self, storage):
        source = self.work / f"upload-{uuid.uuid4().hex}.mp4"
        storage.save(source)
        try:
            entry = self.convert(source, Path(storage.filename or "upload.mp4").name)
        finally:
            source.unlink(missing_ok=True)
        key = uuid.uuid4().hex[:12]
        self.uploads[key] = entry
        return key, entry

    @staticmethod
    def url_input(url):
        url = url.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 or ch in "\"'\\!" for ch in url):
            raise ValueError("Stream address contains unsupported characters")
        if re.fullmatch(r"rtsp://[^\s\"'\\!]+", url):
            return {"name": url, "kind": "rtsp", "url": url}
        if re.fullmatch(r"rtmp://[^/\s\"'\\!]+/[^/\s\"'\\!]+/[^\s\"'\\!]+", url):
            return {"name": url, "kind": "rtmp", "url": url}
        if url.startswith("rtmp://"):
            raise ValueError("RTMP addresses need an application and a stream name: rtmp://host/app/stream")
        raise ValueError(f"Use an rtsp:// or rtmp:// address: {url}")

    def pick_estimator(self, item):
        choice = (item["model"], item.get("precision")) if "model" in item else self.default
        if choice[0] == "":
            return None
        if choice[0] not in self.models or choice[1] not in self.models[choice[0]]["precisions"]:
            raise ValueError("Choose an installed pose model and precision for every stream")
        return choice

    def start(self, spec):
        inputs, chosen = [], []
        for item in spec.get("inputs", []):
            chosen.append(self.pick_estimator(item))
            kind, value = item.get("type"), str(item.get("value", ""))
            if kind == "sample":
                inputs.append(dict(self.sample(value), kind="file"))
            elif kind == "upload":
                if value not in self.uploads:
                    raise ValueError("An uploaded video is no longer available; upload it again")
                inputs.append(dict(self.uploads[value], kind="file"))
            elif kind == "url":
                inputs.append(self.url_input(value))
        if not 1 <= len(inputs) <= MAX_STREAMS:
            raise ValueError(f"Choose 1 to {MAX_STREAMS} inputs")


        try:
            score = float(spec.get("score_threshold", 0.5))
            max_det = int(spec.get("max_detections", 32))
            kpt_thr = float(spec.get("keypoint_threshold", 0.3))
            analysis_fps = float(spec.get("analysis_fps", 120.0))
        except (TypeError, ValueError):
            raise ValueError("Thresholds, max persons and analysis FPS must be numbers") from None
        if not 0 < score <= 1:
            raise ValueError("The score threshold must be in (0, 1]")
        if not 1 <= max_det <= 300:
            raise ValueError("Max persons must be in 1..300")
        if not 0 <= kpt_thr <= 100:
            raise ValueError("The keypoint threshold must be in [0, 100]")
        if not 0.1 <= analysis_fps <= 120.0:
            raise ValueError("Analysis FPS must be in [0.1, 120]")

        pairs = sorted({c for c in chosen if c}, key=chosen.index)
        estimators = []
        for name, precision in pairs:
            folder = Path(self.models[name]["path"]).resolve()
            estimators.append({
                "model": str(folder),
                "name": name,
                "precision": precision,
            })
        for entry, choice in zip(inputs, chosen, strict=True):
            entry["estimator"] = pairs.index(choice) if choice else None

        config = {
            "inputs": inputs,
            "estimators": estimators,
            "score_threshold": score,
            "max_detections": max_det,
            "keypoint_threshold": kpt_thr,
            "draw_boxes": bool(spec.get("draw_boxes", False)),
            "analysis_fps": analysis_fps,
        }
        with self.lock:
            self._stop()
            path = self.work / "session.json"
            path.write_text(json.dumps(config))
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self.port = s.getsockname()[1]
            self.process = subprocess.Popen(
                [self.python, str(ROOT / "video_worker.py"), "--port", str(self.port),
                 "--rtsp-port", str(self.rtsp_port), "--config", str(path)],
                env=self._env(), cwd=str(DEMO),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        for _ in range(50):
            if self.stats() is not None:
                return
            time.sleep(0.2)
        raise RuntimeError("The video worker did not start")

    def _call(self, method, path, timeout=3, *, port=None):
        if port is None:
            with self.lock:
                if self.process is None:
                    return None
                port = self.port
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
        try:
            with NO_PROXY.open(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            try:
                return json.load(exc)
            except ValueError:
                return None
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def stats(self):
        with self.lock:
            proc, port = self.process, self.port
        if proc is None:
            return None
        data = self._call("GET", "/stats", port=port)
        if data is None and proc.poll() is not None:
            with self.lock:
                if self.process is proc:
                    self.process = None
        return data

    def select(self, index):
        return self._call("POST", f"/select?i={int(index)}")

    def set_analysis_fps(self, fps):
        return self._call("POST", f"/analysis-fps?fps={float(fps):g}")

    def _stop(self):
        proc, port = self.process, self.port
        self.process, self.port = None, None
        if proc is not None:
            self._call("POST", "/stop", port=port)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdin.close()

    def stop(self):
        with self.lock:
            self._stop()

    def close(self):
        self.stop()
        shutil.rmtree(self.work, ignore_errors=True)


def make_app(video: Video) -> Flask:
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/api/video/info")
    def video_info():
        models = [{"name": name, "precisions": m["precisions"], "default": m["default"]}
                  for name, m in video.models.items()]
        session = video.stats()
        return jsonify(
            available=video.reason is None,
            reason=video.reason,
            samples=video.samples(),
            models=models,
            default={"model": video.default[0], "precision": video.default[1]},
            max_streams=MAX_STREAMS,
            rtsp_port=video.rtsp_port,
            running=session is not None,
            session=session,
        )

    @app.post("/api/video/upload")
    def video_upload():
        if video.reason is not None:
            return jsonify(error=video.reason), 503
        file = request.files.get("video")
        if file is None or not file.filename:
            return jsonify(error="Choose an H.264 mp4 file"), 400
        try:
            key, entry = video.upload(file)
            return jsonify(id=key, name=entry["name"], width=entry["width"], height=entry["height"],
                           framerate=entry["framerate"], seconds=entry["seconds"])
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.post("/api/video/start")
    def video_start():
        if video.reason is not None:
            return jsonify(error=video.reason), 503
        data = request.get_json(force=True, silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Expected a JSON object"), 400
        try:
            video.start(data)
            return jsonify(ok=True)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except (OSError, RuntimeError) as exc:
            app.logger.exception("Starting the video pipeline failed")
            return jsonify(error=str(exc)), 503

    @app.post("/api/video/stop")
    def video_stop():
        video.stop()
        return jsonify(ok=True)

    @app.post("/api/video/select")
    def video_select():
        data = request.get_json(force=True, silent=True) or {}
        result = video.select(data.get("index", 0))
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.post("/api/video/analysis-fps")
    def video_analysis_fps():
        data = request.get_json(force=True, silent=True) or {}
        try:
            fps = float(data.get("analysis_fps"))
        except (TypeError, ValueError):
            return jsonify(error="Analysis FPS must be a number"), 400
        if not 0.1 <= fps <= 120.0:
            return jsonify(error="Analysis FPS must be in [0.1, 120]"), 400
        result = video.set_analysis_fps(fps)
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.get("/api/video/stats")
    def video_stats():
        data = video.stats()
        return jsonify(data) if data is not None else (jsonify(state="idle"), 200)

    return app


def main():
    parser = argparse.ArgumentParser(description="RTMO Multi-Stream GStreamer Web Demo")
    parser.add_argument("--models", type=Path, default=Path("models"),
                        help="folder with the RTMO model folders")
    parser.add_argument("--model", help="default pose model for streams (default: rtmo_s)")
    parser.add_argument("--precision", choices=PRECISIONS,
                        help="default precision for streams (default: w8a16)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=51121)
    parser.add_argument("--system-python", default="/usr/bin/python3",
                        help="Python with the GStreamer bindings (python3-gi)")
    parser.add_argument("--rtsp-port", type=int, default=8554, help="RTSP port of the output streams")
    args = parser.parse_args()

    models = discover_models(args.models)
    if not models:
        parser.error(f"no RTMO model for this device in {args.models}; download one first")

    name = args.model or ("rtmo_s" if "rtmo_s" in models else next(iter(models)))
    if name not in models:
        parser.error(f"{name} is not installed; installed models: {', '.join(models)}")
    precision = args.precision or models[name]["default"]
    if precision not in models[name]["precisions"]:
        parser.error(f"{name} has no {precision} files here; available: {', '.join(models[name]['precisions'])}")

    vid_model = (
        ("rtmo_s", "w8a16")
        if not args.model and not args.precision and "w8a16" in models.get("rtmo_s", {}).get("precisions", ())
        else (name, precision)
    )
    video = Video(models, vid_model, args.system_python, args.rtsp_port)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        make_app(video).run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        video.close()


if __name__ == "__main__":
    main()
