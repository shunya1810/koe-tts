"use strict";
const $ = (id) => document.getElementById(id);
const icons = {
  play: '<path fill="currentColor" stroke="none" d="M6 4.8Q6 3 8 4l13 7q1.6 1 0 2L8 20q-2 1-2-.8Z"/>',
  stop: '<rect fill="currentColor" x="5" y="5" width="14" height="14" rx="3"/>',
  pause:
    '<rect fill="currentColor" x="5" y="4" width="5" height="16" rx="1.5"/><rect fill="currentColor" x="14" y="4" width="5" height="16" rx="1.5"/>',
  wave: '<path d="M2 10v4m4-8v12m4-15v18m4-13v8m4-11v14m4-9v4" stroke-width="2.3"/>',
  speed:
    '<path d="M3 18a10 10 0 1 1 18 0ZM12 14l5-6M5 13h1m2-5 1 1m3-3v1m6 6h1"/><circle cx="12" cy="14" r="1"/>',
  speaker:
    '<path d="M3 9h4l5-5v16l-5-5H3zM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14"/>',
  history: '<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2"/>',
  gear: '<circle cx="12" cy="12" r="3.2"/><path d="m10 2-.6 2.6-2.1.9L5 4.2 2.4 8.7 4.5 10v4l-2.1 1.4L5 20l2.3-1.4 2.1.9L10 22h4l.6-2.5 2.1-.9L19 20l2.6-4.6-2.1-1.4v-4l2.1-1.3L19 4.2l-2.3 1.3-2.1-.9L14 2Z"/>',
  file: '<path d="M14 2H5a1 1 0 0 0-1 1v18a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V8ZM14 2v6h6M8 12h8m-8 4h6"/>',
  edit: '<path d="m15 5 4 4M4 16 17 3a2 2 0 0 1 3 0l1 1a2 2 0 0 1 0 3L8 20l-5 1z"/>',
  trash: '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15m-9 5v6m4-6v6"/>',
  chip: '<rect x="5" y="5" width="14" height="14" rx="3"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8zm-10 9 10 5 10-5M2 16l10 5 10-5"/>',
  shield: '<path d="m12 2 8 3v6q0 7-8 11-8-4-8-11V5zM8 12l3 3 5-6"/>',
  down: '<path d="m5 9 7 7 7-7"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
  upload: '<path d="M12 17V3m-6 6 6-6 6 6M4 15v6h16v-6"/>',
  folder: '<path d="M3 19V5h7l3 3h8v3M3 19h17l2-8H6Z"/>',
};
const svg = (key) =>
  '<svg viewBox="0 0 24 24" aria-hidden="true">' + icons[key] + "</svg>";
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => (el.innerHTML = svg(el.dataset.icon)));
let bookFormat = "MP3";
const allowed = document
  .querySelector("meta[name=precisions]")
  .content.split(",");
const token = document.querySelector("meta[name=local-form]").content;
const samples = [
  "おはようございます。今日は、どんな一日になるでしょう。\n朝の光を浴びながら、ゆっくりと深呼吸してみましょう。",
  "本日はご来場いただき、ありがとうございます。まもなく、午後の部の公演が始まります。お席にお戻りください。",
  "雨が上がったばかりの森に、ひとすじの光が差し込みました。\n小さなきつねは耳をすませ、遠くから聞こえる鈴の音をたどって歩き始めました。",
];
const text = $("text"),
  play = $("play"),
  seek = $("seek"),
  go = $("generate");
const rate = 24000;
const bufferLimit = 2048 * 1920;
let running = null,
  selected = null,
  records = [],
  audio = null,
  context = null,
  nodes = [];
let position = 0,
  playing = false,
  pace = 1,
  next = 0,
  liveStart = 0,
  frame = 0,
  peakBins = [];
const stamp = (s) =>
  Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");
const hideError = () => {
  $("notice").hidden = true;
};
function warn(message) {
  $("notice").textContent = message;
  $("notice").hidden = false;
}
function refresh() {
  let n = Array.from(text.value).length;
  $("count").textContent = n.toLocaleString("ja-JP") + " / 500,000";
  $("count").classList.toggle("excess", n > 500000);
  $("clear").disabled = !n;
  if (n <= 500000) hideError();
  else warn("50万文字以内にしてください。");
  $("longHint").hidden = n <= 150;
  if (!running)
    go.innerHTML = svg("wave") + (n > 150 ? bookFormat + "を作成" : "読み上げる");
  $("autoplay").disabled = !!running || n > 150;
}
function insert(value) {
  editMode(true);
  text.value = value;
  refresh();
  text.focus();
  text.setSelectionRange(value.length, value.length);
}
function editMode(on) {
  $("typing").hidden = !on;
  $("drop").hidden = on;
  for (const el of [$("write"), $("fileBtn")]) {
    const active = (el.id === "write") === on;
    el.classList.toggle("active", active);
    el.setAttribute("aria-pressed", String(active));
  }
  if (on) text.focus();
}
$("write").onclick = () => editMode(true);
$("fileBtn").onclick = () => editMode(false);
$("clear").onclick = () => insert("");
$("choose").onclick = () => $("file").click();
async function importFile(file) {
  if (!file) return;
  if (!/\.txt$/i.test(file.name) || file.size > 4194304)
    return warn("4 MB以内のTXTファイルを選択してください。");
  try {
    let value = new TextDecoder("utf-8", { fatal: true })
      .decode(await file.arrayBuffer())
      .replace(/\r\n?/g, "\n");
    if (!value.trim() || value.includes("\0"))
      return warn("ファイルから文章を読み取れませんでした。");
    insert(value);
  } catch {
    warn("UTF-8形式のテキストファイルを選択してください。");
  }
}
$("file").onchange = (e) => {
  importFile(e.target.files[0]);
  e.target.value = "";
};
$("drop").ondragover = (e) => {
  e.preventDefault();
  $("drop").classList.add("over");
};
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => {
  e.preventDefault();
  $("drop").classList.remove("over");
  importFile(e.dataTransfer.files[0]);
};
text.oninput = refresh;
for (let button of document.querySelectorAll("[data-example]")) {
  button.onclick = () => insert(samples[Number(button.dataset.example)]);
}
for (const entry of $("preset").options)
  entry.disabled = !allowed.includes(entry.value);
$("preset").value = allowed.find(Boolean) || "";
function wav(samples) {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(bytes);
  const put = (pos, s) =>
    Array.from(s).forEach((v, i) => view.setUint8(pos + i, v.charCodeAt(0)));
  put(0, "RIFF");
  put(8, "WAVEfmt ");
  put(36, "data");
  for (const [i, v] of [
    [4, bytes.byteLength - 8],
    [16, 16],
    [24, rate],
    [28, rate * 2],
    [40, samples.length * 2],
  ])
    view.setUint32(i, v, true);
  for (const [i, v] of [
    [20, 1],
    [22, 1],
    [32, 2],
    [34, 16],
  ])
    view.setUint16(i, v, true);
  const pcm = new Int16Array(bytes, 44);
  for (let i = 0; i < pcm.length; i++)
    pcm[i] = Math.max(-32768, Math.min(32767, Math.round(samples[i] * 32768)));
  return new Blob([bytes], { type: "audio/wav" });
}
function status(s) {
  $("detail").textContent = s;
}
function renderTrack() {
  const canvas = $("wave");
  const w = canvas.clientWidth,
    h = canvas.clientHeight,
    scale = devicePixelRatio || 1;
  if (!w || !h) return;
  if (
    canvas.width !== Math.round(w * scale) ||
    canvas.height !== Math.round(h * scale)
  ) {
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const n = Math.floor(w / 5),
    duration = audio ? audio.duration : 0;
  const pct = duration ? position / duration : 0;
  const colors = getComputedStyle(document.documentElement);
  for (let i = 0; i < n; i++) {
    const x = (i + 0.5) / n;
    const envelope = Math.pow(Math.sin(x * Math.PI), 0.55);
    const fallback =
      0.08 +
      envelope *
        (0.15 +
          0.29 * (0.5 + 0.5 * Math.sin(43 * x)) +
          0.19 * Math.abs(Math.cos(i * 2.23)) +
          0.14 * Math.sin(97 * x));
    const a = peakBins.length
      ? peakBins[Math.floor(x * peakBins.length)]
      : fallback;
    const height = Math.min(h - 1, Math.max(4, a * h));
    ctx.fillStyle = colors.getPropertyValue(audio && x < pct ? "--ink" : running ? "--muted" : "--bars");
    ctx.beginPath();
    ctx.roundRect(x * w - 1.45, (h - height) / 2, 2.9, height, 1.45);
    ctx.fill();
  }
  if (audio && pct > 0 && pct < 1) {
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--ink");
    ctx.fillRect(w * pct, 0, 1.5, h);
  }
  $("time").innerHTML = stamp(position) + " <em>/</em> " + stamp(duration);
  seek.max = duration || 1;
  seek.value = position;
  seek.setAttribute(
    "aria-valuetext",
    stamp(position) + " / " + stamp(duration),
  );
}
function hidePlayer() {
  play.disabled = true;
  seek.disabled = true;
  position = 0;
  peakBins = [];
  audio = null;
  const a = $("save");
  a.classList.add("disabled");
  a.removeAttribute("href");
  a.setAttribute("aria-disabled", "true");
  $("caption").hidden = true;
  renderTrack();
}
function makePeaks(samples) {
  const peaks = [];
  const step = Math.ceil(samples.length / 600);
  for (let i = 0; i < samples.length; i += step) {
    let m = 0;
    for (let k = i; k < Math.min(i + step, samples.length); k++)
      m = Math.max(m, Math.abs(samples[k]));
    peaks.push(Math.sqrt(m));
  }
  return peaks;
}
function showItem(row) {
  selected = row;
  audio = row.buffer;
  peakBins = row.peaks;
  play.disabled = false;
  seek.disabled = false;
  status(
    row.preset + " ・ 24 kHz ・ " + row.buffer.duration.toFixed(2) + " 秒",
  );
  $("save").href = row.url;
  $("save").download = row.filename;
  $("save").classList.remove("disabled");
  $("save").removeAttribute("aria-disabled");
  $("caption").textContent = row.text;
  $("caption").hidden = false;
  renderTrack();
}
function playerIcon() {
  play.innerHTML = svg(playing ? "pause" : "play");
  play.setAttribute("aria-label", playing ? "一時停止" : "再生");
}
function cancelNodes() {
  cancelAnimationFrame(frame);
  for (let node of nodes) {
    node.onended = null;
    node.stop();
    node.disconnect();
  }
  nodes = [];
  playing = false;
  next = 0;
  playerIcon();
}
function stop() {
  cancelNodes();
  position = 0;
  renderTrack();
}
function animate() {
  if (!playing) return;
  position = Math.max(0, (context.currentTime - liveStart) * pace);
  if (audio) position = Math.min(position, audio.duration);
  renderTrack();
  frame = requestAnimationFrame(animate);
}
function schedule(buffer, offset = 0, overlap = 0) {
  const src = context.createBufferSource();
  src.buffer = buffer;
  src.playbackRate.value = pace;
  src.connect(context.destination);
  const target = next > 0 ? next - overlap : 0;
  const at = Math.max(context.currentTime + 0.01, target);
  if (!playing) {
    liveStart = at - offset / pace;
    playing = true;
    playerIcon();
    frame = requestAnimationFrame(animate);
  }
  next = at + (buffer.duration - offset) / pace;
  src.onended = () => {
    nodes = nodes.filter((x) => x !== src);
    src.disconnect();
    if (!nodes.length && !running) {
      cancelNodes();
      position = audio ? audio.duration : 0;
      renderTrack();
    }
  };
  src.start(at, offset);
  nodes.push(src);
}
function wake() {
  const AC = window.AudioContext || window.webkitAudioContext;
  context ??= new AC();
  if (context.state !== "running") context.resume().catch(() => {});
}
function toBuffer(samples) {
  let buf = context.createBuffer(1, samples.length, rate);
  buf.copyToChannel(samples, 0);
  return buf;
}
play.onclick = () => {
  if (!audio || running) return;
  if (playing) {
    cancelNodes();
    return;
  }
  if (position >= audio.duration) position = 0;
  wake();
  schedule(audio, position);
};
seek.oninput = () => {
  const was = playing;
  cancelNodes();
  position = Number(seek.value);
  if (was && position < audio.duration) schedule(audio, position);
  renderTrack();
};
$("speed").onchange = () => {
  const was = playing;
  cancelNodes();
  pace = Number($("speed").value);
  if (was && audio && position < audio.duration) schedule(audio, position);
};
function controls(busy) {
  for (const k of ["preset", "speed", "autoplay", "historyBtn", "settingsBtn"])
    $(k).disabled = busy;
  go.classList.toggle("cancel", busy);
  if (!busy) return refresh();
  go.innerHTML = svg("stop") + "生成を中止";
}
function discard(item) {
  if (item) URL.revokeObjectURL(item.url);
}
function resetHistory() {
  stop();
  for (const item of records) discard(item);
  if (selected && !records.includes(selected)) discard(selected);
  records = [];
  selected = null;
  hidePlayer();
  status("24 kHz ・ モノラル");
}
function showHistory() {
  const list = $("entries");
  list.replaceChildren();
  if (!records.length) {
    const msg = document.createElement("p");
    msg.textContent = "生成履歴はまだありません。";
    list.append(msg);
  }
  $("erase").hidden = !records.length;
  for (const row of records) {
    const el = document.createElement("div");
    el.className = "historyRow";
    const choice = document.createElement("button"),
      remove = document.createElement("button");
    const title = document.createElement("strong"),
      details = document.createElement("small");
    title.textContent = row.text;
    details.textContent =
      row.clock +
      " ・ " +
      row.preset +
      " ・ " +
      row.buffer.duration.toFixed(2) +
      " 秒";
    choice.append(title, details);
    choice.onclick = () => {
      stop();
      showItem(row);
      insert(row.text);
      $("preset").value = row.preset;
      $("history").close();
    };
    remove.innerHTML = svg("trash");
    remove.className = "icon";
    remove.setAttribute("aria-label", "履歴から削除");
    remove.onclick = () => {
      records = records.filter((r) => r !== row);
      if (selected === row) {
        stop();
        selected = null;
        hidePlayer();
        status("24 kHz ・ モノラル");
      }
      discard(row);
      showHistory();
    };
    el.append(choice, remove);
    list.append(el);
  }
}
$("erase").onclick = () => {
  resetHistory();
  showHistory();
};
$("historyBtn").onclick = () => {
  showHistory();
  $("history").showModal();
};
$("settingsBtn").onclick = () => $("prefs").showModal();
for (let btn of document.querySelectorAll(".close"))
  btn.onclick = () => btn.closest("dialog").close();
$("remember").onchange = () => {
  if (!$("remember").checked) {
    for (let row of records) if (row !== selected) discard(row);
    records = [];
  }
};
const errors = {
  400: "入力内容を確認してください。",
  403: "画面を再読み込みしてから生成してください。",
  409: "別の合成を処理中です。少し待ってからお試しください。",
  503: "合成を開始できませんでした。モデルの配置、空き容量、メモリを確認してください。",
};
async function generate() {
  if (running) {
    running.abort();
    return;
  }
  if (bookActive) return;
  const value = text.value,
    preset = $("preset").value;
  if (!value.trim()) {
    text.focus();
    warn("読み上げたい文章を入力してください。");
    return;
  }
  const length = Array.from(value).length;
  if (length > 500000) {
    warn("読み上げる文章を50万文字以内にしてください。");
    return;
  }
  hideError();
  stop();
  if (length > 150) {
    go.disabled = true;
    $("pauseBook").textContent = "一時停止";
    try {
      showBook(await bookRequest("/book", { text: value, preset }));
    } catch (e) {
      warn(e.message);
    } finally {
      go.disabled = bookActive;
    }
    return;
  }
  hidePlayer();
  controls(true);
  const controller = (running = new AbortController());
  const auto = $("autoplay").checked,
    stream = $("delivery").value === "stream";
  const start = performance.now();
  let timer = setInterval(
    () =>
      status(
        "音声を生成中 ・ " +
          ((performance.now() - start) / 1000).toFixed(1) +
          " 秒",
      ),
    250,
  );
  status("モデルを読み込み中…");
  try {
    wake();
    const response = await fetch("/speak", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Local-Form": document.querySelector("meta[name=local-form]").content,
      },
      signal: controller.signal,
      body: JSON.stringify({ text: value, preset }),
    });
    if (!response.ok)
      throw new Error(errors[response.status] || "合成処理が中断されました。");
    const reader = response.body.getReader(),
      initialSize = bufferLimit * 4;
    const canStream =
      stream &&
      auto &&
      !(preset === "BF16" && pace > 1.25) &&
      !(preset === "Q8" && pace > 1.75);
    const prebuffer = preset === "BF16" ? 19200 : 9600;
    const stepSamples = 7680;
    const xfade = 48;
    let raw = new Uint8Array(initialSize);
    let n = 0,
      queued = 0;
    while (true) {
      const packet = await reader.read();
      if (packet.done) break;
      if (n + packet.value.length > raw.length) {
        if (raw.length >= initialSize * 4)
          throw new Error("音声が長すぎます。文章を分けてください。");
        const expanded = new Uint8Array(raw.length * 2);
        expanded.set(raw);
        raw = expanded;
      }
      raw.set(packet.value, n);
      n += packet.value.length;
      const count = Math.floor(n / 4);
      if (
        canStream &&
        context.state === "running" &&
        count - queued >= (queued ? stepSamples : prebuffer) + xfade
      ) {
        const len = count - queued;
        const seg = new Float32Array(len);
        seg.set(new Float32Array(raw.buffer, queued * 4, len));
        for (let i = 0; i < xfade; i++) {
          seg[i] *= i / xfade;
          seg[len - xfade + i] *= (xfade - i) / xfade;
        }
        schedule(toBuffer(seg), 0, queued > 0 ? xfade / rate / pace : 0);
        queued = count - xfade;
      }
      if (n > 0) {
        const a = new Float32Array(raw.buffer, 0, count);
        peakBins = makePeaks(a);
        renderTrack();
      }
    }
    if (!n || n % (1920 * 4))
      throw new Error("音声を最後まで受信できませんでした。");
    const pcm = new Float32Array(raw.buffer, 0, n / 4);
    if (!pcm.every(Number.isFinite))
      throw new Error("出力音声に異常があります。");
    if (pcm.length === bufferLimit)
      warn(
        "生成上限に達しました。末尾を確認し、必要に応じて文章を分けてください。",
      );
    const buf = toBuffer(pcm);
    if (selected && !records.includes(selected)) discard(selected);
    const stamp = new Date();
    const row = {
      buffer: buf,
      peaks: makePeaks(pcm),
      text: value,
      preset,
      url: URL.createObjectURL(wav(pcm)),
      clock: stamp.toLocaleTimeString("ja-JP"),
      filename: "koe-tts-" + preset + "-" + stamp.getTime() + ".wav",
    };
    if ($("remember").checked) {
      records.unshift(row);
      if (records.length > 10) discard(records.pop());
    }
    showItem(row);
    if (auto && context.state === "running" && queued < pcm.length) {
      if (queued === 0) {
        schedule(buf, 0);
      } else {
        const tail = new Float32Array(pcm.length - queued);
        tail.set(pcm.subarray(queued));
        const ramp = Math.min(xfade, tail.length);
        for (let i = 0; i < ramp; i++) tail[i] *= i / ramp;
        schedule(toBuffer(tail), 0, xfade / rate / pace);
      }
    }
    if (!nodes.length && playing) {
      cancelNodes();
      position = buf.duration;
      renderTrack();
    }
  } catch (err) {
    stop();
    if (!controller.signal.aborted)
      warn(
        err instanceof TypeError
          ? "音声を受信できませんでした。起動状態を確認してください。"
          : err.message,
      );
    if (selected) showItem(selected);
    else {
      hidePlayer();
      status(
        controller.signal.aborted ? "生成を中止しました" : "24 kHz ・ モノラル",
      );
    }
  } finally {
    clearInterval(timer);
    running = null;
    controls(false);
    refresh();
  }
}
let bookActive = false;
let pollTimer;
async function bookRequest(path, data = {}) {
  const res = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Local-Form": document.querySelector("meta[name=local-form]").content,
    },
    body: JSON.stringify(data),
  });
  if (!res.ok)
    throw Error(
      res.status === 409
        ? "別の音声を生成中です。"
        : res.status === 400
          ? "本文に使用できない文字が含まれています。"
          : "長文処理に失敗しました。ページを再読み込みして、モデルと空き容量を確認してください。",
    );
  return res.json();
}
function showBook(job) {
  if (job.phase === "idle") return;
  bookActive = job.phase === "running";
  go.disabled = bookActive;
  $("book").hidden = false;
  $("pauseBook").hidden = !bookActive;
  $("meter").max = job.total;
  $("meter").value = job.done;
  const label = {
    running: "生成中",
    done: "完了",
    paused: "一時停止中",
    error: "処理停止 ・ 空き容量とモデルを確認してください",
  }[job.phase];
  $("report").textContent = [
    job.preset,
    label,
    job.done.toLocaleString() + " / " + job.total.toLocaleString() + " 区間",
    ((100 * job.done) / job.total).toFixed(2) + "%",
    (job.size / 1e6).toFixed(1) + " MB",
  ].join(" ・ ");
  if (bookActive && job.seconds) {
    $("report").textContent +=
      " ・ 残り約" +
      (job.seconds >= 3600
        ? (job.seconds / 3600).toFixed(1) + "時間"
        : Math.ceil(job.seconds / 60) + "分");
  }
  if (job.low_space && job.done < job.total)
    $("report").textContent +=
      " ・ 空き容量が不足する見込みです。";
  $("output").textContent = job.file;
  clearTimeout(pollTimer);
  if (bookActive) pollTimer = setTimeout(pollBook, 1500);
}
async function pollBook() {
  try {
    showBook(await bookRequest("/progress"));
  } catch (e) {
    warn("接続を確認してページを再読み込みしてください。");
  }
}
$("pauseBook").onclick = async () => {
  try {
    await bookRequest("/pause");
    $("pauseBook").textContent = "区間の終了後に停止";
  } catch (e) {
    warn(e.message);
  }
};
$("folder").onclick = () =>
  bookRequest("/folder").catch((e) => warn(e.message));
pollBook();
go.onclick = generate;
document.addEventListener("keydown", (e) => {
  if (
    e.key === "Enter" &&
    (e.ctrlKey || e.metaKey) &&
    !e.isComposing &&
    !document.querySelector("dialog[open]")
  ) {
    e.preventDefault();
    generate();
  }
});
window.addEventListener("pagehide", () => {
  if (running) running.abort();
  stop();
});
new ResizeObserver(renderTrack).observe($("wave"));
if (!allowed.some(Boolean)) warn("ローカルモデルが見つかりません。");
$("theme").value = localStorage.getItem("theme") || "system";
function setTheme() {
  document.documentElement.dataset.theme = $("theme").value;
  localStorage.setItem("theme", $("theme").value);
  renderTrack();
}
$("theme").onchange = setTheme;
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", renderTrack);
setTheme();
fetch("/health").then(r => r.json()).then(({hardware}) => {
  bookFormat = hardware.lame ? "MP3" : "M4A";
  refresh();
  if (!allowed.some(Boolean)) warn("モデルが見つかりません。ターミナルで ./scripts/setup.sh --download-models を実行してください。");
}).catch(() => warn("接続を確認してください。"));
refresh();
renderTrack();
