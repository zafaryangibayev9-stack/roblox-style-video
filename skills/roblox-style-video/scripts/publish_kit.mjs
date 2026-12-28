#!/usr/bin/env node
/**
 * publish_kit.mjs
 * The last step before a video is posted (Node standard library + ffmpeg / ffprobe).
 *
 * - Cover: picks the frame a cover should be made from (a readable face in a strong moment, or
 *   publish.cover) and writes cover.jpg (the title set inside the centre 3:4 area),
 *   cover_3x4.jpg (what profile grids crop to) and cover_clean.jpg (no text). The renderer
 *   supplies a full-size render of that frame; for clips made in other tools the frame is taken
 *   from the video.
 * - Delivery check: reads the finished MP4 the way a platform will. Container and stream format,
 *   BT.709 tags, fast start, loudness and true peak, silences, black / white / frozen frames the
 *   edit did not plan, how bright each shot is, whether a character reads big enough in the
 *   first second and a half, and captions that land on a face.
 * - Shareability: the Gate 12 checks of drift_check.mjs on the spec.
 * - Copy: title options, description, hashtags, a comment prompt and a posting checklist as
 *   publish.md, and everything as data in publish.json. The text comes from the spec's own
 *   fields (hookText, titles, publish.*): nothing is invented that the story does not say.
 * - Phone test: opening_strip.jpg (the first 1.5 seconds) and contact_sheet.jpg (one frame per
 *   shot at thumbnail size).
 *
 * Usage:
 *   node scripts/publish_kit.mjs --video <final.mp4> [--spec <episode.json>] [--out-dir <dir>]
 *                                [--platform <names>] [--lang zh|en] [--json]
 * render_preview.mjs and assemble_clips.mjs run it after the encode (--no-publish-kit skips it).
 *
 * spec.publish (all optional):
 *   platforms      ["douyin", "xiaohongshu", ...]  (also sets the caption-safe area)
 *   title / titles the title, or up to three options
 *   description    one or two sentences under the title
 *   hashtags       ["roblox", ...]  (your own tags come first)
 *   baseTags       false = use only your own hashtags. By default the kit adds Roblox and
 *                  tone tags after them; turn that off for videos that only borrow the look
 *   commentPrompt  the question viewers are asked to answer; pinnedComment for the first comment
 *   part           episode number of a series (drawn as a badge on the cover)
 *   cover          { shot: 12, at: 0.6, title: "Who *took* it?", sub: "", position: "top" | "bottom" }
 */

import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import {
  PLATFORMS,
  buildCoverAss,
  buildEditTimeline,
  captionLayout,
  collectDialogue,
  hasFfmpeg,
  normalizePlatforms,
  planShotDurations,
  stripEmphasis,
  wrapText
} from "./edit_pipeline.mjs";
import { inspectPublishReadiness } from "./drift_check.mjs";

const clamp = (x, a, b) => (x < a ? a : x > b ? b : x);
const CJK_RE = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]/;
const hasCjk = (s) => CJK_RE.test(String(s ?? ""));
const pick = (v, lang) => (typeof v === "string" ? v : v && typeof v === "object" ? (lang === "en" ? v.en || v.zh : v.zh || v.en) || "" : "");
const shotId = (shots, i) => (shots[i] && shots[i].id) || `shot_${String(i + 1).padStart(2, "0")}`;
const secs = (t) => `${Number(t).toFixed(1)}s`;

/** The language the kit is written in: --lang, publish.lang, then the language of the captions. */
export function resolveKitLang(spec = {}, override = null) {
  const o = String(override || (spec.publish && spec.publish.lang) || "").toLowerCase();
  if (o.startsWith("zh") || o === "cn") return "zh";
  if (o.startsWith("en")) return "en";
  if (String(spec.captions || "").toLowerCase() === "en") return "en";
  const hook = spec.hookText;
  const sample = [spec.titleZh, typeof hook === "string" ? hook : hook && hook.zh, ...(spec.shots || []).slice(0, 6).flatMap((s) => (Array.isArray(s.dialogue) ? s.dialogue.map((d) => (d && (d.zh || d.text)) || "") : []))];
  return hasCjk(sample.join("")) ? "zh" : "en";
}

// ---------------------------------------------------------------------------------------
// Cover
// ---------------------------------------------------------------------------------------

const COVER_SIZE_SCORE = { ecu: 1.6, cu: 3.0, mcu: 3.2, ms: 2.5, mws: 1.7, fs: 1.1, ws: 0.5, ews: 0.1, insert: -2 };
const CALM_FACES = new Set(["", "smile", "neutral", "deadpan", "idle", "blank", "calm", "thinking", "sleeping", "cute"]);
const DARK_GRADES = new Set(["night", "horror", "noir"]);
const MOVES_ENDING_CLOSE = new Set(["push_in", "crash_zoom", "zoom_punch", "crane_down", "whip_in", "dolly_zoom"]);
const MOVES_ENDING_WIDE = new Set(["pull_out", "zoom_out", "crane_up", "whip_out"]);

/**
 * The frame a cover is made from. publish.cover ({ shot, at } or a shot number / id) wins;
 * otherwise every shot is scored: a face at medium close-up or close-up, an expression that is
 * not the resting one, two characters in a relation, a beat that is a turn of the story, not a
 * dark grade, not the ending. Returns { shot (index), shotId, phase, tSec, explicit, reasonEn,
 * reasonZh } or null for a spec without shots.
 */
export function planCover(spec = {}, timeline = null, opts = {}) {
  const shots = Array.isArray(spec.shots) ? spec.shots : [];
  if (!shots.length) return null;
  const own = spec.publish && spec.publish.cover;
  const ownObj = own && typeof own === "object" ? own : {};
  const ownShot = typeof own === "number" || typeof own === "string" ? own : ownObj.shot;
  const camOf = (s) => (s.camera && typeof s.camera === "object" ? s.camera : {});
  const result = (i, phase, explicit, reasonEn, reasonZh) => {
    const e = timeline && timeline.shots ? timeline.shots[i] : null;
    return { shot: i, shotId: shotId(shots, i), phase, tSec: e ? Number((e.start + phase * e.dur).toFixed(3)) : null, explicit, reasonEn, reasonZh };
  };
  if (ownShot !== undefined && ownShot !== null && ownShot !== "") {
    const i = typeof ownShot === "string" && !/^\d+$/.test(ownShot.trim()) ? shots.findIndex((s) => s.id === ownShot) : Number(ownShot) - 1;
    if (i >= 0 && i < shots.length) return result(i, clamp(Number(ownObj.at ?? 0.55), 0, 1), true, "set in publish.cover", "由 publish.cover 指定");
  }
  const phaseOf = (cam) => {
    const move = String(cam.move || "");
    return MOVES_ENDING_CLOSE.has(move) ? 0.8 : MOVES_ENDING_WIDE.has(move) ? 0.25 : 0.55;
  };
  let best = -1;
  let bestScore = -Infinity;
  let bestWhy = [];
  shots.forEach((s, i) => {
    const cam = camOf(s);
    const why = [];
    let score = COVER_SIZE_SCORE[cam.size] ?? 1.5;
    if (["mcu", "cu"].includes(cam.size)) why.push(["a readable face", "脸部清晰可读"]);
    const subjects = Array.isArray(cam.subject) ? cam.subject : cam.subject ? [cam.subject] : [];
    const actors = Array.isArray(s.actors) ? s.actors : [];
    const seen = subjects.length ? actors.filter((a) => subjects.some((id) => String(id).split(":")[0] === a.castId)) : actors;
    if ((seen.length ? seen : actors).some((a) => !CALM_FACES.has(String(a.expression || s.expressionPrimary || "").toLowerCase()))) {
      score += 0.8;
      why.push(["a strong expression", "表情有戏"]);
    }
    if (subjects.length >= 2) {
      score += 0.5;
      why.push(["two characters in one frame", "两个角色同框"]);
    }
    // An over-the-shoulder shot puts a soft back of a head in front of the face.
    if (cam.ots) score -= 0.9;
    const beat = `${s.beat || ""} ${s.role || ""}`.toLowerCase();
    if (/climax|twist|reveal|standoff|reaction|realize|shock|payoff|turn/.test(beat)) {
      score += 0.7;
      why.push(["a turn of the story", "故事的转折点"]);
    }
    if (/cta|establish|insert|title|outro|credits/.test(beat)) score -= 0.8;
    if (DARK_GRADES.has(String(s.grade || (spec.look && spec.look.grade) || ""))) score -= 0.6;
    if (i === shots.length - 1 && shots.length > 2) score -= 0.5;
    if ((Number(s.durationSec) || 1) < 0.8) score -= 0.3;
    // With the renderer's head data (opts.faceOn(shotIndex, phase) -> 1 facing the lens ... -1
    // facing away): a face turned away is not a cover, however strong the beat.
    if (typeof opts.faceOn === "function") {
      const f = opts.faceOn(i, phaseOf(cam));
      if (Number.isFinite(f)) {
        if (f < 0.6) score -= 1.2;
        else if (f >= 0.85) {
          score += 0.3;
          why.push(["the face turned to the lens", "脸正对镜头"]);
        }
      }
    }
    if (score > bestScore + 1e-9) {
      best = i;
      bestScore = score;
      bestWhy = why;
    }
  });
  const phase = phaseOf(camOf(shots[best]));
  return result(best, phase, false, bestWhy.map((w) => w[0]).join(", ") || "the clearest frame of the cut", bestWhy.map((w) => w[1]).join("、") || "全片最清楚的一帧");
}

/** Cover text from the spec: publish.cover.title, publish.coverTitle, the hook, then the title. */
export function coverText(spec = {}, lang = "zh") {
  const p = spec.publish || {};
  const c = p.cover && typeof p.cover === "object" ? p.cover : {};
  const title = pick(c.title, lang) || pick(p.coverTitle, lang) || pick(spec.hookText, lang) || (lang === "en" ? spec.titleEn || spec.titleZh : spec.titleZh || spec.titleEn) || "";
  const part = p.part ?? p.episode;
  const badge = pick(c.badge, lang) || (part !== undefined && part !== null && part !== "" ? (/^\d+$/.test(String(part)) ? (lang === "en" ? `Part ${part}` : `第 ${part} 集`) : String(part)) : "");
  return { title: String(title).trim(), sub: String(pick(c.sub, lang) || "").trim(), badge, position: String(c.position || "auto").toLowerCase() };
}

/**
 * For a cover pulled from the video: a moment of the planned shot with no caption, bubble,
 * sticker, title card, hook or transition on screen (they are burned into the frames). Falls
 * back to the planned moment when the whole shot is busy.
 */
export function quietCoverTime(spec = {}, timeline, plan) {
  const e = timeline && timeline.shots ? timeline.shots[plan.shot] : null;
  if (!e) return plan.tSec;
  const shot = (spec.shots || [])[plan.shot] || {};
  const busy = [];
  const captions = String(spec.captions || "zh").toLowerCase() !== "none";
  for (const d of collectDialogue(spec, timeline)) if (d.shot === plan.shot && (captions || d.bubble)) busy.push([d.start - 0.05, d.end + 0.12]);
  if (spec.hookText) busy.push([0, (typeof spec.hookText === "object" && Number(spec.hookText.sec)) || 2.6]);
  const tc = shot.titleCard;
  if (tc) busy.push([e.start, e.start + Math.min(e.dur, (typeof tc === "object" && Number(tc.sec)) || Math.min(2.2, e.dur)) + 0.25]);
  if (shot.chatEn) busy.push([e.start, e.end]);
  for (const st of Array.isArray(shot.stickers) ? shot.stickers : []) {
    const at = (st && Number(st.at)) || 0;
    busy.push([e.start + at - 0.05, e.start + at + ((st && Number(st.dur)) || 1.1) + 0.15]);
  }
  busy.push([e.start - 0.1, e.start + (e.hIn || 0) + 0.12], [e.end - (e.hOut || 0) - 0.12, e.end + 0.1]);
  for (const phase of [plan.phase, 0.4, 0.7, 0.25, 0.85, 0.12, 0.95]) {
    const t = e.start + phase * e.dur;
    if (!busy.some(([a, b]) => t >= a && t <= b)) return Number(t.toFixed(3));
  }
  return plan.tSec;
}

function runFfmpeg(args, cwd) {
  const r = spawnSync("ffmpeg", ["-y", "-v", "error", ...args], { cwd, encoding: "utf8", maxBuffer: 1 << 24 });
  if (r.status !== 0) throw new Error(`ffmpeg: ${String(r.stderr || r.error || "failed").trim().split(/\r?\n/).slice(-2).join(" | ")}`);
}

const JPEG_ARGS = ["-frames:v", "1", "-update", "1", "-q:v", "2"];
const CROP_3X4 = "crop=w='min(iw,ih*3/4)':h='min(ih,iw*4/3)'";
/**
 * RGB frames -> BT.709 YUV before any text is drawn: on RGB frames ffmpeg draws subtitle colours
 * range-compressed (white comes out light grey, black dark grey).
 */
const RGB_TO_709 = "scale=out_color_matrix=bt709:out_range=tv,format=yuv444p,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv";
/**
 * YUV frames -> a JPEG's own colour encoding (BT.601, full range). Left to the defaults, BT.709
 * video keeps its matrix and every saturated colour of the still shifts.
 */
function toJpeg(colorSpace = "bt709", colorRange = "tv", height = 1080) {
  const matrix = colorSpace === "bt709" ? "bt709" : ["smpte170m", "bt470bg", "bt601"].includes(colorSpace) ? "bt601" : height >= 720 ? "bt709" : "bt601";
  return `scale=in_color_matrix=${matrix}:in_range=${colorRange === "pc" ? "pc" : "tv"}:out_color_matrix=bt601:out_range=pc,format=yuvj444p`;
}

const overlapArea = (a, b) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));

/**
 * Write cover.jpg, cover_3x4.jpg and cover_clean.jpg.
 * source: { rgba, width, height } (a finished full-size render) or { video, at, width, height }.
 * The title goes to whichever of the top and the bottom of the centre 3:4 area covers less of the
 * faces (heads: boxes in source pixels), unless position says "top" or "bottom".
 */
export function writeCoverSet({ source, spec = {}, title = "", sub = "", badge = "", position = "auto", heads = [], outDir, workDir }) {
  const W = source.width;
  const H = source.height;
  fs.mkdirSync(outDir, { recursive: true });
  fs.mkdirSync(workDir, { recursive: true });
  let input;
  // head: filters that bring the source to YUV; tail: the conversion to a JPEG's colours.
  let head = [];
  let tail;
  if (source.rgba) {
    const rgb = Buffer.alloc(W * H * 3);
    for (let i = 0, j = 0; i < source.rgba.length; i += 4, j += 3) {
      rgb[j] = source.rgba[i];
      rgb[j + 1] = source.rgba[i + 1];
      rgb[j + 2] = source.rgba[i + 2];
    }
    fs.writeFileSync(path.join(workDir, "cover_src.rgb"), rgb);
    input = ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", `${W}x${H}`, "-i", "cover_src.rgb"];
    head = [RGB_TO_709];
    tail = toJpeg("bt709", "tv", H);
  } else {
    input = ["-ss", Math.max(0, Number(source.at) || 0).toFixed(3), "-i", path.resolve(source.video)];
    tail = toJpeg(source.colorSpace, source.colorRange, H);
  }
  const chain = (...mid) => ["-vf", [...head, ...mid, tail].join(",")];

  let art = null;
  if (title) {
    const make = (pos) => buildCoverAss(spec, { title, sub, badge, position: pos, outW: W, outH: H });
    const top = make("top");
    const bottom = make("bottom");
    const faces = heads.filter((h) => h && h.visible);
    const covered = (a) => (a ? faces.reduce((acc, h) => acc + overlapArea(a.box, h), 0) : Infinity);
    art = position === "top" ? top : position === "bottom" ? bottom : covered(top) <= covered(bottom) ? top : bottom;
    if (art) art.position = art === top ? "top" : "bottom";
  }
  const files = { cover: path.join(outDir, "cover.jpg"), cover3x4: path.join(outDir, "cover_3x4.jpg"), clean: path.join(outDir, "cover_clean.jpg") };
  runFfmpeg([...input, ...chain(), ...JPEG_ARGS, files.clean], workDir);
  if (art) {
    fs.writeFileSync(path.join(workDir, "cover_title.ass"), art.ass, "utf8");
    runFfmpeg([...input, ...chain("ass=cover_title.ass"), ...JPEG_ARGS, files.cover], workDir);
    runFfmpeg([...input, ...chain("ass=cover_title.ass", CROP_3X4), ...JPEG_ARGS, files.cover3x4], workDir);
  } else {
    fs.copyFileSync(files.clean, files.cover);
    runFfmpeg([...input, ...chain(CROP_3X4), ...JPEG_ARGS, files.cover3x4], workDir);
  }
  for (const f of ["cover_src.rgb", "cover_title.ass"]) fs.rmSync(path.join(workDir, f), { force: true });
  return { files, titlePosition: art ? art.position : null, width: W, height: H };
}

/** Tile frames of a video taken at `times` (seconds) into one JPEG. */
function writeFrameGrid(video, probe, times, cols, cellW, outFile, cwd) {
  const frames = [...new Set(times.map((t) => clamp(Math.round(t * probe.fps), 0, Math.max(0, probe.frames - 1))))].sort((a, b) => a - b);
  if (!frames.length) return null;
  const rows = Math.ceil(frames.length / cols);
  const select = frames.map((n) => `eq(n,${n})`).join("+");
  const vf = `select='${select}',scale=${cellW}:-2:flags=area,tile=${cols}x${rows}:padding=8:margin=8:color=white,${toJpeg(probe.colorSpace, probe.colorRange, probe.height)}`;
  runFfmpeg(["-i", path.resolve(video), "-an", "-vf", vf, "-frames:v", "1", "-update", "1", "-q:v", "3", outFile], cwd);
  return outFile;
}

// ---------------------------------------------------------------------------------------
// Delivery check
// ---------------------------------------------------------------------------------------

/** Stream facts of a video file through ffprobe, or null when it cannot be read. */
export function probeVideo(file) {
  const r = spawnSync("ffprobe", ["-v", "error", "-print_format", "json", "-show_format", "-show_streams", file], { encoding: "utf8", maxBuffer: 1 << 24 });
  if (r.status !== 0) return null;
  let j;
  try {
    j = JSON.parse(r.stdout);
  } catch {
    return null;
  }
  const v = (j.streams || []).find((s) => s.codec_type === "video");
  const a = (j.streams || []).find((s) => s.codec_type === "audio");
  if (!v) return null;
  const ratio = (s) => {
    const [n, d] = String(s || "0/1").split("/").map(Number);
    return d ? n / d : 0;
  };
  const durationSec = Number(v.duration) || Number(j.format && j.format.duration) || 0;
  const fps = ratio(v.avg_frame_rate) || ratio(v.r_frame_rate);
  return {
    width: v.width,
    height: v.height,
    fps: Number(fps.toFixed(3)),
    durationSec,
    frames: Number(v.nb_frames) || Math.round(durationSec * fps),
    vcodec: v.codec_name,
    profile: v.profile || "",
    pixFmt: v.pix_fmt,
    colorSpace: v.color_space || "",
    colorPrimaries: v.color_primaries || "",
    colorTransfer: v.color_transfer || "",
    colorRange: v.color_range || "",
    bitRate: Number(j.format && j.format.bit_rate) || 0,
    sizeBytes: Number(j.format && j.format.size) || 0,
    audio: a ? { codec: a.codec_name, channels: a.channels, sampleRate: Number(a.sample_rate) || 0, bitRate: Number(a.bit_rate) || 0 } : null
  };
}

/** True when the moov box comes before the media data (the file starts playing while it loads). */
export function hasFastStart(file) {
  let fd;
  try {
    fd = fs.openSync(file, "r");
    const size = fs.fstatSync(fd).size;
    const head = Buffer.alloc(16);
    let pos = 0;
    for (let guard = 0; guard < 64 && pos + 8 <= size; guard++) {
      fs.readSync(fd, head, 0, 16, pos);
      let len = head.readUInt32BE(0);
      const type = head.toString("latin1", 4, 8);
      if (type === "moov") return true;
      if (type === "mdat") return false;
      if (len === 1) len = Number(head.readBigUInt64BE(8));
      if (len < 8) break;
      pos += len;
    }
  } catch {
    /* unreadable: report as not fast-start */
  } finally {
    if (fd !== undefined) fs.closeSync(fd);
  }
  return false;
}

/** Integrated loudness, loudness range, true peak and silent spans of the first audio stream. */
export function measureAudio(file, durationSec = 0) {
  const r = spawnSync("ffmpeg", ["-hide_banner", "-nostats", "-i", file, "-map", "0:a:0", "-af", "silencedetect=noise=-50dB:d=0.8,ebur128=peak=true:framelog=verbose", "-f", "null", "-"], { encoding: "utf8", maxBuffer: 1 << 26 });
  if (r.status !== 0) return null;
  const err = String(r.stderr || "");
  const sum = err.slice(Math.max(0, err.lastIndexOf("Summary:")));
  const num = (re) => {
    const m = sum.match(re);
    return m ? Number(m[1]) : NaN;
  };
  const silences = [];
  const starts = [...err.matchAll(/silence_start:\s*(-?[\d.]+)/g)].map((m) => Math.max(0, Number(m[1])));
  const ends = [...err.matchAll(/silence_end:\s*([\d.]+)/g)].map((m) => Number(m[1]));
  starts.forEach((s, k) => silences.push({ from: s, to: ends[k] !== undefined ? ends[k] : durationSec || s }));
  return { i: num(/I:\s*(-?\d+(?:\.\d+)?)\s*LUFS/), lra: num(/LRA:\s*(-?\d+(?:\.\d+)?)\s*LU/), tp: num(/Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS/), silences };
}

/**
 * Decode the video at thumbnail size and measure every sample: mean brightness (0-1), mean
 * saturation (0-1) and how much the picture changed since the previous sample.
 */
export function scanFrames(file, probe) {
  const dur = probe.durationSec || 0;
  if (!(dur > 0) || !probe.width || !probe.height) return null;
  const rate = Math.min(12, probe.fps || 12, Math.max(1, 5000 / dur));
  const sw = 64;
  const sh = Math.max(2, 2 * Math.round((sw * probe.height) / probe.width / 2));
  const r = spawnSync("ffmpeg", ["-v", "error", "-i", file, "-an", "-vf", `fps=${rate.toFixed(4)},scale=${sw}:${sh}:flags=area,format=rgb24`, "-f", "rawvideo", "-"], { maxBuffer: 1 << 28 });
  if (r.status !== 0 || !r.stdout || !r.stdout.length) return null;
  const px = sw * sh;
  const n = Math.floor(r.stdout.length / (px * 3));
  const luma = new Float32Array(n);
  const sat = new Float32Array(n);
  const diff = new Float32Array(n);
  const prev = new Float32Array(px);
  for (let k = 0; k < n; k++) {
    const o = k * px * 3;
    let ySum = 0;
    let sSum = 0;
    let dSum = 0;
    for (let p = 0; p < px; p++) {
      const cr = r.stdout[o + p * 3];
      const cg = r.stdout[o + p * 3 + 1];
      const cb = r.stdout[o + p * 3 + 2];
      const y = 0.2126 * cr + 0.7152 * cg + 0.0722 * cb;
      const mx = Math.max(cr, cg, cb);
      if (mx > 24) sSum += (mx - Math.min(cr, cg, cb)) / mx;
      ySum += y;
      dSum += Math.abs(y - prev[p]);
      prev[p] = y;
    }
    luma[k] = ySum / (px * 255);
    sat[k] = sSum / px;
    diff[k] = k ? dSum / (px * 255) : 0;
  }
  return { rate, n, luma, sat, diff };
}

/** Runs of consecutive samples where test(k) holds, at least minLen long: [[from, to), ...]. */
function runsOf(n, test, minLen) {
  const out = [];
  let start = -1;
  for (let k = 0; k <= n; k++) {
    const on = k < n && test(k);
    if (on && start < 0) start = k;
    else if (!on && start >= 0) {
      if (k - start >= minLen) out.push([start, k]);
      start = -1;
    }
  }
  return out;
}

/** Windows where the edit itself goes to black or white (dips, flash cuts): [[t0, t1], ...]. */
function plannedFlashes(timeline) {
  const black = [];
  const white = [];
  for (const e of (timeline && timeline.shots) || []) {
    const t = e.transIn || {};
    const half = Math.max(0.12, (Number(t.sec) || 0) / 2) + 0.15;
    if (t.type === "dip_black") black.push([e.start - half, e.start + half]);
    if (t.type === "dip_white" || t.type === "zoom_through") white.push([e.start - half, e.start + half]);
    if (t.type === "smash_cut") white.push([e.start - 0.1, e.start + Math.max(0.08, Number(t.sec) || 0) + 0.2]);
  }
  return { black, white };
}

const inWindows = (t, windows) => windows.some(([a, b]) => t >= a && t <= b);
const shotAt = (timeline, t) => {
  const list = (timeline && timeline.shots) || [];
  return list.find((e) => t >= e.start && t < e.end) || list[list.length - 1] || null;
};

/** A picture that changes less than this between two samples (1/12 s apart) is standing still. */
const FREEZE_EPS = 0.0006;
/** Head height as a share of the frame height at which a face reads on a phone. */
const HEAD_READS = 0.09;
const HEAD_SMALL = 0.07;

/**
 * Check a finished video. Options (all optional):
 *   spec, timeline   the episode and its edit timeline: transitions that go to black or white on
 *                    purpose are not reported, and per-shot checks name the shot
 *   headBoxes        (shotIndex, phase, tSec, W, H) -> [{ castId, x0, y0, x1, y1, share, visible, facing }]
 *                    from the renderer, for the opening and the caption checks
 *   platform         platform names for the caption-safe area
 * Returns { status: PASS | WARN, checks: [{ id, gate, status: PASS | INFO | WARN, reasonEn,
 * reasonZh, at }], metrics } or null when the file cannot be probed. Advisory: nothing here
 * blocks a render.
 */
export function inspectDelivery(file, opts = {}) {
  const probe = opts.probe || probeVideo(file);
  if (!probe) return null;
  const spec = opts.spec || null;
  const shots = (spec && Array.isArray(spec.shots) && spec.shots) || [];
  // A timeline only applies when it is the timeline of this very file.
  const timeline = opts.timeline && Math.abs(opts.timeline.totalSec - probe.durationSec) <= 0.6 ? opts.timeline : null;
  const checks = [];
  const add = (id, gate, status, reasonEn, reasonZh, at = []) => checks.push({ id, gate, status, reasonEn, reasonZh, at });
  const metrics = {
    width: probe.width,
    height: probe.height,
    fps: probe.fps,
    durationSec: Number(probe.durationSec.toFixed(2)),
    sizeMB: Number((probe.sizeBytes / 1048576).toFixed(2)),
    bitrateKbps: Math.round(probe.bitRate / 1000)
  };

  // 1. Picture format.
  const notes = [];
  let fmt = "PASS";
  const bump = (level) => {
    if (level === "WARN" || fmt === "PASS") fmt = level;
  };
  if (probe.vcodec !== "h264") {
    bump("INFO");
    notes.push([`video codec is ${probe.vcodec}; H.264 is the one every platform takes`, `视频编码是 ${probe.vcodec}；H.264 才是所有平台都收的格式`]);
  }
  if (!/^yuvj?420p$/.test(probe.pixFmt || "")) {
    bump("WARN");
    notes.push([`pixel format ${probe.pixFmt} (10-bit or 4:4:4 may not play in the app); use yuv420p`, `像素格式 ${probe.pixFmt}（10bit 或 4:4:4 可能无法在 App 内播放），请用 yuv420p`]);
  }
  const aspect = probe.width / probe.height;
  if (Math.abs(aspect - 9 / 16) > 0.01) {
    bump("INFO");
    notes.push([`the frame is ${probe.width}x${probe.height}, not vertical 9:16`, `画面是 ${probe.width}x${probe.height}，不是竖屏 9:16`]);
  }
  if (Math.min(probe.width, probe.height) < 720) {
    bump("WARN");
    notes.push(["shorter side under 720 px: it will look soft after the platform's own compression", "短边不足 720 像素，平台二次压缩后会发糊"]);
  } else if (Math.min(probe.width, probe.height) < 1080) {
    bump("INFO");
    notes.push(["720p delivery: fine for a draft, post the 1080p render", "720p 成片：打样可以，正式发布请用 1080p"]);
  }
  if (probe.fps < 23.5 || probe.fps > 60.5) {
    bump("INFO");
    notes.push([`${probe.fps} fps is unusual; 24, 25, 30 or 60 play everywhere`, `${probe.fps} 帧率不常见；24、25、30、60 最稳妥`]);
  }
  add("format", "Format / 画面格式", fmt, notes.length ? `${notes.map((x) => x[0]).join("; ")}.` : `${probe.vcodec} ${probe.pixFmt}, ${probe.width}x${probe.height} at ${probe.fps} fps.`, notes.length ? `${notes.map((x) => x[1]).join("；")}。` : `${probe.vcodec} ${probe.pixFmt}，${probe.width}x${probe.height}，${probe.fps} 帧。`);

  // 2. Colour tags.
  const hdr = /smpte2084|arib-std-b67/.test(probe.colorTransfer) || /bt2020/.test(probe.colorPrimaries);
  const tagged = probe.colorSpace === "bt709" && probe.colorPrimaries === "bt709" && probe.colorTransfer === "bt709";
  if (hdr) add("colour", "Colour / 色彩标记", "WARN", "The video is tagged HDR / BT.2020. Phones and platforms that expect SDR show it washed out: export BT.709.", "视频带 HDR / BT.2020 标记。按 SDR 处理的手机和平台会显示发灰：请导出 BT.709。");
  else if (!tagged) add("colour", "Colour / 色彩标记", "WARN", "Colour tags are missing or not BT.709, so players guess and saturated colours shift. Re-export through this pipeline, which converts and tags BT.709.", "缺少色彩标记或不是 BT.709，播放器只能猜，鲜艳颜色会偏。请用本管线重新导出（会转换并标记 BT.709）。");
  else add("colour", "Colour / 色彩标记", "PASS", "Tagged BT.709, limited range.", "已标记 BT.709（有限范围）。");

  // 3. Fast start.
  const fast = hasFastStart(file);
  add("faststart", "Fast Start / 快速起播", fast ? "PASS" : "INFO", fast ? "The index is at the front of the file: it plays while it loads." : "The index is at the end of the file; add -movflags +faststart so previews start at once.", fast ? "索引在文件开头，边下边播。" : "索引在文件末尾；加上 -movflags +faststart 才能边下边播。");

  // 4-6. Sound.
  if (!probe.audio) {
    add("audio", "Sound / 声音", "WARN", "The file has no audio track. A silent short is skipped: keep music or room sound under the whole cut.", "文件没有音轨。静音的短视频会被划走：请全程保留音乐或环境声。");
  } else {
    const a = probe.audio;
    const audioOk = a.codec === "aac" && a.channels >= 2 && [44100, 48000].includes(a.sampleRate);
    add("audio", "Audio Format / 音频格式", audioOk ? "PASS" : "INFO", `${a.codec}, ${a.channels === 1 ? "mono" : `${a.channels} channels`}, ${a.sampleRate} Hz${audioOk ? "." : ": AAC stereo at 44.1 or 48 kHz is what platforms expect."}`, `${a.codec}，${a.channels === 1 ? "单声道" : `${a.channels} 声道`}，${a.sampleRate} Hz${audioOk ? "。" : "：平台期望 AAC 立体声、44.1 或 48 kHz。"}`);
    const loud = opts.audio || measureAudio(file, probe.durationSec);
    if (loud && Number.isFinite(loud.i)) {
      metrics.loudnessLufs = loud.i;
      metrics.loudnessRange = loud.lra;
      metrics.truePeakDb = loud.tp;
      const quiet = loud.i < -16.5;
      const hot = loud.i > -12.5;
      const clip = Number.isFinite(loud.tp) && loud.tp > -1;
      const en = [`${loud.i.toFixed(1)} LUFS integrated, true peak ${Number.isFinite(loud.tp) ? loud.tp.toFixed(1) : "?"} dBFS`];
      const zh = [`响度 ${loud.i.toFixed(1)} LUFS，真峰值 ${Number.isFinite(loud.tp) ? loud.tp.toFixed(1) : "?"} dBFS`];
      if (quiet) {
        en.push("quieter than the videos around it (platforms play at about -14 LUFS and do not turn quiet videos up much)");
        zh.push("比前后的视频小声（平台按约 -14 LUFS 播放，小声的片子不会被明显调大）");
      }
      if (hot) {
        en.push("louder than -14 LUFS: the platform turns it down, and its limiter can pump");
        zh.push("高于 -14 LUFS：平台会压低音量，限制器可能产生抽吸感");
      }
      if (clip) {
        en.push("peaks above -1 dBFS can distort after the platform re-encodes the audio");
        zh.push("峰值超过 -1 dBFS，平台转码后可能失真");
      }
      add("loudness", "Loudness / 响度", quiet || hot || clip ? "WARN" : "PASS", `${en.join("; ")}.`, `${zh.join("；")}。`);
      const gaps = (loud.silences || []).filter((s) => s.to - s.from >= 0.8);
      const gapSec = gaps.reduce((acc, s) => acc + (s.to - s.from), 0);
      metrics.silentSec = Number(gapSec.toFixed(2));
      if (!gaps.length) add("silence", "Silence / 静音段", "PASS", "No silent stretch: there is sound under the whole cut.", "没有静音段，全程有声音。");
      else {
        const worst = gaps.some((s) => s.to - s.from >= 2) || gapSec > probe.durationSec * 0.1;
        const list = gaps.slice(0, 6).map((s) => `${secs(s.from)}-${secs(s.to)}`);
        add("silence", "Silence / 静音段", worst ? "WARN" : "INFO", `Silent at ${list.join(", ")}. Put room sound or music under these moments (a pause before a punchline still needs air).`, `静音段：${list.join("、")}。请在这些位置垫环境声或音乐（包袱前的停顿也要有底噪）。`, gaps.map((s) => Number(s.from.toFixed(2))));
      }
    }
  }

  // 7-10. Picture scan.
  const scan = opts.scan || scanFrames(file, probe);
  if (scan && scan.n > 1) {
    const tOf = (k) => k / scan.rate;
    const planned = plannedFlashes(timeline);
    let lumaSum = 0;
    let satSum = 0;
    for (let k = 0; k < scan.n; k++) {
      lumaSum += scan.luma[k];
      satSum += scan.sat[k];
    }
    metrics.brightness = Number((lumaSum / scan.n).toFixed(3));
    metrics.saturation = Number((satSum / scan.n).toFixed(3));

    const black = runsOf(scan.n, (k) => scan.luma[k] < 0.03, 2).filter(([a, b]) => !inWindows(tOf((a + b) / 2), planned.black));
    if (black.length) add("black", "Black Frames / 黑帧", "WARN", `The picture goes black at ${black.slice(0, 6).map(([a, b]) => `${secs(tOf(a))}-${secs(tOf(b))}`).join(", ")} with no fade planned there (a missing clip or a failed render).`, `画面在 ${black.slice(0, 6).map(([a, b]) => `${secs(tOf(a))}-${secs(tOf(b))}`).join("、")} 变黑，而剪辑里没有安排黑场（可能缺素材或渲染失败）。`, black.map(([a]) => Number(tOf(a).toFixed(2))));
    else add("black", "Black Frames / 黑帧", "PASS", "No unplanned black frames.", "没有计划外的黑帧。");

    const white = runsOf(scan.n, (k) => scan.luma[k] > 0.94 && scan.sat[k] < 0.06, 1).filter(([a, b]) => !inWindows(tOf((a + b) / 2), planned.white));
    if (white.length) add("white", "White Frames / 白帧", "INFO", `Blank white picture at ${white.slice(0, 6).map(([a]) => secs(tOf(a))).join(", ")} with no flash planned there.`, `在 ${white.slice(0, 6).map(([a]) => secs(tOf(a))).join("、")} 出现整屏白画面，而剪辑里没有安排闪白。`, white.map(([a]) => Number(tOf(a).toFixed(2))));

    const frozen = runsOf(scan.n, (k) => k > 0 && scan.diff[k] < FREEZE_EPS, Math.ceil(2 * scan.rate));
    if (frozen.length) {
      const long = frozen.some(([a, b]) => (b - a) / scan.rate >= 3);
      add("frozen", "Frozen Picture / 画面静止", long ? "WARN" : "INFO", `Nothing moves at ${frozen.slice(0, 6).map(([a, b]) => `${secs(tOf(a))}-${secs(tOf(b))}`).join(", ")}. A picture that stands still for 3 s reads as a still image: add a slow push, a blink or a cut.`, `画面在 ${frozen.slice(0, 6).map(([a, b]) => `${secs(tOf(a))}-${secs(tOf(b))}`).join("、")} 完全不动。静止 3 秒会被当成图片：请加缓推、眨眼或剪一刀。`, frozen.map(([a]) => Number(tOf(a).toFixed(2))));
    } else add("frozen", "Frozen Picture / 画面静止", "PASS", "The picture keeps moving.", "画面一直在动。");

    // Brightness per shot (or over the whole video when there is no timeline).
    const dark = [];
    const washed = [];
    if (timeline) {
      for (const e of timeline.shots) {
        const k0 = Math.ceil((e.start + 0.1) * scan.rate);
        const k1 = Math.min(scan.n, Math.floor((e.end - 0.1) * scan.rate));
        if (k1 <= k0) continue;
        let acc = 0;
        for (let k = k0; k < k1; k++) acc += scan.luma[k];
        const mean = acc / (k1 - k0);
        if (mean < 0.15) dark.push(shotId(shots, e.index));
        else if (mean > 0.82) washed.push(shotId(shots, e.index));
      }
    }
    const overall = metrics.brightness;
    if (dark.length || overall < 0.2) add("exposure", "Brightness / 明暗", "INFO", `${dark.length ? `Dark shots: ${dark.slice(0, 8).join(", ")}.` : `The whole video is dark (mean brightness ${overall.toFixed(2)}).`} On a phone in daylight a dark picture is a black rectangle: keep faces lit even in night scenes.`, `${dark.length ? `偏暗的镜头：${dark.slice(0, 8).join("、")}。` : `全片偏暗（平均亮度 ${overall.toFixed(2)}）。`}白天在手机上看，暗画面就是一块黑：夜戏也要把脸打亮。`);
    else if (washed.length || overall > 0.75) add("exposure", "Brightness / 明暗", "INFO", `${washed.length ? `Very bright shots: ${washed.slice(0, 8).join(", ")}.` : `The whole video is very bright (mean brightness ${overall.toFixed(2)}).`} Check that faces and captions still separate from the background.`, `${washed.length ? `过亮的镜头：${washed.slice(0, 8).join("、")}。` : `全片过亮（平均亮度 ${overall.toFixed(2)}）。`}请确认脸和字幕仍然能从背景里分出来。`);
    else add("exposure", "Brightness / 明暗", "PASS", `Mean brightness ${overall.toFixed(2)}, saturation ${metrics.saturation.toFixed(2)}.`, `平均亮度 ${overall.toFixed(2)}，饱和度 ${metrics.saturation.toFixed(2)}。`);

    // Opening: the first second and a half decides whether the thumb stops.
    const kOpen = Math.max(1, Math.min(scan.n, Math.round(1.5 * scan.rate)));
    let openLuma = 0;
    let openMove = 0;
    for (let k = 0; k < kOpen; k++) {
      openLuma += scan.luma[k];
      openMove += scan.diff[k];
    }
    openLuma /= kOpen;
    openMove /= Math.max(1, kOpen - 1);
    metrics.openingBrightness = Number(openLuma.toFixed(3));
    let openStatus = "PASS";
    const openEn = [];
    const openZh = [];
    if (openLuma < 0.14) {
      openStatus = "WARN";
      openEn.push(`the first 1.5 s are dark (brightness ${openLuma.toFixed(2)}): in a feed that is a black rectangle`);
      openZh.push(`前 1.5 秒偏暗（亮度 ${openLuma.toFixed(2)}），在信息流里就是一块黑`);
    }
    if (openMove < FREEZE_EPS) {
      if (openStatus === "PASS") openStatus = "INFO";
      openEn.push("nothing moves in the first 1.5 s");
      openZh.push("前 1.5 秒画面没有动");
    }
    if (typeof opts.headBoxes === "function" && timeline) {
      let bestShare = 0;
      let readsAt = null;
      for (let t = 0; t <= Math.min(1.5, probe.durationSec - 0.05) + 1e-6; t += 0.25) {
        const e = shotAt(timeline, t);
        if (!e) continue;
        const local = clamp(t - e.start, 0, e.dur);
        const boxes = opts.headBoxes(e.index, clamp(local / e.dur, 0, 1), local, probe.width, probe.height) || [];
        for (const h of boxes) {
          if (!h || !h.visible) continue;
          if (h.share > bestShare) bestShare = h.share;
          if (readsAt === null && h.share >= HEAD_READS) readsAt = t;
        }
      }
      metrics.openingHeadShare = Number(bestShare.toFixed(3));
      metrics.openingFaceReadsAtSec = readsAt;
      if (bestShare <= 0) {
        openStatus = "WARN";
        openEn.push("no character is on screen in the first 1.5 s");
        openZh.push("前 1.5 秒里没有角色");
      } else if (bestShare < HEAD_SMALL) {
        openStatus = "WARN";
        openEn.push(`the largest head in the first 1.5 s is ${(bestShare * 100).toFixed(0)}% of the frame height: too small to read on a phone (aim for 10% or more, or start close and pull back)`);
        openZh.push(`前 1.5 秒里最大的头只占画面高度的 ${(bestShare * 100).toFixed(0)}%，手机上看不清（建议 10% 以上，或先近景再拉开）`);
      } else if (bestShare < HEAD_READS) {
        if (openStatus === "PASS") openStatus = "INFO";
        openEn.push(`the largest head in the first 1.5 s is ${(bestShare * 100).toFixed(0)}% of the frame height: on the small side (10% or more reads at once)`);
        openZh.push(`前 1.5 秒里最大的头占画面高度的 ${(bestShare * 100).toFixed(0)}%，略小（10% 以上才能一眼看清）`);
      } else {
        openEn.push(`a face reads from ${secs(readsAt ?? 0)} (head ${(bestShare * 100).toFixed(0)}% of the frame height)`);
        openZh.push(`${secs(readsAt ?? 0)} 起就能看清脸（头占画面高度 ${(bestShare * 100).toFixed(0)}%）`);
      }
    }
    add("opening", "Opening 1.5 s / 开场 1.5 秒", openStatus, openEn.length ? `${openEn.join("; ")}.`.replace(/^./, (c) => c.toUpperCase()) : "The opening is bright and moving.", openZh.length ? `${openZh.join("；")}。` : "开场明亮、画面在动。");
  }

  // 11. Captions that land on a face.
  if (spec && timeline && typeof opts.headBoxes === "function" && String(spec.captions || "zh").toLowerCase() !== "none") {
    const lay = captionLayout(spec, { outW: probe.width, outH: probe.height, platform: opts.platform });
    const mode = String(spec.captions || "zh").toLowerCase();
    const hit = new Set();
    for (const d of collectDialogue(spec, timeline)) {
      if (d.bubble && mode !== "always") continue;
      const text = mode === "en" ? d.en || d.text : d.zh || d.text || d.en;
      if (!text) continue;
      const cjk = hasCjk(text);
      const size = cjk ? lay.capSize : lay.latSize;
      const lines = wrapText(text, cjk ? lay.capUnits : lay.latUnits);
      const y1 = probe.height - lay.marginV;
      // Bilingual captions stack: the English lines sit on the baseline and lift the main line.
      const enLines = mode === "zh+en" && d.en && cjk ? wrapText(d.en, lay.enUnits).length : 0;
      const lift = enLines ? enLines * lay.enSize * 1.25 + lay.capSize * 0.25 : 0;
      const band = { x0: lay.sideMargin, x1: probe.width - lay.sideMargin, y0: y1 - lift - lines.length * size * 1.2, y1 };
      const e = timeline.shots[d.shot];
      const local = clamp((d.start + d.end) / 2 - e.start, 0, e.dur);
      const boxes = opts.headBoxes(d.shot, clamp(local / e.dur, 0, 1), local, probe.width, probe.height) || [];
      // The face is the middle of the head box: hair and chin may touch a caption, eyes may not.
      if (boxes.some((h) => h && h.visible && overlapArea(band, { x0: h.x0, x1: h.x1, y0: h.y0 + (h.y1 - h.y0) * 0.2, y1: h.y1 - (h.y1 - h.y0) * 0.15 }) > 0)) hit.add(shotId(shots, d.shot));
    }
    if (hit.size) add("captionFace", "Captions on Faces / 字幕压脸", "INFO", `A caption covers a face in ${[...hit].slice(0, 8).join(", ")}. Frame the character higher, or set that line as a speech bubble ("bubble": true).`, `字幕压到了脸：${[...hit].slice(0, 8).join("、")}。请把角色构图抬高，或把这句改成头顶气泡（"bubble": true）。`);
    else add("captionFace", "Captions on Faces / 字幕压脸", "PASS", "No caption covers a face.", "没有字幕压到脸。");
  }

  // 12. Running time against the plan.
  const want = spec ? Number(spec.durationSeconds) || 0 : 0;
  if (want > 0 && Math.abs(want - probe.durationSec) > 0.5) add("duration", "Running Time / 时长", "INFO", `The video runs ${probe.durationSec.toFixed(1)} s; the spec asks for ${want.toFixed(1)} s.`, `成片 ${probe.durationSec.toFixed(1)} 秒，规格里要求 ${want.toFixed(1)} 秒。`);

  return { status: checks.some((c) => c.status === "WARN") ? "WARN" : "PASS", checks, metrics };
}

// ---------------------------------------------------------------------------------------
// Copy
// ---------------------------------------------------------------------------------------

const DEFAULT_PLATFORMS = { zh: ["douyin", "xiaohongshu", "kuaishou", "wechat", "bilibili"], en: ["tiktok", "shorts", "reels"] };

/**
 * Title lengths are the ones these apps have enforced for years; they still change, so the kit
 * says "about" and the app has the last word. Apps without a number here are not guessed.
 */
const PLATFORM_FACTS = {
  xiaohongshu: { titleMax: 20, cover: "cover_3x4.jpg", en: "The feed shows 3:4 covers: use cover_3x4.jpg.", zh: "双列信息流按 3:4 显示封面：请用 cover_3x4.jpg。" },
  shorts: { titleMax: 100, cover: "cover.jpg", en: "The title is the only text most viewers see: put the hook in it.", zh: "多数观众只看得到标题：把钩子放进标题。" },
  bilibili: { titleMax: 80, cover: "cover.jpg", en: "Pick a partition that fits (animation or gaming) and add tags.", zh: "选对分区（动画或游戏），并补上标签。" },
  douyin: { cover: "cover.jpg", en: "Upload cover.jpg in the cover step; the profile grid crops it to the centre 3:4.", zh: "在「选封面」里上传 cover.jpg；主页网格会裁成中间的 3:4。" },
  tiktok: { cover: "cover.jpg", en: "Set cover.jpg as the cover; the profile grid crops it to the centre.", zh: "把 cover.jpg 设为封面；主页网格会裁到中间区域。" },
  reels: { cover: "cover.jpg", en: "Set cover.jpg as the cover; the profile grid crops it to the centre.", zh: "把 cover.jpg 设为封面；主页网格会裁到中间区域。" },
  kuaishou: { cover: "cover.jpg", en: "Upload cover.jpg as the cover.", zh: "上传 cover.jpg 作为封面。" },
  wechat: { cover: "cover.jpg", en: "Upload cover.jpg as the cover.", zh: "上传 cover.jpg 作为封面。" }
};

const BASE_TAGS = { zh: ["roblox", "罗布乐思", "roblox剧情", "方块人", "动画短片"], en: ["roblox", "robloxshorts", "robloxstories", "robloxanimation", "robloxfunny", "robloxmemes", "shorts"] };
const TONE_TAGS = {
  comedy: { zh: ["搞笑", "沙雕动画"], en: ["funny", "robloxmemes"] },
  drama: { zh: ["剧情", "反转"], en: ["drama", "plottwist"] },
  horror: { zh: ["恐怖", "悬疑"], en: ["scary", "robloxhorror"] },
  tension: { zh: ["悬疑", "反转"], en: ["suspense", "plottwist"] },
  action: { zh: ["动作", "热血"], en: ["action", "fight"] },
  cozy: { zh: ["治愈", "日常"], en: ["wholesome", "cozy"] },
  epic: { zh: ["史诗感", "预告片"], en: ["epic", "trailer"] }
};

const tagOf = (t) => {
  const s = String(t ?? "").trim().replace(/^#+/, "").replace(/\s+/g, "");
  return s ? `#${s}` : "";
};
const lengthOf = (s) => Array.from(String(s)).length;

/**
 * Posting copy from the spec's own text. Returns { lang, titles, description, hashtags,
 * commentPrompt, pinnedComment, platforms: [{ id, label, title, titleMax, titleTooLong, cover,
 * note }], other: { lang, titles, hashtags } | null }.
 */
export function buildPublishCopy(spec = {}, opts = {}) {
  const lang = resolveKitLang(spec, opts.lang);
  const p = spec.publish || {};
  const shots = Array.isArray(spec.shots) ? spec.shots : [];
  const tone = String(spec.tone || (spec.audio && spec.audio.mood) || "").toLowerCase();
  const titlesFor = (lg) => {
    const out = [];
    const push = (t) => {
      const s = stripEmphasis(String(t ?? "")).replace(/\s*\r?\n\s*/g, " ").trim();
      if (s && !out.some((x) => x.toLowerCase() === s.toLowerCase())) out.push(s);
    };
    for (const t of Array.isArray(p.titles) ? p.titles : []) push(pick(t, lg));
    push(pick(p.title, lg));
    const hook = pick(spec.hookText, lg);
    const name = lg === "en" ? spec.titleEn : spec.titleZh;
    // Skip text that is in the other language (a zh-only hook is no English title).
    if (hook && (lg === "zh" || !hasCjk(hook))) push(hook);
    if (name) push(name);
    if (!out.length) push(spec.titleEn || spec.titleZh || spec.slug || "");
    return out.slice(0, 3);
  };
  const tagsFor = (lg) => {
    const out = [];
    const push = (t) => {
      const tag = tagOf(t);
      if (tag && !out.some((x) => x.toLowerCase() === tag.toLowerCase())) out.push(tag);
    };
    // Your own tags first; a tag in Chinese is not offered for the English post.
    for (const t of Array.isArray(p.hashtags) ? p.hashtags : typeof p.hashtags === "string" ? p.hashtags.split(/[\s,，]+/) : []) if (lg === "zh" || !hasCjk(t)) push(t);
    // The added tags say "Roblox"; a video that only borrows the blocky look turns them off.
    if (p.baseTags === false) return out.slice(0, 8);
    const toneKey = Object.keys(TONE_TAGS).find((k) => tone.includes(k));
    const [first, ...rest] = BASE_TAGS[lg];
    push(first);
    for (const t of (toneKey && TONE_TAGS[toneKey][lg]) || []) push(t);
    for (const t of rest) push(t);
    return out.slice(0, 8);
  };
  // The question the ending puts to the audience: the closing card of a [cta] beat, or any
  // closing card that asks something. A question inside the dialogue belongs to the story.
  const asked = shots
    .slice(-2)
    .reverse()
    .map((s) => ({ card: s.titleCard ? stripEmphasis(String(pick(s.titleCard, lang))).trim() : "", cta: s.beat === "cta" }))
    .find((c) => c.card && (c.cta || /[?？]/.test(c.card)));
  const commentPrompt = String(pick(p.commentPrompt, lang) || pick(p.cta, lang) || (asked && asked.card) || "").trim();
  const titles = titlesFor(lang);
  const description = String(pick(p.description, lang) || pick(spec.logline, lang) || pick(spec.premise, lang) || pick(spec.synopsis, lang) || "").trim();
  const ids = normalizePlatforms(opts.platform || spec.platform || spec.platforms || p.platforms).filter((id) => id !== "universal");
  const platforms = (ids.length ? ids : DEFAULT_PLATFORMS[lang]).map((id) => {
    const facts = PLATFORM_FACTS[id] || {};
    const fits = titles.find((t) => !facts.titleMax || lengthOf(t) <= facts.titleMax);
    const title = fits || titles[0] || "";
    return { id, label: lang === "zh" ? PLATFORMS[id].labelZh : PLATFORMS[id].label, title, titleMax: facts.titleMax || null, titleTooLong: Boolean(facts.titleMax && lengthOf(title) > facts.titleMax), cover: facts.cover || "cover.jpg", note: (lang === "zh" ? facts.zh : facts.en) || "" };
  });
  const otherLang = lang === "zh" ? "en" : "zh";
  const otherTitles = (otherLang === "zh" ? spec.titleZh || (spec.hookText && spec.hookText.zh) : spec.titleEn || (spec.hookText && spec.hookText.en)) ? titlesFor(otherLang) : [];
  return {
    lang,
    titles,
    description,
    hashtags: tagsFor(lang),
    commentPrompt,
    pinnedComment: String(pick(p.pinnedComment, lang) || commentPrompt || "").trim(),
    platforms,
    other: otherTitles.length ? { lang: otherLang, titles: otherTitles, hashtags: tagsFor(otherLang) } : null
  };
}

const CHECKLIST = [
  ["Look at opening_strip.jpg on your phone at arm's length: who is it, and what is happening?", "把 opening_strip.jpg 发到手机上，伸直手臂看：是谁？在干什么？"],
  ["Upload the MP4 as it is. It is already 9:16 H.264 in BT.709 at -14 LUFS; another export in an editing app only costs quality.", "直接上传这个 MP4。它已经是 9:16、H.264、BT.709、-14 LUFS；再过一遍剪辑软件只会掉画质。"],
  ["Set cover.jpg as the cover instead of a frame the app picks.", "封面用 cover.jpg，不要让 App 自动抽帧。"],
  ["Paste one title and the hashtags; post the comment prompt as the first comment and pin it.", "粘贴一个标题和话题；把评论引导发成第一条评论并置顶。"],
  ["If any clip was made by an AI video model, switch on the platform's AI-generated label.", "如果有画面出自 AI 视频模型，请打开平台的「AI 生成」标识。"],
  ["Post the original file to every platform, never a download from another app (watermarks get a post held back).", "每个平台都上传原文件，不要搬运带其他平台水印的下载件（会被限流）。"]
];

// ---------------------------------------------------------------------------------------
// The kit
// ---------------------------------------------------------------------------------------

const MARK = { PASS: "OK", INFO: "note", WARN: "FIX" };
const MARK_ZH = { PASS: "通过", INFO: "提示", WARN: "需改" };

/** publish.md: the report as a page to read and paste from. */
export function formatPublishMarkdown(report) {
  const zh = report.lang === "zh";
  const L = (en, cn) => (zh ? cn : en);
  const out = [];
  const m = (report.delivery && report.delivery.metrics) || {};
  out.push(`# ${L("Publish kit", "发布套件")}: ${report.title}`, "");
  if (report.video) out.push(`\`${path.basename(report.video)}\` · ${m.width}x${m.height} · ${m.fps} fps · ${m.durationSec} s · ${m.sizeMB} MB${Number.isFinite(m.loudnessLufs) ? ` · ${m.loudnessLufs.toFixed(1)} LUFS` : ""}`, "");

  const todo = [...((report.delivery && report.delivery.checks) || []), ...((report.shareability && report.shareability.checks) || [])].filter((c) => c.status !== "PASS").sort((a, b) => (a.status === "WARN" ? 0 : 1) - (b.status === "WARN" ? 0 : 1));
  out.push(`## ${L("Before you post", "发布前先看")}`, "");
  if (!todo.length) out.push(L("Every check passed. Post it.", "所有检查都通过，可以发布。"), "");
  else {
    for (const c of todo) out.push(`- **${zh ? MARK_ZH[c.status] : MARK[c.status]}** ${c.gate.split(" / ")[zh ? 1 : 0] || c.gate}: ${zh ? c.reasonZh : c.reasonEn}`);
    out.push("");
  }

  if (report.cover) {
    out.push(`## ${L("Cover", "封面")}`, "");
    out.push(`- \`cover.jpg\` ${L("9:16, title inside the centre 3:4 area", "9:16，标题在中间 3:4 区域内")}`);
    out.push(`- \`cover_3x4.jpg\` ${L("what profile grids and 3:4 feeds show", "主页网格和 3:4 信息流显示的样子")}`);
    out.push(`- \`cover_clean.jpg\` ${L("no text, for your own design", "无文字版，可自行设计")}`);
    out.push(`- ${L("Frame", "取帧")}: ${report.cover.shotId || L("from the video", "取自成片")}${report.cover.tSec !== null && report.cover.tSec !== undefined ? ` @ ${secs(report.cover.tSec)}` : ""} (${zh ? report.cover.reasonZh : report.cover.reasonEn}${report.cover.native ? L("; rendered at full size", "；按原尺寸单独渲染") : ""})`);
    if (report.cover.title) out.push(`- ${L("Title on the cover", "封面文字")}: ${stripEmphasis(report.cover.title).replace(/\r?\n/g, " ")}`);
    out.push("");
  }

  const copy = report.copy;
  if (copy) {
    out.push(`## ${L("Title options", "标题备选")}`, "");
    copy.titles.forEach((t, i) => out.push(`${i + 1}. ${t}`));
    out.push("");
    if (copy.description) out.push(`## ${L("Description", "简介")}`, "", copy.description, "");
    out.push(`## ${L("Hashtags", "话题标签")}`, "", copy.hashtags.join(" "), "");
    if (copy.commentPrompt) out.push(`## ${L("First comment (pin it)", "第一条评论（置顶）")}`, "", copy.pinnedComment || copy.commentPrompt, "");
    out.push(`## ${L("By platform", "分平台")}`, "", `| ${L("Platform", "平台")} | ${L("Title", "标题")} | ${L("Cover", "封面")} | ${L("Note", "要点")} |`, "| --- | --- | --- | --- |");
    for (const pf of copy.platforms) {
      const limit = pf.titleMax ? ` (${L("about", "约")} ${pf.titleMax} ${L("characters max", "字以内")}${pf.titleTooLong ? L(": too long, shorten it", "：超长，请缩短") : ""})` : "";
      out.push(`| ${pf.label} | ${pf.title}${limit} | \`${pf.cover}\` | ${pf.note} |`);
    }
    out.push("");
    if (copy.other) out.push(`## ${copy.other.lang === "en" ? "English" : "中文"}`, "", ...copy.other.titles.map((t, i) => `${i + 1}. ${t}`), "", copy.other.hashtags.join(" "), "");
  }

  const table = (title, checks) => {
    if (!checks || !checks.length) return;
    out.push(`## ${title}`, "", `| ${L("Check", "项目")} | ${L("Result", "结果")} | ${L("Detail", "说明")} |`, "| --- | --- | --- |");
    for (const c of checks) out.push(`| ${c.gate.split(" / ")[zh ? 1 : 0] || c.gate} | ${zh ? MARK_ZH[c.status] : MARK[c.status]} | ${zh ? c.reasonZh : c.reasonEn} |`);
    out.push("");
  };
  table(L("Delivery check (the finished file)", "成片质检"), report.delivery && report.delivery.checks);
  table(L("Shareability (the story and the edit)", "传播度检查（故事与剪辑）"), report.shareability && report.shareability.checks);
  if (report.delivery === null) out.push(L("> ffmpeg / ffprobe were not found, so the file itself was not checked.", "> 未找到 ffmpeg / ffprobe，没有检查成片文件本身。"), "");

  out.push(`## ${L("Posting checklist", "发布清单")}`, "");
  for (const [en, cn] of CHECKLIST) out.push(`- [ ] ${L(en, cn)}`);
  out.push("");
  if (report.files.openingStrip) out.push(L("`opening_strip.jpg`: the frames at 0, 0.5, 1 and 1.5 s. `contact_sheet.jpg`: one frame per shot.", "`opening_strip.jpg`：0、0.5、1、1.5 秒的画面。`contact_sheet.jpg`：每个镜头一帧。"), "");
  out.push(L("The shareability numbers are tendencies measured on small samples of short videos, not rules: the story decides.", "传播度数据是在小样本短视频上测出的倾向，不是规则：以故事为准。"), "");
  return out.join("\n");
}

/**
 * Write the publish kit into <outDir>/publish and return the report.
 * @param opts.videoPath   the finished MP4
 * @param opts.spec        the episode spec (optional for a bare video)
 * @param opts.timeline    its edit timeline (default: rebuilt from the spec)
 * @param opts.outDir      the deliverables folder (default: next to the video)
 * @param opts.workDir     scratch folder for ffmpeg (default: the publish folder)
 * @param opts.renderCover (shotIndex, phase) -> { rgba, width, height, heads } full-size cover frame
 * @param opts.headBoxes   see inspectDelivery
 * @param opts.platform, opts.lang
 */
export function writePublishKit(opts = {}) {
  const spec = opts.spec || {};
  const videoPath = path.resolve(opts.videoPath);
  const dir = path.join(opts.outDir ? path.resolve(opts.outDir) : path.dirname(videoPath), "publish");
  const workDir = opts.workDir ? path.resolve(opts.workDir) : dir;
  fs.mkdirSync(dir, { recursive: true });
  const lang = resolveKitLang(spec, opts.lang);
  const tools = hasFfmpeg();
  const probe = tools ? probeVideo(videoPath) : null;
  let timeline = opts.timeline || null;
  if (!timeline && probe && Array.isArray(spec.shots) && spec.shots.length) timeline = buildEditTimeline(spec, planShotDurations(spec), { fps: probe.fps || 24, renderFps: "full" });
  if (timeline && probe && Math.abs(timeline.totalSec - probe.durationSec) > 0.6) timeline = null;
  const files = {};
  const report = {
    kitVersion: 1,
    title: stripEmphasis((lang === "en" ? spec.titleEn || spec.titleZh : spec.titleZh || spec.titleEn) || spec.slug || path.basename(videoPath, path.extname(videoPath))),
    lang,
    video: videoPath,
    cover: null,
    delivery: null,
    shareability: null,
    copy: buildPublishCopy(spec, { lang, platform: opts.platform }),
    files
  };

  if (probe) {
    const scan = scanFrames(videoPath, probe);
    report.delivery = inspectDelivery(videoPath, { probe, scan, spec: opts.spec || null, timeline, headBoxes: opts.headBoxes, platform: opts.platform });

    // Cover.
    try {
      // How squarely the framed characters face the lens, from the renderer's head data.
      const faceOn =
        typeof opts.headBoxes === "function" && timeline
          ? (i, phase) => {
              const e = timeline.shots[i];
              const cam = spec.shots[i] && spec.shots[i].camera && typeof spec.shots[i].camera === "object" ? spec.shots[i].camera : {};
              const ids = (Array.isArray(cam.subject) ? cam.subject : cam.subject ? [cam.subject] : []).map((id) => String(id).split(":")[0]);
              if (!e) return null;
              const seen = (opts.headBoxes(i, phase, phase * e.dur, 1080, 1920) || []).filter((b) => b.visible && Number.isFinite(b.facing) && (!ids.length || ids.includes(b.castId)));
              return seen.length ? Math.max(...seen.map((b) => b.facing)) : null;
            }
          : null;
      const plan = planCover(spec, timeline, { faceOn });
      const text = coverText(spec, lang);
      let source = null;
      let heads = [];
      let native = false;
      if (plan && typeof opts.renderCover === "function") {
        const shot = opts.renderCover(plan.shot, plan.phase);
        if (shot && shot.rgba) {
          source = { rgba: shot.rgba, width: shot.width, height: shot.height };
          heads = shot.heads || [];
          native = true;
        }
      }
      if (!source) {
        // From the video: the planned moment, or a still, bright moment near the 40% mark.
        let at = plan && plan.tSec !== null ? quietCoverTime(spec, timeline, plan) : probe.durationSec * 0.4;
        if ((!plan || plan.tSec === null) && scan) {
          let bestK = Math.round(at * scan.rate);
          let bestScore = -Infinity;
          for (let k = Math.floor(scan.n * 0.15); k < Math.floor(scan.n * 0.85); k++) {
            const score = scan.sat[k] * (1 - Math.abs(scan.luma[k] - 0.5)) - 12 * scan.diff[k] - 0.15 * Math.abs(k / scan.n - 0.4);
            if (score > bestScore) {
              bestScore = score;
              bestK = k;
            }
          }
          at = bestK / scan.rate;
        }
        source = { video: videoPath, at, width: probe.width, height: probe.height, colorSpace: probe.colorSpace, colorRange: probe.colorRange };
        if (plan && typeof opts.headBoxes === "function" && timeline) heads = opts.headBoxes(plan.shot, plan.phase, plan.phase * timeline.shots[plan.shot].dur, probe.width, probe.height) || [];
        report.cover = { shotId: plan ? plan.shotId : null, tSec: Number(at.toFixed(2)), reasonEn: plan ? plan.reasonEn : "a still, colourful moment", reasonZh: plan ? plan.reasonZh : "一个稳定、色彩饱满的瞬间", native: false };
      } else report.cover = { shotId: plan.shotId, tSec: plan.tSec, reasonEn: plan.reasonEn, reasonZh: plan.reasonZh, native };
      const set = writeCoverSet({ source, spec, title: text.title, sub: text.sub, badge: text.badge, position: text.position, heads, outDir: dir, workDir });
      Object.assign(files, { cover: set.files.cover, cover3x4: set.files.cover3x4, coverClean: set.files.clean });
      Object.assign(report.cover, { title: text.title, titlePosition: set.titlePosition, width: set.width, height: set.height, explicit: Boolean(plan && plan.explicit) });
    } catch (err) {
      report.cover = null;
      report.coverError = err.message;
    }

    // Phone test images.
    try {
      const openTimes = [0, 0.5, 1, 1.5].filter((t) => t < probe.durationSec);
      files.openingStrip = writeFrameGrid(videoPath, probe, openTimes, openTimes.length, 270, path.join(dir, "opening_strip.jpg"), workDir);
      const mids = timeline ? timeline.shots.map((e) => e.start + e.dur * 0.5) : Array.from({ length: 12 }, (_, k) => ((k + 0.5) / 12) * probe.durationSec);
      const step = Math.max(1, Math.ceil(mids.length / 24));
      const picked = mids.filter((_, k) => k % step === 0);
      files.contactSheet = writeFrameGrid(videoPath, probe, picked, picked.length <= 8 ? 4 : 6, 180, path.join(dir, "contact_sheet.jpg"), workDir);
    } catch (err) {
      report.imagesError = err.message;
    }
  }

  if (Array.isArray(spec.shots) && spec.shots.length) {
    const gate = inspectPublishReadiness(spec);
    report.shareability = { status: gate.status, checks: gate.checks, metrics: gate.metrics };
  }
  const levels = [report.delivery && report.delivery.status, report.shareability && report.shareability.status];
  report.status = levels.includes("WARN") ? "WARN" : "PASS";
  files.markdown = path.join(dir, "publish.md");
  files.json = path.join(dir, "publish.json");
  fs.writeFileSync(files.markdown, formatPublishMarkdown(report), "utf8");
  fs.writeFileSync(files.json, JSON.stringify(report, null, 2), "utf8");
  return { dir, report };
}

/** One line per finding for the console. */
export function summarizePublishKit(report) {
  const zh = report.lang === "zh";
  const all = [...((report.delivery && report.delivery.checks) || []), ...((report.shareability && report.shareability.checks) || [])];
  const warn = all.filter((c) => c.status === "WARN");
  const info = all.filter((c) => c.status === "INFO");
  const lines = [`Publish kit: ${report.status}${all.length ? ` (${all.length - warn.length - info.length} ok, ${info.length} notes, ${warn.length} to fix)` : ""}`];
  for (const c of warn) lines.push(`  FIX  ${c.gate.split(" / ")[zh ? 1 : 0] || c.gate}: ${zh ? c.reasonZh : c.reasonEn}`);
  for (const c of info) lines.push(`  note ${c.gate.split(" / ")[zh ? 1 : 0] || c.gate}: ${zh ? c.reasonZh : c.reasonEn}`);
  return lines.join("\n");
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));
if (isMain) {
  const argv = process.argv.slice(2);
  const arg = (flag) => {
    const i = argv.indexOf(flag);
    return i !== -1 && argv[i + 1] ? argv[i + 1] : null;
  };
  const video = arg("--video");
  if (!video || argv.includes("--help") || argv.includes("-h")) {
    console.log(`Usage:
  node scripts/publish_kit.mjs --video <final.mp4> [--spec <episode.json>] [--out-dir <dir>]
                               [--platform <names>] [--lang zh|en] [--json]

Writes <out-dir>/publish/: cover.jpg, cover_3x4.jpg, cover_clean.jpg, opening_strip.jpg,
contact_sheet.jpg, publish.md (titles, hashtags, comment prompt, checks, posting checklist) and
publish.json. With --spec the checks know the edit (planned fades, shots, captions) and the copy
uses the spec's hook, titles and publish block. Advisory: the exit code is 0 unless the video
cannot be read.`);
    process.exit(video ? 0 : 1);
  }
  if (!fs.existsSync(video)) {
    console.error(`ERROR: video not found: ${video}`);
    process.exit(1);
  }
  const specPath = arg("--spec");
  let spec = null;
  if (specPath) {
    if (!fs.existsSync(specPath)) {
      console.error(`ERROR: spec not found: ${specPath}`);
      process.exit(1);
    }
    spec = JSON.parse(fs.readFileSync(specPath, "utf8").replace(/^\uFEFF/, ""));
  }
  if (!hasFfmpeg()) console.warn("WARN: ffmpeg not found on PATH: writing the copy and the spec checks only.");
  const { dir, report } = writePublishKit({ videoPath: video, spec: spec || undefined, outDir: arg("--out-dir"), platform: arg("--platform"), lang: arg("--lang") });
  if (argv.includes("--json")) console.log(JSON.stringify(report, null, 2));
  else {
    console.log(summarizePublishKit(report));
    console.log(`Wrote ${dir}`);
  }
}
