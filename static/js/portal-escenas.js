// Portal de inicio: escenas 3D con personitas. Es el MISMO motor del sitio web (golden-sitio-web, src/scripts/escenas.ts) pasado a JavaScript plano: canvas con perspectiva real,
// personitas que caminan de frente/perfil/espalda y se rodean sin atravesarse, objetos tocables, cámara que acerca y brillos. Sin librerías y sin pedir nada al servidor.
// Cada <canvas data-escena="clave"> se anima solo cuando está a la vista y con la pestaña activa; con «reducir movimiento» se dibuja un único cuadro fijo.
// Ninguna personita representa a una persona real: son figuras sin rostro. Los colores van aquí porque un lienzo no lee los tokens CSS; el marco de la tarjeta sí usa --gw-*.
// En el escenario, z negativo es hacia la cámara (adelante) y z positivo es el fondo.
(function () {
'use strict';
const C = {
  marino: "#0a0e2e",
  marino2: "#161a45",
  marino3: "#232861",
  crema: "#f3ebdd",
  miel: "#d4a64a",
  mielClaro: "#f0cf85",
  terracota: "#b85a3c",
  azul: "#517fc7",
  azulClaro: "#8fb0e6",
  verde: "#3fbf7f",
  rojo: "#e2574c",
  blanco: "#ffffff"
};
const CUERPOS = [C.crema, C.miel, C.terracota, C.azul, "#e8e4f3", C.azulClaro, "#f0cf85", "#d98a6a", "#ffffff", "#3d59a8"];
const PIELES = ["#f2c9a5", "#e0a878", "#c68857", "#9a6238", "#6e4326", "#f5d7bd"];
const PELOS = ["#1c1410", "#3a2415", "#5c3a1e", "#8a5a2b", "#c9a15a", "#2b2b33", "#b9b4ad"];
const PANTS = ["#1b2050", "#2a2f6b", "#30303c", "#3b2a22", "#243a5e"];
const RADIO = 0.8;
const rnd = (a, b) => a + Math.random() * (b - a);
const elige = (a) => a[Math.random() * a.length | 0];
function tono(hex, f) {
  const n = parseInt(hex.slice(1), 16);
  const c = (v) => Math.max(0, Math.min(255, Math.round(f > 1 ? v + (255 - v) * (f - 1) : v * f)));
  return `rgb(${c(n >> 16)},${c(n >> 8 & 255)},${c(n & 255)})`;
}

class Escena {
  cv;
  g;
  W = 0;
  H = 0;
  dpr = 1;
  yaw = -0.3;
  cabeceo = 0.46;
  dist = 17;
  foco = 1;
  oy = 0.62;
  yawBase = -0.3;
  yawMeta = 0;
  dx = 0;
  dy = 0;
  zoom = 1;
  marco = [-7, 7, 3, -3, 4];
  gente = [];
  parts = [];
  cola = [];
  objetos = [];
  luces = [];
  vk = 1;
  vkMeta = 1;
  fx = 0;
  fy = 0;
  fxMeta = 0;
  fyMeta = 0;
  vuelve = 0;
  tocada = false;
  t = 0;
  viva = false;
  visible = false;
  ultimo = 0;
  tipo;
  est = {};
  paso = () => {};
  fondo = () => {};
  constructor(cv, tipo) {
    this.cv = cv;
    this.g = cv.getContext("2d");
    this.tipo = tipo;
    (ESCENAS[tipo] || ESCENAS.flujo)(this);
    this.yaw = this.yawBase;
    this.medir();
  }
  medir() {
    const r = this.cv.getBoundingClientRect();
    this.dpr = Math.min(2, window.devicePixelRatio || 1);
    this.W = Math.max(1, r.width);
    this.H = Math.max(1, r.height);
    this.fx = this.fxMeta = this.W / 2;
    this.fy = this.fyMeta = this.H / 2;
    this.cv.width = Math.round(this.W * this.dpr);
    this.cv.height = Math.round(this.H * this.dpr);
    const [x0, x1, alto, z0, z1] = this.marco, yawAhora = this.yaw;
    this.yaw = this.yawBase;
    this.foco = 100;
    this.dx = 0;
    this.dy = 0;
    let a = 1e9, b = -1e9, c = 1e9, d = -1e9;
    for (const x of [x0, x1])
      for (const y of [0, alto])
        for (const z of [z0, z1]) {
          const q = this.p(x, y, z);
          a = Math.min(a, q.x);
          b = Math.max(b, q.x);
          c = Math.min(c, q.y);
          d = Math.max(d, q.y);
        }
    const k = Math.min(this.W * 0.96 / (b - a), this.H * 0.9 / (d - c)) * this.zoom;
    this.foco = 100 * k;
    this.dx = -((a + b) / 2 - this.W / 2) * k;
    this.dy = this.H / 2 - (this.H * this.oy + ((c + d) / 2 - this.H * this.oy) * k);
    this.yaw = yawAhora;
  }
  hud(k, v) {
    const el = (this.cv.closest("[data-marco]") ?? this.cv.parentElement)?.querySelector(`[data-hud="${k}"]`);
    if (el && el.textContent !== String(v))
      el.textContent = String(v);
  }
  p(x, y, z) {
    const ca = Math.cos(this.yaw), sa = Math.sin(this.yaw), cp = Math.cos(this.cabeceo), sp = Math.sin(this.cabeceo);
    const x1 = x * ca - z * sa, z1 = x * sa + z * ca;
    const y2 = y * cp + z1 * sp, z2 = -y * sp + z1 * cp + this.dist;
    const s = this.foco / Math.max(0.1, z2);
    return { x: this.W / 2 + x1 * s + this.dx, y: this.H * this.oy - y2 * s + this.dy, s, z: z2 };
  }
  nueva(x, z, extra = {}) {
    const pe = {
      x,
      z,
      tx: x,
      tz: z,
      vel: 2.4,
      fase: rnd(0, 6),
      cuerpo: elige(CUERPOS),
      piel: elige(PIELES),
      pelo: elige(PELOS),
      pant: elige(PANTS),
      salto: 0,
      quieto: 0,
      escarapela: false,
      manilla: null,
      estado: "",
      dato: 0,
      vy: 0,
      hx: 0,
      hz: -1,
      alto: rnd(0.92, 1.08),
      ...extra
    };
    this.gente.push(pe);
    return pe;
  }
  ir(pe, x, z, al) {
    pe.tx = x;
    pe.tz = z;
    pe.al = al;
  }
  chispa(tipo, x, y, z, o = {}) {
    this.parts.push({ x, y, z, vx: 0, vy: 1.1, vz: 0, vida: 0, max: 1.1, tipo, color: C.verde, giro: 0, ...o });
  }
  confeti(x, y, z, n = 60) {
    const col = [C.miel, C.terracota, C.crema, C.azul, C.verde, C.mielClaro];
    for (let i = 0;i < n; i++)
      this.chispa("confeti", x, y, z, { vx: rnd(-3.2, 3.2), vy: rnd(2.5, 7), vz: rnd(-1.5, 1.5), max: rnd(1.4, 2.4), color: elige(col), giro: rnd(0, 6) });
  }
  poli(pts, color, alfa = 1) {
    const g = this.g;
    g.globalAlpha = alfa;
    g.fillStyle = color;
    g.beginPath();
    pts.forEach((q, i) => i ? g.lineTo(q.x, q.y) : g.moveTo(q.x, q.y));
    g.closePath();
    g.fill();
    g.globalAlpha = 1;
  }
  suelo(x0, z0, x1, z1, color, alfa = 1) {
    this.poli([this.p(x0, 0, z0), this.p(x1, 0, z0), this.p(x1, 0, z1), this.p(x0, 0, z1)], color, alfa);
  }
  linea(a, b, color, ancho = 1, alfa = 1) {
    const g = this.g, A = this.p(...a), B = this.p(...b);
    g.globalAlpha = alfa;
    g.strokeStyle = color;
    g.lineWidth = ancho * (A.s + B.s) / 2 / 40;
    g.lineCap = "round";
    g.beginPath();
    g.moveTo(A.x, A.y);
    g.lineTo(B.x, B.y);
    g.stroke();
    g.globalAlpha = 1;
  }
  caja(x, y, z, w, h, d, color, brillo = 0) {
    const v = (dx, dy, dz) => this.p(x + dx * w, y + dy * h, z + dz * d);
    const caras = [
      [[v(0, 1, 0), v(1, 1, 0), v(1, 1, 1), v(0, 1, 1)], 1.16],
      [[v(0, 0, 0), v(1, 0, 0), v(1, 1, 0), v(0, 1, 0)], 1],
      [[v(0, 0, 1), v(1, 0, 1), v(1, 1, 1), v(0, 1, 1)], 0.9],
      [[v(0, 0, 0), v(0, 0, 1), v(0, 1, 1), v(0, 1, 0)], 0.74],
      [[v(1, 0, 0), v(1, 0, 1), v(1, 1, 1), v(1, 1, 0)], 0.8]
    ];
    caras.sort((a, b) => b[0].reduce((s, q) => s + q.z, 0) - a[0].reduce((s, q) => s + q.z, 0));
    for (const [pts, f] of caras)
      this.poli(pts, tono(color, f + brillo));
  }
  poner(z, f) {
    this.cola.push({ z, f });
  }
  cajaZ(x, y, z, w, h, d, color, brillo = 0) {
    this.poner(this.p(x + w / 2, 0, z + d / 2).z, () => this.caja(x, y, z, w, h, d, color, brillo));
  }
  texto(x, y, z, str, tam, color, peso = "700", fuente = "Agrandir, Montserrat, system-ui, sans-serif") {
    const q = this.p(x, y, z), g = this.g;
    g.font = `${peso} ${Math.max(7, tam * q.s)}px ${fuente}`;
    g.fillStyle = color;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(str, q.x, q.y);
  }
  rr(x, y, w, h, r) {
    const g = this.g;
    r = Math.min(r, w / 2, h / 2);
    g.beginPath();
    g.moveTo(x + r, y);
    g.arcTo(x + w, y, x + w, y + h, r);
    g.arcTo(x + w, y + h, x, y + h, r);
    g.arcTo(x, y + h, x, y, r);
    g.arcTo(x, y, x + w, y, r);
    g.closePath();
  }
  persona(pe) {
    const g = this.g, b = this.p(pe.x, 0, pe.z), s = b.s * pe.alto;
    const anda = Math.hypot(pe.tx - pe.x, pe.tz - pe.z) > 0.05 && pe.quieto <= 0;
    const sw = anda ? Math.sin(pe.fase) : 0;
    const bote = anda ? Math.abs(Math.cos(pe.fase)) * 0.045 : Math.sin(this.t * 2 + pe.fase) * 0.012;
    const yb = b.y - (pe.salto + bote) * s;
    const ca = Math.cos(this.yaw), sa = Math.sin(this.yaw);
    const cx = pe.hx * ca - pe.hz * sa, cz = pe.hx * sa + pe.hz * ca;
    const lado = Math.abs(cx) > Math.abs(cz) * 0.75, dir = cx >= 0 ? 1 : -1, espalda = !lado && cz > 0;
    const hy = yb - 1.3 * s, hr = 0.215 * s, hombro = yb - 1.02 * s, cadera = yb - 0.5 * s;
    g.fillStyle = "rgba(4,6,24,.32)";
    g.beginPath();
    g.ellipse(b.x, b.y + 0.02 * s, (0.36 - pe.salto * 0.08) * s, (0.12 - pe.salto * 0.03) * s, 0, 0, 7);
    g.fill();
    const miembro = (x, y, ang, w, h, color, mano, manilla = null) => {
      g.save();
      g.translate(x, y);
      g.rotate(ang);
      g.fillStyle = color;
      this.rr(-w / 2, 0, w, h, w / 2);
      g.fill();
      if (mano) {
        g.fillStyle = mano;
        g.beginPath();
        g.arc(0, h, w * 0.5, 0, 7);
        g.fill();
      }
      if (manilla) {
        g.fillStyle = manilla;
        g.fillRect(-w * 0.54, h * 0.78, w * 1.08, 0.05 * s);
      }
      g.restore();
    };
    const cuerpo = (w) => {
      const ch = 0.7 * s, x0 = b.x - w / 2, y0 = yb - 0.42 * s - ch;
      const gr = g.createLinearGradient(x0, 0, x0 + w, 0);
      gr.addColorStop(0, tono(pe.cuerpo, 1.12));
      gr.addColorStop(0.55, pe.cuerpo);
      gr.addColorStop(1, tono(pe.cuerpo, 0.68));
      g.fillStyle = gr;
      this.rr(x0, y0, w, ch, Math.min(0.26 * s, w / 2));
      g.fill();
      return y0;
    };
    const piel = () => {
      const gh = g.createRadialGradient(b.x - hr * 0.35, hy - hr * 0.4, hr * 0.1, b.x, hy, hr);
      gh.addColorStop(0, tono(pe.piel, 1.18));
      gh.addColorStop(1, tono(pe.piel, 0.82));
      return gh;
    };
    if (lado) {
      const A = 0.6 * sw * dir;
      miembro(b.x, hombro, -A * 0.9, 0.13 * s, 0.46 * s, tono(pe.cuerpo, 0.62), tono(pe.piel, 0.8));
      miembro(b.x, cadera, A, 0.17 * s, 0.5 * s, tono(pe.pant, 0.78), null);
      miembro(b.x, cadera, -A, 0.17 * s, 0.5 * s, pe.pant, null);
      const y0 = cuerpo(0.42 * s);
      if (pe.escarapela) {
        g.fillStyle = "#fff";
        this.rr(b.x + dir * 0.13 * s - 0.05 * s, y0 + 0.28 * s, 0.1 * s, 0.22 * s, 0.02 * s);
        g.fill();
        g.strokeStyle = C.miel;
        g.lineWidth = Math.max(1, 0.03 * s);
        g.beginPath();
        g.moveTo(b.x + dir * 0.02 * s, y0 + 0.05 * s);
        g.lineTo(b.x + dir * 0.13 * s, y0 + 0.29 * s);
        g.stroke();
      }
      miembro(b.x, hombro, A * 0.9, 0.14 * s, 0.46 * s, tono(pe.cuerpo, 0.92), pe.piel, pe.manilla);
      g.fillStyle = pe.pelo;
      g.beginPath();
      g.arc(b.x - dir * 0.045 * s, hy - 0.025 * s, hr * 1.04, 0, 7);
      g.fill();
      g.fillStyle = piel();
      g.beginPath();
      g.arc(b.x + dir * 0.05 * s, hy + 0.03 * s, hr * 0.84, 0, 7);
      g.fill();
      return;
    }
    for (const l of [-1, 1]) {
      const k = Math.max(0, sw * l);
      g.fillStyle = tono(pe.pant, l < 0 ? 0.85 : 1);
      this.rr(b.x + l * 0.115 * s - 0.085 * s, cadera - k * 0.09 * s, 0.17 * s, 0.5 * s - k * 0.03 * s, 0.08 * s);
      g.fill();
    }
    for (const l of [-1, 1]) {
      const k = Math.max(0, -sw * l);
      miembro(b.x + l * 0.3 * s, hombro, -l * 0.07, 0.14 * s, (0.46 - k * 0.12) * s, tono(pe.cuerpo, l < 0 ? 0.74 : 0.9), pe.piel, l > 0 ? pe.manilla : null);
    }
    const y0 = cuerpo(0.56 * s);
    if (espalda) {
      g.fillStyle = piel();
      g.beginPath();
      g.arc(b.x, hy, hr, 0, 7);
      g.fill();
      g.fillStyle = pe.pelo;
      g.beginPath();
      g.arc(b.x, hy - hr * 0.12, hr * 1.03, 0, 7);
      g.fill();
      if (pe.escarapela) {
        g.strokeStyle = C.miel;
        g.lineWidth = Math.max(1, 0.03 * s);
        g.beginPath();
        g.moveTo(b.x - 0.12 * s, y0 + 0.05 * s);
        g.quadraticCurveTo(b.x, y0 + 0.12 * s, b.x + 0.12 * s, y0 + 0.05 * s);
        g.stroke();
      }
      return;
    }
    if (pe.escarapela) {
      g.strokeStyle = C.miel;
      g.lineWidth = Math.max(1, 0.03 * s);
      g.beginPath();
      g.moveTo(b.x - 0.13 * s, y0 + 0.04 * s);
      g.lineTo(b.x, y0 + 0.3 * s);
      g.lineTo(b.x + 0.13 * s, y0 + 0.04 * s);
      g.stroke();
      g.fillStyle = "#fff";
      this.rr(b.x - 0.1 * s, y0 + 0.28 * s, 0.2 * s, 0.25 * s, 0.03 * s);
      g.fill();
      g.fillStyle = C.marino3;
      g.fillRect(b.x - 0.065 * s, y0 + 0.33 * s, 0.13 * s, 0.04 * s);
    }
    g.fillStyle = piel();
    g.beginPath();
    g.arc(b.x, hy, hr, 0, 7);
    g.fill();
    g.fillStyle = pe.pelo;
    g.beginPath();
    g.arc(b.x, hy - hr * 0.08, hr * 1.04, Math.PI * 1.05, Math.PI * 1.98);
    g.quadraticCurveTo(b.x, hy - hr * 0.55, b.x - hr, hy - hr * 0.2);
    g.fill();
  }
  brillos(x, y, n = 14) {
    const col = [C.mielClaro, "#fff", C.miel, C.azulClaro, C.terracota];
    for (let i = 0;i < n; i++) {
      const a = rnd(0, 6.28), v = rnd(40, 190);
      this.luces.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - 60, vida: 0, max: rnd(0.5, 1), color: elige(col), tam: rnd(3, 8) });
    }
  }
  enfocar(x, y, z, k = 1.9, seg = 2.4) {
    const q = this.p(x, y, z);
    this.fxMeta = q.x;
    this.fyMeta = q.y;
    this.vkMeta = k;
    this.vuelve = seg;
  }
  tocar(mx, my) {
    this.tocada = true;
    const X = (mx - this.W / 2) / this.vk + this.fx, Y = (my - this.H / 2) / this.vk + this.fy;
    let mejor = null, zMin = 1e9;
    for (const pe of this.gente) {
      const b = this.p(pe.x, 0, pe.z), s = b.s * pe.alto;
      if (Math.abs(X - b.x) < 0.42 * s && Y < b.y + 0.1 * s && Y > b.y - 1.65 * s && b.z < zMin) {
        zMin = b.z;
        mejor = pe;
      }
    }
    if (mejor) {
      const b = this.p(mejor.x, 0, mejor.z);
      this.saltar(mejor, 4.6);
      this.brillos(b.x, b.y - 1.3 * b.s, 16);
      return;
    }
    for (const o of this.objetos) {
      const q = this.p(o.x, o.y, o.z);
      if (Math.hypot(X - q.x, Y - q.y) < o.r * q.s) {
        o.al();
        this.brillos(q.x, q.y, 8);
        return;
      }
    }
    this.brillos(X, Y, 10);
    for (const pe of this.gente) {
      const b = this.p(pe.x, 0, pe.z);
      if (Math.hypot(X - b.x, Y - b.y) < 2.2 * b.s)
        this.saltar(pe, rnd(2.2, 3.2));
    }
  }
  avanzar(dt) {
    this.t += dt;
    this.yaw += (this.yawBase + this.yawMeta - this.yaw) * Math.min(1, dt * 3);
    this.paso(dt);
    for (const pe of this.gente) {
      if (pe.vel > 0 && (pe.quieto > 0 || Math.hypot(pe.tx - pe.x, pe.tz - pe.z) <= 0.05)) {
        for (const q of this.gente) {
          if (q === pe || q.fuera)
            continue;
          const ex = pe.x - q.x, ez = pe.z - q.z, e = Math.hypot(ex, ez);
          if (e < 0.62 && e > 0.001) {
            const k = (0.62 - e) * Math.min(1, dt * 6);
            pe.x += ex / e * k;
            pe.z += ez / e * k;
            if (pe.quieto <= 0) {
              pe.tx = pe.x;
              pe.tz = pe.z;
            }
          }
        }
      }
      if (pe.quieto > 0) {
        pe.quieto -= dt;
        continue;
      }
      const dx = pe.tx - pe.x, dz = pe.tz - pe.z, d = Math.hypot(dx, dz);
      if (d > 0.05 && pe.vel > 0) {
        const ux = dx / d, uz = dz / d;
        let sx = ux, sz = uz, bloqueo = 0;
        for (const q of this.gente) {
          if (q === pe || q.fuera)
            continue;
          const ex = pe.x - q.x, ez = pe.z - q.z;
          if (Math.abs(ex) > RADIO || Math.abs(ez) > RADIO)
            continue;
          const e = Math.hypot(ex, ez);
          if (e >= RADIO || e < 0.001)
            continue;
          if (-(ex * ux + ez * uz) < -0.15 && e > 0.4)
            continue;
          const w = (RADIO - e) / RADIO, lado = ux * ez - uz * ex >= 0 ? 1 : -1;
          sx += ex / e * w * 1.5 - uz * lado * w * 1.7;
          sz += ez / e * w * 1.5 + ux * lado * w * 1.7;
          bloqueo = Math.max(bloqueo, w);
        }
        const n = Math.hypot(sx, sz) || 1;
        sx /= n;
        sz /= n;
        const m = Math.min(d, pe.vel * (1 - 0.4 * bloqueo) * dt);
        pe.x += sx * m;
        pe.z += sz * m;
        pe.fase += dt * pe.vel * 3.4;
        pe.hx += (sx - pe.hx) * Math.min(1, dt * 8);
        pe.hz += (sz - pe.hz) * Math.min(1, dt * 8);
        if (pe.al && d < 0.75 && bloqueo > 0.3) {
          const f = pe.al;
          pe.al = undefined;
          pe.tx = pe.x;
          pe.tz = pe.z;
          f();
        }
      } else if (pe.al) {
        const f = pe.al;
        pe.al = undefined;
        f();
      }
      if (pe.salto > 0 || pe.vy > 0) {
        pe.vy -= dt * 9;
        pe.salto = Math.max(0, pe.salto + pe.vy * dt);
        if (pe.salto === 0)
          pe.vy = 0;
      }
    }
    this.gente = this.gente.filter((q) => !q.fuera);
    if (this.vuelve > 0) {
      this.vuelve -= dt;
      if (this.vuelve <= 0)
        this.vkMeta = 1;
    }
    const kk = Math.min(1, dt * 4.5);
    this.vk += (this.vkMeta - this.vk) * kk;
    if (this.vkMeta === 1) {
      this.fxMeta = this.W / 2;
      this.fyMeta = this.H / 2;
    }
    this.fx += (this.fxMeta - this.fx) * kk;
    this.fy += (this.fyMeta - this.fy) * kk;
    for (const l of this.luces) {
      l.vida += dt;
      l.vy += 320 * dt;
      l.x += l.vx * dt;
      l.y += l.vy * dt;
    }
    this.luces = this.luces.filter((l) => l.vida < l.max);
    for (const a of this.parts) {
      a.vida += dt;
      if (a.tipo === "confeti") {
        a.vy -= 7 * dt;
        a.x += a.vx * dt;
        a.y += a.vy * dt;
        a.z += a.vz * dt;
        a.giro += dt * 9;
        if (a.y < 0) {
          a.y = 0;
          a.vx *= 0.9;
          a.vy = 0;
        }
      } else if (a.tipo === "tarjeta") {
        const k = Math.min(1, a.vida / a.max), e = k * k * (3 - 2 * k);
        a.x = a.x0 + (a.tx - a.x0) * e;
        a.z = a.z0 + (a.tz - a.z0) * e;
        a.y = a.y0 + (a.ty - a.y0) * e + Math.sin(k * Math.PI) * 1.1;
      } else
        a.y += a.vy * dt;
    }
    this.parts = this.parts.filter((a) => a.vida < a.max);
  }
  rozar(mx, my) {
    const X = (mx - this.W / 2) / this.vk + this.fx, Y = (my - this.H / 2) / this.vk + this.fy;
    for (const pe of this.gente) { const b = this.p(pe.x, 0, pe.z), s = b.s * pe.alto; if (pe.salto <= 0 && Math.abs(X - b.x) < 0.42 * s && Y < b.y + 0.1 * s && Y > b.y - 1.65 * s) { this.saltar(pe, 3.8); this.brillos(b.x, b.y - 1.3 * b.s, 7); return; } }
  }
  saltar(pe, fuerza = 3.4) {
    if (pe.salto <= 0) {
      pe.salto = 0.001;
      pe.vy = fuerza;
    }
  }
  pintar() {
    const g = this.g;
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    g.clearRect(0, 0, this.W, this.H);
    if (!this.fx) {
      this.fx = this.fxMeta = this.W / 2;
      this.fy = this.fyMeta = this.H / 2;
    }
    g.translate(this.W / 2, this.H / 2);
    g.scale(this.vk, this.vk);
    g.translate(-this.fx, -this.fy);
    this.cola = [];
    this.fondo();
    for (const pe of this.gente)
      this.poner(this.p(pe.x, 0, pe.z).z, () => this.persona(pe));
    this.cola.sort((a, b) => b.z - a.z);
    for (const d of this.cola)
      d.f();
    for (const a of this.parts)
      this.particula(a);
    for (const l of this.luces) {
      const k = l.vida / l.max, r = l.tam * (1 - k * 0.6);
      g.globalAlpha = 1 - k;
      g.fillStyle = l.color;
      g.beginPath();
      for (let i = 0;i < 8; i++) {
        const a = i * Math.PI / 4 + l.vida * 5, rr = i % 2 ? r * 0.4 : r;
        g.lineTo(l.x + Math.cos(a) * rr, l.y + Math.sin(a) * rr);
      }
      g.closePath();
      g.fill();
    }
    g.globalAlpha = 1;
  }
  particula(a) {
    const g = this.g, q = this.p(a.x, a.y, a.z), k = a.vida / a.max, s = q.s;
    if (a.tipo === "confeti") {
      g.save();
      g.translate(q.x, q.y);
      g.rotate(a.giro);
      g.globalAlpha = Math.min(1, (1 - k) * 2.5);
      g.fillStyle = a.color;
      g.fillRect(-0.07 * s, -0.035 * s * Math.abs(Math.cos(a.giro * 1.7)) - 0.01 * s, 0.14 * s, 0.07 * s * Math.abs(Math.cos(a.giro * 1.7)) + 0.02 * s);
      g.restore();
      return;
    }
    if (a.tipo === "tarjeta") {
      g.save();
      g.translate(q.x, q.y);
      g.rotate(Math.sin(k * 6) * 0.4);
      g.fillStyle = "#fff";
      this.rr(-0.17 * s, -0.11 * s, 0.34 * s, 0.22 * s, 0.03 * s);
      g.fill();
      g.fillStyle = a.color;
      g.fillRect(-0.12 * s, -0.06 * s, 0.1 * s, 0.1 * s);
      g.fillStyle = "#c9cbd8";
      g.fillRect(0.01 * s, -0.05 * s, 0.11 * s, 0.03 * s);
      g.fillRect(0.01 * s, 0.01 * s, 0.08 * s, 0.03 * s);
      g.restore();
      return;
    }
    const e = Math.min(1, a.vida * 7), r = 0.2 * s * (0.4 + 0.6 * e * (2 - e));
    g.globalAlpha = k > 0.6 ? (1 - k) / 0.4 : 1;
    if (a.tipo === "mas") {
      g.font = `700 ${0.3 * s}px Agrandir, Montserrat, sans-serif`;
      g.fillStyle = a.color;
      g.textAlign = "center";
      g.fillText("+1", q.x, q.y);
      g.globalAlpha = 1;
      return;
    }
    g.fillStyle = a.tipo === "ok" ? C.verde : C.rojo;
    g.beginPath();
    g.arc(q.x, q.y, r, 0, 7);
    g.fill();
    g.strokeStyle = "#fff";
    g.lineWidth = r * 0.24;
    g.lineCap = "round";
    g.lineJoin = "round";
    g.beginPath();
    if (a.tipo === "ok") {
      g.moveTo(q.x - r * 0.45, q.y + r * 0.02);
      g.lineTo(q.x - r * 0.1, q.y + r * 0.36);
      g.lineTo(q.x + r * 0.48, q.y - r * 0.32);
    } else {
      g.moveTo(q.x - r * 0.35, q.y - r * 0.35);
      g.lineTo(q.x + r * 0.35, q.y + r * 0.35);
      g.moveTo(q.x + r * 0.35, q.y - r * 0.35);
      g.lineTo(q.x - r * 0.35, q.y + r * 0.35);
    }
    g.stroke();
    g.globalAlpha = 1;
  }
  cuadro = (ahora) => {
    if (!this.viva)
      return;
    const dt = Math.min(0.05, (ahora - this.ultimo) / 1000 || 0.016);
    this.ultimo = ahora;
    this.avanzar(dt);
    this.pintar();
    requestAnimationFrame(this.cuadro);
  };
  encender(si) {
    if (si && !this.viva) {
      this.viva = true;
      this.ultimo = performance.now();
      requestAnimationFrame(this.cuadro);
    }
    if (!si)
      this.viva = false;
  }
  fijo() {
    for (let i = 0;i < 260; i++)
      this.avanzar(0.033);
    this.luces = [];
    this.pintar();
  }
  piso(ancho = 11, fondo = 6, color = "#141a4a") {
    const g = this.g, c = this.p(0, 0, 0.5);
    const gr = g.createRadialGradient(c.x, c.y, 0, c.x, c.y, this.W * 0.62);
    gr.addColorStop(0, "rgba(120,140,230,.30)");
    gr.addColorStop(0.5, "rgba(60,72,170,.12)");
    gr.addColorStop(1, "rgba(10,14,46,0)");
    this.suelo(-ancho, -fondo, ancho, fondo, color, 0.55);
    g.fillStyle = gr;
    g.fillRect(-this.W, -this.H, this.W * 3, this.H * 3);
  }
  arco(x, z, luz, color = C.miel) {
    const col = luz > 0 ? C.verde : color;
    this.cajaZ(x - 0.14, 0, z - 0.95, 0.28, 2.35, 0.2, C.crema);
    this.cajaZ(x - 0.14, 0, z + 0.75, 0.28, 2.35, 0.2, C.crema);
    this.poner(this.p(x, 0, z).z - 0.02, () => {
      if (luz > 0)
        this.poli([this.p(x, 0.05, z - 0.75), this.p(x, 0.05, z + 0.75), this.p(x, 2.3, z + 0.75), this.p(x, 2.3, z - 0.75)], C.verde, 0.16 * luz);
      this.caja(x - 0.17, 2.3, z - 0.98, 0.34, 0.3, 1.96, C.crema);
      this.caja(x - 0.185, 2.36, z - 0.8, 0.02, 0.17, 1.6, col, luz > 0 ? 0.25 : 0);
    });
  }
}

// ================= Escenas del portal: una por cada opción del menú =================
const vuela = (e, a, b, color, max = 1.1) => e.chispa('tarjeta', a[0], a[1], a[2], { x0: a[0], y0: a[1], z0: a[2], tx: b[0], ty: b[1], tz: b[2], max, color });
const edificio = (e, x, z, w, h, d, luz = 0) => {
  e.cajaZ(x, 0, z, w, h, d, C.crema, luz * 0.12);
  e.poner(e.p(x + w / 2, 0, z + d / 2).z - 0.01, () => {
    e.caja(x - 0.06, h, z - 0.06, w + 0.12, 0.2, d + 0.12, C.miel);
    for (let i = 0; i < 2; i++) for (let j = 0; j * 0.75 + 1.25 < h; j++) e.poli([e.p(x + 0.22 + i * (w - 0.84), 0.95 + j * 0.75, z - 0.01), e.p(x + 0.62 + i * (w - 0.84), 0.95 + j * 0.75, z - 0.01), e.p(x + 0.62 + i * (w - 0.84), 1.4 + j * 0.75, z - 0.01), e.p(x + 0.22 + i * (w - 0.84), 1.4 + j * 0.75, z - 0.01)], (i + j + ((e.t / 2) | 0)) % 3 ? C.azulClaro : C.mielClaro);
    e.poli([e.p(x + w / 2 - 0.22, 0, z - 0.01), e.p(x + w / 2 + 0.22, 0, z - 0.01), e.p(x + w / 2 + 0.22, 0.75, z - 0.01), e.p(x + w / 2 - 0.22, 0.75, z - 0.01)], C.marino3);
  });
};
const torre = (e, x, z, luz) => {
  e.cajaZ(x, 0, z, 1.3, 2.7, 1, C.crema);
  e.poner(e.p(x + 0.65, 0, z + 0.5).z - 0.01, () => { for (let j = 0; j < 4; j++) { e.poli([e.p(x + 0.15, 0.4 + j * 0.56, z - 0.01), e.p(x + 1.15, 0.4 + j * 0.56, z - 0.01), e.p(x + 1.15, 0.72 + j * 0.56, z - 0.01), e.p(x + 0.15, 0.72 + j * 0.56, z - 0.01)], C.marino3); const q = e.p(x + 0.32, 0.56 + j * 0.56, z - 0.02); e.g.fillStyle = (j + ((e.t * 3) | 0)) % 4 === 0 || luz > 0 ? C.verde : C.miel; e.g.beginPath(); e.g.arc(q.x, q.y, 0.07 * q.s, 0, 7); e.g.fill(); } });
};
const mesa = (e, x, z, w = 1.5, d = 0.8) => { e.cajaZ(x, 0.78, z, w, 0.1, d, C.crema); e.cajaZ(x + 0.06, 0, z + 0.06, 0.1, 0.78, 0.1, C.crema); e.cajaZ(x + w - 0.16, 0, z + d - 0.16, 0.1, 0.78, 0.1, C.crema); };

const ESCENAS = {
  // Portada: gente que va llegando al evento.
  desfile(e) {
    e.yawBase = -0.2; e.cabeceo = 0.36; e.marco = [-8, 8, 1.9, -1.2, 1.4]; e.zoom = 1.1;
    const carriles = [-0.9, 0.3, 1.5]; const ritmo = [0, 0.5, 0.9];
    const sale = (i, x = -14) => { const pe = e.nueva(x, carriles[i] + rnd(-0.15, 0.15), { vel: rnd(2.2, 3.1), escarapela: Math.random() < 0.7 }); e.ir(pe, 15, pe.z, () => { pe.fuera = true; }); };
    for (let i = 0; i < 3; i++) for (let x = -13; x < 14; x += rnd(2.4, 4.4)) sale(i, x);
    e.paso = (dt) => { for (let i = 0; i < 3; i++) { ritmo[i] -= dt; if (ritmo[i] <= 0) { sale(i); ritmo[i] = rnd(1.1, 2); } } };
    e.fondo = () => { e.linea([-16, 0, -1.6], [16, 0, -1.6], C.miel, 1.4, 0.5); e.linea([-16, 0, 2.2], [16, 0, 2.2], C.miel, 1.4, 0.25); };
  },

  // Clientes: las empresas y la gente que las visita.
  clientes(e) {
    e.yawBase = -0.3; e.cabeceo = 0.46; e.marco = [-5.4, 5.4, 3.5, -2.8, 3.4]; e.zoom = 1.18;
    const eds = [{ x: -4.6, h: 2.5 }, { x: -1, h: 3.3 }, { x: 2.6, h: 2.1 }]; const luz = [0, 0, 0];
    const pasear = (pe) => {
      if (Math.random() < 0.55) { const i = (Math.random() * 3) | 0; e.ir(pe, eds[i].x + 1 + rnd(-0.3, 0.3), 1.3, () => { luz[i] = 1; e.chispa('ok', eds[i].x + 1, eds[i].h + 0.6, 2.4, { max: 0.9 }); pe.quieto = rnd(0.8, 1.6); pasear(pe); }); }
      else e.ir(pe, rnd(-4.6, 4.6), rnd(-2.4, 0.6), () => { pe.quieto = rnd(0.3, 1.2); pasear(pe); });
    };
    for (let i = 0; i < 7; i++) pasear(e.nueva(rnd(-4.6, 4.6), rnd(-2.4, 0.6), { vel: rnd(2.2, 3), escarapela: i % 2 === 0 }));
    eds.forEach((b, i) => e.objetos.push({ x: b.x + 1, y: 1.4, z: 2.4, r: 1.3, al: () => { luz[i] = 1; e.enfocar(b.x + 1, 1.4, 2.4, 1.6, 1.6); } }));
    e.paso = (dt) => { for (let i = 0; i < 3; i++) luz[i] = Math.max(0, luz[i] - dt * 1.5); };
    e.fondo = () => { e.piso(8, 5); e.suelo(-5.4, 0.9, 5.4, 1.7, '#1d2460', 0.8); eds.forEach((b, i) => edificio(e, b.x, 2, 2, b.h, 1.4, luz[i])); };
  },

  // CRM: cada oportunidad avanza de etapa hasta ganarse.
  crm(e) {
    e.yawBase = -0.22; e.cabeceo = 0.58; e.marco = [-8.3, 8.3, 2.6, -5, 3.4]; e.zoom = 1.25;
    const z = [{ a: -8.2, b: -2.9, n: 'CONTACTO', c: C.azul }, { a: -2.7, b: 2.7, n: 'COTIZACIÓN', c: C.miel }, { a: 2.9, b: 8.2, n: 'GANADA', c: C.verde }];
    let reloj = 0; const n = [0, 0, 0];
    const sale = (x = -11, k = 0) => {
      const pe = e.nueva(x, rnd(-2, 2.4), { vel: rnd(2.4, 3.1), dato: k });
      const sigue = () => { const q = z[pe.dato]; e.ir(pe, rnd(q.a + 0.9, q.b - 0.9), rnd(-2.2, 2.6), () => {
        if (pe.dato === 2) { e.confeti(pe.x, 1.9, pe.z, 22); e.saltar(pe, 4); pe.quieto = 1.1; e.ir(pe, 12, pe.z, () => { pe.fuera = true; }); return; }
        vuela(e, [pe.x, 1.1, pe.z], [z[pe.dato + 1].a + 1, 1.2, pe.z], z[pe.dato + 1].c, 0.9); pe.quieto = rnd(1, 2.2); pe.dato++; sigue();
      }); };
      sigue();
    };
    sale(-6, 0); sale(-4, 0); sale(-1, 1); sale(1, 1); sale(4, 2);
    e.paso = (dt) => { reloj -= dt; if (reloj <= 0 && e.gente.length < 9) { sale(); reloj = rnd(1.3, 2.2); } n.fill(0); e.gente.forEach((q) => n[q.x < -2.8 ? 0 : q.x < 2.8 ? 1 : 2]++); };
    e.fondo = () => {
      e.piso(12, 6.5);
      z.forEach((q) => { e.suelo(q.a, -3.2, q.b, 3.4, q.c, 0.2); e.linea([q.a, 0, -3.2], [q.b, 0, -3.2], q.c, 2.4, 0.9); e.linea([q.a, 0, 3.4], [q.b, 0, 3.4], q.c, 2.4, 0.9);
        e.poner(-99, () => e.texto((q.a + q.b) / 2, 0, -4.2, q.n, 0.5, q.c === C.azul ? C.azulClaro : q.c, '700')); });
    };
  },

  // Eventos: la gente entra sin filas y sale con su escarapela.
  eventos(e) {
    e.yawBase = -0.34; e.cabeceo = 0.44; e.marco = [-5.4, 5.4, 2.9, -2.6, 3]; e.zoom = 1.15;
    const carriles = [-1.3, 1.3]; const luces = [0, 0]; const ritmo = [0, 0.3];
    const sale = (i, x = -12) => { const pe = e.nueva(x, carriles[i] + rnd(-0.12, 0.12), { vel: rnd(3, 3.8), estado: 'entra', dato: i }); e.ir(pe, 13, pe.z, () => { pe.fuera = true; }); };
    for (let i = 0; i < 2; i++) for (let x = -11; x < 12; x += rnd(1.8, 2.8)) { sale(i, x); const pe = e.gente[e.gente.length - 1]; if (x > 0) { pe.estado = 'dentro'; pe.escarapela = true; } }
    e.paso = (dt) => {
      for (let i = 0; i < 2; i++) { ritmo[i] -= dt; if (ritmo[i] <= 0) { sale(i); ritmo[i] = rnd(0.6, 1); } luces[i] = Math.max(0, luces[i] - dt * 3.2); }
      for (const pe of e.gente) if (pe.estado === 'entra' && pe.x > 0) { pe.estado = 'dentro'; pe.escarapela = true; luces[pe.dato] = 1; e.chispa('ok', pe.x + 0.2, 2.05, pe.z, { vy: 1.3, max: 0.9 }); }
    };
    carriles.forEach((z, i) => e.objetos.push({ x: 0, y: 1.6, z, r: 1.1, al: () => { luces[i] = 1; e.chispa('ok', 0.2, 2.6, z, { max: 0.9 }); e.enfocar(0, 1.2, z, 1.7, 1.8); } }));
    e.fondo = () => {
      e.piso(13, 6.5);
      for (const z of carriles) { e.suelo(-13, z - 0.62, 13, z + 0.62, '#1d2460', 0.75); e.linea([-13, 0, z - 0.62], [13, 0, z - 0.62], C.miel, 1.1, 0.22); e.linea([-13, 0, z + 0.62], [13, 0, z + 0.62], C.miel, 1.1, 0.22); }
      carriles.forEach((z, i) => e.arco(0, z, luces[i]));
    };
  },

  // Calendario: un mes en el piso; cada día que alguien pisa se enciende.
  calendario(e) {
    e.yawBase = -0.26; e.cabeceo = 0.66; e.marco = [-5.4, 5.4, 2.2, -3.2, 4.2];
    const dias = []; for (let r = 0; r < 3; r++) for (let c = 0; c < 5; c++) dias.push({ x: -4 + c * 2, z: -2 + r * 2, luz: Math.random() < 0.25 ? 1 : 0 });
    const pasear = (pe) => { const d = elige(dias); e.ir(pe, d.x + rnd(-0.3, 0.3), d.z + rnd(-0.3, 0.3), () => { d.luz = 1; e.chispa('ok', d.x, 2, d.z, { max: 0.8 }); pe.quieto = rnd(0.7, 1.6); pasear(pe); }); };
    for (let i = 0; i < 5; i++) pasear(e.nueva(rnd(-4, 4), rnd(-2, 2), { vel: rnd(2.4, 3.2) }));
    dias.forEach((d) => e.objetos.push({ x: d.x, y: 0.1, z: d.z, r: 0.9, al: () => { d.luz = 1; } }));
    e.paso = (dt) => { for (const d of dias) d.luz = Math.max(0, d.luz - dt * 0.22); };
    e.fondo = () => {
      e.piso(8, 6);
      e.suelo(-5.1, 3.2, 5.1, 4.1, C.miel, 0.95);
      for (const x of [-3, 3]) e.cajaZ(x - 0.1, 0, 3.55, 0.2, 0.7, 0.2, C.crema);
      for (const d of dias) { e.suelo(d.x - 0.86, d.z - 0.86, d.x + 0.86, d.z + 0.86, '#1d2460', 0.9); if (d.luz > 0) e.suelo(d.x - 0.86, d.z - 0.86, d.x + 0.86, d.z + 0.86, C.miel, Math.min(0.85, d.luz * 1.6)); }
    };
  },

  // Inventario: del estante a la mesa de despacho, caja por caja.
  inventario(e) {
    e.yawBase = -0.32; e.cabeceo = 0.46; e.marco = [-5.6, 6, 3.1, -2.8, 3.6]; e.zoom = 1.04;
    const col = [C.terracota, C.miel, C.azul]; let listas = 1;
    const ciclo = (pe) => { const u = (Math.random() * 3) | 0; e.ir(pe, -4.2 + u * 2.6 + rnd(-0.4, 0.4), 1.6, () => { pe.estado = 'carga'; pe.dato = u; pe.quieto = 0.5; e.ir(pe, 3.3 + rnd(-0.2, 0.2), -1.2 + rnd(-0.3, 0.5), () => { pe.estado = ''; listas = listas >= 5 ? 1 : listas + 1; e.chispa('ok', 4.4, 2.2, -1.4, { max: 0.8 }); pe.quieto = 0.5; ciclo(pe); }); }); };
    for (let i = 0; i < 4; i++) ciclo(e.nueva(rnd(-4, 3), rnd(-2, 1), { vel: rnd(2.5, 3.2) }));
    e.objetos.push({ x: 4.6, y: 1, z: -1.4, r: 1.2, al: () => e.enfocar(4.6, 1, -1.4, 1.7, 1.8) });
    e.fondo = () => {
      e.piso(8, 5);
      for (let u = 0; u < 3; u++) { const x = -5.2 + u * 2.6;
        for (const px of [x, x + 2.1]) e.cajaZ(px, 0, 2.4, 0.12, 2.9, 0.9, C.crema);
        for (let n = 0; n < 3; n++) { e.cajaZ(x, 0.02 + n * 0.95, 2.4, 2.2, 0.08, 0.9, C.crema); for (let k = 0; k < 2; k++) if ((u + n + k) % 4 !== 3) e.poner(e.p(x + 1.1, 0, 2.85).z - 0.02 * (n + 1), () => e.caja(x + 0.25 + k * 0.95, 0.1 + n * 0.95, 2.5, 0.75, 0.6, 0.6, col[(u + n + k) % 3])); } }
      mesa(e, 3.9, -2, 1.5, 1.1);
      e.poner(e.p(4.65, 0, -1.45).z - 0.05, () => { for (let k = 0; k < listas; k++) e.caja(4 + (k % 2) * 0.62, 0.88 + ((k / 2) | 0) * 0.5, -1.75, 0.56, 0.46, 0.56, col[k % 3]); });
      for (const pe of e.gente) if (pe.estado === 'carga') e.poner(e.p(pe.x, 0, pe.z).z - 0.03, () => e.caja(pe.x - 0.28, 0.78 + pe.salto, pe.z - 0.56, 0.56, 0.46, 0.46, col[pe.dato % 3]));
    };
  },

  // Servidor local: el evento baja al equipo y las tabletas trabajan sin internet.
  servidor_local(e) {
    e.yawBase = -0.3; e.cabeceo = 0.46; e.marco = [-5.2, 5.4, 3.3, -2.8, 3.2]; e.zoom = 1.15;
    const mesas = [-3.6, 0, 3.6]; let reloj = 0.6, turno = 0, luz = 0;
    mesas.forEach((x) => e.nueva(x + 0.75, -0.3, { vel: 0, hz: -1 }));
    const va = e.nueva(-2, 0.8, { vel: 2.6 }); const ronda = () => e.ir(va, elige(mesas) + rnd(0, 1.5), rnd(0.5, 1.3), () => { va.quieto = rnd(0.8, 1.6); ronda(); }); ronda();
    e.objetos.push({ x: 0, y: 1.4, z: 2.4, r: 1.3, al: () => { luz = 1; mesas.forEach((x) => vuela(e, [0, 2.9, 2.4], [x + 0.75, 1.1, -1.2], C.verde)); e.enfocar(0, 1.4, 2.4, 1.6, 1.6); } });
    e.paso = (dt) => { reloj -= dt; luz = Math.max(0, luz - dt * 2); if (reloj <= 0) { const x = mesas[turno++ % 3]; vuela(e, [0, 2.9, 2.4], [x + 0.75, 1.1, -1.2], turno % 2 ? C.miel : C.azul); luz = 1; reloj = 0.9; } };
    e.fondo = () => {
      e.piso(8, 5);
      torre(e, -0.65, 1.9, luz);
      mesas.forEach((x) => { e.linea([0, 0, 1.9], [x + 0.75, 0, -0.8], C.miel, 1.4, 0.35); mesa(e, x, -1.6); e.poner(e.p(x + 0.75, 0, -1.2).z - 0.02, () => e.caja(x + 0.45, 0.9, -1.25, 0.6, 0.42, 0.06, C.marino3, 0.6)); });
    };
  },

  // Sincronización: lo hecho sin internet sube a la nube.
  sincronizacion(e) {
    e.yawBase = -0.28; e.cabeceo = 0.42; e.marco = [-5.6, 5.8, 3.9, -2.6, 2.4]; e.zoom = 1.12;
    let reloj = 0.4, sube = true, luz = 0;
    const a = e.nueva(-2.6, -0.8, { vel: 2.4 }), b = e.nueva(-3.4, -1.8, { vel: 2.4 });
    const ronda = (pe) => e.ir(pe, rnd(-4.6, -1), rnd(-2.2, -0.5), () => { pe.quieto = rnd(1, 2.2); ronda(pe); }); ronda(a); ronda(b);
    e.objetos.push({ x: 3.8, y: 2.9, z: -0.6, r: 1.5, al: () => { e.confeti(3.8, 3.2, -0.6, 26); e.saltar(a, 4); e.saltar(b, 4); } });
    e.paso = (dt) => { reloj -= dt; luz = Math.max(0, luz - dt * 2.4); if (reloj <= 0) { sube = !sube; const s = [-3.9, 2.8, 0.7], n = [3.8 + rnd(-0.8, 0.8), 2.9, -0.6]; if (sube) vuela(e, s, n, C.miel, 1.2); else vuela(e, n, s, C.azul, 1.2); luz = 1; reloj = 0.55; if (Math.random() < 0.18) e.chispa('ok', 3.8, 3.9, -0.6, { max: 0.9 }); } };
    e.fondo = () => {
      e.piso(8, 5);
      torre(e, -4.6, 0.2, luz);
      const sube2 = Math.sin(e.t * 1.6) * 0.1;
      e.poner(e.p(3.8, 0, -0.6).z, () => { e.g.fillStyle = 'rgba(4,6,24,.28)'; const q = e.p(3.8, 0, -0.6); e.g.beginPath(); e.g.ellipse(q.x, q.y, 1.5 * q.s, 0.45 * q.s, 0, 0, 7); e.g.fill();
        e.caja(2.2, 2.2 + sube2, -1.3, 3.2, 0.55, 1.4, C.azulClaro, 0.1); e.caja(2.8, 2.75 + sube2, -1.2, 1.3, 0.5, 1.2, C.azulClaro, 0.16); e.caja(3.7, 2.75 + sube2, -1.1, 1.2, 0.32, 1, C.azulClaro, 0.13); });
    };
  },

  // Cuentas de cobro: una fila corta, se revisa y se aprueba.
  cuentas_cobro(e) {
    e.yawBase = -0.32; e.cabeceo = 0.44; e.marco = [-4.6, 5.2, 2.8, -2.2, 2.2]; e.zoom = 1.2;
    const cola = []; let reloj = 0, atiende = 0, luz = 0;
    e.nueva(4.3, 0, { vel: 0, hx: -1, hz: 0, escarapela: true });
    const llega = (x) => { const pe = e.nueva(x, rnd(-0.2, 0.2), { vel: rnd(2.6, 3.1) }); cola.push(pe); };
    llega(1.4); llega(0.2); llega(-1.1);
    e.objetos.push({ x: 3.2, y: 1, z: 0, r: 1.2, al: () => { luz = 1; e.enfocar(3.2, 1, 0, 1.7, 1.8); } });
    e.paso = (dt) => {
      reloj -= dt; luz = Math.max(0, luz - dt * 2);
      if (reloj <= 0 && cola.length < 5) { llega(-10); reloj = rnd(1.4, 2.2); }
      cola.forEach((pe, i) => { pe.tx = 1.5 - i * 1.15; pe.tz = 0; });
      const f = cola[0];
      if (f && Math.abs(f.x - 1.5) < 0.2) { atiende += dt; if (atiende > 1.2) { atiende = 0; cola.shift(); luz = 1; vuela(e, [f.x, 1.1, 0], [3.3, 1.15, 0], C.miel, 0.7); e.chispa('ok', 3.3, 2.3, 0, { max: 1 }); e.saltar(f, 3.6); e.ir(f, 10, -3.4, () => { f.fuera = true; }); } }
    };
    e.fondo = () => {
      e.piso(8, 5); e.suelo(-6, -0.6, 2.2, 0.6, '#1d2460', 0.8);
      e.cajaZ(2.7, 0, -1.2, 0.9, 1.02, 2.4, C.crema, luz * 0.1);
      e.poner(e.p(3.15, 0, 0).z - 0.02, () => { e.caja(2.9, 1.04, -0.5, 0.5, 0.04, 0.7, '#ffffff'); e.caja(2.95, 1.04, 0.5, 0.3, 0.2 + luz * 0.15, 0.3, luz > 0 ? C.verde : C.miel); });
    };
  },

  // Configuración: tableros con perillas y un engranaje que no para.
  configuracion(e) {
    e.yawBase = -0.3; e.cabeceo = 0.44; e.marco = [-5, 5, 3.6, -2.2, 3.6]; e.zoom = 1.15;
    const cons = [-3.8, -0.6, 2.6]; const est = [0, 1, 2]; const col = [C.miel, C.verde, C.azul]; const luz = [0, 0, 0];
    const pasear = (pe) => { const i = (Math.random() * 3) | 0; e.ir(pe, cons[i] + 0.6 + rnd(-0.3, 0.3), 0.6, () => { est[i] = (est[i] + 1) % 3; luz[i] = 1; e.chispa('ok', cons[i] + 0.6, 2, 1.6, { max: 0.7 }); pe.quieto = rnd(0.8, 1.6); pasear(pe); }); };
    for (let i = 0; i < 3; i++) pasear(e.nueva(rnd(-4, 4), rnd(-2, 0), { vel: rnd(2.4, 3) }));
    cons.forEach((x, i) => e.objetos.push({ x: x + 0.6, y: 1, z: 1.6, r: 1, al: () => { est[i] = (est[i] + 1) % 3; luz[i] = 1; } }));
    const engrane = (cx, cy, r, dientes, giro, color) => { const pts = []; for (let k = 0; k < dientes * 4; k++) { const a = giro + k * Math.PI / (dientes * 2), rr = (k % 4 < 2) ? r : r * 0.78; pts.push(e.p(cx + Math.cos(a) * rr, cy + Math.sin(a) * rr, 3.5)); } e.poli(pts, color); const q = e.p(cx, cy, 3.5); e.g.fillStyle = C.marino2; e.g.beginPath(); e.g.arc(q.x, q.y, r * 0.3 * q.s, 0, 7); e.g.fill(); };
    e.paso = (dt) => { for (let i = 0; i < 3; i++) luz[i] = Math.max(0, luz[i] - dt * 2); };
    e.fondo = () => {
      e.piso(8, 5);
      e.poner(99, () => { engrane(-0.9, 2.1, 1.35, 10, e.t * 0.5, C.miel); engrane(1.55, 1.45, 0.85, 7, -e.t * 0.78 + 0.2, C.crema); });
      cons.forEach((x, i) => { e.cajaZ(x, 0, 1.3, 1.2, 1, 0.7, C.crema, luz[i] * 0.12);
        e.poner(e.p(x + 0.6, 0, 1.65).z - 0.02, () => { e.caja(x + 0.1, 1.02, 1.4, 1, 0.05, 0.5, C.marino3); e.caja(x + 0.18 + est[i] * 0.3, 1.07, 1.5, 0.22, 0.2, 0.3, col[est[i]], 0.15); }); });
    };
  },

  // Estado del sistema: una pantalla grande con el pulso y luces en verde.
  sistema(e) {
    e.yawBase = -0.26; e.cabeceo = 0.42; e.marco = [-4.8, 4.8, 3.6, -2.4, 3.5]; e.zoom = 1.15;
    let reloj = 1; const dots = [0, 0, 0, 0];
    e.nueva(-2.2, -0.6, { vel: 0, hz: 1 }); e.nueva(2.4, -0.6, { vel: 0, hz: 1 });
    const va = e.nueva(0, -1.6, { vel: 2.4 }); const ronda = () => e.ir(va, rnd(-4, 4), rnd(-2.2, -1.4), () => { va.quieto = rnd(1, 2); ronda(); }); ronda();
    e.objetos.push({ x: 0, y: 2.1, z: 3.2, r: 2.4, al: () => { dots.fill(1); e.enfocar(0, 2.1, 3.2, 1.5, 1.8); } });
    e.paso = (dt) => { reloj -= dt; for (let i = 0; i < 4; i++) dots[i] = Math.max(0, dots[i] - dt); if (reloj <= 0) { const i = (Math.random() * 4) | 0; dots[i] = 1; e.chispa('ok', -3 + i * 2, 3.7, 3.2, { max: 0.8 }); reloj = rnd(0.9, 1.6); } };
    e.fondo = () => {
      e.piso(8, 5);
      e.poner(99, () => {
        e.caja(-4.3, 0.75, 3.26, 8.6, 2.75, 0.14, C.crema);
        e.poli([e.p(-4.1, 0.95, 3.25), e.p(4.1, 0.95, 3.25), e.p(4.1, 3.3, 3.25), e.p(-4.1, 3.3, 3.25)], C.marino);
        const g = e.g; g.strokeStyle = C.miel; g.lineJoin = 'round'; g.lineCap = 'round'; g.beginPath();
        for (let i = 0; i <= 76; i++) { const x = -3.8 + i * 0.1, f = (((x - e.t * 2.2) % 2.6) + 2.6) % 2.6; const y = 1.9 + (f < 0.15 ? f / 0.15 * 0.8 : f < 0.35 ? 0.8 - (f - 0.15) / 0.2 * 1.4 : f < 0.5 ? -0.6 + (f - 0.35) / 0.15 * 0.6 : 0); const q = e.p(x, y, 3.24); g.lineWidth = 0.06 * q.s; if (i) g.lineTo(q.x, q.y); else g.moveTo(q.x, q.y); }
        g.stroke();
        dots.forEach((d, i) => { const q = e.p(-3 + i * 2, 2.95, 3.24); g.fillStyle = C.verde; g.globalAlpha = 0.55 + 0.45 * Math.max(d, Math.sin(e.t * 3 + i) * 0.5 + 0.5); g.beginPath(); g.arc(q.x, q.y, (0.11 + d * 0.06) * q.s, 0, 7); g.fill(); g.globalAlpha = 1; });
      });
      for (const x of [-3, 1.6]) { mesa(e, x, 0); e.poner(e.p(x + 0.75, 0, 0.4).z - 0.02, () => e.caja(x + 0.45, 0.9, 0.5, 0.6, 0.42, 0.06, C.marino3, 0.6)); }
    };
  },

  // Gastos: cada gasto suma a su barra.
  gastos(e) {
    e.yawBase = -0.34; e.cabeceo = 0.46; e.marco = [-4.8, 4.8, 3.7, -2.8, 2]; e.zoom = 1.08;
    const xs = [-3.4, -1.4, 0.6, 2.6]; const h = [0.9, 1.5, 1.1, 2]; const meta = h.slice(); const col = [C.azul, C.azulClaro, C.terracota, C.miel];
    const ciclo = (pe) => { const i = (Math.random() * 4) | 0; pe.estado = 'carga'; e.ir(pe, xs[i] + 0.6 + rnd(-0.2, 0.2), -0.5, () => {
      pe.estado = ''; meta[i] += 0.4; e.chispa('mas', xs[i] + 0.6, meta[i] + 0.7, 1, { color: C.mielClaro, max: 1 });
      if (meta[i] > 3.3) { e.confeti(xs[i] + 0.6, 3.4, 1, 26); for (let k = 0; k < 4; k++) meta[k] = rnd(0.7, 1.6); }
      pe.quieto = 0.4; e.ir(pe, -9, rnd(-2.6, -1), () => ciclo(pe)); }); };
    for (let i = 0; i < 4; i++) { const pe = e.nueva(-9 + i * 2.6, rnd(-2.6, -1), { vel: rnd(2.6, 3.2) }); ciclo(pe); }
    xs.forEach((x, i) => e.objetos.push({ x: x + 0.6, y: 1, z: 1, r: 1, al: () => { meta[i] += 0.4; e.chispa('mas', x + 0.6, meta[i] + 0.7, 1, { color: C.mielClaro }); } }));
    e.paso = (dt) => { for (let i = 0; i < 4; i++) h[i] += (meta[i] - h[i]) * Math.min(1, dt * 5); };
    e.fondo = () => {
      e.piso(8, 5); e.suelo(-4, 0.1, 4.4, 1.9, '#1d2460', 0.8);
      xs.forEach((x, i) => e.cajaZ(x, 0, 0.4, 1.2, h[i], 1.2, col[i]));
      for (const pe of e.gente) if (pe.estado === 'carga') e.poner(e.p(pe.x, 0, pe.z).z - 0.03, () => { const q = e.p(pe.x + 0.1, 1.05 + pe.salto, pe.z - 0.25); e.g.fillStyle = C.miel; e.g.beginPath(); e.g.arc(q.x, q.y, 0.17 * q.s, 0, 7); e.g.fill(); e.g.fillStyle = C.mielClaro; e.g.beginPath(); e.g.arc(q.x, q.y, 0.1 * q.s, 0, 7); e.g.fill(); });
    };
  },

  // Pollas: un partido en la cancha, el marcador arriba y la gente que celebra cuando acierta.
  pollas(e) {
    e.yawBase = -0.28; e.cabeceo = 0.5; e.marco = [-5.2, 5.2, 3.6, -2.8, 3.4]; e.zoom = 1.12;
    const bola = { x: 0, z: 0.4, vx: 2.2, vz: 0.9 }; const gol = [0, 0]; let luz = 0, reloj = 2.5;
    const hinchas = []; for (let i = 0; i < 6; i++) hinchas.push(e.nueva(-4 + i * 1.6, -2.1 + (i % 2) * 0.35, { vel: 0, hz: 1, manilla: i % 2 ? C.azul : C.terracota }));
    const jug = [e.nueva(-2, 0.4, { vel: 3.2, manilla: C.azul }), e.nueva(2, 0.8, { vel: 3.2, manilla: C.terracota })];
    const anota = (k) => { gol[k] = (gol[k] + 1) % 10; luz = 1; e.confeti(k ? 3.6 : -3.6, 1.6, 0.6, 22); hinchas.forEach((h, i) => { if (i % 2 === k) e.saltar(h, 3 + Math.random()); }); bola.x = 0; bola.z = 0.4; bola.vx = (k ? -1 : 1) * rnd(1.8, 2.6); bola.vz = rnd(-1, 1); };
    e.objetos.push({ x: 0, y: 3, z: 2.9, r: 1.6, al: () => anota((Math.random() * 2) | 0) });
    e.paso = (dt) => {
      luz = Math.max(0, luz - dt * 1.6); reloj -= dt;
      bola.x += bola.vx * dt; bola.z += bola.vz * dt;
      if (bola.z > 1.9 || bola.z < -0.9) bola.vz *= -1;
      if (bola.x > 3.7) anota(0); else if (bola.x < -3.7) anota(1);
      jug[0].tx = Math.min(-0.4, bola.x - 0.5); jug[0].tz = bola.z; jug[1].tx = Math.max(0.4, bola.x + 0.5); jug[1].tz = bola.z;
      if (reloj <= 0) { bola.vz = rnd(-1.4, 1.4); reloj = rnd(1.2, 2.4); }
    };
    e.fondo = () => {
      e.piso(8.4, 5.4); e.suelo(-4, -1.1, 4, 2.1, '#1f7a4d', 0.85);
      e.linea([0, 0.01, -1.1], [0, 0.01, 2.1], C.blanco, 1.6, 0.8); for (const x of [-4, 4]) e.linea([x, 0.01, -1.1], [x, 0.01, 2.1], C.blanco, 1.6, 0.8);
      for (const z of [-1.1, 2.1]) e.linea([-4, 0.01, z], [4, 0.01, z], C.blanco, 1.6, 0.8);
      for (const x of [-4.1, 3.95]) { e.cajaZ(x, 0, 0.1, 0.15, 1, 0.1, C.blanco); e.cajaZ(x, 0, 0.9, 0.15, 1, 0.1, C.blanco); e.cajaZ(x, 1, 0.1, 0.15, 0.1, 0.9, C.blanco); }
      e.poner(99, () => { e.caja(-1.5, 2.3, 3.1, 3, 1.3, 0.14, C.marino3, luz * 0.3); const g = e.g; const q = e.p(0, 2.95, 3.05); g.fillStyle = luz > 0 ? C.mielClaro : C.crema; g.font = `800 ${0.8 * q.s}px sans-serif`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(`${gol[0]} - ${gol[1]}`, q.x, q.y); });
      e.poner(e.p(bola.x, 0, bola.z).z - 0.02, () => { const q = e.p(bola.x, 0.18, bola.z); e.g.fillStyle = C.blanco; e.g.beginPath(); e.g.arc(q.x, q.y, 0.16 * q.s, 0, 7); e.g.fill(); });
    };
  },

  // Contabilidad: entra el dinero de las facturas a una balanza de dos columnas (facturado y cobrado) y a cada digitador le sale su pago.
  contabilidad(e) {
    e.yawBase = -0.3; e.cabeceo = 0.45; e.marco = [-5, 5, 3.6, -2.6, 2.6]; e.zoom = 1.12;
    const fila = []; let reloj = 0.6, paga = 0, luz = 0; const h = [2.3, 0.9]; const meta = h.slice();
    e.nueva(3.9, 0.9, { vel: 0, hx: -1, hz: 0, escarapela: true });
    const llega = (x) => { const pe = e.nueva(x, rnd(-1.1, -0.7), { vel: rnd(2.5, 3) }); fila.push(pe); };
    llega(1.2); llega(-0.2); llega(-1.6);
    e.objetos.push({ x: -3, y: 1.4, z: 2.2, r: 1.6, al: () => { meta[1] = Math.min(meta[0], meta[1] + 0.5); luz = 1; e.enfocar(-3, 1.4, 2.2, 1.6, 1.8); } });
    e.paso = (dt) => {
      reloj -= dt; luz = Math.max(0, luz - dt * 2);
      for (let i = 0; i < 2; i++) h[i] += (meta[i] - h[i]) * Math.min(1, dt * 4);
      if (reloj <= 0 && fila.length < 5) { llega(-10); reloj = rnd(1.6, 2.4); }
      fila.forEach((pe, i) => { pe.tx = 2.3 - i * 1.2; pe.tz = -0.9; });
      const f = fila[0];
      if (f && Math.abs(f.x - 2.3) < 0.25) { paga += dt; if (paga > 1.1) { paga = 0; fila.shift(); luz = 1;
        vuela(e, [3.6, 1.1, 0.6], [f.x, 1.2, f.z], C.miel, 0.7); e.chispa('ok', f.x, 2.3, f.z, { max: 0.9 }); e.saltar(f, 3.4);
        meta[1] += 0.35; if (meta[1] >= meta[0]) { e.confeti(-3, 3.4, 2.2, 24); meta[0] = rnd(2.2, 3); meta[1] = rnd(0.5, 1.1); }
        e.ir(f, 10, -2.4, () => { f.fuera = true; }); } }
    };
    e.fondo = () => {
      e.piso(8, 5); e.suelo(-4.4, 1.4, -1.6, 3, '#1d2460', 0.8);
      e.cajaZ(-4, 0, 1.8, 1, h[0], 1, C.miel); e.cajaZ(-2.7, 0, 1.8, 1, h[1], 1, C.verde, luz * 0.15);
      mesa(e, 3.1, 0.3, 1.6, 0.9);
      e.poner(e.p(3.6, 0, 0.7).z - 0.02, () => { e.caja(3.3, 0.9, 0.5, 0.7, 0.05, 0.5, C.blanco); e.caja(4.15, 0.9, 0.55, 0.3, 0.16 + luz * 0.14, 0.3, luz > 0 ? C.verde : C.miel); });
    };
  },

  // Empresas (SaaS): cada empresa en su espacio, con su propia gente.
  plataforma(e) {
    e.yawBase = -0.24; e.cabeceo = 0.54; e.marco = [-8.3, 8.3, 3.6, -3.4, 4]; e.zoom = 1.15;
    const z = [{ a: -8.2, b: -3.1, c: C.azul, h: 2.4 }, { a: -2.5, b: 2.5, c: C.miel, h: 3.2 }, { a: 3.1, b: 8.2, c: C.terracota, h: 2 }]; const luz = [0, 0, 0]; let reloj = 1;
    const pasear = (pe) => { const q = z[pe.dato]; e.ir(pe, rnd(q.a + 0.7, q.b - 0.7), rnd(-2.6, 1), () => { pe.quieto = rnd(0.4, 1.5); pasear(pe); }); };
    z.forEach((q, k) => { for (let i = 0; i < 4; i++) pasear(e.nueva(rnd(q.a + 0.7, q.b - 0.7), rnd(-2.6, 1), { dato: k, vel: rnd(2.2, 3), escarapela: true, manilla: q.c })); e.objetos.push({ x: (q.a + q.b) / 2, y: 1.4, z: 2.4, r: 1.4, al: () => { luz[k] = 1; e.confeti((q.a + q.b) / 2, q.h + 0.5, 2.4, 20); } }); });
    e.paso = (dt) => { reloj -= dt; for (let i = 0; i < 3; i++) luz[i] = Math.max(0, luz[i] - dt * 1.5); if (reloj <= 0) { const k = (Math.random() * 3) | 0; luz[k] = 1; e.chispa('ok', (z[k].a + z[k].b) / 2, z[k].h + 0.7, 2.4, { max: 0.9 }); reloj = rnd(1.2, 2.2); } };
    e.fondo = () => {
      e.piso(12, 6.5);
      z.forEach((q, k) => { e.suelo(q.a, -3.2, q.b, 3.6, q.c, 0.2); for (const zz of [-3.2, 3.6]) e.linea([q.a, 0, zz], [q.b, 0, zz], q.c, 2.4, 0.9); for (const xx of [q.a, q.b]) e.linea([xx, 0, -3.2], [xx, 0, 3.6], q.c, 2.4, 0.9); edificio(e, (q.a + q.b) / 2 - 1, 1.9, 2, q.h, 1.3, luz[k]); });
    };
  },
};

// ================= Arranque =================
function iniciar() {
  const reducir = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const vivas = new Map();
  const io = new IntersectionObserver((es) => es.forEach((en) => {
    const cv = en.target; let e = vivas.get(cv);
    if (en.isIntersecting && !e) { e = new Escena(cv, cv.dataset.escena || 'eventos'); vivas.set(cv, e); if (reducir) e.fijo(); }
    if (!e) return;
    e.visible = en.isIntersecting;
    if (!reducir) e.encender(e.visible && !document.hidden);
  }), { rootMargin: '80px' });
  document.querySelectorAll('canvas[data-escena]').forEach((cv) => {
    io.observe(cv);
    const zona = cv.closest('[data-pt-card]') || cv;
    // El mouse «roza» a las personitas (saltan con brillos); el clic entra a la opción, como cualquier enlace.
    zona.addEventListener('pointermove', (ev) => { const e = vivas.get(cv); if (!e || reducir || ev.pointerType === 'touch') return; const r = cv.getBoundingClientRect(); e.rozar(ev.clientX - r.left, ev.clientY - r.top); }, { passive: true });
    zona.addEventListener('pointerdown', (ev) => { const e = vivas.get(cv); if (!e) return; const r = cv.getBoundingClientRect(); if (ev.clientY <= r.bottom) e.tocar(ev.clientX - r.left, ev.clientY - r.top); if (reducir) e.pintar(); });
  });
  let tm = 0;
  addEventListener('resize', () => { clearTimeout(tm); tm = setTimeout(() => vivas.forEach((e) => { e.medir(); if (reducir || !e.viva) e.pintar(); }), 150); });
  document.addEventListener('visibilitychange', () => { if (!reducir) vivas.forEach((e) => e.encender(e.visible && !document.hidden)); });
  if (!reducir && matchMedia('(hover: hover) and (pointer: fine)').matches) {
    addEventListener('pointermove', (ev) => { const k = (ev.clientX / innerWidth - 0.5) * 0.22; vivas.forEach((e) => { if (e.viva) e.yawMeta = k; }); }, { passive: true });
  }
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar); else iniciar();
})();
