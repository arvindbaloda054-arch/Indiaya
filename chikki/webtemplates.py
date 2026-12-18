"""Web, PWA and React templates for Chikki's Autonomous Project Builder."""

WEBGAME_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<div id="hud">
  <div class="brand">__TITLE__</div>
  <div class="stats">
    <span>SCORE <b id="score">0</b></span>
    <span>LIVES <b id="lives">3</b></span>
    <span>WAVE <b id="wave">1</b></span>
  </div>
</div>
<canvas id="game" width="900" height="600"></canvas>
<div id="overlay" class="overlay">
  <h1>__TITLE__</h1>
  <p>Move with mouse, touch, arrow keys or A/D. Survive the neon storm, Boss.</p>
  <button id="start">START GAME</button>
</div>
<script src="game.js"></script>
</body>
</html>
'''

WEBGAME_CSS = r'''*{box-sizing:border-box}
html,body{margin:0;height:100%;background:#04070d;color:#d7f6ff;font-family:'Segoe UI',system-ui,monospace;overflow:hidden}
#hud{position:fixed;top:0;left:0;right:0;display:flex;justify-content:space-between;align-items:center;padding:12px 18px;background:linear-gradient(180deg,rgba(4,10,18,.95),rgba(4,10,18,0));z-index:5;pointer-events:none}
.brand{font-weight:700;letter-spacing:3px;color:#00e5ff;text-transform:uppercase}
.stats{display:flex;gap:16px;font-size:13px;letter-spacing:1px;color:#7fa9c4}
.stats b{color:#ffb000;margin-left:4px}
#game{display:block;width:100vw;height:100vh;background:#060b14;touch-action:none}
.overlay{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;background:rgba(3,7,13,.86);z-index:10;text-align:center;padding:24px}
.overlay.hidden{display:none}
.overlay h1{color:#00e5ff;letter-spacing:5px;text-transform:uppercase;font-size:clamp(26px,6vw,52px);margin:0 0 12px}
.overlay p{color:#8fb7cf;max-width:520px;line-height:1.6}
button{background:#062234;color:#00e5ff;border:1px solid #00e5ff;border-radius:10px;padding:14px 30px;font-size:16px;font-weight:700;letter-spacing:2px;cursor:pointer;margin-top:14px}
button:hover{background:#0a3550}
'''

WEBGAME_JS = r'''/* __TITLE__ — HTML5 canvas arcade shooter */
(function () {
  var canvas = document.getElementById('game');
  var ctx = canvas.getContext('2d');
  var overlay = document.getElementById('overlay');
  var startBtn = document.getElementById('start');
  var scoreEl = document.getElementById('score');
  var livesEl = document.getElementById('lives');
  var waveEl = document.getElementById('wave');
  var state = null;
  var keys = {};
  var pointerX = null;
  var running = false;
  var lastTime = 0;

  function reset() {
    state = {
      W: canvas.width, H: canvas.height,
      player: { x: canvas.width / 2, y: canvas.height - 54, w: 44, h: 26, speed: 430 },
      bullets: [], enemies: [], particles: [], stars: [],
      dir: 1, wave: 1, score: 0, lives: 3, fire: 0, gameOver: false
    };
    for (var i = 0; i < 90; i++) {
      state.stars.push({ x: Math.random() * state.W, y: Math.random() * state.H,
                         s: 20 + Math.random() * 90, r: 1 + Math.random() * 1.6 });
    }
    spawnWave();
    syncHud();
  }

  function spawnWave() {
    var count = Math.min(24, 9 + state.wave * 3);
    state.enemies = [];
    for (var i = 0; i < count; i++) {
      state.enemies.push({ x: 60 + (i % 8) * 92, y: 70 + Math.floor(i / 8) * 58, w: 42, h: 30 });
    }
    state.dir = 1;
  }

  function syncHud() {
    scoreEl.textContent = state.score;
    livesEl.textContent = state.lives;
    waveEl.textContent = state.wave;
  }

  function fire() {
    if (state.gameOver) { return; }
    state.bullets.push({ x: state.player.x + state.player.w / 2 - 2, y: state.player.y, w: 4, h: 14 });
  }

  function boom(x, y, color) {
    for (var i = 0; i < 9; i++) {
      var a = Math.random() * Math.PI * 2;
      var sp = 60 + Math.random() * 180;
      state.particles.push({ x: x, y: y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp,
                             life: 0.45 + Math.random() * 0.3, color: color });
    }
  }

  function overlap(a, b) {
    return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
  }

  function update(dt) {
    var p = state.player;
    var d = 0;
    if (keys.ArrowLeft || keys.KeyA) { d -= 1; }
    if (keys.ArrowRight || keys.KeyD) { d += 1; }
    p.x += d * p.speed * dt;
    if (pointerX !== null) {
      p.x += (pointerX - (p.x + p.w / 2)) * Math.min(1, dt * 10);
    }
    p.x = Math.max(0, Math.min(state.W - p.w, p.x));

    for (var i = 0; i < state.stars.length; i++) {
      var st = state.stars[i];
      st.y += st.s * dt;
      if (st.y > state.H) { st.y = -2; st.x = Math.random() * state.W; }
    }

    state.fire -= dt;
    if (state.fire <= 0) { fire(); state.fire = 0.22; }

    for (var b = state.bullets.length - 1; b >= 0; b--) {
      var bu = state.bullets[b];
      bu.y -= 620 * dt;
      if (bu.y + bu.h < 0) { state.bullets.splice(b, 1); continue; }
      for (var e = state.enemies.length - 1; e >= 0; e--) {
        if (overlap(bu, state.enemies[e])) {
          var en = state.enemies[e];
          boom(en.x + en.w / 2, en.y + en.h / 2, '#ffb000');
          state.enemies.splice(e, 1);
          state.bullets.splice(b, 1);
          state.score += 1;
          break;
        }
      }
    }

    var speed = 55 + Math.min(120, state.score * 3);
    var hitWall = false;
    for (var k = 0; k < state.enemies.length; k++) {
      var en2 = state.enemies[k];
      en2.x += state.dir * speed * dt;
      if (en2.x <= 0 || en2.x + en2.w >= state.W) { hitWall = true; }
    }
    if (hitWall) {
      state.dir *= -1;
      for (var m = 0; m < state.enemies.length; m++) { state.enemies[m].y += 18; }
    }

    for (var n = state.enemies.length - 1; n >= 0; n--) {
      var enemy = state.enemies[n];
      if (enemy.y + enemy.h >= state.H - 50) {
        boom(enemy.x + 20, enemy.y + 15, '#ff3848');
        state.enemies.splice(n, 1);
        state.lives -= 1;
        if (state.lives <= 0) { state.gameOver = true; running = false; showOverlay(true); break; }
      }
    }
    if (!state.enemies.length && !state.gameOver) {
      state.wave += 1;
      spawnWave();
    }

    for (var q = state.particles.length - 1; q >= 0; q--) {
      var pt = state.particles[q];
      pt.x += pt.vx * dt;
      pt.y += pt.vy * dt;
      pt.life -= dt;
      if (pt.life <= 0) { state.particles.splice(q, 1); }
    }
    syncHud();
  }

  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
    ctx.fill();
  }

  function draw() {
    var W = state.W, H = state.H;
    ctx.fillStyle = '#050914';
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = '#8fd0ff';
    for (var i = 0; i < state.stars.length; i++) {
      var st = state.stars[i];
      ctx.globalAlpha = 0.25 + (st.r - 1) * 0.4;
      ctx.fillRect(st.x, st.y, st.r, st.r * 2);
    }
    ctx.globalAlpha = 1;
    for (var e = 0; e < state.enemies.length; e++) {
      var en = state.enemies[e];
      ctx.fillStyle = '#ff566e';
      roundRect(en.x, en.y, en.w, en.h, 7);
      ctx.fillStyle = '#ffd08a';
      roundRect(en.x + 12, en.y + 9, 18, 8, 3);
    }
    ctx.fillStyle = '#00ffdc';
    for (var b = 0; b < state.bullets.length; b++) {
      var bu = state.bullets[b];
      ctx.fillRect(bu.x, bu.y, bu.w, bu.h);
    }
    for (var q = 0; q < state.particles.length; q++) {
      var pt = state.particles[q];
      ctx.globalAlpha = Math.max(0, pt.life);
      ctx.fillStyle = pt.color;
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, 3, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    var p = state.player;
    ctx.fillStyle = 'rgba(0,229,255,.35)';
    ctx.beginPath();
    ctx.moveTo(p.x + p.w / 2, p.y + p.h);
    ctx.lineTo(p.x - 8, p.y + p.h + 22);
    ctx.lineTo(p.x + p.w + 8, p.y + p.h + 22);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = '#00e5ff';
    ctx.beginPath();
    ctx.moveTo(p.x + p.w / 2, p.y);
    ctx.lineTo(p.x, p.y + p.h);
    ctx.lineTo(p.x + p.w / 2, p.y + p.h - 8);
    ctx.lineTo(p.x + p.w, p.y + p.h);
    ctx.closePath();
    ctx.fill();
  }

  function showOverlay(gameOver) {
    overlay.classList.remove('hidden');
    overlay.querySelector('h1').textContent = gameOver ? 'GAME OVER — SCORE ' + state.score : '__TITLE__';
    overlay.querySelector('p').textContent = gameOver
      ? 'Wave ' + state.wave + ', score ' + state.score + '. Hit restart and take revenge, Boss.'
      : 'Move with mouse, touch, arrow keys or A/D. Survive the neon storm, Boss.';
    startBtn.textContent = gameOver ? 'RESTART' : 'START GAME';
  }

  function start() {
    overlay.classList.add('hidden');
    if (!state || state.gameOver) { reset(); }
    running = true;
    lastTime = performance.now();
    requestAnimationFrame(frame);
  }

  function frame(now) {
    if (!running) { return; }
    var dt = Math.min(0.05, (now - lastTime) / 1000);
    lastTime = now;
    update(dt);
    draw();
    requestAnimationFrame(frame);
  }

  window.addEventListener('keydown', function (ev) {
    keys[ev.code] = true;
    if (ev.code === 'Space') { ev.preventDefault(); if (!running) { start(); } }
    if (ev.code === 'KeyP' && running) {
      running = false;
      overlay.classList.remove('hidden');
      overlay.querySelector('h1').textContent = 'PAUSED';
      startBtn.textContent = 'RESUME';
    }
  });
  window.addEventListener('keyup', function (ev) { keys[ev.code] = false; });

  function movePointer(clientX) {
    var rect = canvas.getBoundingClientRect();
    pointerX = (clientX - rect.left) * (canvas.width / rect.width);
  }
  canvas.addEventListener('mousemove', function (ev) { movePointer(ev.clientX); });
  canvas.addEventListener('mouseleave', function () { pointerX = null; });
  canvas.addEventListener('touchmove', function (ev) {
    if (ev.touches.length) { movePointer(ev.touches[0].clientX); ev.preventDefault(); }
  }, { passive: false });
  canvas.addEventListener('touchstart', function (ev) {
    if (ev.touches.length) { movePointer(ev.touches[0].clientX); }
    if (!running) { start(); }
  }, { passive: true });

  startBtn.addEventListener('click', start);
  reset();
  draw();
})();
'''

WEBGAME_README = """# __TITLE__

HTML5 Canvas arcade shooter generated by Chikki AI Assistant.

## Run
Open `index.html` in any modern browser, or serve the folder:
```
python3 -m http.server 8000
```
Controls: mouse/touch or A/D/arrows to move, bullets fire automatically, P pauses.
"""

WEBTHREE_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<div id="hud"><span class="brand">__TITLE__</span><span>SCORE <b id="score">0</b></span></div>
<div id="overlay"><h1>__TITLE__</h1><p id="msg">Booting 3D engine...</p></div>
<script src="main.js"></script>
</body>
</html>
'''

WEBTHREE_CSS = r'''html,body{margin:0;height:100%;overflow:hidden;background:#04070d;color:#d7f6ff;font-family:'Segoe UI',system-ui,monospace}
canvas{display:block}
#hud{position:fixed;top:0;left:0;right:0;display:flex;justify-content:space-between;padding:14px 18px;letter-spacing:2px;font-size:13px;color:#8fb7cf;pointer-events:none;z-index:5}
.brand{color:#00e5ff;font-weight:700;text-transform:uppercase}
#hud b{color:#ffb000;margin-left:4px}
#overlay{position:fixed;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:24px;background:rgba(3,7,13,.8);z-index:10}
#overlay.hidden{display:none}
#overlay h1{color:#00e5ff;letter-spacing:4px;text-transform:uppercase;margin:0 0 10px}
#overlay p{color:#8fb7cf;max-width:520px;line-height:1.6}
'''

WEBTHREE_JS = r'''/* __TITLE__ — Three.js 3D collect-em-up */
(function () {
  var overlay = document.getElementById('overlay');
  var msg = document.getElementById('msg');
  var scoreEl = document.getElementById('score');

  async function boot() {
    var THREE;
    try {
      THREE = await import('https://unpkg.com/three@0.160.0/build/three.module.js');
    } catch (err) {
      msg.textContent = '3D engine needs internet once to load three.js from CDN, Boss. Reload when online.';
      return;
    }
    run(THREE);
  }

  function run(THREE) {
    var scene = new THREE.Scene();
    scene.background = new THREE.Color(0x04070d);
    scene.fog = new THREE.FogExp2(0x04070d, 0.035);

    var camera = new THREE.PerspectiveCamera(60, window.innerWidth / window.innerHeight, 0.1, 200);
    camera.position.set(0, 5, 11);

    var renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(window.innerWidth, window.innerHeight);
    document.body.appendChild(renderer.domElement);

    scene.add(new THREE.AmbientLight(0x6699cc, 1.2));
    var key = new THREE.DirectionalLight(0x00e5ff, 2.2);
    key.position.set(6, 10, 8);
    scene.add(key);
    var warm = new THREE.PointLight(0xffb000, 30, 30);
    warm.position.set(-5, 3, 4);
    scene.add(warm);

    var player = new THREE.Mesh(
      new THREE.TorusKnotGeometry(1.0, 0.30, 120, 16),
      new THREE.MeshStandardMaterial({ color: 0x00e5ff, roughness: 0.25, metalness: 0.85, emissive: 0x004455 })
    );
    player.position.set(0, 2.2, 0);
    scene.add(player);

    var grid = new THREE.GridHelper(60, 40, 0x0d4a66, 0x0a2233);
    grid.position.y = -3.2;
    scene.add(grid);

    var cubes = [];
    var colors = [0xff5c78, 0xffb000, 0x00e0cc, 0xb46bff];

    function spawnCube() {
      var mesh = new THREE.Mesh(
        new THREE.BoxGeometry(0.8, 0.8, 0.8),
        new THREE.MeshStandardMaterial({
          color: colors[Math.floor(Math.random() * colors.length)],
          roughness: 0.3, metalness: 0.5, emissive: 0x111111
        })
      );
      mesh.position.set((Math.random() - 0.5) * 16, -1.6 + Math.random() * 4, -6 - Math.random() * 20);
      mesh.userData.spin = 0.5 + Math.random() * 1.5;
      scene.add(mesh);
      cubes.push(mesh);
    }
    for (var i = 0; i < 18; i++) { spawnCube(); }

    var score = 0;
    var target = new THREE.Vector2(0, 2.2);
    var clock = new THREE.Clock();
    var raycaster = new THREE.Raycaster();
    var pointer = new THREE.Vector2();
    overlay.classList.add('hidden');

    window.addEventListener('resize', function () {
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(window.innerWidth, window.innerHeight);
    });
    window.addEventListener('pointermove', function (ev) {
      pointer.x = (ev.clientX / window.innerWidth) * 2 - 1;
      pointer.y = -(ev.clientY / window.innerHeight) * 2 + 1;
      target.x = pointer.x * 7;
      target.y = 1.2 + pointer.y * 4;
    });
    window.addEventListener('pointerdown', function () {
      raycaster.setFromCamera(pointer, camera);
      var hits = raycaster.intersectObjects(cubes);
      if (hits.length) {
        var hit = hits[0].object;
        scene.remove(hit);
        cubes.splice(cubes.indexOf(hit), 1);
        score += 1;
        scoreEl.textContent = score;
        spawnCube();
      }
    });

    function animate() {
      requestAnimationFrame(animate);
      var dt = Math.min(clock.getDelta(), 0.05);
      var t = clock.elapsedTime;
      player.position.x += (target.x - player.position.x) * Math.min(1, dt * 5);
      player.position.y += (target.y - player.position.y) * Math.min(1, dt * 5);
      player.rotation.x += dt * 0.7;
      player.rotation.y += dt * 1.1;
      for (var c = 0; c < cubes.length; c++) {
        var cube = cubes[c];
        cube.rotation.x += dt * cube.userData.spin;
        cube.rotation.y += dt * cube.userData.spin * 0.7;
        cube.position.y += Math.sin(t * 1.5 + c) * dt * 0.25;
      }
      camera.lookAt(0, 1.5, -4);
      renderer.render(scene, camera);
    }
    animate();
  }

  boot();
})();
'''

WEBTHREE_README = """# __TITLE__

Three.js 3D collect-em-up generated by Chikki AI Assistant.

## Run
Open `index.html` or serve the folder with `python3 -m http.server 8000`.
Move the pointer to fly the torus knot; click glowing cubes to collect them.
Note: three.js is loaded once from the unpkg CDN, so the first load needs internet.
"""

WEBAPP_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#06101d">
<title>__TITLE__</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<header>
  <div class="logo">__TITLE__</div>
  <div class="meta" id="date"></div>
</header>
<main>
  <section class="hero">
    <h1>Command your day, Boss.</h1>
    <p>Lightweight offline workspace that saves everything in your browser.</p>
    <div class="stats">
      <div><b id="stat-total">0</b><span>TASKS</span></div>
      <div><b id="stat-done">0</b><span>DONE</span></div>
      <div><b id="stat-open">0</b><span>OPEN</span></div>
    </div>
  </section>
  <section class="panel">
    <form id="task-form">
      <input id="task-input" type="text" maxlength="160" placeholder="Add a task and press Enter..." autocomplete="off">
      <button type="submit">ADD</button>
    </form>
    <div class="filters">
      <button class="filter active" data-filter="all">ALL</button>
      <button class="filter" data-filter="open">OPEN</button>
      <button class="filter" data-filter="done">DONE</button>
      <button id="clear-done" class="danger">CLEAR DONE</button>
    </div>
    <ul id="task-list"></ul>
    <p id="empty" class="empty">No tasks yet. Add your first mission above.</p>
  </section>
</main>
<footer>__TITLE__ · built autonomously by Chikki AI Assistant · offline-first</footer>
<script src="app.js"></script>
</body>
</html>
'''

WEBAPP_CSS = r'''*{box-sizing:border-box}
:root{--bg:#040912;--panel:#0a1424;--line:#15364f;--cyan:#00e5ff;--teal:#00e0cc;--amber:#ffb000;--red:#ff5566;--muted:#6f93ad;--text:#dbf6ff}
html,body{margin:0;min-height:100%;background:radial-gradient(circle at 50% -10%,#0a2638 0%,var(--bg) 55%);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif}
body{padding:20px;max-width:820px;margin:0 auto}
header{display:flex;justify-content:space-between;align-items:center;margin-bottom:26px}
.logo{font-size:18px;font-weight:800;letter-spacing:3px;color:var(--cyan);text-transform:uppercase}
.meta{font-size:12px;color:var(--muted);letter-spacing:1.5px}
.hero{margin-bottom:22px}
.hero h1{font-size:clamp(26px,5vw,40px);margin:0 0 8px;color:#eafaff}
.hero p{color:var(--muted);margin:0 0 18px;line-height:1.5}
.stats{display:flex;gap:10px}
.stats div{flex:1;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px;text-align:center}
.stats b{display:block;font-size:24px;color:var(--cyan)}
.stats span{font-size:10px;letter-spacing:2px;color:var(--muted)}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;box-shadow:0 0 30px rgba(0,229,255,.06)}
form{display:flex;gap:8px}
input[type=text]{flex:1;background:#040b14;color:var(--text);border:1px solid var(--line);border-radius:9px;padding:13px 14px;font-family:inherit;font-size:15px;outline:none}
input[type=text]:focus{border-color:var(--cyan);box-shadow:0 0 0 2px rgba(0,229,255,.14)}
button{background:#062234;color:var(--cyan);border:1px solid var(--cyan);border-radius:9px;padding:12px 16px;font-family:inherit;font-weight:700;letter-spacing:1px;cursor:pointer}
button:hover{background:#0a3550}
button.danger{color:var(--red);border-color:var(--red);background:#1e0609}
.filters{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}
.filter{padding:8px 12px;font-size:11px;background:transparent;border-color:var(--line);color:var(--muted)}
.filter.active{color:var(--cyan);border-color:var(--cyan);background:#062234}
#clear-done{margin-left:auto;padding:8px 12px;font-size:11px}
ul{list-style:none;margin:0;padding:0}
li{display:flex;align-items:center;gap:12px;padding:12px 4px;border-bottom:1px solid rgba(21,54,79,.6)}
li:last-child{border-bottom:none}
li input[type=checkbox]{width:20px;height:20px;accent-color:var(--teal)}
li .text{flex:1;line-height:1.4;word-break:break-word}
li.done .text{text-decoration:line-through;color:var(--muted)}
li button{padding:6px 10px;font-size:11px;color:var(--red);border-color:var(--red);background:#1e0609}
.empty{color:var(--muted);text-align:center;padding:22px 0 8px;margin:0}
footer{text-align:center;color:var(--muted);font-size:10px;letter-spacing:1.5px;margin-top:24px}
@media (max-width:520px){form{flex-direction:column}.stats{gap:6px}.stats b{font-size:20px}}
'''

WEBAPP_JS = r'''/* __TITLE__ — offline-first task workstation */
(function () {
  var STORAGE_KEY = 'chikki_tasks_v1';
  var form = document.getElementById('task-form');
  var input = document.getElementById('task-input');
  var list = document.getElementById('task-list');
  var empty = document.getElementById('empty');
  var dateEl = document.getElementById('date');
  var statTotal = document.getElementById('stat-total');
  var statDone = document.getElementById('stat-done');
  var statOpen = document.getElementById('stat-open');
  var filter = 'all';
  var tasks = load();

  function load() {
    try {
      var raw = localStorage.getItem(STORAGE_KEY);
      var data = raw ? JSON.parse(raw) : [];
      return Array.isArray(data) ? data : [];
    } catch (e) {
      return [];
    }
  }
  function save() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(tasks)); } catch (e) {}
  }
  function uid() {
    return 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  }
  function render() {
    list.innerHTML = '';
    var visible = tasks.filter(function (t) {
      if (filter === 'open') { return !t.done; }
      if (filter === 'done') { return t.done; }
      return true;
    });
    visible.forEach(function (task) {
      var li = document.createElement('li');
      if (task.done) { li.className = 'done'; }
      var cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = !!task.done;
      cb.setAttribute('aria-label', 'Toggle task');
      cb.addEventListener('change', function () {
        task.done = cb.checked;
        save();
        render();
      });
      var span = document.createElement('span');
      span.className = 'text';
      span.textContent = task.text;
      var del = document.createElement('button');
      del.textContent = 'X';
      del.setAttribute('aria-label', 'Delete task');
      del.addEventListener('click', function () {
        tasks = tasks.filter(function (t) { return t.id !== task.id; });
        save();
        render();
      });
      li.appendChild(cb);
      li.appendChild(span);
      li.appendChild(del);
      list.appendChild(li);
    });
    var done = tasks.filter(function (t) { return t.done; }).length;
    statTotal.textContent = tasks.length;
    statDone.textContent = done;
    statOpen.textContent = tasks.length - done;
    empty.style.display = visible.length ? 'none' : 'block';
    empty.textContent = tasks.length ? 'Nothing in this filter, Boss.' : 'No tasks yet. Add your first mission above.';
  }

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    var text = input.value.trim();
    if (!text) { return; }
    tasks.unshift({ id: uid(), text: text, done: false });
    input.value = '';
    save();
    render();
  });

  document.querySelectorAll('.filter').forEach(function (btn) {
    btn.addEventListener('click', function () {
      filter = btn.getAttribute('data-filter');
      document.querySelectorAll('.filter').forEach(function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      render();
    });
  });

  document.getElementById('clear-done').addEventListener('click', function () {
    tasks = tasks.filter(function (t) { return !t.done; });
    save();
    render();
  });

  if (dateEl) {
    try {
      dateEl.textContent = new Date().toLocaleDateString(undefined, { weekday: 'short', year: 'numeric', month: 'short', day: 'numeric' }).toUpperCase();
    } catch (e) { dateEl.textContent = ''; }
  }
  render();
})();
'''

WEBAPP_README = """# __TITLE__

Offline-first task manager generated by Chikki AI Assistant.

## Run
Open `index.html` directly, or serve the folder:
```
python3 -m http.server 8000
```
Tasks persist in `localStorage`. No build step, no dependencies.
"""

LANDING_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#060d18">
<title>__TITLE__</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<nav id="nav">
  <span class="logo">__TITLE__</span>
  <div class="links">
    <a href="#features">Features</a>
    <a href="#about">About</a>
    <a href="#contact" class="cta">Get in touch</a>
  </div>
  <button id="menu-btn" aria-label="Menu">&#9776;</button>
</nav>
<header class="hero">
  <div class="hero-inner reveal">
    <span class="badge">NEXT-GEN EXPERIENCE</span>
    <h1>__TITLE__</h1>
    <p>Fast, modern and built to impress. Launch your next chapter with a landing page crafted by Chikki AI Assistant.</p>
    <div class="actions">
      <a href="#features" class="btn primary">Explore</a>
      <a href="#contact" class="btn ghost">Contact</a>
    </div>
  </div>
</header>
<section id="features" class="section">
  <h2 class="reveal">Why choose us</h2>
  <div class="cards">
    <article class="card reveal"><div class="icon">&#9889;</div><h3>Lightning fast</h3><p>Zero dependencies, instant load and smooth 60 FPS animations.</p></article>
    <article class="card reveal"><div class="icon">&#9670;</div><h3>Responsive design</h3><p>Looks sharp on phones, tablets and desktops without extra work.</p></article>
    <article class="card reveal"><div class="icon">&#10022;</div><h3>Built to convert</h3><p>Clear hierarchy, focused calls to action and accessible contrast.</p></article>
  </div>
</section>
<section id="about" class="section alt">
  <div class="about-inner reveal">
    <h2>Designed for people who ship</h2>
    <p>This site was generated in seconds by the Chikki Autonomous Project Builder. Edit the text in <code>index.html</code> and the palette in <code>style.css</code> to make it yours.</p>
    <div class="metrics">
      <div><b>0</b><span>Dependencies</span></div>
      <div><b>100%</b><span>Responsive</span></div>
      <div><b>&lt;5KB</b><span>JavaScript</span></div>
    </div>
  </div>
</section>
<section id="contact" class="section">
  <div class="contact-box reveal">
    <h2>Ready when you are</h2>
    <p>Drop your details and we will get back to you at warp speed.</p>
    <form id="contact-form">
      <input id="name" type="text" placeholder="Your name" required>
      <input id="email" type="email" placeholder="Email address" required>
      <textarea id="message" rows="4" placeholder="Your message" required></textarea>
      <button type="submit" class="btn primary">Send message</button>
      <p id="form-note" class="note"></p>
    </form>
  </div>
</section>
<footer>&copy; <span id="year"></span> __TITLE__ · Generated by Chikki AI Assistant</footer>
<script src="app.js"></script>
</body>
</html>
'''

LANDING_CSS = r'''*{box-sizing:border-box}
:root{--bg:#050b14;--panel:#0b1626;--line:#17364f;--cyan:#00e5ff;--amber:#ffb000;--muted:#7d9ab3;--text:#e3f7ff}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;line-height:1.6}
nav{position:sticky;top:0;z-index:20;display:flex;align-items:center;justify-content:space-between;padding:14px 6vw;background:rgba(5,11,20,.86);backdrop-filter:blur(10px);border-bottom:1px solid var(--line)}
.logo{font-weight:800;letter-spacing:3px;color:var(--cyan);text-transform:uppercase}
.links{display:flex;align-items:center;gap:22px}
.links a{color:var(--text);text-decoration:none;font-size:14px}
.links a:hover{color:var(--cyan)}
.links .cta{border:1px solid var(--cyan);color:var(--cyan);padding:8px 14px;border-radius:8px}
#menu-btn{display:none;background:none;border:1px solid var(--line);color:var(--cyan);border-radius:8px;padding:6px 10px;font-size:18px;cursor:pointer}
.hero{min-height:82vh;display:flex;align-items:center;justify-content:center;text-align:center;padding:60px 6vw;background:radial-gradient(circle at 50% 0%,#0c3550 0%,var(--bg) 62%)}
.hero h1{font-size:clamp(38px,7vw,78px);margin:12px 0;letter-spacing:-1px;background:linear-gradient(90deg,#00e5ff,#00e0cc,#ffb000);-webkit-background-clip:text;background-clip:text;color:transparent}
.hero p{color:var(--muted);max-width:640px;margin:0 auto 26px;font-size:clamp(15px,2vw,19px)}
.badge{display:inline-block;font-size:11px;letter-spacing:3px;color:var(--amber);border:1px solid var(--amber);padding:5px 12px;border-radius:999px}
.actions{display:flex;gap:12px;justify-content:center;flex-wrap:wrap}
.btn{display:inline-block;padding:13px 26px;border-radius:10px;text-decoration:none;font-weight:700;letter-spacing:1px;cursor:pointer;font-family:inherit;font-size:14px;border:1px solid transparent}
.btn.primary{background:var(--cyan);color:#02121a}
.btn.ghost{border-color:var(--cyan);color:var(--cyan);background:transparent}
.section{padding:72px 6vw}
.section.alt{background:#061120;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.section h2{text-align:center;font-size:clamp(24px,4vw,36px);margin:0 0 32px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:18px;max-width:1080px;margin:0 auto}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:24px;transition:transform .25s,border-color .25s}
.card:hover{transform:translateY(-5px);border-color:var(--cyan)}
.card .icon{font-size:24px;color:var(--amber);margin-bottom:10px}
.card h3{margin:0 0 8px;color:#eafaff}
.card p{margin:0;color:var(--muted);font-size:14px}
.about-inner{max-width:820px;margin:0 auto;text-align:center}
.about-inner p{color:var(--muted)}
.about-inner code{color:var(--amber);background:#040a12;padding:2px 6px;border-radius:4px}
.metrics{display:flex;gap:14px;justify-content:center;flex-wrap:wrap;margin-top:28px}
.metrics div{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 26px;min-width:130px}
.metrics b{display:block;font-size:26px;color:var(--cyan)}
.metrics span{font-size:11px;letter-spacing:2px;color:var(--muted);text-transform:uppercase}
.contact-box{max-width:600px;margin:0 auto;text-align:center;background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:28px}
.contact-box form{display:flex;flex-direction:column;gap:12px;margin-top:18px}
.contact-box input,.contact-box textarea{background:#040a12;color:var(--text);border:1px solid var(--line);border-radius:9px;padding:12px 14px;font-family:inherit;font-size:14px;outline:none}
.contact-box input:focus,.contact-box textarea:focus{border-color:var(--cyan)}
.note{color:var(--cyan);font-size:13px;min-height:20px;margin:0}
footer{text-align:center;padding:24px 6vw;color:var(--muted);font-size:12px;border-top:1px solid var(--line)}
.reveal{opacity:0;transform:translateY(18px);transition:opacity .6s ease,transform .6s ease}
.reveal.visible{opacity:1;transform:none}
@media (max-width:720px){
  .links{position:absolute;top:100%;left:0;right:0;flex-direction:column;align-items:flex-start;gap:0;background:#061120;border-bottom:1px solid var(--line);display:none;padding:8px 6vw}
  .links.open{display:flex}
  .links a{padding:12px 0;width:100%}
  #menu-btn{display:block}
}
'''

LANDING_JS = r'''/* __TITLE__ — landing page interactions */
(function () {
  var menuBtn = document.getElementById('menu-btn');
  var links = document.querySelector('.links');
  if (menuBtn && links) {
    menuBtn.addEventListener('click', function () { links.classList.toggle('open'); });
    links.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', function () { links.classList.remove('open'); });
    });
  }
  var year = document.getElementById('year');
  if (year) { year.textContent = new Date().getFullYear(); }

  var revealEls = document.querySelectorAll('.reveal');
  if ('IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('visible');
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12 });
    revealEls.forEach(function (el) { io.observe(el); });
  } else {
    revealEls.forEach(function (el) { el.classList.add('visible'); });
  }

  var form = document.getElementById('contact-form');
  if (form) {
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      var name = (document.getElementById('name').value || 'Boss').trim();
      var note = document.getElementById('form-note');
      note.textContent = 'Thanks ' + name + ', your message is ready. Connect a backend or email service to send it.';
      form.reset();
    });
  }
})();
'''

LANDING_README = """# __TITLE__

Static landing page generated by Chikki AI Assistant.

## Run
Open `index.html` directly or serve the folder with `python3 -m http.server 8000`.
Customize copy in `index.html` and colors in `style.css`. The contact form is front-end only.
"""

PWA_MANIFEST = {
    "name": "__TITLE__",
    "short_name": "__SHORT__",
    "description": "__TITLE__ — offline-first app installable on Android, built by Chikki AI Assistant.",
    "start_url": "./",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait-primary",
    "background_color": "#040912",
    "theme_color": "#06101d",
    "icons": [
        {"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
}

PWA_SW = r'''/* __TITLE__ service worker — cache-first offline shell */
var CACHE_NAME = 'chikki-pwa-v1';
var ASSETS = [
  './', './index.html', './style.css', './app.js', './manifest.json',
  './icons/icon-192.png', './icons/icon-512.png'
];
self.addEventListener('install', function (event) {
  event.waitUntil(caches.open(CACHE_NAME).then(function (cache) {
    return cache.addAll(ASSETS);
  }).then(function () { return self.skipWaiting(); }));
});
self.addEventListener('activate', function (event) {
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE_NAME; })
      .map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});
self.addEventListener('fetch', function (event) {
  if (event.request.method !== 'GET') { return; }
  event.respondWith(caches.match(event.request).then(function (cached) {
    return cached || fetch(event.request).then(function (response) {
      var copy = response.clone();
      caches.open(CACHE_NAME).then(function (cache) { cache.put(event.request, copy); });
      return response;
    }).catch(function () { return caches.match('./index.html'); });
  }));
});
'''

PWA_README = """# __TITLE__

Installable Progressive Web App generated by Chikki AI Assistant.

## Run locally
```
python3 -m http.server 8000
```
Then open the URL on your phone or desktop browser.

## Install on Android
1. Serve this folder over HTTPS or `localhost` (or use a tunnel).
2. Open it in Chrome on Android.
3. Tap the menu -> "Add to Home screen" / "Install app". It works offline after first load.
"""

PWA_INSTALL_JS = r'''

/* PWA: service worker registration + Android install prompt */
(function () {
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('./sw.js').catch(function () {});
    });
  }
  var installBtn = document.getElementById('install-btn');
  var deferred = null;
  window.addEventListener('beforeinstallprompt', function (ev) {
    ev.preventDefault();
    deferred = ev;
    if (installBtn) { installBtn.style.display = 'inline-block'; }
  });
  if (installBtn) {
    installBtn.style.display = 'none';
    installBtn.addEventListener('click', function () {
      if (!deferred) { return; }
      deferred.prompt();
      deferred.userChoice.then(function () {
        deferred = null;
        installBtn.style.display = 'none';
      });
    });
  }
})();
'''

# React template parts
REACT_PACKAGE = {
    "name": "_SLUG_",
    "private": True,
    "version": "1.0.0",
    "type": "module",
    "scripts": {"dev": "vite", "build": "vite build", "preview": "vite preview"},
    "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
    "devDependencies": {"@vitejs/plugin-react": "^4.3.1", "vite": "^5.4.0"},
}

REACT_VITE = r'''import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  base: './',
  server: { host: true, port: 5173 },
});
'''

REACT_INDEX = r'''<!doctype html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="theme-color" content="#06101d" />
  <title>__TITLE__</title>
</head>
<body>
  <div id="root"></div>
  <script type="module" src="/src/main.jsx"></script>
</body>
</html>
'''

REACT_MAIN = r'''import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
'''

REACT_APP = r'''import { useEffect, useMemo, useState } from 'react';

const STORAGE_KEY = 'chikki_react_tasks_v1';

function loadTasks() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const data = raw ? JSON.parse(raw) : [];
    return Array.isArray(data) ? data : [];
  } catch (err) {
    return [];
  }
}

export default function App() {
  const [tasks, setTasks] = useState(loadTasks);
  const [text, setText] = useState('');
  const [filter, setFilter] = useState('all');

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(tasks));
    } catch (err) {
      /* storage unavailable */
    }
  }, [tasks]);

  const visible = useMemo(() => tasks.filter((task) => {
    if (filter === 'open') return !task.done;
    if (filter === 'done') return task.done;
    return true;
  }), [tasks, filter]);

  const doneCount = tasks.filter((task) => task.done).length;

  function addTask(event) {
    event.preventDefault();
    const value = text.trim();
    if (!value) return;
    setTasks([{ id: 't' + Date.now() + Math.random().toString(36).slice(2, 7), text: value, done: false }, ...tasks]);
    setText('');
  }

  function toggleTask(id) {
    setTasks(tasks.map((task) => (task.id === id ? { ...task, done: !task.done } : task)));
  }

  function removeTask(id) {
    setTasks(tasks.filter((task) => task.id !== id));
  }

  return (
    <div className="app">
      <header>
        <div className="logo">__TITLE__</div>
        <div className="meta">{tasks.length} tasks · {doneCount} done</div>
      </header>
      <main>
        <section className="hero">
          <h1>Command your day, Boss.</h1>
          <p>A React + Vite workspace built by Chikki AI Assistant. Your tasks stay in this browser.</p>
        </section>
        <section className="panel">
          <form onSubmit={addTask}>
            <input
              type="text"
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Add a task and press Enter..."
              maxLength={160}
              aria-label="New task"
            />
            <button type="submit">ADD</button>
          </form>
          <div className="filters">
            {['all', 'open', 'done'].map((key) => (
              <button
                key={key}
                type="button"
                className={filter === key ? 'filter active' : 'filter'}
                onClick={() => setFilter(key)}
              >
                {key.toUpperCase()}
              </button>
            ))}
          </div>
          {visible.length === 0 ? (
            <p className="empty">Nothing here yet, Boss. Add a task above.</p>
          ) : (
            <ul>
              {visible.map((task) => (
                <li key={task.id} className={task.done ? 'done' : ''}>
                  <input type="checkbox" checked={task.done} onChange={() => toggleTask(task.id)} aria-label="Toggle task" />
                  <span className="text">{task.text}</span>
                  <button type="button" className="remove" onClick={() => removeTask(task.id)}>X</button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </main>
      <footer>__TITLE__ · React + Vite · built by Chikki AI Assistant</footer>
    </div>
  );
}
'''

REACT_CSS = r'''*{box-sizing:border-box}
:root{--bg:#040912;--panel:#0a1424;--line:#15364f;--cyan:#00e5ff;--teal:#00e0cc;--amber:#ffb000;--red:#ff5566;--muted:#6f93ad;--text:#dbf6ff}
html,body,#root{margin:0;min-height:100%}
body{background:radial-gradient(circle at 50% -10%,#0a2638 0%,var(--bg) 55%);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif}
.app{max-width:820px;margin:0 auto;padding:22px 18px}
header{display:flex;justify-content:space-between;align-items:center;margin-bottom:24px;gap:12px;flex-wrap:wrap}
.logo{font-size:18px;font-weight:800;letter-spacing:3px;color:var(--cyan);text-transform:uppercase}
.meta{font-size:12px;color:var(--muted);letter-spacing:1px}
.hero h1{font-size:clamp(26px,5vw,40px);margin:0 0 8px}
.hero p{color:var(--muted);margin:0 0 20px;line-height:1.5}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;box-shadow:0 0 30px rgba(0,229,255,.06)}
form{display:flex;gap:8px}
input[type=text]{flex:1;background:#040b14;color:var(--text);border:1px solid var(--line);border-radius:9px;padding:13px 14px;font-family:inherit;font-size:15px;outline:none}
input[type=text]:focus{border-color:var(--cyan);box-shadow:0 0 0 2px rgba(0,229,255,.14)}
button{background:#062234;color:var(--cyan);border:1px solid var(--cyan);border-radius:9px;padding:12px 16px;font-family:inherit;font-weight:700;letter-spacing:1px;cursor:pointer}
button:hover{background:#0a3550}
.filters{display:flex;gap:8px;margin:14px 0}
.filter{padding:8px 12px;font-size:11px;background:transparent;border-color:var(--line);color:var(--muted)}
.filter.active{color:var(--cyan);border-color:var(--cyan);background:#062234}
ul{list-style:none;margin:0;padding:0}
li{display:flex;align-items:center;gap:12px;padding:12px 4px;border-bottom:1px solid rgba(21,54,79,.6)}
li:last-child{border-bottom:none}
li input[type=checkbox]{width:20px;height:20px;accent-color:var(--teal)}
li .text{flex:1;line-height:1.4;word-break:break-word}
li.done .text{text-decoration:line-through;color:var(--muted)}
li .remove{padding:6px 10px;font-size:11px;color:var(--red);border-color:var(--red);background:#1e0609}
.empty{color:var(--muted);text-align:center;padding:22px 0 8px;margin:0}
footer{text-align:center;color:var(--muted);font-size:10px;letter-spacing:1.5px;margin-top:24px}
@media (max-width:520px){form{flex-direction:column}}
'''

REACT_README = """# __TITLE__

React + Vite app generated by Chikki AI Assistant.

## Run
```
npm install
npm run dev
```
Build for production with `npm run build` (output in `dist/`).
Note: requires Node.js 18+ and npm. The build uses `base: './'` so `dist/` works from any relative path.
"""
