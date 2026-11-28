/*
 * Metal-human intro + video background.
 *
 * 1. On open, thousands of tiny chrome slivers drift in from all around the screen and are pulled together
 *    until they form the metal human. The slivers are sampled from the first frame of the video
 *    (assets/human-points.js), so what they build is the same picture the video starts with.
 * 2. A light sweep runs across the finished figure, then the real video fades in underneath while the
 *    slivers fade out, and the page content fades up. The video then loops as the page background.
 *
 * The video box is positioned by layout() below; the slivers are mapped through the same box, so the
 * hand-over from particles to video is seamless. Skip: click, tap, Esc, Enter, Space or the Skip button.
 */
(function () {
  'use strict';

  var root = document.documentElement;
  var video = document.getElementById('bgVideo');
  var canvas = document.getElementById('introCanvas');
  var skipBtn = document.getElementById('introSkip');
  var P = window.HUMAN_POINTS;

  var introOn = root.classList.contains('intro-on');
  var CENTER_U = 0.482; // horizontal centre of the figure inside the video frame

  // ---- timeline (seconds) ----
  var T_LAND = 3.1;       // last sliver lands
  var T_SWEEP = 2.9;      // light sweep starts
  var SWEEP_LEN = 1.0;
  var T_HANDOVER = 3.35;  // video fades in / slivers fade out
  var T_REVEAL = 3.75;    // page content fades up

  // ---------------------------------------------------------------- layout
  var box = { x: 0, y: 0, w: 1, h: 1 };

  function layout() {
    var vw = window.innerWidth, vh = window.innerHeight;
    var ratio = P ? P.w / P.h : 1440 / 1076;
    var w, h, x, y;
    if (vw / vh >= 1) {            // landscape: figure on the right, text stays readable on the left
      h = vh * 0.92; w = h * ratio;
      x = 0.76 * vw - CENTER_U * w; y = vh - h; // sits on the bottom edge, below the headline
    } else {                       // portrait: figure centred near the top, fades out toward the bottom
      w = vw * 1.45; h = w / ratio;
      var maxH = vh * 0.7;
      if (h > maxH) { h = maxH; w = h * ratio; }
      x = 0.5 * vw - CENTER_U * w; y = vh * 0.04;
    }
    box.x = x; box.y = y; box.w = w; box.h = h;
    video.style.left = x + 'px';
    video.style.top = y + 'px';
    video.style.width = w + 'px';
    video.style.height = h + 'px';
  }

  function playVideo() {
    var pr;
    try { video.currentTime = 0; pr = video.play(); } catch (e) { return; }
    if (pr && pr.catch) {
      pr.catch(function () {
        // autoplay blocked (e.g. low-power mode): the poster frame stays, retry on first touch
        var retry = function () { video.play().catch(function () {}); };
        window.addEventListener('pointerdown', retry, { once: true });
      });
    }
  }

  function showVideo(play) {
    video.classList.add('on');
    if (play) playVideo();
  }

  var resizeQueued = false;
  window.addEventListener('resize', function () {
    if (resizeQueued) return;
    resizeQueued = true;
    requestAnimationFrame(function () {
      resizeQueued = false;
      layout();
      if (sim) sim.resize();
    });
  });

  var sim = null;

  // fade the figure back as the page scrolls so content below the hero stays readable
  var stageEl = document.getElementById('stage');
  var dimQueued = false;
  function updateDim() {
    dimQueued = false;
    var d = Math.min(0.6, Math.max(0, window.scrollY / (window.innerHeight * 0.9)) * 0.6);
    stageEl.style.setProperty('--dim', d.toFixed(3));
  }
  window.addEventListener('scroll', function () {
    if (dimQueued) return;
    dimQueued = true;
    requestAnimationFrame(updateDim);
  }, { passive: true });
  updateDim();

  // ---------------------------------------------------------------- no intro (reduced motion / ?nointro / failure)
  function noIntro() {
    root.classList.remove('intro-on');
    canvas.style.display = 'none';
    skipBtn.classList.add('gone');
    video.style.transition = 'none';
    var reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
    showVideo(!reduce); // reduced motion: the still poster frame only, no moving background
  }

  layout();

  if (!introOn || !P || !P.data) { noIntro(); return; }

  try {
    startIntro();
  } catch (err) {
    if (window.console) console.error('[intro] failed, showing page directly', err);
    sim = null;
    noIntro();
  }

  // ---------------------------------------------------------------- intro
  function startIntro() {
    var vw0 = window.innerWidth, vh0 = window.innerHeight;
    var small = Math.min(vw0, vh0) < 600 || (navigator.hardwareConcurrency || 8) <= 4;
    var N = small ? Math.min(P.n, 9000) : P.n;
    var dpr = Math.min(window.devicePixelRatio || 1, small ? 1.5 : 2);
    var ctx = canvas.getContext('2d');

    // deterministic random so every visit builds the same figure
    var seed = 20261129;
    function rnd() {
      seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
      var t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    }

    // decode points: 5 bytes each = u16 u, u16 v, u8 palette index
    var bin = atob(P.data);
    var U = new Float32Array(N), V = new Float32Array(N), C = new Uint8Array(N);
    for (var i = 0; i < N; i++) {
      var o = i * 5;
      U[i] = (bin.charCodeAt(o) | (bin.charCodeAt(o + 1) << 8)) / 65535;
      V[i] = (bin.charCodeAt(o + 2) | (bin.charCodeAt(o + 3) << 8)) / 65535;
      C[i] = bin.charCodeAt(o + 4);
    }

    var pal = P.palette.map(function (c) { return 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')'; });
    var groups = pal.map(function () { return []; });
    for (i = 0; i < N; i++) groups[C[i]].push(i);
    groups = groups.map(function (g) { return Int32Array.from(g); });

    // per-sliver constants
    var ang = new Float32Array(N), rad = new Float32Array(N), curve = new Float32Array(N);
    var delay = new Float32Array(N), dur = new Float32Array(N), lenR = new Float32Array(N), phase = new Float32Array(N);
    for (i = 0; i < N; i++) {
      ang[i] = rnd() * Math.PI * 2;
      rad[i] = 0.22 + 0.78 * Math.pow(rnd(), 0.65);
      curve[i] = (rnd() - 0.5) * 0.7;
      // head forms first, body fills in after; plenty of randomness so it reads as dust being pulled in
      delay[i] = (0.62 * rnd() + 0.38 * V[i]) * 0.95;
      dur[i] = 1.55 + rnd() * 0.55;
      lenR[i] = rnd();
      phase[i] = rnd() * 6.2832;
    }

    var tx = new Float32Array(N), ty = new Float32Array(N), sx = new Float32Array(N), sy = new Float32Array(N);
    var proj = new Float32Array(N);
    var X = new Float32Array(N), Y = new Float32Array(N);
    var SW = Math.cos(-0.5), SH = Math.sin(-0.5); // sweep direction
    var vw = 0, vh = 0, sc = 1;

    function place() {
      vw = window.innerWidth; vh = window.innerHeight;
      canvas.width = Math.round(vw * dpr); canvas.height = Math.round(vh * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      sc = Math.max(0.6, box.w / (P.w || 1440));
      var cx = box.x + CENTER_U * box.w, cy = box.y + 0.62 * box.h;
      var rmax = 0.62 * Math.hypot(vw, vh);
      for (var k = 0; k < N; k++) {
        tx[k] = box.x + U[k] * box.w;
        ty[k] = box.y + V[k] * box.h;
        sx[k] = cx + Math.cos(ang[k]) * rad[k] * rmax;
        sy[k] = cy + Math.sin(ang[k]) * rad[k] * rmax * 0.8;
        proj[k] = U[k] * SW + V[k] * SH;
      }
    }
    place();

    var t0 = 0, raf = 0, finishing = false, handedOver = false, revealed = false, stopped = false;
    var holdT = -1; // when set, the animation time is frozen at this value (skip)

    function clamp01(v) { return v < 0 ? 0 : v > 1 ? 1 : v; }

    function draw(t) {
      ctx.clearRect(0, 0, vw, vh);
      var fade = clamp01(t / 0.8);
      var pull = clamp01((t - 0.5) / (T_LAND - 0.5));
      ctx.globalAlpha = fade * (0.55 + 0.45 * pull);

      // positions
      for (var k = 0; k < N; k++) {
        var p = (t - delay[k]) / dur[k];
        p = p < 0 ? 0 : p > 1 ? 1 : p;
        var e = 1 - Math.pow(1 - p, 3);
        var dx = tx[k] - sx[k], dy = ty[k] - sy[k];
        var bend = curve[k] * 4 * e * (1 - e);
        var drift = (1 - e) * 5;
        X[k] = sx[k] + dx * e - dy * bend + Math.sin(t * 0.9 + phase[k]) * drift;
        Y[k] = sy[k] + dy * e + dx * bend + Math.cos(t * 0.7 + phase[k] * 1.3) * drift;
      }

      // slivers, grouped by colour so fillStyle changes only ~28 times a frame
      var th = Math.max(1, 1.15 * sc);
      for (var g = 0; g < groups.length; g++) {
        var idx = groups[g];
        if (!idx.length) continue;
        ctx.fillStyle = pal[g];
        for (var j = 0; j < idx.length; j++) {
          var m = idx[j];
          var l = (3 + lenR[m] * 6) * sc;
          ctx.fillRect(X[m] - l * 0.5, Y[m], l, th);
        }
      }

      // light sweep across the finished figure
      var s = (t - T_SWEEP) / SWEEP_LEN;
      if (s > 0 && s < 1) {
        var c = -0.5 + s * 1.9, bw = 0.13;
        ctx.globalAlpha = 1;
        for (k = 0; k < N; k++) {
          var d = Math.abs(proj[k] - c);
          if (d < bw) {
            ctx.fillStyle = 'rgba(255,255,255,' + (0.7 * (1 - d / bw)).toFixed(2) + ')';
            var l2 = (3 + lenR[k] * 6) * sc;
            ctx.fillRect(X[k] - l2 * 0.5, Y[k], l2, th);
          }
        }
      }
    }

    function handOver(fast) {
      if (handedOver) return;
      handedOver = true;
      if (fast) { video.style.transitionDuration = '.45s'; canvas.style.transitionDuration = '.45s'; }
      showVideo(true);
      canvas.classList.add('out');
    }

    function reveal(fast) {
      if (revealed) return;
      revealed = true;
      root.classList.remove('intro-on');
      skipBtn.classList.remove('show');
      skipBtn.classList.add('gone');
      var wait = fast ? 700 : 1500;
      setTimeout(stop, wait);
    }

    function stop() {
      if (stopped) return;
      stopped = true;
      cancelAnimationFrame(raf);
      canvas.style.display = 'none';
      sim = null;
      detach();
    }

    function skip() {
      if (finishing) return;
      finishing = true;
      // freeze on the fully built figure (past the light sweep) and dissolve it into the video
      holdT = Math.max(T_SWEEP + SWEEP_LEN, t0 ? (performance.now() - t0) / 1000 : 0);
      handOver(true);
      reveal(true);
    }

    function onKey(ev) {
      if (ev.key === 'Escape' || ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); skip(); }
    }
    function onPointer() { skip(); }
    function detach() {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointer);
      skipBtn.removeEventListener('click', skip);
    }
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    skipBtn.addEventListener('click', skip);

    function tick(now) {
      if (stopped) return;
      if (!t0) t0 = now;
      var t = holdT >= 0 ? holdT : (now - t0) / 1000;
      if (holdT < 0) {
        if (t >= T_HANDOVER) handOver(false);
        if (t >= T_REVEAL) reveal(false);
      }
      draw(t);
      raf = requestAnimationFrame(tick);
    }

    sim = { resize: function () { if (!stopped) place(); } };
    setTimeout(function () { if (!stopped && !finishing) skipBtn.classList.add('show'); }, 500);
    raf = requestAnimationFrame(tick);
  }
})();
