const $ = (id) => document.getElementById(id);
let info = null;
let lastResult = null;
let lastImg = null;
let activeObjectUrl = null;

function revokeActiveObjectUrl() {
  if (activeObjectUrl) {
    URL.revokeObjectURL(activeObjectUrl);
    activeObjectUrl = null;
  }
}

async function init() {
  try {
    const res = await fetch("/api/info");
    info = await res.json();
  } catch (err) {
    $("stats").textContent = `Error: ${err.message || err}`;
    return;
  }
  const mSel = $("model");
  for (const m of info.models) {
    const opt = document.createElement("option");
    opt.value = m.name;
    opt.textContent = `${m.name} (${m.input[0]}x${m.input[1]})`;
    if (m.name === info.default_model) opt.selected = true;
    mSel.appendChild(opt);
  }
  const sSel = $("sample");
  for (const s of info.samples) {
    const opt = document.createElement("option");
    opt.value = s;
    opt.textContent = s;
    sSel.appendChild(opt);
  }
  syncPrecisions(info.default_precision);
  mSel.onchange = () => syncPrecisions();
  $("score").oninput = () => ($("scoreVal").textContent = Number($("score").value).toFixed(2));
  $("kpt").oninput = () => {
    $("kptVal").textContent = Number($("kpt").value).toFixed(2);
    if (lastImg && lastResult) render(lastImg, lastResult);
  };
  $("runBtn").onclick = run;
  $("sample").onchange = () => {
    $("upload").value = "";
    revokeActiveObjectUrl();
    run();
  };
  $("upload").onchange = run;
  if (info.samples.length) run();
}

function syncPrecisions(preferred = "") {
  const pSel = $("precision");
  pSel.innerHTML = "";
  const m = info.models.find((x) => x.name === $("model").value);
  for (const p of (m ? m.precisions : ["w8a16"])) {
    const opt = document.createElement("option");
    opt.value = p;
    opt.textContent = p;
    if (preferred && p === preferred) opt.selected = true;
    pSel.appendChild(opt);
  }
}

function render(img, data) {
  const canvas = $("canvas");
  canvas.width = img.naturalWidth;
  canvas.height = img.naturalHeight;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, 0, 0);
  const kptThr = Number($("kpt").value);
  const lw = Math.max(2, Math.round(Math.min(canvas.width, canvas.height) / 280));
  const r = Math.max(3, Math.round(Math.min(canvas.width, canvas.height) / 220));
  for (const pose of data.poses) {
    const [x1, y1, x2, y2] = pose.bbox;
    ctx.strokeStyle = "#00E676";
    ctx.lineWidth = lw;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
    ctx.strokeStyle = "#2EE59D";
    for (const [a, b] of data.skeleton) {
      if (pose.scores[a] >= kptThr && pose.scores[b] >= kptThr) {
        ctx.beginPath();
        ctx.moveTo(pose.keypoints[a][0], pose.keypoints[a][1]);
        ctx.lineTo(pose.keypoints[b][0], pose.keypoints[b][1]);
        ctx.stroke();
      }
    }
    for (let i = 0; i < pose.scores.length; i++) {
      if (pose.scores[i] >= kptThr) {
        ctx.beginPath();
        ctx.arc(pose.keypoints[i][0], pose.keypoints[i][1], r, 0, Math.PI * 2);
        ctx.fillStyle = "#2EE59D";
        ctx.fill();
      }
    }
  }
}

async function run() {
  const fd = new FormData();
  fd.append("model", $("model").value);
  fd.append("precision", $("precision").value);
  fd.append("score_threshold", $("score").value);
  const file = $("upload").files[0];
  let imgUrl = "";
  let isObjectUrl = false;
  revokeActiveObjectUrl();
  if (file) {
    fd.append("image", file);
    imgUrl = URL.createObjectURL(file);
    activeObjectUrl = imgUrl;
    isObjectUrl = true;
  } else {
    fd.append("sample", $("sample").value);
    imgUrl = `/api/samples/${encodeURIComponent($("sample").value)}`;
  }
  $("stats").textContent = "Running on Qualcomm NPU...";
  let res;
  let data;
  try {
    res = await fetch("/api/estimate", { method: "POST", body: fd });
    const text = await res.text();
    try {
      data = JSON.parse(text);
    } catch {
      data = { error: text || res.statusText };
    }
  } catch (err) {
    if (isObjectUrl) revokeActiveObjectUrl();
    $("stats").textContent = `Error: ${err.message || err}`;
    return;
  }
  if (!res.ok) {
    if (isObjectUrl) revokeActiveObjectUrl();
    $("stats").textContent = `Error: ${data.error || res.statusText}`;
    return;
  }
  const img = new Image();
  img.onload = () => {
    lastImg = img;
    lastResult = data;
    render(img, data);
    if (isObjectUrl && activeObjectUrl === imgUrl) {
      revokeActiveObjectUrl();
    }
  };
  img.onerror = () => {
    if (isObjectUrl && activeObjectUrl === imgUrl) {
      revokeActiveObjectUrl();
    }
  };
  img.src = imgUrl;
  $("stats").textContent =
    `Model: ${data.model} (${data.precision}, ${data.target})
` +
    `Persons: ${data.count}
NPU: ${data.inference_ms} ms | E2E: ${data.e2e_ms} ms`;
}

init();
