// Shared overlay logic: live event stream, alert queue, sounds, particle bursts, chat.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let STATE = {};
const T = (k, d) => (STATE.texts && STATE.texts[k]) || d;
const THEMES = {
  fire: ["#ff5a1f", "#ff4655", "#ffc531"],
  purple: ["#7c3aed", "#db2777", "#facc15"],
  ice: ["#0ea5e9", "#6366f1", "#a5f3fc"],
  green: ["#16a34a", "#0d9488", "#facc15"],
};
function applyTheme() {
  const t = THEMES[STATE.theme] || THEMES.fire, r = document.documentElement.style;
  r.setProperty("--fire", t[0]); r.setProperty("--red", t[1]); r.setProperty("--gold", t[2]);
}
const handlers = [];
function onEvent(fn) { handlers.push(fn); }

function connect() {
  const es = new EventSource("/events");
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.type === "state") { STATE = ev; applyTheme(); }
    handlers.forEach((h) => h(ev));
    if (["sub", "superchat", "sticker", "member", "likes"].includes(ev.type)) queueAlert(ev);
  };
  es.onerror = () => { es.close(); setTimeout(connect, 3000); };
}

// ---------- sound (synthesised, no audio files needed)
let AC;
function tone(freqs, dur = 0.12, type = "triangle", gap = 0.09, vol = 0.18) {
  AC = AC || new AudioContext();
  freqs.forEach((f, i) => {
    const o = AC.createOscillator(), g = AC.createGain(), t = AC.currentTime + i * gap;
    o.type = type; o.frequency.value = f;
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(vol, t + 0.01); g.gain.exponentialRampToValueAtTime(0.001, t + dur + 0.25);
    o.connect(g).connect(AC.destination); o.start(t); o.stop(t + dur + 0.3);
  });
}
const SOUNDS = {
  sub: () => tone([523, 659, 784, 1047]),
  member: () => tone([392, 523, 659, 784, 1047], 0.14),
  likes: () => tone([880, 1175], 0.1, "sine"),
  superchat: () => { tone([659, 784, 988, 1319, 1568], 0.16, "square", 0.08, 0.09); setTimeout(() => tone([1568, 1319, 1568], 0.2, "sine"), 600); },
  sticker: () => tone([784, 988, 1319], 0.14, "square", 0.08, 0.1),
};

// ---------- particles (confetti / embers burst)
function burst(canvas, x, y, n = 90, colors = ["#ff5a1f", "#ff4655", "#ffc531", "#ffffff"]) {
  const ctx = canvas.getContext("2d");
  const parts = Array.from({ length: n }, () => {
    const a = Math.random() * Math.PI * 2, v = 4 + Math.random() * 11;
    return { x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - 5, r: 3 + Math.random() * 6, c: colors[(Math.random() * colors.length) | 0], life: 1, rot: Math.random() * 6 };
  });
  (function step() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    let alive = 0;
    for (const p of parts) {
      if (p.life <= 0) continue;
      alive++; p.x += p.vx; p.y += p.vy; p.vy += 0.32; p.vx *= 0.985; p.life -= 0.012; p.rot += 0.2;
      ctx.globalAlpha = Math.max(0, p.life); ctx.fillStyle = p.c;
      ctx.save(); ctx.translate(p.x, p.y); ctx.rotate(p.rot); ctx.fillRect(-p.r, -p.r / 2, p.r * 2, p.r); ctx.restore();
    }
    if (alive) requestAnimationFrame(step); else ctx.clearRect(0, 0, canvas.width, canvas.height);
  })();
}

// ---------- alert queue
const Q = [];
let busy = false;
function queueAlert(ev) { Q.push(ev); if (!busy) nextAlert(); }
function alertHTML(ev) {
  const av = ev.avatar ? `<img class="avatar" style="width:96px;height:96px" src="${esc(ev.avatar)}">` : "";
  switch (ev.type) {
    case "sub": return { icon: "🔔", cls: "", html: `<div class="kind">New Subscriber</div><div class="who">${esc(ev.name)}</div><div class="note">${esc(T("sub_note", "Welcome to the family! 🔥"))}</div>`, av, ms: 6500 };
    case "member": return { icon: "👑", cls: "tier3", html: `<div class="kind">New Member</div><div class="who">${esc(ev.name)}</div><div class="note">${esc(ev.level)}</div>`, av, ms: 7000 };
    case "likes": return { icon: "👍", cls: "", html: `<div class="kind">Like Goal</div><div class="who">${esc(ev.count)} Likes!</div><div class="note">${esc(T("like_note", "Thank you all - keep the likes coming! ❤️"))}</div>`, av: "", ms: 5000 };
    case "sticker": return { icon: "✨", cls: "tier" + (ev.tier || 2), html: `<div class="kind">Super Sticker</div><div class="who">${esc(ev.name)}<span class="amount">${esc(ev.amount)}</span></div>`, av, ms: 8000 };
    default: return { icon: "💸", cls: "tier" + (ev.tier || 3), html: `<div class="kind">Super Chat</div><div class="who">${esc(ev.name)}<span class="amount">${esc(ev.amount)}</span></div>${ev.message ? `<div class="note">“${esc(ev.message)}”</div>` : ""}`, av, ms: 7000 + Math.min(6000, (ev.message || "").length * 60) };
  }
}
function nextAlert() {
  const stage = $("#alert-stage");
  const ev = Q.shift();
  if (!ev || !stage) { busy = false; return; }
  busy = true;
  const a = alertHTML(ev);
  const el = document.createElement("div");
  el.className = "alert glow " + a.cls;
  el.innerHTML = `<span class="ring"></span><span class="ring"></span><span class="ring"></span><div class="icon">${a.icon}</div>${a.av}<div>${a.html}</div>`;
  stage.appendChild(el);
  (SOUNDS[ev.type] || SOUNDS.sub)();
  const fx = $("#fx");
  if (fx) {
    const r = stage.getBoundingClientRect();
    const big = ev.type === "superchat" || ev.type === "sticker" || ev.type === "member";
    setTimeout(() => burst(fx, r.left + r.width / 2, r.top + r.height / 2, big ? 180 : 80), 250);
    if (big) setTimeout(() => burst(fx, r.left + 120, r.top + 80, 90), 900);
  }
  setTimeout(() => { el.classList.add("leave"); setTimeout(() => { el.remove(); nextAlert(); }, 520); }, a.ms);
}

// ---------- chat list
function addChat(box, ev, keep = 7, ttl = 60000) {
  if (!box) return;
  const d = document.createElement("div");
  d.className = "msg" + (ev.owner ? " owner" : ev.mod ? " mod" : ev.member ? " member" : "");
  d.innerHTML = `<b>${esc(ev.name)}</b>${esc(ev.text)}`;
  box.appendChild(d);
  while (box.children.length > keep) box.firstChild.remove();
  setTimeout(() => { d.classList.add("out"); setTimeout(() => d.remove(), 650); }, ttl);
}

// ---------- number roll animation
function roll(el, to) {
  if (!el) return;
  const from = Number(el.dataset.v || 0); to = Number(to || 0); el.dataset.v = to;
  const t0 = performance.now();
  (function f(t) { const k = Math.min(1, (t - t0) / 1200); el.textContent = Math.round(from + (to - from) * (1 - Math.pow(1 - k, 3))).toLocaleString(); if (k < 1) requestAnimationFrame(f); })(t0);
}

function sizeCanvas(c) { c.width = 1920; c.height = 1080; }
window.addEventListener("load", connect);
