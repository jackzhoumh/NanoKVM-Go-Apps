import * as p from "three";
import { Vector3 as yt, Line3 as Va, Plane as ga, Triangle as Sa, BufferGeometry as Es, Float32BufferAttribute as ve, Mesh as Ma, Euler as za, Matrix3 as Ra, Matrix4 as Co } from "three";
import * as F from "cannon-es";
/*! open-dice-dnd (MIT). Includes ConvexHull (a port of quickhull3d by Mauricio Poppe), ConvexGeometry and DecalGeometry from the three.js r187 examples, MIT License, Copyright (c) 2010-2026 three.js authors. Full notices: THIRD_PARTY_NOTICES.txt */
const ye = { vertices: [[1, 1, 1], [-1, -1, 1], [-1, 1, -1], [1, -1, -1]], faces: [[1, 0, 2, 1], [0, 1, 3, 2], [0, 3, 2, 3], [1, 2, 3, 4]], faceValues: ["", 1, 2, 3, 4] }, on = { vertices: [
  [-1, -1, -1],
  [1, -1, -1],
  [1, 1, -1],
  [-1, 1, -1],
  [-1, -1, 1],
  [1, -1, 1],
  [1, 1, 1],
  [-1, 1, 1]
], faces: [
  [0, 3, 2, 1, 1],
  [1, 2, 6, 5, 2],
  [0, 1, 5, 4, 3],
  [3, 7, 6, 2, 4],
  [0, 4, 7, 3, 5],
  [4, 5, 6, 7, 6]
], faceValues: ["", 1, 2, 3, 4, 5, 6] }, Ze = { vertices: [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], faces: [
  [0, 2, 4, 1],
  [0, 4, 3, 2],
  [0, 3, 5, 3],
  [0, 5, 2, 4],
  [1, 3, 4, 5],
  [1, 4, 2, 6],
  [1, 2, 5, 7],
  [1, 5, 3, 8]
], faceValues: ["", 1, 2, 3, 4, 5, 6, 7, 8] }, _n = 11, kt = (() => {
  const e = [], t = _n - 1, n = [
    [5, 7, 11, 0],
    [4, 2, 10, 1],
    [1, 3, 11, 2],
    [0, 8, 10, 3],
    [7, 9, 11, 4],
    [8, 6, 10, 5],
    [9, 1, 11, 6],
    [2, 0, 10, 7],
    [3, 5, 11, 8],
    [6, 4, 10, 9],
    [1, 0, 2, t],
    [1, 2, 3, t],
    [3, 2, 4, t],
    [3, 4, 5, t],
    [5, 4, 6, t],
    [5, 6, 7, t],
    [7, 6, 8, t],
    [7, 8, 9, t],
    [9, 8, 0, t],
    [9, 0, 1, t]
  ];
  for (let s = 0, l = 0; s < 10; ++s, l += Math.PI * 2 / 10)
    e.push([Math.cos(l), Math.sin(l), 0.105 * (s % 2 ? 1 : -1)]);
  return e.push([0, 0, -1]), e.push([0, 0, 1]), { vertices: e, faces: n, faceValues: ["", 1, 10, 2, 9, 3, 8, 4, 7, 5, 6] };
})(), fe = (() => {
  const e = (1 + Math.sqrt(5)) / 2, t = 1 / e;
  return { vertices: [
    [0, t, e],
    [0, t, -e],
    [0, -t, e],
    [0, -t, -e],
    [e, 0, t],
    [e, 0, -t],
    [-e, 0, t],
    [-e, 0, -t],
    [t, e, 0],
    [t, -e, 0],
    [-t, e, 0],
    [-t, -e, 0],
    [1, 1, 1],
    [1, 1, -1],
    [1, -1, 1],
    [1, -1, -1],
    [-1, 1, 1],
    [-1, 1, -1],
    [-1, -1, 1],
    [-1, -1, -1]
  ], faces: [
    [2, 14, 4, 12, 0, 1],
    [15, 9, 11, 19, 3, 2],
    [16, 10, 17, 7, 6, 3],
    [6, 7, 19, 11, 18, 4],
    [6, 18, 2, 0, 16, 5],
    [18, 11, 9, 14, 2, 6],
    [1, 17, 10, 8, 13, 7],
    [1, 13, 5, 15, 3, 8],
    [13, 8, 12, 4, 5, 9],
    [5, 4, 14, 9, 15, 10],
    [0, 12, 8, 10, 16, 11],
    [3, 19, 7, 17, 1, 12]
  ], faceValues: ["", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] };
})(), Xe = (() => {
  const e = (1 + Math.sqrt(5)) / 2;
  return { vertices: [
    [-1, e, 0],
    [1, e, 0],
    [-1, -e, 0],
    [1, -e, 0],
    [0, -1, e],
    [0, 1, e],
    [0, -1, -e],
    [0, 1, -e],
    [e, 0, -1],
    [e, 0, 1],
    [-e, 0, -1],
    [-e, 0, 1]
  ], faces: [
    [0, 11, 5, 1],
    [0, 5, 1, 2],
    [0, 1, 7, 3],
    [0, 7, 10, 4],
    [0, 10, 11, 5],
    [1, 5, 9, 6],
    [5, 11, 4, 7],
    [11, 10, 2, 8],
    [10, 7, 6, 9],
    [7, 1, 8, 10],
    [3, 9, 4, 11],
    [3, 4, 2, 12],
    [3, 2, 6, 13],
    [3, 6, 8, 14],
    [3, 8, 9, 15],
    [4, 9, 5, 16],
    [2, 4, 11, 17],
    [6, 2, 10, 18],
    [8, 6, 7, 19],
    [9, 8, 1, 20]
  ], faceValues: ["", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20] };
})();
function Ya(e, t) {
  const n = e[t[0]], o = e[t[1]], s = e[t[2]];
  return new p.Vector3().subVectors(o, n).cross(new p.Vector3().subVectors(s, n)).normalize();
}
function se(e, t, n) {
  let o = [], s = [], l = new Array(e.length);
  const a = t.map((c) => Ya(e, c));
  for (let c = 0; c < e.length; ++c) l[c] = [];
  for (let c = 0; c < t.length; ++c) {
    let i = t[c], r = i.length - 1, d = new p.Vector3(), u = new Array(r);
    for (let m = 0; m < r; ++m) {
      let b = e[i[m]].clone();
      d.add(b), l[i[m]].push(u[m] = o.push(b) - 1);
    }
    d.divideScalar(r);
    for (let m = 0; m < r; ++m) {
      let b = o[u[m]];
      b.subVectors(b, d).multiplyScalar(n).addVectors(b, d);
    }
    u.push(i[r]), s.push(u);
  }
  for (let c = 0; c < t.length - 1; ++c)
    for (let i = c + 1; i < t.length; ++i) {
      let r = [], d = -1;
      for (let b = 0; b < t[c].length - 1; ++b) {
        let h = t[i].indexOf(t[c][b]);
        h >= 0 && h < t[i].length - 1 && (d >= 0 && b !== d + 1 ? r.unshift([c, b], [i, h]) : r.push([c, b], [i, h]), d = b);
      }
      if (r.length !== 4) continue;
      const m = a[c].dot(a[i]) > 0.9999 ? Math.max(t[c][t[c].length - 1], t[i][t[i].length - 1]) : -1;
      s.push([
        s[r[0][0]][r[0][1]],
        s[r[1][0]][r[1][1]],
        s[r[3][0]][r[3][1]],
        s[r[2][0]][r[2][1]],
        m
      ]);
    }
  for (let c = 0; c < l.length; ++c) {
    let i = l[c], r = [i[0]], d = i.length - 1;
    for (; d; ) {
      for (let u = t.length; u < s.length; ++u) {
        let m = s[u].indexOf(r[r.length - 1]);
        if (m >= 0 && m < 4) {
          --m === -1 && (m = 3);
          let b = s[u][m];
          if (i.indexOf(b) >= 0) {
            r.push(b);
            break;
          }
        }
      }
      --d;
    }
    r.push(-1), s.push(r);
  }
  return { vectors: o, faces: s };
}
const ko = /* @__PURE__ */ new Map();
function le(e, t) {
  let n = ko.get(e);
  return n || (n = t(), n.userData.shared = !0, ko.set(e, n)), n;
}
function ae(e, t, n, o, s) {
  let l = new p.BufferGeometry();
  for (let b = 0; b < e.length; ++b)
    e[b] = e[b].multiplyScalar(n);
  let a = [];
  const c = [], i = [], r = new p.Vector3(), d = new p.Vector3();
  let u, m = 0;
  for (let b = 0; b < t.length; ++b) {
    let h = t[b], G = h.length - 1, y = Math.PI * 2 / G;
    u = h[G] + 1;
    for (let Z = 0; Z < G - 2; ++Z)
      a.push(...e[h[0]].toArray()), a.push(...e[h[Z + 1]].toArray()), a.push(...e[h[Z + 2]].toArray()), r.subVectors(e[h[Z + 2]], e[h[Z + 1]]), d.subVectors(e[h[0]], e[h[Z + 1]]), r.cross(d), r.normalize(), c.push(...r.toArray()), c.push(...r.toArray()), c.push(...r.toArray()), i.push((Math.cos(s) + 1 + o) / 2 / (1 + o), (Math.sin(s) + 1 + o) / 2 / (1 + o)), i.push((Math.cos(y * (Z + 1) + s) + 1 + o) / 2 / (1 + o), (Math.sin(y * (Z + 1) + s) + 1 + o) / 2 / (1 + o)), i.push((Math.cos(y * (Z + 2) + s) + 1 + o) / 2 / (1 + o), (Math.sin(y * (Z + 2) + s) + 1 + o) / 2 / (1 + o));
    let f = (G - 2) * 3;
    for (let Z = 0; Z < f / 3; Z++)
      l.addGroup(m, 3, u), m += 3;
  }
  return l.setAttribute("position", new p.Float32BufferAttribute(a, 3)), l.setAttribute("normal", new p.Float32BufferAttribute(c, 3)), l.setAttribute("uv", new p.Float32BufferAttribute(i, 2)), l.boundingSphere = new p.Sphere(new p.Vector3(), n), l;
}
let wa = (e) => {
  const t = document.createElement("canvas");
  return t.width = t.height = e, t;
}, Ca = (e) => new Path2D(e);
function zt(e) {
  return wa(e);
}
function As(e) {
  return Ca(e);
}
const ka = /* @__PURE__ */ new Set(["6", "9", "60", "90"]);
function Wn(e) {
  return ka.has(String(e));
}
function Ds(e) {
  return Math.max(128, Math.pow(2, Math.floor(Math.log(e) / Math.log(2))));
}
function $n(e, t, n) {
  e.fillStyle = n, e.fillRect(0, 0, t, t);
}
function Sn(e, t, n, o, s) {
  e.font = n / (1 + 2 * 1) + "pt Arial", e.textAlign = "center", e.textBaseline = "middle", e.fillStyle = o;
  const l = n / 2, a = n / 2 + s;
  if (e.fillText(t, l, a), Wn(t)) {
    const c = e.measureText(t).width, i = a + n * 0.165;
    e.beginPath(), e.strokeStyle = o, e.lineWidth = Math.max(3, n * 0.02), e.moveTo(l - c / 2, i), e.lineTo(l + c / 2, i), e.stroke();
  }
}
function sn(e, t, n, o) {
  const s = n.scale ?? 1, l = (n.offsetX ?? 0) * o, a = (n.offsetY ?? 0) * o, c = (n.rotation ?? 0) * Math.PI / 180, i = o * 0.7 * s;
  e.save(), e.translate(o / 2 + l, o / 2 + a), e.rotate(c), e.drawImage(t, -i / 2, -i / 2, i, i), e.restore();
}
function va({
  text: e,
  textColor: t,
  backgroundColor: n,
  decal: o,
  decalRegistry: s,
  isSecret: l = !1,
  textOffsetY: a = 0
}) {
  const c = Ds(75) * 2, i = zt(c), r = i.getContext("2d");
  $n(r, c, n);
  const d = new p.Texture(i);
  if (d.needsUpdate = !0, l)
    return Sn(r, "?", c, t, a), d.needsUpdate = !0, d;
  if (o && o.src && s) {
    const u = s.get(o.src);
    return u ? (sn(r, u, o, c), d.needsUpdate = !0, d) : (Sn(r, String(e), c, t, a), d.needsUpdate = !0, s.load(o.src).then((m) => {
      r.clearRect(0, 0, c, c), $n(r, c, n), sn(r, m, o, c), d.needsUpdate = !0;
    }).catch(() => {
    }), d);
  }
  return Sn(r, String(e), c, t, a), d.needsUpdate = !0, d;
}
function vo(e, t, n, o) {
  e.font = n / 5 + "pt Arial", e.textAlign = "center", e.textBaseline = "middle", e.fillStyle = o, e.fillText(t, n / 2, n / 2 - n * 0.3);
}
function Os(e, t, n, o) {
  const s = n.scale ?? 1, l = (n.offsetX ?? 0) * o, a = (n.offsetY ?? 0) * o, c = (n.rotation ?? 0) * Math.PI / 180, i = o * 0.28 * s;
  e.save(), e.translate(o / 2 + l, o / 2 - o * 0.3 + a), e.rotate(c), e.drawImage(t, -i / 2, -i / 2, i, i), e.restore();
}
function Ka({
  values: e,
  textColor: t,
  backgroundColor: n,
  decals: o,
  decalRegistry: s
}) {
  const l = Ds(125) * 2, a = zt(l), c = a.getContext("2d"), i = new p.Texture(a);
  i.needsUpdate = !0;
  const r = () => {
    c.setTransform(1, 0, 0, 1, 0, 0), $n(c, l, n);
    for (let d = 0; d < e.length; d++) {
      const u = String(e[d]), m = o && u ? o[u] : null, b = m && m.src && s ? s.get(m.src) : null;
      b ? Os(c, b, m, l) : m && m.src && s ? (vo(c, u, l, t), s.load(m.src).then(() => {
        r(), i.needsUpdate = !0;
      }).catch(() => {
      })) : vo(c, u, l, t), c.translate(l / 2, l / 2), c.rotate(Math.PI * 2 / 3), c.translate(-l / 2, -l / 2);
    }
  };
  return r(), i;
}
const Pt = Object.freeze({
  d4: Object.freeze({ sides: 3, tab: -0.1, af: Math.PI * 7 / 6, shape: "triCorners" }),
  d6: Object.freeze({ sides: 4, tab: 0.1, af: Math.PI / 4, shape: "square" }),
  d8: Object.freeze({ sides: 3, tab: 0, af: -Math.PI / 8, shape: "tri" }),
  d10: Object.freeze({ sides: 3, tab: 0, af: Math.PI * 6 / 5, shape: "kite" }),
  d12: Object.freeze({ sides: 5, tab: 0.2, af: -Math.PI / 8, shape: "pent" }),
  d20: Object.freeze({ sides: 3, tab: -0.2, af: -Math.PI / 8, shape: "tri" }),
  d100: Object.freeze({ sides: 3, tab: 0, af: Math.PI * 6 / 5, shape: "kite" })
});
function ce(e, t) {
  return t / (2 * (1 + e.tab));
}
function Fa(e, t) {
  const n = ce(e, t), o = t / 2, s = [];
  for (let l = 0; l < e.sides; l++) {
    const a = Math.PI * 2 * l / e.sides + e.af;
    s.push([o + n * Math.cos(a), o - n * Math.sin(a)]);
  }
  return s;
}
function qs(e, t, n) {
  const o = ce(t, n);
  e.translate(n / 2, n / 2), e.scale(o, -o), e.rotate(t.af);
}
function Na(e, t) {
  const n = Fa(e, t), o = t / 2;
  return n.map((s, l) => {
    const a = n[(l + 1) % n.length];
    let c = [a[1] - s[1], s[0] - a[0]];
    const i = Math.hypot(c[0], c[1]) || 1;
    return c = [c[0] / i, c[1] / i], c[0] * (s[0] - o) + c[1] * (s[1] - o) < 0 && (c = [-c[0], -c[1]]), { n: c, h: c[0] * s[0] + c[1] * s[1] };
  });
}
const Ko = ["noise", "marble", "veins", "scales", "pour", "circuit", "felt"];
function _s(e) {
  let t = 2166136261;
  for (let n = 0; n < e.length; n++)
    t ^= e.charCodeAt(n), t = Math.imul(t, 16777619);
  return t >>> 0;
}
function ke(e, t, n) {
  let o = Math.imul(t, 374761393) + Math.imul(n, 668265263) + e | 0;
  return o = Math.imul(o ^ o >>> 13, 1274126177), ((o ^ o >>> 16) >>> 0) / 4294967296;
}
const Fo = (e) => e * e * (3 - 2 * e);
function $s(e, t, n) {
  const o = Math.floor(t), s = Math.floor(n), l = t - o, a = n - s, c = ke(e, o, s), i = ke(e, o + 1, s), r = ke(e, o, s + 1), d = ke(e, o + 1, s + 1), u = Fo(l), m = Fo(a);
  return (c * (1 - u) + i * u) * (1 - m) + (r * (1 - u) + d * u) * m;
}
function Bt(e, t, n, o = 4) {
  let s = 0, l = 0.5, a = 1, c = 0;
  for (let i = 0; i < o; i++)
    s += l * $s(e + i * 101 >>> 0, t * a, n * a), c += l, l *= 0.5, a *= 2;
  return s / c;
}
const Me = (e) => e < 0 ? 0 : e > 1 ? 1 : e;
function Ta(e, t, n, o, s) {
  const l = n * s, a = o * s;
  switch (e) {
    case "marble": {
      const c = Bt(t, l, a, 4);
      return Me(0.5 + 0.5 * Math.sin((l + a) * 2.2 + c * 6));
    }
    case "veins": {
      const c = Bt(t, l, a, 5), i = 1 - Math.abs(2 * c - 1);
      return Me(Math.pow(Math.max(0, i), 6));
    }
    case "scales": {
      const i = 1 / Math.max(2, Math.round(s)), r = i * 0.72, d = i * 0.68, u = Math.floor(o / r);
      let m = 0.15;
      for (let b = 0; b <= 1; b++) {
        const h = u - b, G = h & 1 ? 0.5 : 0, y = h * r;
        if (o < y) continue;
        const f = Math.round(n / i - G);
        for (let Z = -1; Z <= 1; Z++) {
          const X = (f + Z + G) * i, L = Math.hypot(n - X, o - y);
          if (L <= d) {
            const V = 0.3 + 0.7 * Math.pow(1 - L / d, 0.55);
            if (b === 0) return Me(V);
            m = Math.max(m, V);
          }
        }
      }
      return Me(m);
    }
    default:
      return Me(Bt(t, l, a, 4));
  }
}
function ln(e) {
  const t = parseInt(e.slice(1), 16);
  return [t >> 16 & 255, t >> 8 & 255, t & 255];
}
const tl = (e) => e < 0 ? 0 : e > 1 ? 1 : e;
function Ha(e, t, n) {
  const o = tl((n - e) / (t - e));
  return o * o * (3 - 2 * o);
}
function Pa(e, t) {
  const n = e.map(ln), o = n.length - 1;
  if (o <= 0) return n[0].slice();
  const s = tl(t) * o, l = Math.min(o - 1, Math.floor(s)), a = s - l, c = n[l], i = n[l + 1];
  return [c[0] + (i[0] - c[0]) * a, c[1] + (i[1] - c[1]) * a, c[2] + (i[2] - c[2]) * a];
}
function Ja({ seed: e, size: t, palette: n, warp: o = 4, scale: s = 3, lacing: l = null }) {
  const a = e >>> 0, c = a + 7 >>> 0, i = a + 13 >>> 0, r = a + 21 >>> 0, d = new Uint8ClampedArray(t * t * 3), u = new Float32Array(t * t), m = l ? ln(l.color) : null, b = l ? l.width ?? 0.02 : 0;
  for (let h = 0; h < t; h++) {
    const G = h / t * s;
    for (let y = 0; y < t; y++) {
      const f = y / t * s, Z = Bt(a, f, G), X = Bt(c, f + o * Z, G + o * Z), L = Bt(i, f + 1.25 * o * X, G + 1.25 * o * X), V = Ha(0.25, 0.75, L), W = h * t + y;
      u[W] = V;
      let [x, S, R] = Pa(n, V);
      m && Math.abs(Bt(r, 2 * f + 3 * X, 2 * G + 3 * X) - 0.5) < b && (x += (m[0] - x) * 0.7, S += (m[1] - S) * 0.7, R += (m[2] - R) * 0.7), d[W * 3] = x, d[W * 3 + 1] = S, d[W * 3 + 2] = R;
    }
  }
  return { rgb: d, value: u };
}
const Ua = 0.015, Qa = 0.025, No = [[1, 0], [0, 1], [-1, 0], [0, -1]];
function Ba(e, t, n, o, s, l) {
  const a = Math.max(0, Math.round(Math.min(n, s))), c = Math.min(t - 1, Math.round(Math.max(n, s))), i = Math.max(0, Math.round(Math.min(o, l))), r = Math.min(t - 1, Math.round(Math.max(o, l)));
  for (let d = i; d <= r; d++) {
    const u = d * t;
    for (let m = a; m <= c; m++) e[u + m] = 255;
  }
}
function Ia(e, t, n, o, s) {
  const l = s * s, a = Math.max(0, Math.floor(n - s)), c = Math.min(t - 1, Math.ceil(n + s)), i = Math.max(0, Math.floor(o - s)), r = Math.min(t - 1, Math.ceil(o + s));
  for (let d = i; d <= r; d++) {
    const u = d + 0.5 - o, m = d * t;
    for (let b = a; b <= c; b++) {
      const h = b + 0.5 - n;
      h * h + u * u <= l && (e[m + b] = 255);
    }
  }
}
function ja({ seed: e, size: t, grid: n = 12, density: o = 40 }) {
  const s = e >>> 0, l = new Uint8ClampedArray(t * t), a = t / n, c = (u) => (u + 0.5) * a, i = Ua * t / 2, r = Qa * t, d = [];
  for (let u = 0; u < o; u++) {
    let m = 0;
    const b = () => ke(s, u + 1, ++m);
    let h = Math.floor(b() * n), G = Math.floor(b() * n), y = Math.floor(b() * 4);
    const f = 3 + Math.floor(b() * 6);
    d.push([h, G]);
    for (let Z = 0; Z < f; Z++) {
      Z > 0 && b() < 0.5 && (y = y + (b() < 0.5 ? 1 : 3) & 3);
      let X = 1 + Math.floor(b() * 4), [L, V] = No[y], W = h + L * X, x = G + V * X;
      if (W < 0 || W >= n || x < 0 || x >= n) {
        y = y + 2 & 3, [L, V] = No[y];
        const S = L > 0 ? n - 1 - h : L < 0 ? h : V > 0 ? n - 1 - G : G;
        X = Math.min(X, S), W = h + L * X, x = G + V * X;
      }
      if (X > 0) {
        const S = c(h), R = c(G), z = c(W), v = c(x);
        Ba(l, t, Math.min(S, z) - i, Math.min(R, v) - i, Math.max(S, z) + i, Math.max(R, v) + i), h = W, G = x;
      }
    }
    d.push([h, G]);
  }
  for (const [u, m] of d) Ia(l, t, c(u), c(m), r);
  return { mask: l, pads: o * 2 };
}
function Ea({ seed: e, size: t, color: n, color2: o, contrast: s = 0.3 }) {
  const l = e >>> 0, a = l + 3 >>> 0, c = new Uint8ClampedArray(t * t * 3), i = new Float32Array(t * t), r = ln(n), d = ln(o);
  for (let u = 0; u < t; u++)
    for (let m = 0; m < t; m++) {
      const b = 0.5 * $s(l, 0.9 * m, 0.9 * u) + 0.5 * Bt(a, m / 40, u / 40, 3), h = (1 - b) * s, G = u * t + m;
      i[G] = b, c[G * 3] = r[0] + (d[0] - r[0]) * h, c[G * 3 + 1] = r[1] + (d[1] - r[1]) * h, c[G * 3 + 2] = r[2] + (d[2] - r[2]) * h;
    }
  return { rgb: c, value: i };
}
function Aa(e, t, n, o = 1) {
  const s = new Uint8ClampedArray(t * n * 4), l = (a, c) => {
    const i = a < 0 ? 0 : a >= t ? t - 1 : a, r = c < 0 ? 0 : c >= n ? n - 1 : c;
    return e[r * t + i] / 255;
  };
  for (let a = 0; a < n; a++)
    for (let c = 0; c < t; c++) {
      const i = l(c + 1, a - 1) + 2 * l(c + 1, a) + l(c + 1, a + 1) - (l(c - 1, a - 1) + 2 * l(c - 1, a) + l(c - 1, a + 1)), r = l(c - 1, a + 1) + 2 * l(c, a + 1) + l(c + 1, a + 1) - (l(c - 1, a - 1) + 2 * l(c, a - 1) + l(c + 1, a - 1));
      let d = -i * o, u = r * o, m = 1;
      const b = Math.hypot(d, u, m);
      d /= b, u /= b, m /= b;
      const h = (a * t + c) * 4;
      s[h] = Math.round((d * 0.5 + 0.5) * 255), s[h + 1] = Math.round((u * 0.5 + 0.5) * 255), s[h + 2] = Math.round((m * 0.5 + 0.5) * 255), s[h + 3] = 255;
    }
  return s;
}
const bt = (e) => Number(e.toFixed(4)).toString();
function To(e, t, n) {
  const o = Math.PI * 2 * t / e;
  return [Math.cos(o) * n, Math.sin(o) * n];
}
function Ee(e, t, n) {
  return `M ${bt(e + n)} ${bt(t)} A ${bt(n)} ${bt(n)} 0 1 0 ${bt(e - n)} ${bt(t)} A ${bt(n)} ${bt(n)} 0 1 0 ${bt(e + n)} ${bt(t)} Z`;
}
function Da(e, { corners: t = !1 } = {}) {
  const n = [];
  for (let s = 0; s < e; s++) {
    const [l, a] = To(e, s, 0.94), [c, i] = To(e, (s + 1) % e, 0.94);
    if (n.push({ d: `M ${bt(l)} ${bt(a)} L ${bt(c)} ${bt(i)}`, stroke: 0.06, fill: !1 }), !t) {
      const r = (l + c) / 2, d = (a + i) / 2, u = r * 0.5, m = d * 0.5;
      n.push({ d: `M ${bt(l)} ${bt(a)} Q ${bt(u)} ${bt(m)} ${bt(c)} ${bt(i)}`, stroke: 0.04, fill: !1 });
      const b = 0.25 * l + 0.5 * u + 0.25 * c, h = 0.25 * a + 0.5 * m + 0.25 * i;
      n.push({ d: Ee(b, h, 0.038), stroke: 0, fill: !0 });
    }
    n.push({ d: Ee(l, a, 0.06), stroke: 0, fill: !0 });
  }
  return t && (n.push({ d: Ee(0, 0, 0.14), stroke: 0.035, fill: !1 }), n.push({ d: Ee(0, 0, 0.045), stroke: 0, fill: !0 })), n;
}
const D = (e) => Number(e.toFixed(4)).toString();
function Le(e, t, n) {
  const o = Math.PI * 2 * t / e;
  return [Math.cos(o) * n, Math.sin(o) * n];
}
function Lt(e, t, n) {
  return `M ${D(e + n)} ${D(t)} A ${D(n)} ${D(n)} 0 1 0 ${D(e - n)} ${D(t)} A ${D(n)} ${D(n)} 0 1 0 ${D(e + n)} ${D(t)} Z`;
}
function Oa(e, t, n, o, s) {
  const l = Math.cos(s) * n, a = Math.sin(s) * n, c = D(s * 180 / Math.PI);
  return `M ${D(e + l)} ${D(t + a)} A ${D(n)} ${D(o)} ${c} 1 0 ${D(e - l)} ${D(t - a)} A ${D(n)} ${D(o)} ${c} 1 0 ${D(e + l)} ${D(t + a)} Z`;
}
function be(e) {
  return e.map(([t, n], o) => `${o ? "L" : "M"} ${D(t)} ${D(n)}`).join(" ") + " Z";
}
function qa(e) {
  const t = [];
  for (let o = 0; o < e; o++) {
    const [s, l] = Le(e, o, 0.94), [a, c] = Le(e, (o + 1) % e, 0.94);
    t.push({ d: `M ${D(s)} ${D(l)} L ${D(a)} ${D(c)}`, stroke: 0.06, fill: !1 }), t.push({ d: Lt(s, l, 0.06), stroke: 0, fill: !0 });
  }
  return t;
}
const _a = 0.8, $a = 0.045, Ho = 0.035, tc = 0.022;
function ec(e) {
  const t = [];
  for (let n = 0; n < e; n++) {
    const o = Math.PI * 2 * n / e, [s, l] = Le(e, n, _a);
    for (let a = 0; a < 3; a++) {
      const c = o + a * Math.PI * 2 / 3;
      t.push({ d: Lt(s + Math.cos(c) * Ho, l + Math.sin(c) * Ho, $a), stroke: 0, fill: !0 });
    }
    t.push({ d: Lt(s, l, tc), stroke: 0, fill: !0 });
  }
  return t;
}
const Po = 0.94, nc = 0.035, oc = 0.03, Jo = 32, sc = 0.06;
function lc(e) {
  const t = e === 3 ? 3 : 4, n = [];
  for (let o = 0; o < e; o++) {
    const [s, l] = Le(e, o, Po), [a, c] = Le(e, (o + 1) % e, Po), i = a - s, r = c - l, d = Math.hypot(i, r), u = -r / d, m = i / d;
    for (const b of [1, -1]) {
      const h = [];
      for (let G = 0; G <= Jo; G++) {
        const y = G / Jo, f = b * nc * Math.sin(t * Math.PI * y);
        h.push(`${G ? "L" : "M"} ${D(s + i * y + u * f)} ${D(l + r * y + m * f)}`);
      }
      n.push({ d: h.join(" "), stroke: oc, fill: !1 });
    }
    n.push({ d: Lt(s, l, sc), stroke: 0, fill: !0 });
  }
  return n;
}
const Uo = 0.94, ac = 0.3, cc = { 3: 0.45, 4: 0.5, 5: 0.54 }, Qo = { at: 0.54, radius: 0.2 }, ic = [0.065, 0.032], rc = [0.04, 0.02], el = 0.03, nl = { main: 0.035, branch: 0.022, twig: 0.015 }, an = 24;
function dc(e) {
  let t = e >>> 0;
  return () => (t = Math.imul(t, 1664525) + 1013904223 >>> 0, t / 4294967296);
}
const Mn = (e, t, n) => t + (n - t) * e(), $t = (e, t) => [e * Math.cos(t), e * Math.sin(t)], cn = ([e, t]) => {
  const n = Math.hypot(e, t) || 1;
  return [e / n, t / n];
}, Wt = ([e, t], n) => [e * Math.cos(n) - t * Math.sin(n), e * Math.sin(n) + t * Math.cos(n)];
function Bo(e, t, n, o, s) {
  const l = 1 - s, a = l * l * l, c = 3 * l * l * s, i = 3 * l * s * s, r = s * s * s;
  return [a * e[0] + c * t[0] + i * n[0] + r * o[0], a * e[1] + c * t[1] + i * n[1] + r * o[1]];
}
function Io(e, t, n, o, s) {
  const l = 1 - s;
  return cn([
    3 * l * l * (t[0] - e[0]) + 6 * l * s * (n[0] - t[0]) + 3 * s * s * (o[0] - n[0]),
    3 * l * l * (t[1] - e[1]) + 6 * l * s * (n[1] - t[1]) + 3 * s * s * (o[1] - n[1])
  ]);
}
function jo(e, t, n, o) {
  const s = 1 - o;
  return [s * s * e[0] + 2 * s * o * t[0] + o * o * n[0], s * s * e[1] + 2 * s * o * t[1] + o * o * n[1]];
}
function Eo(e, t, n, o) {
  return cn([(1 - o) * (t[0] - e[0]) + o * (n[0] - t[0]), (1 - o) * (t[1] - e[1]) + o * (n[1] - t[1])]);
}
function uc(e, t) {
  const n = [];
  for (let s = 0; s < e; s++) n.push($t(1, Math.PI * (2 * s + 1) / e));
  const o = [{ x: 0, y: 0, r: t ? ac : cc[e] || 0.5 }];
  if (t) for (let s = 0; s < e; s++) {
    const [l, a] = Le(e, s, Qo.at);
    o.push({ x: l, y: a, r: Qo.radius });
  }
  return { apothem: Math.cos(Math.PI / e), normals: n, discs: o, leaf: t ? rc : ic };
}
function rn(e, t, n) {
  return t.every(([o, s]) => e.normals.every(([l, a]) => o * l + s * a <= e.apothem - n) && e.discs.every((l) => Math.hypot(o - l.x, s - l.y) > l.r + 0.01));
}
function ol(e, t, n) {
  return { d: Oa(e[0] + t[0] * n[0], e[1] + t[1] * n[0], n[0], n[1], Math.atan2(t[1], t[0])), stroke: 0, fill: !0 };
}
function sl(e, t, n) {
  const o = [e[0] + t[0] * 2 * n[0], e[1] + t[1] * 2 * n[0]], s = [-t[1] * n[1], t[0] * n[1]], l = [e[0] + t[0] * n[0], e[1] + t[1] * n[0]];
  return [o, [l[0] + s[0], l[1] + s[1]], [l[0] - s[0], l[1] - s[1]]];
}
function Ao(e, t, n, o, s, l) {
  const a = [];
  for (let i = 1; i <= an; i++) a.push(Bo(t, n, o, s, i / an));
  const c = Io(t, n, o, s, 1);
  return !rn(e, [t], 1e-9) || !rn(e, [...a, n, o, ...sl(s, c, e.leaf)], el) ? null : {
    at: (i) => Bo(t, n, o, s, i),
    tangent: (i) => Io(t, n, o, s, i),
    stem: { d: `M ${D(t[0])} ${D(t[1])} C ${D(n[0])} ${D(n[1])} ${D(o[0])} ${D(o[1])} ${D(s[0])} ${D(s[1])}`, stroke: nl[l], fill: !1 },
    leaf: ol(s, c, e.leaf)
  };
}
function mc(e, t, n, o, s, l) {
  const a = [t[0] + n[0] * o, t[1] + n[1] * o], c = [-n[1], n[0]];
  for (let i = 0; i < 4; i++) {
    const r = i < 3 ? s / 2 ** i : 0, d = [(t[0] + a[0]) / 2 + c[0] * r, (t[1] + a[1]) / 2 + c[1] * r], u = [];
    for (let b = 1; b <= an; b++) u.push(jo(t, d, a, b / an));
    const m = Eo(t, d, a, 1);
    if (!(!rn(e, [t], 1e-9) || !rn(e, [...u, d, ...sl(a, m, e.leaf)], el)))
      return {
        at: (b) => jo(t, d, a, b),
        tangent: (b) => Eo(t, d, a, b),
        stem: { d: `M ${D(t[0])} ${D(t[1])} Q ${D(d[0])} ${D(d[1])} ${D(a[0])} ${D(a[1])}`, stroke: nl[l], fill: !1 },
        leaf: ol(a, m, e.leaf)
      };
  }
  return null;
}
function Do(e, t, n, o, s, l) {
  for (const a of n)
    for (const c of [1, 0.75, 0.55, 0.4]) {
      const i = o * c, r = mc(e, t, a, i, s * i, l);
      if (r) return r;
    }
  return null;
}
function hc(e, { corners: t = !1 } = {}) {
  const n = dc(_s(`vines:${e}:${t ? "corners" : "centre"}`)), o = uc(e, t), s = o.apothem * Uo, l = [], a = (c) => l.push(c.stem, c.leaf);
  for (let c = 0; c < e; c++) {
    const i = Math.PI * (2 * c + 1) / e, r = $t(s, i), d = n() < 0.5 ? 1 : -1, u = Math.PI * 2 * (c + (d > 0 ? 1 : 0)) / e;
    let m = null;
    if (t) {
      const R = d, z = Math.PI / 180;
      for (const [v, g] of [[22, 0.4], [18, 0.4], [26, 0.38], [14, 0.4], [20, 0.36]]) {
        const K = $t(0.37, i + R * 8 * z), U = $t(0.335, i + R * (v + 8) * z), B = $t(g, i + R * v * z);
        if (m = Ao(o, r, K, U, B, "main"), m) break;
      }
    } else {
      const R = $t(Uo, u), z = (g) => [r[0] + (R[0] - r[0]) * g, r[1] + (R[1] - r[1]) * g], v = (g, K) => {
        const U = cn([-g[0], -g[1]]);
        return [g[0] + U[0] * K, g[1] + U[1] * K];
      };
      t: for (const [g, K] of [[0.1, 0.16], [0.07, 0.12], [0.04, 0.08], [0.02, 0.04], [0, 0.01]])
        for (const U of [0.82, 0.76, 0.7, 0.64, 0.58]) {
          const B = v(z(0.33), g), N = v(z(0.66), K), A = $t(U, u);
          if (m = Ao(o, r, B, N, A, "main"), m) break t;
        }
    }
    if (!m) continue;
    a(m);
    const b = Mn(n, 0.3, 0.5), h = m.at(b), G = m.tangent(b), y = cn([-h[0], -h[1]]), f = [-y[0], -y[1]], Z = t ? [Wt(f, 0.6), Wt(f, -0.6), Wt(G, 1.2), Wt(G, -1.2)] : [Wt(f, Mn(n, 0.4, 0.9) * (n() < 0.5 ? 1 : -1)), Wt(G, 1), Wt(G, -1), f], X = Do(o, h, Z, 0.32 * o.apothem, 0.25, "branch");
    if (!X) continue;
    a(X);
    const L = Mn(n, 0.45, 0.7), V = X.at(L), W = X.tangent(L), x = [Wt(W, 0.9), Wt(W, -0.9), Wt(W, 0.5), Wt(W, -0.5)], S = Do(o, V, x, 0.16 * o.apothem, 0.2, "twig");
    S && a(S);
  }
  return l;
}
const pc = /^[a-z0-9]+(-[a-z0-9]+)*$/, bc = /^[MLHVCSQTAZmlhvcsqtaz0-9 .,\-eE]+$/, Gc = ["nonzero", "evenodd"], Oo = [...new Set(Object.values(Pt).map((e) => e.shape))], yc = Object.freeze(["filigree", "frame", "corners", "knotwork", "vines"]), Zc = Object.freeze(["sunburst", "star", "crown", "skull"]), dn = /* @__PURE__ */ new Map(), un = /* @__PURE__ */ new Map(), fc = Object.freeze([]);
function Gt(e) {
  throw new Error(`open-dice-dnd: ${e}`);
}
function ll(e) {
  return (!Array.isArray(e) || e.length === 0) && Gt("art paths must be a non-empty array of { d, stroke, fill }"), Object.freeze(e.map((t, n) => {
    const o = `paths[${n}]`;
    (!t || typeof t != "object") && Gt(`${o} must be { d, stroke, fill }`), (typeof t.d != "string" || !t.d.trim()) && Gt(`${o}.d: path data required`), bc.test(t.d) || Gt(`${o}.d: path data may only use the commands M L H V C S Q T A Z (or lowercase) and numbers`), t.fill != null && typeof t.fill != "boolean" && Gt(`${o}.fill must be true or false`);
    const s = t.fill === !0;
    s ? t.stroke != null && !(typeof t.stroke == "number" && t.stroke >= 0) && Gt(`${o}.stroke: a fill path's stroke must be 0`) : (typeof t.stroke != "number" || !Number.isFinite(t.stroke) || t.stroke <= 0) && Gt(`${o}.stroke: a stroke path needs a positive stroke width`), t.rule != null && !Gc.includes(t.rule) && Gt(`${o}.rule must be nonzero or evenodd`);
    const l = { d: t.d, stroke: s ? 0 : t.stroke, fill: s };
    return t.rule && (l.rule = t.rule), Object.freeze(l);
  }));
}
function al(e, t, n, o) {
  (typeof t != "string" || !pc.test(t)) && Gt(`${e} art id must be kebab-case (a-z, 0-9, single hyphens), got ${JSON.stringify(t)}`), n.includes(t) && Gt(`${e} art "${t}" is built in and cannot be replaced`), o.has(t) && Gt(`${e} art "${t}" is already registered`);
}
function Qu(e, t) {
  al("decor", e, yc, dn);
  const n = `(expected an object mapping face shapes ${Oo.join(", ")} to path lists)`;
  (!t || typeof t != "object" || Array.isArray(t)) && Gt(`decor art "${e}" needs a face shape map ${n}`);
  const o = Object.keys(t);
  o.length === 0 && Gt(`decor art "${e}" needs at least one face shape ${n}`);
  const s = {};
  for (const l of o)
    Oo.includes(l) || Gt(`decor art "${e}": unknown face shape "${l}" ${n}`), s[l] = ll(t[l]);
  dn.set(e, Object.freeze(s));
}
function Bu(e, t) {
  al("emblem", e, Zc, un), un.set(e, ll(t));
}
function Xc(e) {
  return dn.has(e);
}
function cl(e) {
  return un.has(e);
}
function Lc(e, t) {
  const n = dn.get(e);
  return n || Gt(`unknown decor art "${e}"`), Object.prototype.hasOwnProperty.call(n, t) ? n[t] : fc;
}
function xc(e) {
  const t = un.get(e);
  return t || Gt(`unknown emblem art "${e}"`), t;
}
const il = ["tri", "triCorners", "square", "kite", "pent"], Wc = { tri: 3, triCorners: 3, square: 4, pent: 5 };
function ze(e) {
  const t = {};
  for (const n of il)
    t[n] = n === "kite" ? [] : e(Wc[n], { corners: n === "triCorners" });
  return t;
}
const rl = Object.freeze({
  filigree: ze(Da),
  frame: ze(qa),
  corners: ze(ec),
  knotwork: ze(lc),
  vines: ze(hc)
}), dl = (e) => Object.prototype.hasOwnProperty.call(rl, e);
function ul(e) {
  return dl(e) || Xc(e);
}
function Vc(e, t) {
  if (!ul(e)) throw new Error(`open-dice-dnd: unknown decor art "${e}"`);
  if (!il.includes(t)) throw new Error(`open-dice-dnd: unknown face shape "${t}"`);
  return dl(e) ? rl[e][t] : Lc(e, t);
}
const Nt = (e, t) => Object.freeze(t ? { d: e, stroke: 0, fill: !0, rule: t } : { d: e, stroke: 0, fill: !0 });
function gc() {
  const e = [];
  for (let t = 0; t < 16; t++) {
    const n = Math.PI * 2 * t / 16, o = t % 2 ? 0.82 : 1, s = 0.38, l = 0.1;
    e.push(Nt(be([
      [Math.cos(n - l) * s, Math.sin(n - l) * s],
      [Math.cos(n) * o, Math.sin(n) * o],
      [Math.cos(n + l) * s, Math.sin(n + l) * s]
    ])));
  }
  return e.push(Nt(Lt(0, 0, 0.42))), e;
}
function Sc() {
  const e = [];
  for (let t = 0; t < 10; t++) {
    const n = t % 2 ? 0.4 : 1, o = Math.PI / 2 + Math.PI * t / 5;
    e.push([Math.cos(o) * n, Math.sin(o) * n]);
  }
  return [Nt(be(e))];
}
function Mc() {
  const e = be([
    [-0.66, -0.66],
    [0.66, -0.66],
    [0.66, -0.3],
    [0.6, 0.55],
    [0.3, -0.05],
    [0, 0.72],
    [-0.3, -0.05],
    [-0.6, 0.55],
    [-0.66, -0.3]
  ]), t = [-0.33, 0, 0.33].map((n) => Lt(n, -0.48, 0.07)).join(" ");
  return [
    Nt(`${e} ${t}`, "evenodd"),
    Nt(Lt(-0.6, 0.66, 0.11)),
    Nt(Lt(0, 0.83, 0.11)),
    Nt(Lt(0.6, 0.66, 0.11))
  ];
}
function zc() {
  const e = Lt(0, 0.18, 0.72), t = `${Lt(-0.29, 0.22, 0.19)} ${Lt(0.29, 0.22, 0.19)}`, n = be([[0, 0.02], [-0.1, -0.26], [0.1, -0.26]]), o = be([[-0.38, -0.5], [0.38, -0.5], [0.38, -0.86], [0.3, -0.92], [-0.3, -0.92], [-0.38, -0.86]]), s = [-0.2, 0, 0.2].map((l) => be([[l - 0.03, -0.62], [l + 0.03, -0.62], [l + 0.03, -0.88], [l - 0.03, -0.88]])).join(" ");
  return [Nt(`${e} ${t} ${n}`, "evenodd"), Nt(`${o} ${s}`, "evenodd")];
}
const ml = Object.freeze({
  sunburst: Object.freeze(gc()),
  star: Object.freeze(Sc()),
  crown: Object.freeze(Mc()),
  skull: Object.freeze(zc())
}), hl = (e) => Object.prototype.hasOwnProperty.call(ml, e);
function Rc(e) {
  return hl(e) || cl(e);
}
function Yc(e) {
  if (hl(e)) return ml[e];
  if (cl(e)) return xc(e);
  throw new Error(`open-dice-dnd: unknown emblem art "${e}"`);
}
const wc = {
  // Cinzel, licence in OFL.txt
  OpenDiceNumerals: "d09GMgABAAAAAAcoAA4AAAAAC4gAAAbPAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAG4MgHCgGYD9TVEFUKgBEEQgKiiyIVQscAAE2AiQDNAQgBYNkByAbpAnIxIfHTXs/hEoC1KFKmWEVqBo105nDzsu5MlOLnLjnj/uVbgWnNYD/6LdNFRaRtrO0gKuRtrPWV3RYwec3fuMHzrfErhbopQt+PAQEAIPZiAWVV1BWB9VY94IJqEBDpH4KBaP98ybgEeGGngYFjyiJBwPct7hO4o3fwYCF6fGUfoT10p/S59IPAJf0gTT5nXRHeq/C+pM2Lv0t/QvsH2ryZ+kz6fdM+F/p78rqf6U/pJ/gqfH+HoWqV+En0kfSN9LF3mRh4KNF4TAoT4je+Mgu6XsY4lZ9J4j0jfSF9C8oEBAw28cCLwM3Ju4BGjKG726T815PyHmhO5CxWBrA90CbaVhhxmxoD9Erh7vAsnSjBxQgYOHmKaWPbd9fjUoPvdgXY6nrwZMYtZg6tiEdNU01WUuDDaQDsSTymJnXIfNDNnSl2WsqKivy8Tp0yJLd+v9hqkF2iyzQAU/RUfIrdYy26TYNHgsBf+9YKKjFg0MLCAU0YEghjWX9gAxlk6Gx7foAjweDj+VPQdaSfTpYoxLpW+m2dG0E3CwmIJIELxqUhXgwAB8xvRGgmhE2mhCxMCBAWT+KAmjaWxE4xyJnFTqzOs80U9G8XLm0R+mpGHXyPOwcx0wLAnGIYv00BzvPOkXiEJSEmT5C5My6S+fOzQbr3Azavolh/Fsbtooi6+R52DmO44ys8+hJC1unICdFkWokDiGP49ApDlq669o5vZO/jkoKJZrzYm1EYDT74dNnvrrjSvw5rp5pOCqONrI00zmjT+ncqmHrVKTbfphlodCwzqNktKtO5HleN1FMSNWsJ3BL+FpBqFO39jqPhrCjAZWFsPOnWefZoY+d0G845K/eelPkbxPNq+MEodHBNbSyLx1llXXPY32B7EuDVIW0dnU6xLX8Qbx+41kx2HEn8cAp2LdfTznMH80LhVmOvSevXjUkHOLA8fn7r+4ljh0nbqRuEO4I9eptP+MMM32Kwxv88Tnrj2oCNl3jhDsCEUWxUdwBd+dOMv99YN917Ngx49ObXg7yP3Am/KWdJ0/uJS6BmebAtE+fII6TrPM47Mdi5kOe9zjkee0xkR9GouBy04pmm2ty0uZa0dzUtLLZ5pqctLlWNjeaMrNcr72W5crMyHK99lqWC51MgFqldjKdB75/LoYJDvlmhkwtaQI80fG55YVnS8IbfMylC605Tdkxpra8msrisjTxuvZsCWFSP3qfWdHc1zBcOGoashYWVt/NkRW0NeH/i4UYMCQVxRn/K3r/YHie/7tzihMyErrbcxfPvIf8FnRqTFebaWlOTE8sapwRG3Srymwtt/lIRTPOJDeQKsb4iHLEgNxw52bm8rPOS9PlfctCpx5lgheYmTuvqr3ULBPiyWhUGhxJUvuHTtb43a/qTLN2W6jiguGxnBWhC9z2BNlLVFUzCuMtJZbywsIVbHnYvVW1lL8ubT2DH99LbAudqksd93uwutJ36h2z6WPf6uhEv1zbk8989P+Q9vNSRbHPh/razOzk0XnZDaQey/NynBjqSnRNLN6YCW+J2R6mjcl55Zq+Jqo9ut1c+989Y0G12vbw9tCKzYvnvE9Q4ZGeVN8bnZ3Ra0wrTYiy2qr0n372nlGZw1i9Xn/9LbP2sYf/WlBpzInV58Vl57Yut9RaWvwKzcY8Ynjry1br7K47mbUFyLdVPdn98M/a4MRuu+0Hm/H+WSW4d05iW8hUXeqE3/1VNT7z3oowfeRbZZH75dmefPrD7wctQilb4vPT7Np05KWOzMuoxRry2EuvdSa6JpZsyIT71GCvNX9sfmuNTsc8cLnwg/F4cWHWZX3wAO2RP0cRnxMTl1JWzqz30m7Whm/Wal8I174AAJB+BAFAAXXGr37s9Er/zUMm+xIArna8GggA7yTF0tL7/z8sL5fdAoEbKAAA+S5iX8etdK30/n/fysu/VYT5HUryK2KpRxBNHoKZGkYUFQczNQp3yoxgahFiqBnwoVqhpxYhmtyAB/7+n+6mxAS8sQje44GMrI/Bqu8aR/+Ngq/iUmIhUOAY9i+27QOLDJF40EJDjXkWOYLRZHGDGjazColQuAjF2wBAj3esEf0YxiCGsMCpX4ApzEcqLPy++ejFPAxjCgsYNlpD4GvHEI1JzMMgLKhEAcqQi2FMYBn6MYYo2DCJMfShAf2Yhz42iQnoEItoWK0+VarrafotaahAJSqQj7RxqaCvgc3l/VNYulRiIxg5sDq76VCHIfRDR9ZbhXlCcgT96MX6c7DwALCtTZ8PHYyH4R/EcON9F6IH0ejFJMZhQQXyUIxa5MLmBuSjBhYiYPpTotIs6WXEwgQAAAA=",
  // Share Tech Mono, licence in OFL-share-tech-mono.txt
  OpenDiceMono: "d09GMgABAAAAAASoAA0AAAAACNgAAARXAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAGx4cLgZgAEQRCAqHUIYMCxwAATYCJAMcBCAFhFoHIBsTB8gEAv7drHkJtdA6t2KEmgjBpLDu/nfqnqO1VSHSIESxSuq0wIkOYr4NMY8QKpEETd4z6TWkT19K/MdgE5sdxEe6qUEACoPqV0R7p81HNAaqNl2fUQiXXwEZHu43cc74qZimjZ43AxPaQ7wuS6rYRQRIW6RebdAWGmIEpSI/JhkjYtoEfVtm+IZfCzpoRqVJnq/H68R8flYTNyJ+le4FVLJRcvKbkBGpCQPF/mii60ilhiYmPpXiVZH+kf6y/lwQSgwSuk7CBuJmMCCEGFHvFEsIYNBkIrMYcZIWyq9LBkNiTIyxf1pCv75xUQMSE9Uf6GuIi42IG2UwRnzyqqJseV3Iq98wGre+hvT2/Yqy5V6koW/eZzRufUDIvcEInwgaDUZixcSbN08Ksfp+RRGGeaw6dS3fdxQPwAtT+szsAyYXba9BnFDEUGOvUR3AiAIZyXEo0Hq48LAgjxk+ZEIYtjBVEXEMU+olYnXweSG4k2kq374Gq+7LIBveKsjPqutVp/igUPOqDAgvpk9MBPe9LL44dq3ehSK8N28eLeQXoBdFPDnv3nnZXfnv5/NAIBywm+zhgHeSL+R3mBwhv2+S7/C36ab0b80Jd8XfdW39j4u/K46franbytxrSkbOnq51aETX/TdhYWan+Z2MRbYZwWE+f27peyff3vvi9zZrL2esTmt4lbY5szRzomWBZao22nzQ4sm0ZK7S5vkDVneTfUJzWtBHxrHnA1Oeco9/fdGn/k+1Hu0YZ61Oa3itti2zNHOlZYFl7WiT9sAzOfag5prGA8FQsD2tPRT0TPKHfcHlto0Z75injwm4Nd+MmNKj6f3Tj6r7zK3p014nNOtnrWP0zXCIx6xOa3hQ2Gn1+oLNae3OJpdXc5gcXs3V5GxvTgv6fnjp4XSP2nk71bzQ4skUmekLfAssxZYFlokZv6RWst9n5Nious21Lf/ZoXcW3ZnWMcq/+NhPu5f0KzWXZCy3zb10QJ17ety4ce8DPrn92Omop1aNTKj/LVqWvzwWezF967eLqy89+U+D/rF+h/yzHASIeicIB/JNPWmo1j/WP5Z/fsPIYVZIg/Dp+4YxgcksJshCRjOJAKNYQSyNYzPRZL7JXRWQdn3RTDgpMsQE/+bvjR6CQ3gXlBLxPK+UCbBo2oArIxjACGUkuZS/N55yYBLzmMcsaimiiLmMZQ6TmcU8kBQy9/3TKGQmc5hIEU46seFlEqOZw3h8jGds4x47M5nBTArwMJ6JzGcaygUA5gTAsesqJRRSTDFleJT2NGYxCSfTYAEJjWM+bU7SOcxk8m4taiqz2jCrDRw9rpRiSihPPIJLYRszmcViqTDxGlSqZDOWnFCHSslH5YIH8S9mVjhhO8x1hBmkLjmgihjgxmXXz89kLvNoZuxpbyFj69x0DQtHyxRikJNED/7JzOviYmHudcOvHhqHSqc0XAhyMJrpLKezroMp67+T1PdQ+uT3DgEAAA=="
}, mn = {
  OpenDiceNumerals: { fallback: 'Georgia, "Times New Roman", serif', weight: "700" },
  OpenDiceMono: { fallback: '"Courier New", monospace', weight: "400" }
}, Cc = "OpenDiceNumerals";
function pl(e) {
  const t = mn[e];
  return t ? `${e}, ${t.fallback}` : e;
}
let Ae = null, bl = !1;
function yo() {
  return bl;
}
async function kc(e) {
  try {
    const t = new FontFace(
      e,
      `url(data:font/woff2;base64,${wc[e]})`,
      { weight: mn[e].weight }
    );
    return await t.load(), document.fonts.add(t), !0;
  } catch (t) {
    return console.warn(`open-dice-dnd: the numeral font ${e} failed to load; using ${mn[e].fallback} instead.`, t), !1;
  }
}
function Gl() {
  return Ae || (Ae = (async () => {
    if (typeof document > "u" || typeof FontFace > "u" || !document.fonts)
      return !1;
    const e = await Promise.all(Object.keys(mn).map(kc));
    return bl = !0, e.every(Boolean);
  })(), Ae);
}
function It(e) {
  const t = parseInt(e.slice(1), 16);
  return [t >> 16 & 255, t >> 8 & 255, t & 255];
}
function yl([e, t, n]) {
  return "#" + [e, t, n].map((o) => Math.max(0, Math.min(255, Math.round(o))).toString(16).padStart(2, "0")).join("");
}
function jt(e, t) {
  const n = It(e);
  return yl(n.map((o) => t >= 0 ? o + (255 - o) * t : o * (1 + t)));
}
function Pe(e, t) {
  return `rgb(0, ${Math.round(e * 255)}, ${Math.round(t * 255)})`;
}
function We(e, t) {
  if (!(t < 1)) return e;
  const n = Math.max(0, t);
  return yl(It(e).map((o) => o * n));
}
const Je = 256, Zl = 0.445, qo = 0.266, vc = 0.3, zn = 0.5, Rn = Object.freeze({ band: 0.1, plain: 0.06, corner: 0.04 }), Kc = -0.38, Fc = 0.4, Nc = 0.55, Tc = 0.85, Hc = 0.6, to = 0.5, fl = 0.8, Rt = (e) => jt(e, Kc);
function Xl(e, t) {
  return `${e.numeral.weight} ${Math.round(t)}px ${pl(e.numeral.font)}`;
}
const _o = /* @__PURE__ */ new Set();
function Zo(e, t) {
  _o.has(e) || (_o.add(e), console.warn(t));
}
function fo(e, t) {
  try {
    return Vc(e, t);
  } catch (n) {
    return Zo(`decor:${e}`, `${n.message}; painting without it.`), [];
  }
}
function Pc(e) {
  try {
    return Yc(e);
  } catch (t) {
    return Zo(`emblem:${e}`, `${t.message}; painting the numeral instead.`), null;
  }
}
const Fe = /* @__PURE__ */ new Map();
function $o(e) {
  return e ? e.values ? e.values.map(String).join(",") : e.text === void 0 || e.text === null ? "" : String(e.text) : "";
}
function eo(e, t, n = "") {
  const o = !!e.body.texture.perFace && n !== "", s = o ? `${e.id}|${t}|${n}` : `${e.id}|${t}`;
  let l = Fe.get(s);
  if (l) return l;
  const a = _s(o ? `${e.id}:${t}:${n}` : `${e.id}:${t}`);
  return l = Jc(e, a), Fe.set(s, l), l;
}
function ts(e, t) {
  for (let n = 0, o = 0; o < t.length; n += 4, o += 3)
    e[n] = t[o], e[n + 1] = t[o + 1], e[n + 2] = t[o + 2], e[n + 3] = 255;
}
function Jc(e, t) {
  const n = Je, o = e.body.texture, s = zt(n), l = s.getContext("2d"), a = l.createImageData(n, n), c = a.data;
  let i, r = null;
  if (o.kind === "pour") {
    const d = o.lacing ? { color: Rt(o.lacing.color), width: o.lacing.width } : null, u = Ja({ seed: t, size: n, palette: o.palette.map(Rt), warp: o.warp, scale: o.scale, lacing: d });
    i = u.value, ts(c, u.rgb);
  } else if (o.kind === "felt") {
    const d = o.color2 || jt(e.body.color, -0.35), u = Ea({ seed: t, size: n, color: Rt(e.body.color), color2: Rt(d), contrast: o.contrast });
    i = u.value, ts(c, u.rgb);
  } else if (o.kind === "circuit") {
    r = ja({ seed: t, size: n, grid: o.grid, density: o.density }).mask, i = new Float32Array(n * n);
    const d = It(Rt(e.body.color)), u = It(Rt(o.color2)), m = o.contrast ?? 0.6;
    for (let b = 0; b < n * n; b++) {
      const h = r[b] ? 1 : 0;
      i[b] = h;
      const G = h * m;
      c[b * 4] = d[0] + (u[0] - d[0]) * G, c[b * 4 + 1] = d[1] + (u[1] - d[1]) * G, c[b * 4 + 2] = d[2] + (u[2] - d[2]) * G, c[b * 4 + 3] = 255;
    }
  } else {
    const { kind: d, color2: u, scale: m, contrast: b } = o, h = It(Rt(e.body.color)), G = It(Rt(u));
    i = new Float32Array(n * n);
    for (let y = 0; y < n; y++)
      for (let f = 0; f < n; f++) {
        const Z = Ta(d, t, f / n, y / n, m), X = Z * b, L = y * n + f;
        i[L] = Z, c[L * 4] = h[0] + (G[0] - h[0]) * X, c[L * 4 + 1] = h[1] + (G[1] - h[1]) * X, c[L * 4 + 2] = h[2] + (G[2] - h[2]) * X, c[L * 4 + 3] = 255;
      }
  }
  return l.putImageData(a, 0, 0), { canvas: s, values: i, mask: r, emissive: /* @__PURE__ */ new Map() };
}
function Uc(e, t) {
  let n = e.emissive.get(t);
  if (n) return n;
  const o = Je;
  n = zt(o);
  const s = n.getContext("2d"), l = s.createImageData(o, o), a = l.data, [c, i, r] = It(t);
  for (let d = 0; d < o * o; d++)
    (e.mask ? e.mask[d] > 0 : e.values[d] > 0.5) && (a[d * 4] = c, a[d * 4 + 1] = i, a[d * 4 + 2] = r), a[d * 4 + 3] = 255;
  return s.putImageData(l, 0, 0), e.emissive.set(t, n), n;
}
let no = /* @__PURE__ */ new WeakMap();
function Qc(e) {
  for (const t of [...Fe.keys()]) t.startsWith(`${e}|`) && Fe.delete(t);
}
function Bc() {
  oo = /* @__PURE__ */ new WeakMap(), Fe.clear(), no = /* @__PURE__ */ new WeakMap();
}
function Ue(e) {
  return e.decor ? (Array.isArray(e.decor) ? e.decor : [e.decor]).filter(Boolean) : [];
}
function Ll(e) {
  return e.emblems ? Object.values(e.emblems).filter(Boolean) : [];
}
const Qe = (e) => e.relief ?? Hc, Xo = (e) => typeof e == "string" ? to : e.relief ?? to, Ne = (e) => e.metal ? 0 : e.glow ?? 0;
function Lo(e) {
  var n, o;
  let t = Math.max(((n = e.numeral.glow) == null ? void 0 : n.intensity) ?? 0, ((o = e.body.emissive) == null ? void 0 : o.intensity) ?? 0);
  for (const s of Ue(e)) t = Math.max(t, Ne(s));
  for (const s of Ll(e)) typeof s == "object" && (t = Math.max(t, s.glow ?? 0));
  return t || 1;
}
function xl(e) {
  let t = 0;
  for (const n of Ue(e)) t = Math.max(t, Qe(n));
  for (const n of Ll(e)) t = Math.max(t, Xo(n));
  return t;
}
const Vn = (e, t) => We("#ffffff", t > 0 ? e / t : 1);
function Ic(e) {
  var t;
  return e.body.vignette != null ? e.body.vignette : (t = Ke[e.family]) != null && t.depthGradient ? Tc : 0;
}
function jc(e, t, n, o, s) {
  const l = ce(Pt[o], t), a = t / 2, c = e.createRadialGradient(a, a, l * 0.15, a, a, l), [i, r, d] = It(Rt(n.body.depthColor || n.body.color));
  c.addColorStop(0, "rgba(0,0,0,0)"), c.addColorStop(1, `rgba(${i},${r},${d},${s})`), e.fillStyle = c, e.fillRect(0, 0, t, t);
}
function Ec(e, t, n) {
  const o = ce(Pt[n], t), s = e.createRadialGradient(t * 0.38, t * 0.36, 0, t * 0.38, t * 0.36, o * 0.55);
  s.addColorStop(0, "rgba(255,255,255,0.08)"), s.addColorStop(1, "rgba(255,255,255,0)"), e.fillStyle = s, e.fillRect(0, 0, t, t);
}
function Ac(e, t, n, o) {
  if (o.fit === "tile") {
    const c = Math.max(1, Math.round(t / (o.scale || 1))), i = zt(c);
    i.getContext("2d").drawImage(n, 0, 0, c, c), e.fillStyle = e.createPattern(i, "repeat"), e.fillRect(0, 0, t, t);
    return;
  }
  const s = n.width || n.naturalWidth || t, l = n.height || n.naturalHeight || t, a = Math.min(s, l);
  e.drawImage(n, (s - a) / 2, (l - a) / 2, a, a, 0, 0, t, t);
}
function Dc(e, t, n, o, s, l, a, c) {
  var i;
  if (l === "albedo") {
    e.fillStyle = Rt(n.body.color), e.fillRect(0, 0, t, t);
    const r = n.body.image ? a(n.body.image.src) : null;
    r ? Ac(e, t, r, n.body.image) : n.body.texture && e.drawImage(eo(n, o, $o(s)).canvas, 0, 0);
    const d = Ic(n);
    d > 0 && jc(e, t, n, o, d), (i = Ke[n.family]) != null && i.depthGradient && Ec(e, t, o);
  } else if (l === "mr")
    e.fillStyle = Pe(n.body.roughness, n.body.metalness), e.fillRect(0, 0, t, t);
  else if (e.fillStyle = "#000000", e.fillRect(0, 0, t, t), l === "emissive" && n.body.emissive && n.body.texture) {
    const r = We(n.body.emissive.color, n.body.emissive.intensity / c);
    e.drawImage(Uc(eo(n, o, $o(s)), r), 0, 0);
  }
}
function Oc(e, t, n, o, s, l, a, c) {
  for (const i of Ue(n))
    i.image ? ti(e, t, i, s, l, a, c) : i.art && i.metal ? s !== "emissive" && qc(e, t, i, o, s, a) : i.art && _c(e, t, i, o, s, a, c);
}
function Wl(e, t) {
  const n = t.scale ?? 1;
  n !== 1 && e.scale(n, n);
}
function xo(e, t, n) {
  for (const o of t) {
    const s = As(o.d);
    o.fill ? (e.fillStyle = n, o.rule ? e.fill(s, o.rule) : e.fill(s)) : (e.strokeStyle = n, e.lineWidth = o.stroke, e.stroke(s));
  }
}
function qc(e, t, n, o, s, l) {
  const a = Pt[o], c = fo(n.art, a.shape), i = Ve[n.metal], r = s === "albedo" ? i.color : s === "mr" ? Pe(i.roughness, i.metalness) : Vn(Qe(n), l);
  if (e.save(), qs(e, a, t), Wl(e, n), e.lineCap = "round", e.lineJoin = "round", xo(e, c, r), s === "albedo") {
    e.strokeStyle = jt(i.color, -0.45), e.globalAlpha = 0.55;
    for (const d of c)
      d.fill || (e.lineWidth = d.stroke * 0.25, e.stroke(As(d.d)));
    e.globalAlpha = 1;
  }
  e.restore();
}
function _c(e, t, n, o, s, l, a) {
  let c;
  if (s === "albedo") c = n.color;
  else if (s === "height") c = Vn(Qe(n), l);
  else if (s === "emissive" && Ne(n) > 0) c = We(n.color, Ne(n) / a);
  else return;
  const i = Pt[o], r = fo(n.art, i.shape);
  e.save(), qs(e, i, t), Wl(e, n), e.lineCap = "round", e.lineJoin = "round", xo(e, r, c), e.restore();
}
function $c(e, t, n) {
  let o = no.get(e);
  o || (o = /* @__PURE__ */ new Map(), no.set(e, o));
  let s = o.get(n);
  if (s) return s;
  s = zt(t);
  const l = s.getContext("2d");
  return l.fillStyle = n, l.fillRect(0, 0, t, t), l.globalCompositeOperation = "destination-in", l.drawImage(e, 0, 0, t, t), o.set(n, s), s;
}
function ti(e, t, n, o, s, l, a) {
  const c = n.metal ? Ve[n.metal] : null;
  let i = null;
  if (o === "albedo")
    c || (i = n.color);
  else if (o === "mr") {
    if (!c) return;
    i = Pe(c.roughness, c.metalness);
  } else if (o === "height")
    i = Vn(Qe(n), l);
  else {
    if (!(Ne(n) > 0)) return;
    i = We(n.color, Ne(n) / a);
  }
  const r = s(n.image.src);
  r && (i === null ? e.drawImage(r, 0, 0, t, t) : e.drawImage($c(r, t, i), 0, 0));
}
function ei(e, t) {
  const n = Pt[t].shape;
  return Ue(e).some((o) => o.image ? n !== "kite" : fo(o.art, n).length > 0);
}
function ni({ ctx: e, text: t, set: n, type: o, basePx: s, x: l, y: a, ts: c, corner: i = !1 }) {
  const r = Pt[o];
  if (!r || !e || typeof e.measureText != "function") return s;
  e.save(), e.font = Xl(n, s), e.textAlign = "center", e.textBaseline = "middle";
  const d = e.measureText(t) || {};
  e.restore();
  const u = (x) => typeof x == "number" && Number.isFinite(x) ? x : null, m = u(d.width) ?? s * 0.62 * String(t).length;
  let b = u(d.actualBoundingBoxLeft) ?? m / 2, h = u(d.actualBoundingBoxRight) ?? m / 2;
  const G = u(d.actualBoundingBoxAscent) ?? s * 0.36;
  let y = u(d.actualBoundingBoxDescent) ?? s * 0.36;
  Wn(t) && (y = Math.max(y, s * 0.37 + Math.max(2, s * 0.045) / 2), b = Math.max(b, m / 2), h = Math.max(h, m / 2));
  const f = n.numeral.style;
  let Z = n.numeral.outline ? n.numeral.outline.width * s / 2 : 0;
  (f === "engraved" || f === "inlay") && (Z += Math.max(1, s * 0.015));
  const X = [[-b - Z, -G - Z], [h + Z, -G - Z], [h + Z, y + Z], [-b - Z, y + Z]], L = ce(r, c) * (i ? Rn.corner : ei(n, o) ? Rn.band : Rn.plain);
  let V = 1;
  const W = () => Zo(`fit:${n.id}:${o}`, `open-dice-dnd: design "${n.id}" numerals cannot fit a ${o} face even at half size; reduce numeral.scale or the outline.`);
  for (const { n: x, h: S } of Na(r, c)) {
    const R = S - L - (x[0] * l + x[1] * a);
    if (R <= 0)
      return W(), s * zn;
    for (const [z, v] of X) {
      const g = x[0] * z + x[1] * v;
      g > 0 && (V = Math.min(V, R / g));
    }
  }
  return V < zn && W(), s * Math.max(zn, Math.min(1, V));
}
function oi(e, t) {
  switch (e) {
    case "d4":
      return ["1", "2", "3", "4"];
    case "d6":
      return ["1", "2", "3", "4", "5", "6"];
    case "d8":
      return ["1", "2", "3", "4", "5", "6", "7", "8"];
    case "d10":
      return ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9"];
    case "d12":
      return Array.from({ length: 12 }, (n, o) => String(o + 1));
    case "d20":
      return Array.from({ length: 20 }, (n, o) => String(o + 1));
    case "d100":
      return String(t).length >= 2 ? ["00", "10", "20", "30", "40", "50", "60", "70", "80", "90"] : ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9"];
    default:
      return [String(t)];
  }
}
let oo = /* @__PURE__ */ new WeakMap();
function si({ ctx: e, text: t, set: n, type: o, basePx: s, x: l, y: a, ts: c, corner: i = !1 }) {
  const r = oi(o, t === "?" ? "0" : t), d = `${o}|${r.length}|${r[0]}|${s}|${l}|${a}|${c}|${i ? 1 : 0}|${yo() ? 1 : 0}`;
  let u = oo.get(n);
  if (u || (u = /* @__PURE__ */ new Map(), oo.set(n, u)), u.has(d)) return u.get(d);
  let m = s;
  for (const b of r) m = Math.min(m, ni({ ctx: e, text: b, set: n, type: o, basePx: s, x: l, y: a, ts: c, corner: i }));
  return u.set(d, m), m;
}
function li(e, t, n, o, s, l) {
  if (!Wn(t)) return;
  const a = e.measureText(t).width, c = o + s * 0.37;
  e.beginPath(), e.strokeStyle = l, e.lineWidth = Math.max(2, s * 0.045), e.moveTo(n - a / 2, c), e.lineTo(n + a / 2, c), e.stroke();
}
function ai(e, t, { x: n, y: o, sizePx: s, set: l, mode: a, intensity: c, fit: i = null }) {
  const { style: r, color: d } = l.numeral;
  if (a === "height" || a === "mr" && r !== "inlay" || a === "emissive" && r !== "glow") return;
  i && (s = si({ ctx: e, text: t, set: l, type: i.type, basePx: s, x: n, y: o, ts: i.ts, corner: i.corner })), e.save(), e.font = Xl(l, s), e.textAlign = "center", e.textBaseline = "middle";
  const u = (m, b = 0, h = 0) => {
    e.fillStyle = m, e.fillText(t, n + b, o + h), li(e, t, n + b, o + h, s, m);
  };
  if (a === "albedo" && l.numeral.outline && (e.lineJoin = "round", e.lineWidth = Math.round(s * l.numeral.outline.width * 100) / 100, e.strokeStyle = l.numeral.outline.color, e.strokeText(t, n, o)), a === "mr")
    u(Pe(Fc, Nc));
  else if (a === "emissive") {
    const m = c ?? Lo(l);
    u(We(l.numeral.glow.color, (l.numeral.glow.intensity ?? 1) / m));
  } else if (r === "engraved") {
    const m = Math.max(1, s * 0.012);
    u(jt(d, 0.55), m, m), u(jt(d, -0.6), -m, -m), u(d);
  } else if (r === "inlay") {
    const m = Ve[l.numeral.metal];
    u(jt(m.color, -0.5), 0, Math.max(1, s * 0.015)), u(m.color);
  } else u(r === "glow" ? l.numeral.glow.color : d);
  e.restore();
}
function Vl(e, t, n = null) {
  if (!e.emblems || t === void 0 || t === null || n === "d100") return null;
  const o = e.emblems[String(t)];
  return o ? typeof o == "string" ? { art: o, metal: null, color: e.numeral.color, scale: fl, relief: to } : o : null;
}
function gl(e, t, n) {
  if (!n || !e.emblems) return 0;
  let o = 0;
  for (const s of n.values ? n.values : [n.text]) {
    const l = Vl(e, s, t);
    l && (o = Math.max(o, Xo(l)));
  }
  return o;
}
function ci(e, t, n, o, s, l, { x: a, y: c, radius: i }, r, d) {
  const u = n.metal ? Ve[n.metal] : null, m = n.color ?? s.numeral.color;
  let b;
  if (l === "albedo") b = u ? u.color : m;
  else if (l === "mr") {
    if (!u) return;
    b = Pe(u.roughness, u.metalness);
  } else if (l === "height") b = Vn(Xo(n), r);
  else {
    if (!(n.glow > 0)) return;
    b = We(u ? u.color : m, n.glow / d);
  }
  const h = i * (n.scale ?? fl) * 0.5;
  e.save(), e.translate(a, c), e.scale(h, -h), e.lineCap = "round", e.lineJoin = "round", xo(e, o, b), e.restore();
}
function ii(e, t, n, o) {
  if (o || !e || !n) return { decal: null, image: null };
  const s = e[n];
  return !s || !s.src || !t ? { decal: null, image: null } : { decal: s, image: t.get(s.src) || null };
}
function Sl(e, t, n, { set: o, type: s, isSecret: l, decals: a, decalRegistry: c, mode: i, maxRelief: r, intensity: d }, u, m, b) {
  const { decal: h, image: G } = ii(a, c, n, l);
  if (G) {
    i === "albedo" && b(G, h);
    return;
  }
  h && u.push(h.src);
  const y = l ? null : Vl(o, n, s), f = y ? Pc(y.art) : null;
  if (f && f.length) {
    ci(e, t, y, f, o, i, m, r, d);
    return;
  }
  ai(e, l ? "?" : n, { x: m.x, y: m.y, sizePx: m.sizePx, set: o, mode: i, intensity: d, fit: { type: s, ts: t, corner: !!m.corner } });
}
function ri(e, t, n, o) {
  const { set: s, face: l, textOffsetY: a, type: c } = n, i = String(l.text), r = { x: t / 2, y: t / 2 + a, sizePx: t * Zl * s.numeral.scale, radius: ce(Pt[c], t) };
  Sl(e, t, i, n, o, r, (d, u) => sn(e, d, u, t));
}
function di(e, t, n, o) {
  const { set: s, face: l, type: a } = n, c = {
    x: t / 2,
    y: t / 2 - t * vc,
    sizePx: t * qo * s.numeral.scale,
    radius: ce(Pt[a], t) * (qo / Zl),
    corner: !0
  };
  e.save();
  for (let i = 0; i < l.values.length; i++)
    Sl(e, t, String(l.values[i]), n, o, c, (r, d) => Os(e, r, d, t)), e.translate(t / 2, t / 2), e.rotate(Math.PI * 2 / 3), e.translate(-t / 2, -t / 2);
  e.restore();
}
function so({ set: e, type: t, face: n, isSecret: o = !1, decals: s = null, decalRegistry: l = null, textOffsetY: a = 0, mode: c = "albedo", canvas: i = null }) {
  const r = Je, d = i || zt(r), u = d.getContext("2d");
  u.setTransform(1, 0, 0, 1, 0, 0), u.globalAlpha = 1;
  const m = [], b = (f) => {
    const Z = l ? l.get(f) : null;
    return Z || m.push(f), Z || null;
  }, h = Lo(e), G = xl(e);
  Dc(u, r, e, t, n, c, b, h), Oc(u, r, e, t, c, b, G, h);
  const y = { set: e, type: t, face: n, isSecret: o, decals: s, decalRegistry: l, textOffsetY: a, mode: c, maxRelief: G, intensity: h };
  return n && n.values ? di(u, r, y, m) : n && n.text !== void 0 && n.text !== null && String(n.text) !== "" && ri(u, r, y, m), { canvas: d, pendingImages: [...new Set(m)] };
}
function ui({ set: e, type: t, face: n = null, isSecret: o = !1, decals: s = null, decalRegistry: l = null, textOffsetY: a = 0, canvas: c = null }) {
  const i = Je, r = Ue(e).reduce((f, Z) => Math.max(f, Qe(Z)), 0), d = o ? 0 : gl(e, t, n), u = e.body.texture ? e.body.normalStrength : 0;
  if (r <= 0 && d <= 0 && u <= 0) return null;
  const m = new Uint8ClampedArray(i * i);
  if (u > 0) {
    const { values: f } = eo(e, t);
    for (let Z = 0; Z < i * i; Z++) m[Z] = f[Z] * u * 160;
  }
  if (r > 0 || d > 0) {
    const f = xl(e), { canvas: Z } = so({ set: e, type: t, face: n, isSecret: o, decals: s, decalRegistry: l, textOffsetY: a, mode: "height" }), X = Z.getContext("2d");
    "filter" in X && (X.filter = "blur(1.5px)", X.drawImage(Z, 0, 0), X.filter = "none");
    const L = X.getImageData(0, 0, i, i).data;
    for (let V = 0; V < i * i; V++) m[V] = Math.min(255, m[V] + L[V * 4] * f);
  }
  const b = Aa(m, i, i, 2.5), h = c || zt(i), G = h.getContext("2d"), y = G.createImageData(i, i);
  return y.data.set(b), G.putImageData(y, 0, 0), h;
}
const lo = p.LinearSRGBColorSpace, mi = ["color", "emissive", "specular", "specularColor", "sheenColor", "attenuationColor"];
function Mt(e, t = new p.Color()) {
  if (e && e.isColor) return t.copy(e);
  if (typeof e == "number") return t.setHex(e, lo);
  if (typeof e == "string") return t.setStyle(e, lo);
  if (e == null) return t;
  throw new TypeError(`open-dice-dnd: not a colour: ${e}`);
}
function $(e, t = {}) {
  const n = { ...t };
  for (const o of mi)
    n[o] != null && (n[o] = Mt(n[o]));
  return new e(n);
}
const Ve = Object.freeze({
  gold: Object.freeze({ color: "#D4AF37", roughness: 0.28, metalness: 1, envMapIntensity: 1 }),
  silver: Object.freeze({ color: "#C9CDD3", roughness: 0.22, metalness: 1, envMapIntensity: 1 }),
  bronze: Object.freeze({ color: "#B07A3A", roughness: 0.35, metalness: 1, envMapIntensity: 1 }),
  iron: Object.freeze({ color: "#5C5F66", roughness: 0.5, metalness: 1, envMapIntensity: 1 })
}), Ke = Object.freeze({
  gem: Object.freeze({ roughness: 0.16, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.06, depthGradient: !0 }),
  glass: Object.freeze({ roughness: 0.12, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.04, depthGradient: !0 }),
  metal: Object.freeze({ roughness: 0.3, metalness: 1, clearcoat: 0, clearcoatRoughness: 0, depthGradient: !1 }),
  textured: Object.freeze({ roughness: 0.55, metalness: 0, clearcoat: 0, clearcoatRoughness: 0, depthGradient: !1 })
});
function hi(e, t = null) {
  const n = e.edge && e.edge.metal !== "none" ? Ve[e.edge.metal] : null;
  return n ? $(p.MeshPhysicalMaterial, {
    color: Mt(n.color),
    roughness: n.roughness,
    metalness: n.metalness,
    envMapIntensity: n.envMapIntensity,
    flatShading: !0
  }) : Ml(e, { map: t });
}
function Ml(e, t) {
  const n = e.body, o = {
    color: Mt("#ffffff"),
    map: t.map || null,
    roughness: t.mr ? 1 : n.roughness,
    metalness: t.mr ? 1 : n.metalness,
    clearcoat: n.clearcoat,
    clearcoatRoughness: n.clearcoatRoughness,
    envMapIntensity: n.envMapIntensity,
    flatShading: !0
  };
  t.mr && (o.roughnessMap = t.mr, o.metalnessMap = t.mr), t.normal && (o.normalMap = t.normal, o.normalScale = new p.Vector2(1, 1));
  const s = $(p.MeshPhysicalMaterial, o);
  return t.emissive ? (s.emissiveMap = t.emissive, s.emissive = Mt("#ffffff"), s.emissiveIntensity = Lo(e)) : n.glow && (s.emissive = Mt(n.glow.color), s.emissiveIntensity = n.glow.intensity), s;
}
const tn = 0, pi = 1, bi = new yt(), es = new Va(), Yn = new ga(), ns = new yt(), De = new Sa();
class zl {
  /**
   * Constructs a new convex hull.
   */
  constructor() {
    this.tolerance = -1, this.faces = [], this.newFaces = [], this.assigned = new os(), this.unassigned = new os(), this.vertices = [];
  }
  /**
   * Computes to convex hull for the given array of points.
   *
   * @param {Array<Vector3>} points - The array of points in 3D space.
   * @return {ConvexHull} A reference to this convex hull.
   */
  setFromPoints(t) {
    if (t.length >= 4) {
      this.makeEmpty();
      for (let n = 0, o = t.length; n < o; n++)
        this.vertices.push(new Gi(t[n]));
      this._compute();
    }
    return this;
  }
  /**
   * Computes the convex hull of the given 3D object (including its descendants),
   * accounting for the world transforms of both the 3D object and its descendants.
   *
   * @param {Object3D} object - The 3D object to compute the convex hull for.
   * @return {ConvexHull} A reference to this convex hull.
   */
  setFromObject(t) {
    const n = [];
    return t.updateMatrixWorld(!0), t.traverse(function(o) {
      const s = o.geometry;
      if (s !== void 0) {
        const l = s.attributes.position;
        if (l !== void 0)
          for (let a = 0, c = l.count; a < c; a++) {
            const i = new yt();
            i.fromBufferAttribute(l, a).applyMatrix4(o.matrixWorld), n.push(i);
          }
      }
    }), this.setFromPoints(n);
  }
  /**
   * Returns `true` if the given point lies in the convex hull.
   *
   * @param {Vector3} point - The point to test.
   * @return {boolean} Whether the given point lies in the convex hull or not.
   */
  containsPoint(t) {
    const n = this.faces;
    for (let o = 0, s = n.length; o < s; o++)
      if (n[o].distanceToPoint(t) > this.tolerance) return !1;
    return !0;
  }
  /**
   * Computes the intersections point of the given ray and this convex hull.
   *
   * @param {Ray} ray - The ray to test.
   * @param {Vector3} target - The target vector that is used to store the method's result.
   * @return {?Vector3} The intersection point. Returns `null` if not intersection was detected.
   */
  intersectRay(t, n) {
    const o = this.faces;
    let s = -1 / 0, l = 1 / 0;
    for (let a = 0, c = o.length; a < c; a++) {
      const i = o[a], r = i.distanceToPoint(t.origin), d = i.normal.dot(t.direction);
      if (r > 0 && d >= 0) return null;
      const u = d !== 0 ? -r / d : 0;
      if (!(u <= 0) && (d > 0 ? l = Math.min(u, l) : s = Math.max(u, s), s > l))
        return null;
    }
    return s !== -1 / 0 ? t.at(s, n) : t.at(l, n), n;
  }
  /**
   * Returns `true` if the given ray intersects with this convex hull.
   *
   * @param {Ray} ray - The ray to test.
   * @return {boolean} Whether the given ray intersects with this convex hull or not.
   */
  intersectsRay(t) {
    return this.intersectRay(t, bi) !== null;
  }
  /**
   * Makes the convex hull empty.
   *
   * @return {ConvexHull} A reference to this convex hull.
   */
  makeEmpty() {
    return this.faces = [], this.vertices = [], this;
  }
  // private
  /**
   * Adds a vertex to the 'assigned' list of vertices and assigns it to the given face.
   *
   * @private
   * @param {VertexNode} vertex - The vertex to add.
   * @param {Face} face - The target face.
   * @return {ConvexHull} A reference to this convex hull.
   */
  _addVertexToFace(t, n) {
    return t.face = n, n.outside === null ? this.assigned.append(t) : this.assigned.insertBefore(n.outside, t), n.outside = t, this;
  }
  /**
   * Removes a vertex from the 'assigned' list of vertices and from the given face.
   * It also makes sure that the link from 'face' to the first vertex it sees in 'assigned'
   * is linked correctly after the removal.
   *
   * @private
   * @param {VertexNode} vertex - The vertex to remove.
   * @param {Face} face - The target face.
   * @return {ConvexHull} A reference to this convex hull.
   */
  _removeVertexFromFace(t, n) {
    return t === n.outside && (t.next !== null && t.next.face === n ? n.outside = t.next : n.outside = null), this.assigned.remove(t), this;
  }
  /**
   * Removes all the visible vertices that a given face is able to see which are stored in
   * the 'assigned' vertex list.
   *
   * @private
   * @param {Face} face - The target face.
   * @return {VertexNode|undefined} A reference to this convex hull.
   */
  _removeAllVerticesFromFace(t) {
    if (t.outside !== null) {
      const n = t.outside;
      let o = t.outside;
      for (; o.next !== null && o.next.face === t; )
        o = o.next;
      return this.assigned.removeSubList(n, o), n.prev = o.next = null, t.outside = null, n;
    }
  }
  /**
   * Removes all the visible vertices that `face` is able to see.
   *
   * - If `absorbingFace` doesn't exist, then all the removed vertices will be added to the 'unassigned' vertex list.
   * - If `absorbingFace` exists, then this method will assign all the vertices of 'face' that can see 'absorbingFace'.
   * - If a vertex cannot see `absorbingFace`, it's added to the 'unassigned' vertex list.
   *
   * @private
   * @param {Face} face - The given face.
   * @param {Face} [absorbingFace] - An optional face that tries to absorb the vertices of the first face.
   * @return {ConvexHull} A reference to this convex hull.
   */
  _deleteFaceVertices(t, n) {
    const o = this._removeAllVerticesFromFace(t);
    if (o !== void 0)
      if (n === void 0)
        this.unassigned.appendChain(o);
      else {
        let s = o;
        do {
          const l = s.next;
          n.distanceToPoint(s.point) > this.tolerance ? this._addVertexToFace(s, n) : this.unassigned.append(s), s = l;
        } while (s !== null);
      }
    return this;
  }
  /**
   * Reassigns as many vertices as possible from the unassigned list to the new faces.
   *
   * @private
   * @param {Array<Face>} newFaces - The new faces.
   * @return {ConvexHull} A reference to this convex hull.
   */
  _resolveUnassignedPoints(t) {
    if (this.unassigned.isEmpty() === !1) {
      let n = this.unassigned.first();
      do {
        const o = n.next;
        let s = this.tolerance, l = null;
        for (let a = 0; a < t.length; a++) {
          const c = t[a];
          if (c.mark === tn) {
            const i = c.distanceToPoint(n.point);
            if (i > s && (s = i, l = c), s > 1e3 * this.tolerance) break;
          }
        }
        l !== null && this._addVertexToFace(n, l), n = o;
      } while (n !== null);
    }
    return this;
  }
  /**
   * Computes the extremes values (min/max vectors) which will be used to
   * compute the initial hull.
   *
   * @private
   * @return {Object} The extremes.
   */
  _computeExtremes() {
    const t = new yt(), n = new yt(), o = [], s = [];
    for (let l = 0; l < 3; l++)
      o[l] = s[l] = this.vertices[0];
    t.copy(this.vertices[0].point), n.copy(this.vertices[0].point);
    for (let l = 0, a = this.vertices.length; l < a; l++) {
      const c = this.vertices[l], i = c.point;
      for (let r = 0; r < 3; r++)
        i.getComponent(r) < t.getComponent(r) && (t.setComponent(r, i.getComponent(r)), o[r] = c);
      for (let r = 0; r < 3; r++)
        i.getComponent(r) > n.getComponent(r) && (n.setComponent(r, i.getComponent(r)), s[r] = c);
    }
    return this.tolerance = 3 * Number.EPSILON * (Math.max(Math.abs(t.x), Math.abs(n.x)) + Math.max(Math.abs(t.y), Math.abs(n.y)) + Math.max(Math.abs(t.z), Math.abs(n.z))), { min: o, max: s };
  }
  /**
   * Computes the initial simplex assigning to its faces all the points that are
   * candidates to form part of the hull.
   *
   * @private
   * @return {ConvexHull} A reference to this convex hull.
   */
  _computeInitialHull() {
    const t = this.vertices, n = this._computeExtremes(), o = n.min, s = n.max;
    let l = 0, a = 0;
    for (let m = 0; m < 3; m++) {
      const b = s[m].point.getComponent(m) - o[m].point.getComponent(m);
      b > l && (l = b, a = m);
    }
    const c = o[a], i = s[a];
    let r, d;
    l = 0, es.set(c.point, i.point);
    for (let m = 0, b = this.vertices.length; m < b; m++) {
      const h = t[m];
      if (h !== c && h !== i) {
        es.closestPointToPoint(h.point, !0, ns);
        const G = ns.distanceToSquared(h.point);
        G > l && (l = G, r = h);
      }
    }
    l = -1, Yn.setFromCoplanarPoints(c.point, i.point, r.point);
    for (let m = 0, b = this.vertices.length; m < b; m++) {
      const h = t[m];
      if (h !== c && h !== i && h !== r) {
        const G = Math.abs(Yn.distanceToPoint(h.point));
        G > l && (l = G, d = h);
      }
    }
    const u = [];
    if (Yn.distanceToPoint(d.point) < 0) {
      u.push(
        Vt.create(c, i, r),
        Vt.create(d, i, c),
        Vt.create(d, r, i),
        Vt.create(d, c, r)
      );
      for (let m = 0; m < 3; m++) {
        const b = (m + 1) % 3;
        u[m + 1].getEdge(2).setTwin(u[0].getEdge(b)), u[m + 1].getEdge(1).setTwin(u[b + 1].getEdge(0));
      }
    } else {
      u.push(
        Vt.create(c, r, i),
        Vt.create(d, c, i),
        Vt.create(d, i, r),
        Vt.create(d, r, c)
      );
      for (let m = 0; m < 3; m++) {
        const b = (m + 1) % 3;
        u[m + 1].getEdge(2).setTwin(u[0].getEdge((3 - m) % 3)), u[m + 1].getEdge(0).setTwin(u[b + 1].getEdge(1));
      }
    }
    for (let m = 0; m < 4; m++)
      this.faces.push(u[m]);
    for (let m = 0, b = t.length; m < b; m++) {
      const h = t[m];
      if (h !== c && h !== i && h !== r && h !== d) {
        l = this.tolerance;
        let G = null;
        for (let y = 0; y < 4; y++) {
          const f = this.faces[y].distanceToPoint(h.point);
          f > l && (l = f, G = this.faces[y]);
        }
        G !== null && this._addVertexToFace(h, G);
      }
    }
    return this;
  }
  /**
   * Removes inactive (e.g. deleted) faces from the internal face list.
   *
   * @private
   * @return {ConvexHull} A reference to this convex hull.
   */
  _reindexFaces() {
    const t = [];
    for (let n = 0; n < this.faces.length; n++) {
      const o = this.faces[n];
      o.mark === tn && t.push(o);
    }
    return this.faces = t, this;
  }
  /**
   * Finds the next vertex to create faces with the current hull.
   *
   * - Let the initial face be the first face existing in the 'assigned' vertex list.
   * - If a face doesn't exist then return since there're no vertices left.
   * - Otherwise for each vertex that face sees find the one furthest away from it.
   *
   * @private
   * @return {?VertexNode} The next vertex to add.
   */
  _nextVertexToAdd() {
    if (this.assigned.isEmpty() === !1) {
      let t, n = 0;
      const o = this.assigned.first().face;
      let s = o.outside;
      do {
        const l = o.distanceToPoint(s.point);
        l > n && (n = l, t = s), s = s.next;
      } while (s !== null && s.face === o);
      return t;
    }
  }
  /**
   * Computes a chain of half edges in CCW order called the 'horizon'. For an edge
   * to be part of the horizon it must join a face that can see 'eyePoint' and a face
   * that cannot see 'eyePoint'.
   *
   * @private
   * @param {Vector3} eyePoint - The 3D-coordinates of a point.
   * @param {HalfEdge} crossEdge - The edge used to jump to the current face.
   * @param {Face} face - The current face being tested.
   * @param {Array<HalfEdge>} horizon - The edges that form part of the horizon in CCW order.
   * @return {ConvexHull} A reference to this convex hull.
   */
  _computeHorizon(t, n, o, s) {
    this._deleteFaceVertices(o), o.mark = pi;
    let l;
    n === null ? l = n = o.getEdge(0) : l = n.next;
    do {
      const a = l.twin, c = a.face;
      c.mark === tn && (c.distanceToPoint(t) > this.tolerance ? this._computeHorizon(t, a, c, s) : s.push(l)), l = l.next;
    } while (l !== n);
    return this;
  }
  /**
   * Creates a face with the vertices 'eyeVertex.point', 'horizonEdge.tail' and 'horizonEdge.head'
   * in CCW order. All the half edges are created in CCW order thus the face is always pointing
   * outside the hull.
   *
   * @private
   * @param {VertexNode} eyeVertex - The vertex that is added to the hull.
   * @param {HalfEdge} horizonEdge - A single edge of the horizon.
   * @return {HalfEdge} The half edge whose vertex is the eyeVertex.
   */
  _addAdjoiningFace(t, n) {
    const o = Vt.create(t, n.tail(), n.head());
    return this.faces.push(o), o.getEdge(-1).setTwin(n.twin), o.getEdge(0);
  }
  /**
   * Adds 'horizon.length' faces to the hull, each face will be linked with the horizon
   * opposite face and the face on the left/right.
   *
   * @private
   * @param {VertexNode} eyeVertex - The vertex that is added to the hull.
   * @param {Array<HalfEdge>} horizon - The horizon.
   * @return {ConvexHull} A reference to this convex hull.
   */
  _addNewFaces(t, n) {
    this.newFaces = [];
    let o = null, s = null;
    for (let l = 0; l < n.length; l++) {
      const a = n[l], c = this._addAdjoiningFace(t, a);
      o === null ? o = c : c.next.setTwin(s), this.newFaces.push(c.face), s = c;
    }
    return o.next.setTwin(s), this;
  }
  /**
   * Adds a vertex to the hull with the following algorithm:
   *
   * - Compute the 'horizon' which is a chain of half edges. For an edge to belong to this group
   * it must be the edge connecting a face that can see 'eyeVertex' and a face which cannot see 'eyeVertex'.
   * - All the faces that can see 'eyeVertex' have its visible vertices removed from the assigned vertex list.
   * - A new set of faces is created with each edge of the 'horizon' and 'eyeVertex'. Each face is connected
   * with the opposite horizon face and the face on the left/right.
   * - The vertices removed from all the visible faces are assigned to the new faces if possible.
   *
   * @private
   * @param {VertexNode} eyeVertex - The vertex to add.
   * @return {ConvexHull} A reference to this convex hull.
   */
  _addVertexToHull(t) {
    const n = [];
    return this.unassigned.clear(), this._removeVertexFromFace(t, t.face), this._computeHorizon(t.point, null, t.face, n), this._addNewFaces(t, n), this._resolveUnassignedPoints(this.newFaces), this;
  }
  /**
   * Cleans up internal properties after computing the convex hull.
   *
   * @private
   * @return {ConvexHull} A reference to this convex hull.
   */
  _cleanup() {
    return this.assigned.clear(), this.unassigned.clear(), this.newFaces = [], this;
  }
  /**
   * Starts the execution of the quick hull algorithm.
   *
   * @private
   * @return {ConvexHull} A reference to this convex hull.
   */
  _compute() {
    let t;
    for (this._computeInitialHull(); (t = this._nextVertexToAdd()) !== void 0; )
      this._addVertexToHull(t);
    return this._reindexFaces(), this._cleanup(), this;
  }
}
class Vt {
  /**
   * Constructs a new face.
   */
  constructor() {
    this.normal = new yt(), this.midpoint = new yt(), this.area = 0, this.constant = 0, this.outside = null, this.mark = tn, this.edge = null;
  }
  /**
   * Creates a face from the given vertex nodes.
   *
   * @private
   * @param {VertexNode} a - The first vertex node.
   * @param {VertexNode} b - The second vertex node.
   * @param {VertexNode} c - The third vertex node.
   * @return {Face} The created face.
   */
  static create(t, n, o) {
    const s = new Vt(), l = new wn(t, s), a = new wn(n, s), c = new wn(o, s);
    return l.next = c.prev = a, a.next = l.prev = c, c.next = a.prev = l, s.edge = l, s.compute();
  }
  /**
   * Returns an edge by the given index.
   *
   * @private
   * @param {number} i - The edge index.
   * @return {HalfEdge} The edge.
   */
  getEdge(t) {
    let n = this.edge;
    for (; t > 0; )
      n = n.next, t--;
    for (; t < 0; )
      n = n.prev, t++;
    return n;
  }
  /**
   * Computes all properties of the face.
   *
   * @private
   * @return {Face} A reference to this face.
   */
  compute() {
    const t = this.edge.tail(), n = this.edge.head(), o = this.edge.next.head();
    return De.set(t.point, n.point, o.point), De.getNormal(this.normal), De.getMidpoint(this.midpoint), this.area = De.getArea(), this.constant = this.normal.dot(this.midpoint), this;
  }
  /**
   * Returns the signed distance from a given point to the plane representation of this face.
   *
   * @private
   * @param {Vector3} point - The point to compute the distance to.
   * @return {number} The distance.
   */
  distanceToPoint(t) {
    return this.normal.dot(t) - this.constant;
  }
}
class wn {
  /**
   * Constructs a new half edge.
   *
   * @param {VertexNode} vertex - A reference to its destination vertex.
   * @param {Face} face - A reference to its face.
   */
  constructor(t, n) {
    this.vertex = t, this.prev = null, this.next = null, this.twin = null, this.face = n;
  }
  /**
   * Returns the destination vertex.
   *
   * @private
   * @return {VertexNode} The destination vertex.
   */
  head() {
    return this.vertex;
  }
  /**
   * Returns the origin vertex.
   *
   * @private
   * @return {?VertexNode} The destination vertex.
   */
  tail() {
    return this.prev ? this.prev.vertex : null;
  }
  /**
   * Returns the Euclidean length (straight-line length) of the edge.
   *
   * @private
   * @return {number} The edge's length.
   */
  length() {
    const t = this.head(), n = this.tail();
    return n !== null ? n.point.distanceTo(t.point) : -1;
  }
  /**
   * Returns the square of the Euclidean length (straight-line length) of the edge.
   *
   * @private
   * @return {number} The square of the edge's length.
   */
  lengthSquared() {
    const t = this.head(), n = this.tail();
    return n !== null ? n.point.distanceToSquared(t.point) : -1;
  }
  /**
   * Sets the twin edge of this half-edge. It also ensures that the twin reference
   * of the given half-edge is correctly set.
   *
   * @private
   * @param {HalfEdge} edge - The twin edge to set.
   * @return {HalfEdge} A reference to this edge.
   */
  setTwin(t) {
    return this.twin = t, t.twin = this, this;
  }
}
class Gi {
  /**
   * Constructs a new vertex node.
   *
   * @param {Vector3} point - A point in 3D space.
   */
  constructor(t) {
    this.point = t, this.prev = null, this.next = null, this.face = null;
  }
}
class os {
  /**
   * Constructs a new vertex list.
   */
  constructor() {
    this.head = null, this.tail = null;
  }
  /**
   * Returns the head reference.
   *
   * @private
   * @return {VertexNode} The head reference.
   */
  first() {
    return this.head;
  }
  /**
   * Returns the tail reference.
   *
   * @private
   * @return {VertexNode} The tail reference.
   */
  last() {
    return this.tail;
  }
  /**
   * Clears the linked list.
   *
   * @private
   * @return {VertexList} A reference to this vertex list.
   */
  clear() {
    return this.head = this.tail = null, this;
  }
  /**
   * Inserts a vertex before a target vertex.
   *
   * @private
   * @param {VertexNode} target - The target.
   * @param {VertexNode} vertex - The vertex to insert.
   * @return {VertexList} A reference to this vertex list.
   */
  insertBefore(t, n) {
    return n.prev = t.prev, n.next = t, n.prev === null ? this.head = n : n.prev.next = n, t.prev = n, this;
  }
  /**
   * Inserts a vertex after a target vertex.
   *
   * @private
   * @param {VertexNode} target - The target.
   * @param {VertexNode} vertex - The vertex to insert.
   * @return {VertexList} A reference to this vertex list.
   */
  insertAfter(t, n) {
    return n.prev = t, n.next = t.next, n.next === null ? this.tail = n : n.next.prev = n, t.next = n, this;
  }
  /**
   * Appends a vertex to this vertex list.
   *
   * @private
   * @param {VertexNode} vertex - The vertex to append.
   * @return {VertexList} A reference to this vertex list.
   */
  append(t) {
    return this.head === null ? this.head = t : this.tail.next = t, t.prev = this.tail, t.next = null, this.tail = t, this;
  }
  /**
   * Appends a chain of vertices where the given vertex is the head.
   *
   * @private
   * @param {VertexNode} vertex - The head vertex of a chain of vertices.
   * @return {VertexList} A reference to this vertex list.
   */
  appendChain(t) {
    for (this.head === null ? this.head = t : this.tail.next = t, t.prev = this.tail; t.next !== null; )
      t = t.next;
    return this.tail = t, this;
  }
  /**
   * Removes a vertex from the linked list.
   *
   * @private
   * @param {VertexNode} vertex - The vertex to remove.
   * @return {VertexList} A reference to this vertex list.
   */
  remove(t) {
    return t.prev === null ? this.head = t.next : t.prev.next = t.next, t.next === null ? this.tail = t.prev : t.next.prev = t.prev, this;
  }
  /**
   * Removes a sublist of vertices from the linked list.
   *
   * @private
   * @param {VertexNode} a - The head of the sublist.
   * @param {VertexNode} b - The tail of the sublist.
   * @return {VertexList} A reference to this vertex list.
   */
  removeSubList(t, n) {
    return t.prev === null ? this.head = n.next : t.prev.next = n.next, n.next === null ? this.tail = t.prev : n.next.prev = t.prev, this;
  }
  /**
   * Returns `true` if the linked list is empty.
   *
   * @private
   * @return {boolean} Whether the linked list is empty or not.
   */
  isEmpty() {
    return this.head === null;
  }
}
class Rl extends Es {
  /**
   * Constructs a new convex geometry.
   *
   * @param {Array<Vector3>} points - An array of points in 3D space which should be enclosed by the convex hull.
   */
  constructor(t = []) {
    super();
    const n = [], o = [], l = new zl().setFromPoints(t).faces;
    for (let a = 0; a < l.length; a++) {
      const c = l[a];
      let i = c.edge;
      do {
        const r = i.head().point;
        n.push(r.x, r.y, r.z), o.push(c.normal.x, c.normal.y, c.normal.z), i = i.next;
      } while (i !== c.edge);
    }
    this.setAttribute("position", new ve(n, 3)), this.setAttribute("normal", new ve(o, 3));
  }
}
class yi extends Es {
  /**
   * Constructs a new decal geometry.
   *
   * @param {Mesh} [mesh] - The base mesh the decal should be projected on.
   * @param {Vector3} [position] - The position of the decal projector.
   * @param {Euler} [orientation] - The orientation of the decal projector.
   * @param {Vector3} [size] - The scale of the decal projector.
   */
  constructor(t = new Ma(), n = new yt(), o = new za(), s = new yt(1, 1, 1)) {
    super();
    const l = [], a = [], c = [], i = new yt(), r = new Ra().getNormalMatrix(t.matrixWorld), d = new Co();
    d.makeRotationFromEuler(o), d.setPosition(n);
    const u = new Co();
    u.copy(d).invert(), m(), this.setAttribute("position", new ve(l, 3)), this.setAttribute("uv", new ve(c, 2)), a.length > 0 && this.setAttribute("normal", new ve(a, 3));
    function m() {
      let y = [];
      const f = new yt(), Z = new yt(), X = t.geometry, L = X.attributes.position, V = X.attributes.normal;
      if (X.index !== null) {
        const W = X.index;
        for (let x = 0; x < W.count; x++)
          f.fromBufferAttribute(L, W.getX(x)), V ? (Z.fromBufferAttribute(V, W.getX(x)), b(y, f, Z)) : b(y, f);
      } else {
        if (L === void 0) return;
        for (let W = 0; W < L.count; W++)
          f.fromBufferAttribute(L, W), V ? (Z.fromBufferAttribute(V, W), b(y, f, Z)) : b(y, f);
      }
      y = h(y, i.set(1, 0, 0)), y = h(y, i.set(-1, 0, 0)), y = h(y, i.set(0, 1, 0)), y = h(y, i.set(0, -1, 0)), y = h(y, i.set(0, 0, 1)), y = h(y, i.set(0, 0, -1));
      for (let W = 0; W < y.length; W++) {
        const x = y[W];
        c.push(
          0.5 + x.position.x / s.x,
          0.5 + x.position.y / s.y
        ), x.position.applyMatrix4(d), l.push(x.position.x, x.position.y, x.position.z), x.normal !== null && a.push(x.normal.x, x.normal.y, x.normal.z);
      }
    }
    function b(y, f, Z = null) {
      f.applyMatrix4(t.matrixWorld), f.applyMatrix4(u), Z ? (Z.applyNormalMatrix(r), y.push(new Cn(f.clone(), Z.clone()))) : y.push(new Cn(f.clone()));
    }
    function h(y, f) {
      const Z = [], X = 0.5 * Math.abs(s.dot(f));
      for (let L = 0; L < y.length; L += 3) {
        let V = 0, W, x, S, R;
        const z = y[L + 0].position.dot(f) - X, v = y[L + 1].position.dot(f) - X, g = y[L + 2].position.dot(f) - X, K = z > 0, U = v > 0, B = g > 0;
        switch (V = (K ? 1 : 0) + (U ? 1 : 0) + (B ? 1 : 0), V) {
          case 0: {
            Z.push(y[L]), Z.push(y[L + 1]), Z.push(y[L + 2]);
            break;
          }
          case 1: {
            if (K && (W = y[L + 1], x = y[L + 2], S = G(y[L], W, f, X), R = G(y[L], x, f, X)), U) {
              W = y[L], x = y[L + 2], S = G(y[L + 1], W, f, X), R = G(y[L + 1], x, f, X), Z.push(S), Z.push(x.clone()), Z.push(W.clone()), Z.push(x.clone()), Z.push(S.clone()), Z.push(R);
              break;
            }
            B && (W = y[L], x = y[L + 1], S = G(y[L + 2], W, f, X), R = G(y[L + 2], x, f, X)), Z.push(W.clone()), Z.push(x.clone()), Z.push(S), Z.push(R), Z.push(S.clone()), Z.push(x.clone());
            break;
          }
          case 2: {
            K || (W = y[L].clone(), x = G(W, y[L + 1], f, X), S = G(W, y[L + 2], f, X), Z.push(W), Z.push(x), Z.push(S)), U || (W = y[L + 1].clone(), x = G(W, y[L + 2], f, X), S = G(W, y[L], f, X), Z.push(W), Z.push(x), Z.push(S)), B || (W = y[L + 2].clone(), x = G(W, y[L], f, X), S = G(W, y[L + 1], f, X), Z.push(W), Z.push(x), Z.push(S));
            break;
          }
        }
      }
      return Z;
    }
    function G(y, f, Z, X) {
      const L = y.position.dot(Z) - X, V = f.position.dot(Z) - X, W = L / (L - V), x = new yt(
        y.position.x + W * (f.position.x - y.position.x),
        y.position.y + W * (f.position.y - y.position.y),
        y.position.z + W * (f.position.z - y.position.z)
      );
      let S = null;
      return y.normal !== null && f.normal !== null && (S = new yt(
        y.normal.x + W * (f.normal.x - y.normal.x),
        y.normal.y + W * (f.normal.y - y.normal.y),
        y.normal.z + W * (f.normal.z - y.normal.z)
      )), new Cn(x, S);
    }
  }
}
class Cn {
  constructor(t, n = null) {
    this.position = t, this.normal = n;
  }
  clone() {
    const t = this.position.clone(), n = this.normal !== null ? this.normal.clone() : null;
    return new this.constructor(t, n);
  }
}
const Zi = (e) => e && e.isVector3 ? e.clone() : new p.Vector3(e[0], e[1], e[2]);
function fi(e) {
  let t = 0;
  for (const n of e) t = Math.max(t, Math.abs(n.x), Math.abs(n.y), Math.abs(n.z));
  return t || 1;
}
function Xi(e, t) {
  const n = new p.Vector3();
  for (let o = 0; o < t.length; o++) {
    const s = e[t[o]], l = e[t[(o + 1) % t.length]];
    n.x += (s.y - l.y) * (s.z + l.z), n.y += (s.z - l.z) * (s.x + l.x), n.z += (s.x - l.x) * (s.y + l.y);
  }
  return n.normalize();
}
function Tt(e) {
  if (!Array.isArray(e) || e.length < 4) throw new Error("open-dice-dnd: a hull needs at least 4 points");
  const t = e.map(Zi), n = fi(t), o = new zl().setFromPoints(t);
  if (o.faces.length < 4) throw new Error("open-dice-dnd: the hull points are flat (they span no volume)");
  const s = /* @__PURE__ */ new Map(), l = [], a = o.faces.map((h) => {
    const G = [];
    let y = h.edge;
    do {
      const f = y.head();
      s.has(f) || (s.set(f, l.length), l.push(f.point.clone())), G.push(s.get(f)), y = y.next;
    } while (y !== h.edge);
    return { loop: G, normal: h.normal.clone(), constant: h.constant };
  });
  let c = 0;
  for (const h of a) {
    const [G, y, f] = h.loop.map((Z) => l[Z]);
    c += G.dot(new p.Vector3().crossVectors(y, f)) / 6;
  }
  if (!(Math.abs(c) > 1e-9 * n ** 3)) throw new Error("open-dice-dnd: the hull points are flat (they span no volume)");
  const i = [];
  for (const h of a) {
    const G = i.find((y) => y.normal.dot(h.normal) > 0.999999999 && Math.abs(y.constant - h.constant) < 1e-9 * n);
    G ? G.triangles.push(h.loop) : i.push({ normal: h.normal, constant: h.constant, triangles: [h.loop] });
  }
  const r = i.map((h) => {
    if (h.triangles.length === 1) return h.triangles[0].slice();
    const G = /* @__PURE__ */ new Set();
    for (const X of h.triangles) for (let L = 0; L < X.length; L++) G.add(`${X[L]}>${X[(L + 1) % X.length]}`);
    const y = /* @__PURE__ */ new Map();
    for (const X of h.triangles)
      for (let L = 0; L < X.length; L++) {
        const V = X[L], W = X[(L + 1) % X.length];
        G.has(`${W}>${V}`) || y.set(V, W);
      }
    const f = h.triangles[0].find((X) => y.has(X)), Z = [f];
    for (let X = y.get(f); X !== f && Z.length <= y.size; X = y.get(X)) Z.push(X);
    return Z.filter((X, L) => {
      const V = l[Z[(L + Z.length - 1) % Z.length]], W = l[X], x = l[Z[(L + 1) % Z.length]];
      return new p.Vector3().crossVectors(new p.Vector3().subVectors(W, V), new p.Vector3().subVectors(x, W)).length() > 1e-12 * n * n;
    });
  }), d = [...new Set(r.flat())].sort((h, G) => h - G), u = new Map(d.map((h, G) => [h, G])), m = d.map((h) => l[h]), b = r.map((h) => h.map((G) => u.get(G)));
  return { points: m, faces: b, normals: b.map((h) => Xi(m, h)) };
}
function Yl(e) {
  const t = [];
  for (const n of e.faces)
    for (let o = 1; o < n.length - 1; o++) t.push([e.points[n[0]], e.points[n[o]], e.points[n[o + 1]]]);
  return t;
}
function wl(e) {
  let t = 0;
  for (const [n, o, s] of Yl(e)) t += n.dot(new p.Vector3().crossVectors(o, s)) / 6;
  return t;
}
function Li(e) {
  let t = 0;
  const n = new p.Vector3();
  for (const [o, s, l] of Yl(e)) {
    const a = o.dot(new p.Vector3().crossVectors(s, l)) / 6;
    t += a, n.addScaledVector(new p.Vector3().add(o).add(s).add(l), a / 4);
  }
  return n.divideScalar(t);
}
function Cl(e) {
  return new F.ConvexPolyhedron({
    vertices: e.points.map((t) => new F.Vec3(t.x, t.y, t.z)),
    faces: e.faces.map((t) => t.slice())
  });
}
function ao(e) {
  const t = [], n = Math.PI * (3 - Math.sqrt(5));
  for (let o = 0; o < e; o++) {
    const s = 1 - 2 * (o + 0.5) / e, l = Math.sqrt(Math.max(0, 1 - s * s));
    t.push(new p.Vector3(l * Math.cos(o * n), s, l * Math.sin(o * n)));
  }
  return t;
}
function ss(e, t) {
  const n = /* @__PURE__ */ new Set(), o = [];
  for (const s of t) {
    let l = 0, a = -1 / 0;
    for (let c = 0; c < e.length; c++) {
      const i = e[c].dot(s);
      i > a && (a = i, l = c);
    }
    n.has(l) || (n.add(l), o.push(l));
  }
  return o;
}
function xi(e, t = 48) {
  const n = Tt(e), o = (c) => c.map((i) => [i.x, i.y, i.z]);
  if (n.points.length <= t) return o(n.points);
  let s = null, l = 8, a = 256;
  for (; l <= a; ) {
    const c = l + a >> 1, i = ss(n.points, ao(c));
    i.length <= t ? (s = i, l = c + 1) : a = c - 1;
  }
  return (!s || s.length < 4) && (s = ss(n.points, ao(8))), o(s.map((c) => n.points[c]));
}
const Dt = ["d4", "d6", "d8", "d10", "d12", "d20"], re = (e, t) => Array.from({ length: t - e + 1 }, (n, o) => e + o), ne = Object.freeze({
  d4: re(1, 4),
  d6: re(1, 6),
  d8: re(1, 8),
  d10: re(0, 9),
  d12: re(1, 12),
  d20: re(1, 20)
}), kl = Object.freeze({ d4: 1.2, d6: 0.9, d8: 1, d10: 0.9, d12: 0.9, d20: 1 }), vl = Object.freeze(/* @__PURE__ */ new Set(["d4"])), Wi = /^#[0-9a-fA-F]{6}$/, me = 5, ls = 240;
function st(e, t) {
  throw new Error(`open-dice-dnd: invalid dice set — ${e}: ${t}`);
}
function Ct(e) {
  return e != null && typeof e == "object" && !Array.isArray(e);
}
function hn(e, t) {
  return (!Array.isArray(t) || t.length !== 3 || !t.every((n) => typeof n == "number" && Number.isFinite(n))) && st(e, "must be [x, y, z] numbers"), [t[0], t[1], t[2]];
}
function kn(e, t) {
  const [n, o, s] = hn(e, t), l = Math.hypot(n, o, s);
  return l > 1e-9 || st(e, "must be a non-zero [x, y, z] direction"), [n / l, o / l, s / l];
}
function he(e, t) {
  return (typeof t != "string" || !Wi.test(t)) && st(e, "must be a #rrggbb colour"), t;
}
function as(e, t, n) {
  const o = ne[t];
  return (!Number.isInteger(n) || !o.includes(n)) && st(e, `a ${t} has values ${o.join(", ")}`), n;
}
function Vi(e, t) {
  if (t == null) return { scale: 1, position: [0, 0, 0], rotation: [0, 0, 0, 1] };
  Ct(t) || st(e, "must be { scale, position, rotation }");
  let n = 1;
  t.scale != null && ((typeof t.scale != "number" || !Number.isFinite(t.scale) || !(t.scale > 0)) && st(`${e}.scale`, "must be a positive number"), n = t.scale);
  const o = t.position == null ? [0, 0, 0] : hn(`${e}.position`, t.position);
  let s = [0, 0, 0, 1];
  if (t.rotation != null) {
    const l = t.rotation;
    (!Array.isArray(l) || l.length !== 4 || !l.every((c) => typeof c == "number" && Number.isFinite(c))) && st(`${e}.rotation`, "must be a non-zero quaternion [x, y, z, w]");
    const a = Math.hypot(...l);
    a > 1e-9 || st(`${e}.rotation`, "must be a non-zero quaternion [x, y, z, w]"), s = l.map((c) => c / a);
  }
  return { scale: n, position: o, rotation: s };
}
function gi(e, t) {
  if (t == null) return null;
  Ct(t) || st(e, "must be { color, outline }");
  const n = { color: t.color == null ? null : he(`${e}.color`, t.color), outline: null };
  if (t.outline != null) {
    Ct(t.outline) || st(`${e}.outline`, "must be { color, width }");
    const o = t.outline.width == null ? 0.08 : t.outline.width;
    (typeof o != "number" || !(o >= 0.02 && o <= 0.2)) && st(`${e}.outline.width`, "must be between 0.02 and 0.2"), n.outline = { color: he(`${e}.outline.color`, t.outline.color), width: o };
  }
  return n;
}
const Oe = Object.freeze({ color: "#FFFFFF", opacity: 0.35, roughness: 0.08 });
function qt(e, t, n, o, s) {
  return t == null ? s : ((typeof t != "number" || !Number.isFinite(t) || t < n || t > o) && st(e, `must be a number between ${n} and ${o}`), t);
}
function Si(e, t) {
  if (t == null) return null;
  Ct(t) || st(e, "must be { color, surfaceColor, glow, level, thickness, glass, neck, slosh }");
  const n = he(`${e}.color`, t.color), o = t.surfaceColor == null ? jt(n, 0.35) : he(`${e}.surfaceColor`, t.surfaceColor);
  let s = null;
  t.glow != null && (Ct(t.glow) || st(`${e}.glow`, "must be { color, intensity }"), s = { color: he(`${e}.glow.color`, t.glow.color), intensity: qt(`${e}.glow.intensity`, t.glow.intensity, 0, 2, 0.3) });
  const l = qt(`${e}.level`, t.level, 0.05, 0.95, 0.6), a = qt(`${e}.thickness`, t.thickness, 0.01, 0.3, 0.06);
  let c = { ...Oe };
  t.glass != null && (Ct(t.glass) || st(`${e}.glass`, "must be { color, opacity, roughness }"), c = {
    color: t.glass.color == null ? Oe.color : he(`${e}.glass.color`, t.glass.color),
    opacity: qt(`${e}.glass.opacity`, t.glass.opacity, 0.05, 0.95, Oe.opacity),
    roughness: qt(`${e}.glass.roughness`, t.glass.roughness, 0, 1, Oe.roughness)
  });
  const i = t.neck == null ? null : qt(`${e}.neck`, t.neck, -me, me, null), r = qt(`${e}.slosh`, t.slosh, 0, 2, 1);
  return { color: n, surfaceColor: o, glow: s, level: l, thickness: a, glass: c, neck: i, slosh: r };
}
function Mi(e, t, n) {
  Ct(n) || st(e, "must be { src, hull, faces, labels }"), (typeof n.src != "string" || !n.src.trim()) && st(`${e}.src`, "required");
  const o = Vi(`${e}.transform`, n.transform);
  (!Array.isArray(n.hull) || n.hull.length < 4 || n.hull.length > 128) && st(`${e}.hull`, "must list 4 to 128 points");
  const s = n.hull.map((m, b) => {
    const h = hn(`${e}.hull[${b}]`, m);
    return h.some((G) => Math.abs(G) > me) && st(`${e}.hull[${b}]`, `must lie within ${me} units of the origin`), h;
  });
  let l;
  try {
    l = Tt(s);
  } catch {
    st(`${e}.hull`, "the points are flat: they span no volume");
  }
  l.faces.every((m, b) => l.normals[b].lengthSq() > 0.5 && l.normals[b].dot(l.points[m[0]]) > 1e-6) || st(`${e}.hull`, "must surround the origin, the centre of mass (analyse the model with analyzeModelDie)");
  const c = ne[t].length;
  (!Array.isArray(n.faces) || n.faces.length !== c) && st(`${e}.faces`, `a ${t} needs ${c} faces, one per value`);
  const i = /* @__PURE__ */ new Set(), r = n.faces.map((m, b) => {
    Ct(m) || st(`${e}.faces[${b}]`, "must be { value, up }");
    const h = as(`${e}.faces[${b}].value`, t, m.value);
    return i.has(h) && st(`${e}.faces[${b}].value`, `${h} appears twice`), i.add(h), { value: h, up: kn(`${e}.faces[${b}].up`, m.up) };
  });
  n.labels != null && !Array.isArray(n.labels) && st(`${e}.labels`, "must be a list");
  const d = n.labels || [];
  d.length > ls && st(`${e}.labels`, `must list at most ${ls} labels`);
  const u = d.map((m, b) => {
    const h = `${e}.labels[${b}]`;
    Ct(m) || st(h, "must be { value, position, normal, up, size }");
    const G = as(`${h}.value`, t, m.value), y = hn(`${h}.position`, m.position);
    y.some((X) => Math.abs(X) > me) && st(`${h}.position`, `must lie within ${me} units of the origin`);
    const f = kn(`${h}.normal`, m.normal), Z = kn(`${h}.up`, m.up);
    return Math.abs(f[0] * Z[0] + f[1] * Z[1] + f[2] * Z[2]) > 0.999 && st(`${h}.up`, "must not be parallel to the normal"), (typeof m.size != "number" || !(m.size >= 0.05 && m.size <= 2)) && st(`${h}.size`, "must be between 0.05 and 2"), { value: G, position: y, normal: f, up: Z, size: m.size };
  });
  return { src: n.src, transform: o, hull: s, faces: r, labels: u, numeral: gi(`${e}.numeral`, n.numeral), liquid: Si(`${e}.liquid`, n.liquid) };
}
function Wo(e) {
  if (e == null) return null;
  Ct(e) || st("models", "must map die types to models");
  const t = {};
  for (const [n, o] of Object.entries(e))
    Dt.includes(n) || st(`models.${n}`, `unknown die type; one of ${Dt.join(", ")} (d100 has no model)`), t[n] = Mi(`models.${n}`, n, o);
  return Object.keys(t).length ? t : null;
}
const zi = /^#[0-9a-fA-F]{6}$/, Ri = /^[a-z0-9]+(-[a-z0-9]+)*$/, cs = ["flat", "engraved", "inlay", "glow"], pe = Object.keys(Ve), is = ["cover", "tile"], rs = 6, ds = ["d4", "d6", "d8", "d10", "d12", "d20", "d100"], _t = (e) => Array.from({ length: e }, (t, n) => String(n + 1)), us = {
  d4: _t(4),
  d6: _t(6),
  d8: _t(8),
  d10: ["0", ..._t(9)],
  d12: _t(12),
  d20: _t(20),
  d100: ["0", ..._t(9), "00", "10", "20", "30", "40", "50", "60", "70", "80", "90"]
};
function Yi(e, t) {
  (!t || typeof t != "object" || Array.isArray(t)) && q(e, "must be { src, scale?, offsetX?, offsetY?, rotation? }"), (typeof t.src != "string" || !t.src.trim()) && q(`${e}.src`, "required");
  const n = { src: t.src };
  return t.scale != null && (n.scale = lt(`${e}.scale`, t.scale, 0.1, 2, 1)), t.offsetX != null && (n.offsetX = lt(`${e}.offsetX`, t.offsetX, -0.5, 0.5, 0)), t.offsetY != null && (n.offsetY = lt(`${e}.offsetY`, t.offsetY, -0.5, 0.5, 0)), t.rotation != null && (n.rotation = lt(`${e}.rotation`, t.rotation, -360, 360, 0)), n;
}
function wi(e) {
  if (e == null) return null;
  (typeof e != "object" || Array.isArray(e)) && q("decals", "must map die types to { faceValue: decal }");
  const t = {};
  for (const [n, o] of Object.entries(e)) {
    ds.includes(n) || q(`decals.${n}`, `unknown die type; one of ${ds.join(", ")}`), (!o || typeof o != "object" || Array.isArray(o)) && q(`decals.${n}`, "must map face values to decals");
    const s = Object.entries(o);
    if (s.length !== 0) {
      t[n] = {};
      for (const [l, a] of s)
        us[n].includes(l) || q(`decals.${n}.${l}`, `a ${n} has no face "${l}"; faces are ${us[n].join(", ")}`), t[n][l] = Yi(`decals.${n}.${l}`, a);
    }
  }
  return Object.keys(t).length ? t : null;
}
function q(e, t) {
  throw new Error(`open-dice-dnd: invalid dice set — ${e}: ${t}`);
}
function ft(e, t, n = !1) {
  return t == null ? (n && q(e, "required"), null) : ((typeof t != "string" || !zi.test(t)) && q(e, "must be a #rrggbb colour"), t);
}
function lt(e, t, n, o, s) {
  return t == null ? s : ((typeof t != "number" || Number.isNaN(t) || t < n || t > o) && q(e, `must be a number between ${n} and ${o}`), t);
}
function vn(e, t) {
  return t == null ? null : (typeof t != "object" && q(e, "must be { color, intensity }"), { color: ft(`${e}.color`, t.color, !0), intensity: lt(`${e}.intensity`, t.intensity, 0, 4, 1) });
}
function Ci(e, t, n) {
  return t == null ? n : (typeof t != "boolean" && q(e, "must be true or false"), t);
}
function co(e, t) {
  return t == null ? null : ((typeof t != "object" || Array.isArray(t)) && q(e, "must be { src }"), (typeof t.src != "string" || !t.src.trim()) && q(`${e}.src`, "required"), { src: t.src });
}
function ki(e, t) {
  (typeof e != "object" || Array.isArray(e)) && q("body.texture", "must be an object"), Ko.includes(e.kind) || q("body.texture.kind", `must be one of ${Ko.join(", ")}`);
  const n = (s) => `body.texture.${s}`, o = { kind: e.kind, scale: lt(n("scale"), e.scale, 1, 12, 3), perFace: Ci(n("perFace"), e.perFace, !1) };
  if (e.kind === "pour") {
    (!Array.isArray(e.palette) || e.palette.length < 2 || e.palette.length > 6) && q(n("palette"), "must list 2 to 6 colours");
    const s = e.palette.map((a, c) => ft(n(`palette[${c}]`), a, !0));
    let l = null;
    return e.lacing != null && (typeof e.lacing != "object" && q(n("lacing"), "must be { color, width }"), l = { color: ft(n("lacing.color"), e.lacing.color, !0), width: lt(n("lacing.width"), e.lacing.width, 5e-3, 0.1, 0.02) }), { ...o, palette: s, warp: lt(n("warp"), e.warp, 0, 8, 4), lacing: l, color2: ft(n("color2"), e.color2), contrast: lt(n("contrast"), e.contrast, 0, 1, 0.3) };
  }
  return e.kind === "circuit" ? { ...o, color2: ft(n("color2"), e.color2, !0), density: lt(n("density"), e.density, 5, 120, 40), grid: lt(n("grid"), e.grid, 6, 24, 12), contrast: lt(n("contrast"), e.contrast, 0, 1, 0.6) } : e.kind === "felt" ? { ...o, color2: ft(n("color2"), e.color2) || jt(t, -0.35), contrast: lt(n("contrast"), e.contrast, 0, 1, 0.3) } : { ...o, color2: ft(n("color2"), e.color2, !0), contrast: lt(n("contrast"), e.contrast, 0, 1, 0.3) };
}
function Kl(e, t, { required: n = !0, defaultColor: o = null } = {}) {
  const s = t.metal != null, l = t.color != null;
  return s && l && q(e, "use either metal or color, not both"), !s && !l ? (n && q(e, "needs a metal or a color"), { metal: null, color: o }) : s ? (pe.includes(t.metal) || q(`${e}.metal`, `must be one of ${pe.join(", ")}`), { metal: t.metal, color: null }) : { metal: null, color: ft(`${e}.color`, t.color, !0) };
}
function vi(e, t) {
  (!t || typeof t != "object" || Array.isArray(t)) && q(e, "must be an object");
  const n = t.art != null, o = t.image != null;
  n && o && q(e, "use either art or image, not both"), !n && !o && q(e, "needs an art or an image"), n && !ul(t.art) && q(`${e}.art`, `unknown decoration "${t.art}"`);
  const s = o ? co(`${e}.image`, t.image) : null, { metal: l, color: a } = Kl(e, t), c = lt(`${e}.glow`, t.glow, 0, 4, 0);
  return c > 0 && l && q(`${e}.glow`, "only a colour layer can glow"), {
    art: n ? t.art : null,
    image: s,
    metal: l,
    color: a,
    relief: lt(`${e}.relief`, t.relief, 0, 1, 0.6),
    scale: lt(`${e}.scale`, t.scale, 0.5, 2, 1),
    glow: c
  };
}
function Ki(e, t, n) {
  const o = typeof t == "string" ? { art: t } : t;
  (!o || typeof o != "object" || Array.isArray(o)) && q(e, "must be an art id or { art, metal | color, scale, relief }"), (typeof o.art != "string" || !Rc(o.art)) && q(`${e}.art`, `unknown emblem "${o.art}"`);
  const { metal: s, color: l } = Kl(e, o, { required: !1, defaultColor: n });
  return { art: o.art, metal: s, color: l, scale: lt(`${e}.scale`, o.scale, 0.3, 1.2, 0.8), relief: lt(`${e}.relief`, o.relief, 0, 1, 0.5) };
}
function Fl(e) {
  for (const t of Object.values(e))
    t && typeof t == "object" && !Object.isFrozen(t) && Fl(t);
  return Object.freeze(e);
}
function Fi(e) {
  (!e || typeof e != "object") && q("definition", "must be an object"), (typeof e.id != "string" || !Ri.test(e.id)) && q("id", "must be kebab-case (a-z, 0-9, single hyphens)"), (typeof e.name != "string" || !e.name.trim()) && q("name", "required"), Object.prototype.hasOwnProperty.call(Ke, e.family) || q("family", `must be one of ${Object.keys(Ke).join(", ")}`);
  const t = Ke[e.family], n = e.body || {}, o = ft("body.color", n.color, !0);
  let s = null;
  n.texture != null ? s = ki(n.texture, o) : e.family === "textured" && q("body.texture", "required for the textured family");
  let l = null;
  if (n.image != null) {
    (typeof n.image != "object" || Array.isArray(n.image)) && q("body.image", "must be { src, fit, scale }");
    const { src: f } = co("body.image", n.image);
    n.image.fit != null && !is.includes(n.image.fit) && q("body.image.fit", `must be one of ${is.join(", ")}`), l = { src: f, fit: n.image.fit || "cover", scale: lt("body.image.scale", n.image.scale, 0.25, 8, 1) };
  }
  const a = {
    color: o,
    depthColor: ft("body.depthColor", n.depthColor) || o,
    roughness: lt("body.roughness", n.roughness, 0, 1, t.roughness),
    metalness: lt("body.metalness", n.metalness, 0, 1, t.metalness),
    clearcoat: lt("body.clearcoat", n.clearcoat, 0, 1, t.clearcoat),
    clearcoatRoughness: lt("body.clearcoatRoughness", n.clearcoatRoughness, 0, 1, t.clearcoatRoughness),
    glow: vn("body.glow", n.glow),
    emissive: vn("body.emissive", n.emissive),
    vignette: lt("body.vignette", n.vignette, 0, 1, t.depthGradient ? 0.85 : 0),
    texture: s,
    image: l,
    normalImage: co("body.normalImage", n.normalImage),
    normalStrength: lt("body.normalStrength", n.normalStrength, 0, 1, 0),
    envMapIntensity: lt("body.envMapIntensity", n.envMapIntensity, 0, 4, 1)
  }, c = e.edge && e.edge.metal != null ? e.edge.metal : "none";
  c !== "none" && !pe.includes(c) && q("edge.metal", `must be none or one of ${pe.join(", ")}`);
  const i = { metal: c }, r = e.numeral || {};
  cs.includes(r.style || "flat") || q("numeral.style", `must be one of ${cs.join(", ")}`);
  const d = r.style || "flat", u = {
    font: typeof r.font == "string" && r.font.trim() ? r.font : Cc,
    weight: lt("numeral.weight", r.weight, 100, 900, 700),
    color: ft("numeral.color", r.color, !0),
    style: d,
    metal: null,
    glow: null,
    scale: lt("numeral.scale", r.scale, 0.5, 2, 1),
    // A stroke around the glyph, for numerals that must read on a busy or light body (pour).
    outline: r.outline == null ? null : {
      color: ft("numeral.outline.color", r.outline.color, !0),
      width: lt("numeral.outline.width", r.outline.width, 0.02, 0.2, 0.08)
    }
  };
  d === "inlay" && (pe.includes(r.metal) || q("numeral.metal", `required for the inlay style; one of ${pe.join(", ")}`), u.metal = r.metal), d === "glow" && (r.glow == null && q("numeral.glow", "required for the glow style"), u.glow = vn("numeral.glow", r.glow));
  let m = null;
  if (e.decor != null) {
    typeof e.decor != "object" && q("decor", "must be a layer, an array of layers or null");
    const f = Array.isArray(e.decor), Z = f ? e.decor : [e.decor];
    (Z.length < 1 || Z.length > rs) && q("decor", `must list 1 to ${rs} layers`), m = Z.map((X, L) => vi(f ? `decor[${L}]` : "decor", X));
  }
  let b = null;
  if (e.emblems != null) {
    (typeof e.emblems != "object" || Array.isArray(e.emblems)) && q("emblems", "must map face values to emblems"), b = {};
    for (const [f, Z] of Object.entries(e.emblems)) b[f] = Ki(`emblems.${f}`, Z, u.color);
  }
  (!Array.isArray(e.swatch) || e.swatch.length < 1 || e.swatch.length > 3) && q("swatch", "must list 1 to 3 colours");
  const h = e.swatch.map((f, Z) => ft(`swatch[${Z}]`, f, !0)), G = wi(e.decals), y = Wo(e.models);
  return Fl({ id: e.id, name: e.name.trim(), family: e.family, body: a, edge: i, numeral: u, decor: m, emblems: b, decals: G, models: y, swatch: h });
}
const xe = /* @__PURE__ */ new Map();
let Nl = 1;
function Tl(e) {
  Nl = Math.max(1, Math.floor(Number(e) || 1));
}
function Vo() {
  return Nl;
}
function Et(e) {
  return e.map((t) => t == null ? "" : String(t)).join("|");
}
function Te(e, t) {
  let n = xe.get(e);
  return n || (n = t(), xe.set(e, n)), n;
}
function Iu() {
  for (const e of xe.values())
    e && typeof e.dispose == "function" && e.dispose();
  xe.clear(), Bc();
}
function Hl(e) {
  for (const [t, n] of [...xe.entries()])
    t.startsWith(`${e}|`) && (n && typeof n.dispose == "function" && n.dispose(), xe.delete(t));
  Qc(e);
}
const Ht = "classic", Ge = Object.freeze({
  id: Ht,
  name: "Classic",
  family: "classic",
  swatch: Object.freeze(["#f0f0f0"])
}), At = /* @__PURE__ */ new Map(), pn = /* @__PURE__ */ new Set();
function Ni(e, t) {
  const n = !!(t && t.replace), o = Fi(e);
  if (o.id === Ht || At.has(o.id) && !n)
    throw new Error(`open-dice-dnd: a dice set with id "${o.id}" already exists.`);
  return At.has(o.id) && Hl(o.id), At.set(o.id, o), pn.delete(o.id), o.id;
}
function Ti(e) {
  return At.has(e) ? (At.delete(e), Hl(e), !0) : !1;
}
function Pl(e) {
  return e === Ht ? Ge : At.get(e);
}
function Hi() {
  return [Ge, ...At.values()].map((e) => ({ id: e.id, name: e.name, family: e.family, swatch: [...e.swatch] }));
}
function oe(e) {
  if (!e) return Ge;
  if (typeof e == "object") return e.id === Ht ? Ge : e;
  const t = Pl(e);
  return t || (pn.has(e) || (pn.add(e), console.warn(`open-dice-dnd: unknown dice set "${e}"; rendering classic dice instead.`)), Ge);
}
function Pi() {
  At.clear(), pn.clear();
}
const Ji = /* @__PURE__ */ Object.freeze(/* @__PURE__ */ Object.defineProperty({
  __proto__: null,
  CLASSIC: Ht,
  CLASSIC_SET: Ge,
  _resetRegistryForTests: Pi,
  getDiceSet: Pl,
  listDiceSets: Hi,
  registerDiceSet: Ni,
  resolveSet: oe,
  unregisterDiceSet: Ti
}, Symbol.toStringTag, { value: "Module" })), Jl = $(p.MeshBasicMaterial, { color: 8421504 });
function Ui(e) {
  let t = 0;
  for (const n of e.groups) t = Math.max(t, n.materialIndex);
  return t + 1;
}
function Qi(e, t) {
  return t && (t.flipY !== void 0 && (e.flipY = t.flipY), t.generateMipmaps !== void 0 && (e.generateMipmaps = t.generateMipmaps), t.linearFilter && (e.minFilter = p.LinearFilter, e.magFilter = p.LinearFilter), t.clamp && (e.wrapS = p.ClampToEdgeWrapping, e.wrapT = p.ClampToEdgeWrapping)), e;
}
function ms(e, t, n, o) {
  const s = e && e.text !== void 0 && e.text !== null ? String(e.text) : "", l = e && e.values ? e.values.join(",") : "";
  let a = "";
  return n && !t && (a = (e && e.values ? e.values.map(String) : [s]).filter((i) => i && n[i] && n[i].src).map((i) => `${i}=${JSON.stringify(n[i])}`).join(",")), Et([s, l, t ? 1 : 0, a, o]);
}
function io(e) {
  const t = new p.Texture(e);
  return t.anisotropy = Vo(), t.needsUpdate = !0, t;
}
function gn(e) {
  return e.decor ? (Array.isArray(e.decor) ? e.decor : [e.decor]).filter(Boolean) : [];
}
function Ul(e) {
  return e.emblems ? Object.values(e.emblems).filter((t) => t && typeof t == "object") : [];
}
function go(e) {
  const t = [], n = (o) => {
    o && o.src && !t.includes(o.src) && t.push(o.src);
  };
  n(e.body.image), n(e.body.normalImage);
  for (const o of gn(e)) n(o.image);
  return t;
}
function Ql(e, t) {
  return t ? go(e).filter((n) => !!t.get(n)).length : 0;
}
function Bi(e) {
  return e.numeral.style === "inlay" || gn(e).some((t) => !!t.metal) ? !0 : Ul(e).some((t) => !!t.metal);
}
function Ii(e) {
  return e.numeral.style === "glow" || e.body.emissive || gn(e).some((t) => !t.metal && t.glow > 0) ? !0 : Ul(e).some((t) => t.glow > 0);
}
const hs = /* @__PURE__ */ new Set();
function Bl(e, t) {
  return e.load(t).catch((n) => (hs.has(t) || (hs.add(t), console.warn(`open-dice-dnd: image "${t}" failed to load; painting without it.`, n)), null));
}
function ji(e, t) {
  for (let n = 0; n < e.length; n += 4)
    e[n] = e[n] + t[n] - 128, e[n + 1] = e[n + 1] + t[n + 1] - 128, e[n + 2] = Math.round(e[n + 2] * t[n + 2] / 255);
}
function Ei(e, t, n) {
  const o = t.width || t.naturalWidth || n, s = t.height || t.naturalHeight || n, l = Math.min(o, s);
  e.drawImage(t, (o - l) / 2, (s - l) / 2, l, l, 0, 0, n, n);
}
function bn(e, t) {
  const n = e.body.normalImage;
  return n && t && t.get(n.src) || null;
}
function Il(e, t) {
  if (!t) return [];
  const n = [], o = (s) => {
    s && s.src && !t.get(s.src) && !n.includes(s.src) && n.push(s.src);
  };
  o(e.body.normalImage);
  for (const s of gn(e)) o(s.image);
  return n;
}
function Gn(e, t, n, o, s = null, l = null) {
  const a = ui({ set: e, type: t, ...s, decalRegistry: o, canvas: n ? null : l });
  if (!n) return a;
  const c = Je, i = l || zt(c), r = i.getContext("2d");
  if (r.setTransform(1, 0, 0, 1, 0, 0), r.globalAlpha = 1, r.globalCompositeOperation = "source-over", Ei(r, n, c), a) {
    const d = r.getImageData(0, 0, c, c), u = a.getContext("2d").getImageData(0, 0, c, c).data;
    ji(d.data, u), r.putImageData(d, 0, 0);
  }
  return i;
}
function Ai(e, t, n) {
  return Te(Et([e.id, t, "normal", `img:${Ql(e, n)}`]), () => {
    const o = Gn(e, t, bn(e, n), n), s = o ? io(o) : null, l = Il(e, n);
    return l.length && Promise.all(l.map((a) => Bl(n, a))).then((a) => {
      !o || !a.some(Boolean) || (Gn(e, t, bn(e, n), n, null, o), s.needsUpdate = !0);
    }), s;
  });
}
function Di(e, t, n, o, s, l) {
  const a = e && e.text !== void 0 && e.text !== null ? String(e.text) : "", c = e && e.values ? e.values.map(String) : null, i = (r) => r && o && o[r] ? JSON.stringify(o[r]) : "";
  return Et([
    c ? `v:${c.join(",")}` : `t:${a}`,
    t.textColor,
    t.backgroundColor,
    n ? 1 : 0,
    c ? c.map(i).join(";") : i(a),
    s,
    l ? JSON.stringify(l) : ""
  ]);
}
function Oi({ type: e, count: t, faces: n, colors: o, isSecret: s = !1, decals: l = null, decalRegistry: a = null, textOffsetY: c = 0, textureTuning: i, classicTextures: r = null }) {
  const d = [];
  for (let u = 0; u < t; u++) {
    const m = n[u] || null, b = () => {
      let G;
      if (m && m.values)
        G = Ka({
          values: m.values,
          textColor: o.textColor,
          backgroundColor: o.backgroundColor,
          decals: l,
          decalRegistry: a
        });
      else {
        const y = m && m.text !== void 0 && m.text !== null ? String(m.text) : "", f = y && l ? l[y] : null;
        G = va({
          text: y,
          textColor: o.textColor,
          backgroundColor: o.backgroundColor,
          decal: f,
          decalRegistry: a,
          isSecret: s,
          textOffsetY: c
        });
      }
      return Qi(G, i);
    }, h = r ? r.acquire(Di(m, o, s, l, c, i), b) : b();
    d.push($(p.MeshPhongMaterial, {
      specular: 1515554,
      color: o.diceColor,
      shininess: 40,
      flatShading: !0,
      map: h
    }));
  }
  return d;
}
function ps(e, t, n, o, s, l, a) {
  const c = yo();
  c || Gl();
  const i = { face: n, isSecret: o, decals: s, textOffsetY: a }, r = `img:${Ql(e, l)}`, d = Et([ms(n, o, s, a), c ? "f1" : "f0", r]), u = ["albedo"];
  Bi(e) && u.push("mr"), Ii(e) && u.push("emissive");
  const m = {}, b = {}, h = /* @__PURE__ */ new Set();
  for (const G of u)
    m[G] = Te(Et([e.id, t, G, d]), () => {
      const y = so({ set: e, type: t, face: n, isSecret: o, decals: s, decalRegistry: l, textOffsetY: a, mode: G });
      return b[G] = y.canvas, y.pendingImages.forEach((f) => h.add(f)), io(y.canvas);
    });
  return !o && gl(e, t, n) > 0 && (m.normal = Te(Et([e.id, t, "normal", ms(n, o, s, a), r]), () => {
    const G = Gn(e, t, bn(e, l), l, i);
    return G && (b.normal = G), Il(e, l).forEach((y) => h.add(y)), G ? io(G) : null;
  })), h.size > 0 && l && Promise.all([...h].map((G) => Bl(l, G))).then((G) => {
    if (G.some(Boolean))
      for (const y of Object.keys(b))
        y === "normal" ? Gn(e, t, bn(e, l), l, i, b.normal) : so({ set: e, type: t, face: n, isSecret: o, decals: s, decalRegistry: l, textOffsetY: a, mode: y, canvas: b[y] }), m[y].needsUpdate = !0;
  }), { map: m.albedo, mr: m.mr || null, emissive: m.emissive || null, normal: m.normal || null };
}
function qi({ set: e, type: t, count: n, faces: o, isSecret: s = !1, decals: l = null, decalRegistry: a = null, textOffsetY: c = 0 }) {
  const i = Ai(e, t, a), r = e.edge.metal === "none" ? ps(e, t, null, !1, null, a, 0).map : null, d = [hi(e, r)];
  for (let u = 1; u < n; u++) {
    const m = ps(e, t, o[u] || null, s, l, a, c);
    d.push(Ml(e, { ...m, normal: m.normal || i }));
  }
  return d;
}
function ie(e) {
  const { geometry: t, visible: n = !0 } = e, o = Ui(t);
  if (!n) return new Array(o).fill(Jl);
  const s = oe(e.set);
  return s.id === Ht ? Oi({ ...e, count: o }) : qi({ ...e, set: s, count: o });
}
function _i(e, t, n, o = 15790320, s = "#FFFFFF", l = "#9b59b6", a = !1, c = null, i = null, r = {}) {
  const d = e * 1.2, u = -0.1, m = Math.PI * 7 / 6, b = le(`d4:${e}`, () => {
    const L = ye.vertices.map((W) => new p.Vector3().fromArray(W).normalize()), V = se(L, ye.faces, 0.96);
    return ae(V.vectors, V.faces, d, u, m);
  }), h = [
    [[], [0, 0, 0], [2, 4, 3], [1, 3, 4], [2, 1, 4], [1, 2, 3]],
    [[], [0, 0, 0], [2, 3, 4], [3, 1, 4], [2, 4, 1], [3, 2, 1]],
    [[], [0, 0, 0], [4, 3, 2], [3, 4, 1], [4, 2, 1], [3, 1, 2]],
    [[], [0, 0, 0], [4, 2, 3], [1, 4, 3], [4, 1, 2], [1, 3, 2]]
  ], G = t != null && n != null, f = h[0].map(
    (L) => L.map((V) => a && V !== 0 ? "?" : G && V === n ? t : G && V === t ? n : V)
  ).map((L) => L.length ? { values: L } : null), Z = ie({
    type: "d4",
    geometry: b,
    faces: f,
    colors: { diceColor: o, textColor: s, backgroundColor: l },
    isSecret: a,
    // Secret corners were rewritten to '?' above, so decal keys cannot match — the value
    // stays hidden without leaking through an icon.
    decals: c,
    decalRegistry: i,
    set: r.set,
    classicTextures: r.classicTextures,
    visible: r.visible !== !1
  }), X = new p.Mesh(b, Z);
  return X.castShadow = !0, X.receiveShadow = !0, X;
}
function $i(e, t) {
  const n = ye.vertices.map((l) => new F.Vec3(l[0] * e, l[1] * e, l[2] * e)), o = ye.faces.map((l) => l.slice(0, l.length - 1)), s = new F.ConvexPolyhedron({ vertices: n, faces: o });
  return new F.Body({ mass: 1, shape: s, material: t });
}
function bs(e, t, n, o = 15790320, s = "#FFFFFF", l = "#e74c3c", a = !1, c = null, i = null, r = {}) {
  const d = e * 0.9, u = 0.1, m = Math.PI / 4, b = le(`d6:${e}`, () => {
    const Z = on.vertices.map((L) => new p.Vector3().fromArray(L).normalize()), X = se(Z, on.faces, 0.96);
    return ae(X.vectors, X.faces, d, u, m);
  }), h = [
    " ",
    "0",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "18",
    "19",
    "20"
  ];
  if (t != null && n != null) {
    const Z = n + 1;
    if (Z >= 0 && Z < h.length) {
      const X = h.indexOf(String(t));
      if (X !== -1) {
        const L = h[Z];
        h[Z] = String(t), h[X] = L;
      }
    }
  }
  const G = h.map((Z, X) => X > 0 && String(Z).trim() !== "" ? { text: String(Z) } : null), y = ie({
    type: "d6",
    geometry: b,
    faces: G,
    colors: { diceColor: o, textColor: s, backgroundColor: l },
    isSecret: a,
    decals: c,
    decalRegistry: i,
    set: r.set,
    classicTextures: r.classicTextures,
    visible: r.visible !== !1
  }), f = new p.Mesh(b, y);
  return f.castShadow = !0, f.receiveShadow = !0, f;
}
function tr(e, t, n, o = 15790320, s = "#FFFFFF", l = "#3498db", a = !1, c = null, i = null, r = {}) {
  const d = e, u = 0, m = -Math.PI / 4 / 2, b = le(`d8:${e}`, () => {
    const Z = Ze.vertices.map((L) => new p.Vector3().fromArray(L).normalize()), X = se(Z, Ze.faces, 0.965);
    return ae(X.vectors, X.faces, d, u, m);
  }), h = [
    " ",
    "0",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "18",
    "19",
    "20"
  ];
  if (t != null && n != null) {
    const Z = n + 1;
    if (Z >= 0 && Z < h.length) {
      const X = h.indexOf(String(t));
      if (X !== -1) {
        const L = h[Z];
        h[Z] = String(t), h[X] = L;
      }
    }
  }
  const G = h.map((Z, X) => X > 0 && String(Z).trim() !== "" ? { text: String(Z) } : null), y = ie({
    type: "d8",
    geometry: b,
    faces: G,
    colors: { diceColor: o, textColor: s, backgroundColor: l },
    isSecret: a,
    decals: c,
    decalRegistry: i,
    set: r.set,
    classicTextures: r.classicTextures,
    visible: r.visible !== !1
  }), f = new p.Mesh(b, y);
  return f.castShadow = !0, f.receiveShadow = !0, f;
}
function er(e, t) {
  const n = Ze.vertices.map((l) => new F.Vec3(l[0] * e, l[1] * e, l[2] * e)), o = Ze.faces.map((l) => l.slice(0, l.length - 1)), s = new F.ConvexPolyhedron({ vertices: n, faces: o });
  return new F.Body({ mass: 1, shape: s, material: t });
}
function nr(e, t, n, o = 15790320, s = "#FFFFFF", l = "#2ecc71", a = !1, c = null, i = null, r = {}) {
  const d = e * 0.9, u = 0, m = Math.PI * 6 / 5, b = le(`d10:${e}`, () => {
    const Z = kt.vertices.map((L) => new p.Vector3().fromArray(L).normalize()), X = se(Z, kt.faces, 0.945);
    return ae(X.vectors, X.faces, d, u, m);
  }), h = ["", 1, 0, 2, 9, 3, 8, 4, 7, 5, 6];
  if (t != null && n != null) {
    const Z = n;
    if (Z >= 0 && Z < h.length) {
      const X = h.indexOf(t === 10 ? 0 : t);
      if (X !== -1) {
        const L = h[Z];
        h[Z] = t === 10 ? 0 : t, h[X] = L;
      }
    }
  }
  const G = h.map((Z, X) => X > 0 && String(Z).trim() !== "" ? { text: String(Z) } : null), y = ie({
    type: "d10",
    geometry: b,
    faces: G,
    colors: { diceColor: o, textColor: s, backgroundColor: l },
    isSecret: a,
    decals: c,
    decalRegistry: i,
    set: r.set,
    classicTextures: r.classicTextures,
    visible: r.visible !== !1
  }), f = new p.Mesh(b, y);
  return f.castShadow = !0, f.receiveShadow = !0, f;
}
function or(e, t) {
  const n = kt.vertices.map((l) => new F.Vec3(l[0] * e, l[1] * e, l[2] * e)), o = [];
  kt.faces.forEach((l) => {
    const a = l.slice(0, l.length - 1);
    a.length === 4 ? (o.push([a[0], a[1], a[2]]), o.push([a[0], a[2], a[3]])) : a.length === 3 && o.push(a);
  });
  const s = new F.ConvexPolyhedron({ vertices: n, faces: o });
  return new F.Body({ mass: 1, shape: s, material: t });
}
function sr(e, t, n, o = 15790320, s = "#FFFFFF", l = "#f39c12", a = !1, c = null, i = null, r = {}) {
  const d = e * 0.9, u = 0.2, m = -Math.PI / 4 / 2, b = le(`d12:${e}`, () => {
    const Z = fe.vertices.map((L) => new p.Vector3().fromArray(L).normalize()), X = se(Z, fe.faces, 0.968);
    return ae(X.vectors, X.faces, d, u, m);
  }), h = [
    " ",
    "0",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "18",
    "19",
    "20"
  ];
  if (t != null && n != null) {
    const Z = n + 1;
    if (Z >= 0 && Z < h.length) {
      const X = h.indexOf(String(t));
      if (X !== -1) {
        const L = h[Z];
        h[Z] = String(t), h[X] = L;
      }
    }
  }
  const G = h.map((Z, X) => X > 0 && String(Z).trim() !== "" ? { text: String(Z) } : null), y = ie({
    type: "d12",
    geometry: b,
    faces: G,
    colors: { diceColor: o, textColor: s, backgroundColor: l },
    isSecret: a,
    decals: c,
    decalRegistry: i,
    set: r.set,
    classicTextures: r.classicTextures,
    visible: r.visible !== !1
  }), f = new p.Mesh(b, y);
  return f.castShadow = !0, f.receiveShadow = !0, f;
}
function lr(e, t) {
  const n = fe.vertices.map((l) => new F.Vec3(l[0], l[1], l[2]).unit().scale(e * 0.9)), o = fe.faces.map((l) => l.slice(0, 5)), s = new F.ConvexPolyhedron({ vertices: n, faces: o });
  return new F.Body({ mass: 1, shape: s, material: t });
}
function ar(e, t, n, o = 15790320, s = "#FFFFFF", l = "#f39c12", a = !1, c = null, i = null, r = {}) {
  const d = e, u = -0.2, m = -Math.PI / 4 / 2, b = le(`d20:${e}`, () => {
    const Z = Xe.vertices.map((L) => new p.Vector3().fromArray(L).normalize()), X = se(Z, Xe.faces, 0.955);
    return ae(X.vectors, X.faces, d, u, m);
  }), h = [
    " ",
    "0",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "18",
    "19",
    "20"
  ];
  if (t != null && n != null) {
    const Z = n + 1;
    if (Z >= 0 && Z < h.length) {
      const X = h.indexOf(String(t));
      if (X !== -1) {
        const L = h[Z];
        h[Z] = String(t), h[X] = L;
      }
    }
  }
  const G = h.map((Z, X) => X > 0 && String(Z).trim() !== "" ? { text: String(Z) } : null), y = ie({
    type: "d20",
    geometry: b,
    faces: G,
    colors: { diceColor: o, textColor: s, backgroundColor: l },
    isSecret: a,
    decals: c,
    decalRegistry: i,
    // The d20 has always used these texture flags; the classic path keeps them.
    textureTuning: { flipY: !0, generateMipmaps: !1, linearFilter: !0, clamp: !0 },
    set: r.set,
    classicTextures: r.classicTextures,
    visible: r.visible !== !1
  }), f = new p.Mesh(b, y);
  return f.castShadow = !0, f.receiveShadow = !0, f;
}
function cr(e, t) {
  const n = Xe.vertices.map((l) => new F.Vec3(l[0], l[1], l[2]).unit().scale(e * 0.9)), o = Xe.faces.map((l) => l.slice(0, l.length - 1)), s = new F.ConvexPolyhedron({ vertices: n, faces: o });
  return new F.Body({ mass: 1, shape: s, material: t });
}
const ir = 16;
function rr(e, t, n, o, s = 15790320, l = "#FFFFFF", a = "#e67e22", c = !1, i = null, r = null, d = {}) {
  const u = e * 0.9, m = 0, b = Math.PI * 6 / 5, h = le(`d100:${e}`, () => {
    const X = kt.vertices.map((V) => new p.Vector3().fromArray(V).normalize()), L = se(X, kt.faces, 0.945);
    return ae(L.vectors, L.faces, u, m, b);
  });
  let G = [];
  if (o ? G = ["", "1", "0", "2", "9", "3", "8", "4", "7", "5", "6"] : G = ["", "10", "00", "20", "90", "30", "80", "40", "70", "50", "60"], t != null && n != null) {
    const X = o ? t % 10 : t - t % 10, L = n;
    if (L >= 0 && L < G.length) {
      const V = String(X === 100 || X === 0 && !o ? "00" : X), W = G.indexOf(V);
      if (W !== -1) {
        const x = G[L];
        G[L] = V, G[W] = x;
      }
    }
  }
  const y = G.map((X, L) => L > 0 && String(X).trim() !== "" ? { text: String(X) } : null), f = ie({
    type: "d100",
    geometry: h,
    faces: y,
    colors: { diceColor: s, textColor: l, backgroundColor: a },
    isSecret: c,
    decals: i,
    decalRegistry: r,
    textOffsetY: ir,
    set: d.set,
    classicTextures: d.classicTextures,
    visible: d.visible !== !1
  }), Z = new p.Mesh(h, f);
  return Z.castShadow = !0, Z.receiveShadow = !0, Z;
}
function dr(e, t) {
  const n = kt.vertices.map((l) => new F.Vec3(l[0] * e, l[1] * e, l[2] * e)), o = [];
  kt.faces.forEach((l) => {
    const a = l.slice(0, l.length - 1);
    a.length === 4 ? (o.push([a[0], a[1], a[2]]), o.push([a[0], a[2], a[3]])) : a.length === 3 && o.push(a);
  });
  const s = new F.ConvexPolyhedron({ vertices: n, faces: o });
  return new F.Body({ mass: 1, shape: s, material: t });
}
function ur(e, t, n) {
  const o = e && e.decals ? e.decals[t] : null;
  return o ? n ? { ...o, ...n } : o : n || null;
}
function jl(e) {
  const t = [];
  for (const n of Object.values(e && e.decals || {}))
    for (const o of Object.values(n || {}))
      o && o.src && !t.includes(o.src) && t.push(o.src);
  return t;
}
const ro = 2e4;
let uo = null, El = ro;
const He = /* @__PURE__ */ new Map(), mo = /* @__PURE__ */ new Set();
function Gs(e, t) {
  mo.has(e) || (mo.add(e), console.warn(`open-dice-dnd: model "${e}" is unavailable (${t}); that die rolls as the design's standard die.`));
}
function ju(e, { timeoutMs: t = ro } = {}) {
  if (e != null && typeof e != "function") throw new TypeError("open-dice-dnd: setModelLoader expects a function or null");
  uo = e || null, El = Number.isFinite(t) && t > 0 ? t : ro;
}
function Al(e) {
  const t = He.get(e);
  if (t) return t.promise;
  if (!uo)
    return Gs(e, "no model loader is installed; call setModelLoader"), Promise.resolve(null);
  const n = { scene: null, promise: null, settled: !1 }, o = uo, s = El;
  let l = null;
  const a = new Promise((c, i) => {
    l = setTimeout(() => i(new Error(`timed out after ${s} ms`)), s);
  });
  return n.promise = Promise.race([Promise.resolve().then(() => o(e)), a]).finally(() => clearTimeout(l)).then((c) => {
    const i = c && c.isObject3D ? c : c && c.scene;
    if (!i || !i.isObject3D) throw new Error("the loader returned no 3D object");
    return n.scene = i, n.settled = !0, i;
  }).catch((c) => (n.settled = !0, Gs(e, c && c.message || String(c)), null)), He.set(e, n), n.promise;
}
function Dl(e) {
  const t = He.get(e);
  return t ? t.scene : null;
}
function mr(e) {
  const t = He.get(e);
  return !!(t && t.settled);
}
function Ol(e) {
  const t = /* @__PURE__ */ new Set();
  for (const n of e)
    if (!(!n || !n.models))
      for (const o of Object.values(n.models)) t.add(o.src);
  return Promise.all([...t].map(Al));
}
function Eu() {
  He.clear(), mo.clear();
}
const ql = 256, hr = 0.62, ys = 0.86;
function pr(e, t) {
  const n = e.numeral, o = t && t.numeral;
  return {
    font: n.font,
    weight: n.weight,
    color: o && o.color || n.color,
    outline: o && o.outline || n.outline || null
  };
}
function Zs(e, t) {
  return `${e.weight} ${Math.round(t)}px ${pl(e.font)}`;
}
function br(e, t, n = [e]) {
  const o = Et([
    "model-label",
    e,
    n.join(","),
    t.font,
    t.weight,
    t.color,
    t.outline ? `${t.outline.color}/${t.outline.width}` : "",
    yo() ? 1 : 0
  ]);
  return Te(o, () => {
    const s = ql, l = zt(s), a = l.getContext("2d"), c = s / 2;
    let i = s * hr;
    a.font = Zs(t, i);
    const r = Math.max(...[e, ...n].map((u) => a.measureText(u).width));
    if (r > s * ys && (i *= s * ys / r, a.font = Zs(t, i)), a.textAlign = "center", a.textBaseline = "middle", t.outline && (a.lineJoin = "round", a.lineWidth = Math.round(i * t.outline.width * 2 * 100) / 100, a.strokeStyle = t.outline.color, a.strokeText(e, c, c)), a.fillStyle = t.color, a.fillText(e, c, c), Wn(e)) {
      const u = a.measureText(e).width, m = c + i * 0.37;
      a.beginPath(), a.strokeStyle = t.color, a.lineWidth = Math.max(2, i * 0.05), a.moveTo(c - u / 2, m), a.lineTo(c + u / 2, m), a.stroke();
    }
    const d = new p.Texture(l);
    return d.anisotropy = Vo(), d.needsUpdate = !0, d;
  });
}
function fs(e, t) {
  const n = Et(["model-label-decal", t.src, t.scale ?? 1, t.offsetX ?? 0, t.offsetY ?? 0, t.rotation ?? 0]);
  return Te(n, () => {
    const o = ql, s = zt(o);
    sn(s.getContext("2d"), e, t, o);
    const l = new p.Texture(s);
    return l.anisotropy = Vo(), l.needsUpdate = !0, l;
  });
}
function Gr(e) {
  const t = new p.Vector3().fromArray(e.normal).normalize(), n = new p.Vector3().fromArray(e.up), o = n.addScaledVector(t, -n.dot(t)).normalize(), s = new p.Vector3().crossVectors(o, t).normalize();
  return new p.Euler().setFromRotationMatrix(new p.Matrix4().makeBasis(s, o, t));
}
function yr(e) {
  if (e.length === 1) return e[0];
  const t = new p.BufferGeometry();
  for (const n of ["position", "normal", "uv"]) {
    const o = e[0].getAttribute(n).itemSize, s = e.reduce((c, i) => c + i.getAttribute(n).array.length, 0), l = new Float32Array(s);
    let a = 0;
    for (const c of e)
      l.set(c.getAttribute(n).array, a), a += c.getAttribute(n).array.length;
    t.setAttribute(n, new p.BufferAttribute(l, o));
  }
  return e.forEach((n) => n.dispose()), t;
}
const Xs = /* @__PURE__ */ new WeakMap();
function Zr(e, t) {
  let n = Xs.get(e);
  if (n || (n = /* @__PURE__ */ new Map(), Xs.set(e, n)), n.has(t)) return n.get(t);
  const o = new p.Vector3().fromArray(t.position), s = Gr(t), l = new p.Vector3(t.size, t.size, t.size), a = [];
  e.traverse((i) => {
    if (!i.isMesh || !i.geometry || !i.geometry.getAttribute("normal") || i.userData.liquid && i.userData.liquid !== "outer") return;
    const r = new yi(i, o, s, l);
    r.getAttribute("position").count > 0 ? a.push(r) : r.dispose();
  });
  const c = a.length ? yr(a) : null;
  return n.set(t, c), c;
}
function So(e) {
  let t = e >>> 0;
  return () => {
    t = t + 1831565813 >>> 0;
    let n = t;
    return n = Math.imul(n ^ n >>> 15, n | 1), n ^= n + Math.imul(n ^ n >>> 7, n | 61), ((n ^ n >>> 14) >>> 0) / 4294967296;
  };
}
const Mo = ["position", "normal", "uv"];
function fr(e) {
  const t = e.geometry.index ? e.geometry.toNonIndexed() : e.geometry.clone();
  for (const n of Object.keys(t.attributes)) Mo.includes(n) || t.deleteAttribute(n);
  return t.applyMatrix4(e.matrixWorld), t.getAttribute("normal") || t.computeVertexNormals(), t;
}
function Ls(e, t) {
  const n = new p.BufferGeometry();
  for (const o of Mo) {
    const s = e.getAttribute(o);
    if (!s) continue;
    const l = new Float32Array(t.length * 3 * s.itemSize);
    let a = 0;
    for (const c of t)
      for (let i = c; i < c + 3; i++) for (let r = 0; r < s.itemSize; r++) l[a++] = s.array[i * s.itemSize + r];
    n.setAttribute(o, new p.BufferAttribute(l, s.itemSize));
  }
  return n;
}
function Xr(e) {
  if (e.length === 1) return e[0];
  const t = new p.BufferGeometry();
  for (const n of Mo) {
    if (!e.every((a) => a.getAttribute(n))) continue;
    const o = e[0].getAttribute(n).itemSize, s = new Float32Array(e.reduce((a, c) => a + c.getAttribute(n).array.length, 0));
    let l = 0;
    for (const a of e)
      s.set(a.getAttribute(n).array, l), l += a.getAttribute(n).array.length;
    t.setAttribute(n, new p.BufferAttribute(s, o));
  }
  return e.forEach((n) => n.dispose()), t;
}
function Lr(e, t) {
  e.updateMatrixWorld(!0);
  const n = [];
  e.traverse((s) => {
    s.isMesh && s.geometry && s.geometry.getAttribute("position") && n.push(s);
  });
  const o = [];
  for (const s of n) {
    const l = fr(s), a = l.getAttribute("position"), c = [], i = [];
    for (let d = 0; d < a.count; d += 3) {
      const u = (a.getY(d) + a.getY(d + 1) + a.getY(d + 2)) / 3;
      (t != null && u > t ? c : i).push(d);
    }
    if (i.length === 0) {
      l.dispose();
      continue;
    }
    if (s.parent.remove(s), c.length === 0) {
      o.push(l);
      continue;
    }
    const r = new p.Mesh(Ls(l, c), s.material);
    r.name = s.name, r.castShadow = s.castShadow, r.receiveShadow = s.receiveShadow, e.add(r), o.push(Ls(l, i)), l.dispose();
  }
  return e.updateMatrixWorld(!0), o.length ? Xr(o) : null;
}
function xr(e, t) {
  const n = Math.min(...e.faces.map((a, c) => e.normals[c].dot(e.points[a[0]]))), o = e.points.map((a) => a.clone().multiplyScalar(1 - t)), s = Tt(o), l = s.faces.map((a, c) => ({ normal: s.normals[c].clone(), constant: s.normals[c].dot(s.points[a[0]]) }));
  return { geometry: new Rl(o), points: o, planes: l, inradius: n };
}
function Wr(e, t = 1024, n = 1) {
  const o = So(n), s = new p.Box3().setFromPoints(e.points), l = new p.Vector3().subVectors(s.max, s.min), a = new Float32Array(t * 3), c = new p.Vector3();
  let i = 0, r = 0;
  for (; i < t && r++ < t * 200; )
    c.set(s.min.x + o() * l.x, s.min.y + o() * l.y, s.min.z + o() * l.z), e.planes.every((d) => d.normal.dot(c) <= d.constant) && (a[3 * i] = c.x, a[3 * i + 1] = c.y, a[3 * i + 2] = c.z, i++);
  if (i < t) throw new Error("open-dice-dnd: the liquid body is too thin to sample");
  return a;
}
function Vr(e, t, n) {
  let o = 0, s = t - 1;
  for (; o < s; ) {
    const l = e[o + s >> 1];
    let a = o, c = s;
    for (; a <= c; ) {
      for (; e[a] < l; ) a++;
      for (; e[c] > l; ) c--;
      if (a <= c) {
        const i = e[a];
        e[a] = e[c], e[c] = i, a++, c--;
      }
    }
    if (n <= c) s = c;
    else if (n >= a) o = a;
    else break;
  }
  return e[n];
}
function gr(e, t, n, o = new Float32Array(e.length / 3)) {
  const s = e.length / 3;
  for (let a = 0; a < s; a++) o[a] = e[3 * a] * t.x + e[3 * a + 1] * t.y + e[3 * a + 2] * t.z;
  const l = Math.min(s - 1, Math.max(0, Math.round(n * s) - 1));
  return Vr(o, s, l);
}
const Xt = Object.freeze({
  stiffness: 40,
  // spring pulling the surface flat
  damping: 6,
  // bleeds the swing; flat within about a second
  push: 0.012,
  // how hard a change in velocity pushes the draught
  maxTilt: Math.tan(20 * Math.PI / 180),
  // the surface never leans past 20 degrees
  maxDt: 0.05,
  // a long frame (a hidden tab) is clamped, not integrated
  ripple: 0.08,
  // ripple amplitude per unit of tilt
  rippleFrequency: 9,
  // ripples per world unit
  rippleSpeed: 14
  // phase advance per second
});
function Sr(e) {
  const t = { x: 0, z: 0, vx: 0, vz: 0, phase: 0, last: null };
  return {
    strength: e,
    state: t,
    get tilt() {
      return Math.hypot(t.x, t.z);
    },
    tick(n, o) {
      if (!(o > 0) || !(e > 0)) return;
      const s = Math.min(o, Xt.maxDt), l = n.velocity;
      t.last && (t.vx += (l.x - t.last.x) / s * Xt.push * e, t.vz += (l.z - t.last.z) / s * Xt.push * e), t.last = { x: l.x, z: l.z }, t.vx += (-Xt.stiffness * t.x - Xt.damping * t.vx) * s, t.vz += (-Xt.stiffness * t.z - Xt.damping * t.vz) * s, t.x += t.vx * s, t.z += t.vz * s;
      const a = Xt.maxTilt * e, c = Math.hypot(t.x, t.z);
      c > a && (t.x *= a / c, t.z *= a / c, t.vx = 0, t.vz = 0), t.phase += s * Xt.rippleSpeed;
    }
  };
}
function Mr(e) {
  return {
    uSurfaceNormal: { value: new p.Vector3(0, 1, 0) },
    uSurfaceHeight: { value: 0 },
    uSurfaceColor: { value: Mt(e.surfaceColor) },
    uRipple: { value: new p.Vector3(0, 0, Xt.rippleFrequency) }
    // amplitude, phase, frequency
  };
}
function zr(e, t) {
  Object.assign(e.uniforms, t), e.vertexShader = e.vertexShader.replace("#include <common>", `#include <common>
varying vec3 vLiquidWorld;`).replace("#include <project_vertex>", `#include <project_vertex>
vLiquidWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;`), e.fragmentShader = e.fragmentShader.replace("#include <common>", [
    "#include <common>",
    "varying vec3 vLiquidWorld;",
    "uniform vec3 uSurfaceNormal;",
    "uniform float uSurfaceHeight;",
    "uniform vec3 uSurfaceColor;",
    "uniform vec3 uRipple;"
  ].join(`
`)).replace("#include <clipping_planes_fragment>", [
    "#include <clipping_planes_fragment>",
    "{",
    "    float liquidRipple = uRipple.x * sin(dot(vLiquidWorld.xz, vec2(uRipple.z)) + uRipple.y);",
    "    if (dot(vLiquidWorld, uSurfaceNormal) - uSurfaceHeight - liquidRipple > 0.0) discard;",
    "}"
  ].join(`
`)).replace("#include <color_fragment>", `#include <color_fragment>
if (!gl_FrontFacing) diffuseColor.rgb = uSurfaceColor;`).replace("#include <normal_fragment_begin>", [
    "#include <normal_fragment_begin>",
    "if (!gl_FrontFacing) {",
    "    normal = normalize((viewMatrix * vec4(uSurfaceNormal, 0.0)).xyz);",
    "    nonPerturbedNormal = normal;",
    "}"
  ].join(`
`));
}
function Rr(e, t) {
  const n = $(p.MeshPhysicalMaterial, {
    color: Mt(e.color),
    roughness: 0.25,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.1,
    side: p.DoubleSide
  });
  return e.glow ? (n.emissive = Mt(e.glow.color), n.emissiveIntensity = e.glow.intensity) : n.emissiveIntensity = 0, n.userData.liquid = t, n.onBeforeCompile = (o) => zr(o, t), n;
}
function xs(e, { inner: t }) {
  return $(p.MeshPhysicalMaterial, {
    color: Mt(e.color),
    roughness: e.roughness,
    metalness: 0,
    clearcoat: 1,
    clearcoatRoughness: 0.04,
    transparent: !0,
    opacity: e.opacity,
    depthWrite: !t,
    side: t ? p.BackSide : p.FrontSide
  });
}
const Ws = new p.Vector3(0, 1, 0), Vs = new p.Vector3(), gs = new p.Quaternion(), Yr = new p.Vector3(), Ss = new p.Vector3(), Ms = new p.Vector3();
function wr(e, t) {
  e.matrixWorld.decompose(Vs, gs, Yr), Ss.copy(Ws).applyQuaternion(gs.invert());
  const n = gr(t.cloud, Ss, t.level, t.heights), { uniforms: o, slosh: s } = t, l = o.uSurfaceNormal.value.set(s.state.x, 1, s.state.z).normalize();
  Ms.copy(Vs).addScaledVector(Ws, n), o.uSurfaceHeight.value = Ms.dot(l), o.uRipple.value.set(s.tilt * Xt.ripple, s.state.phase, Xt.rippleFrequency);
}
const Cr = 1024, _l = /* @__PURE__ */ new WeakMap(), zs = /* @__PURE__ */ new WeakSet();
function kr(e, t, n) {
  const o = t.liquid, s = Lr(e, o.neck);
  if (s) {
    const c = new p.Mesh(s, xs(o.glass, { inner: !0 }));
    c.name = "liquid-shell-inner", c.userData.liquid = "inner", c.renderOrder = 0;
    const i = new p.Mesh(s, xs(o.glass, { inner: !1 }));
    i.name = "liquid-shell-outer", i.userData.liquid = "outer", i.renderOrder = 1, e.add(c, i);
  } else zs.has(t) || (zs.add(t), console.warn(`open-dice-dnd: nothing lies below its liquid neck in model "${t.src}"; the model keeps its own look and the draught is drawn inside it.`));
  const l = xr(n, o.thickness), a = new p.Mesh(l.geometry, $(p.MeshBasicMaterial, { color: Mt(o.color) }));
  a.name = "liquid-body", a.userData.liquid = "body", e.add(a), _l.set(e, Wr(l, Cr, 1));
}
function vr(e, t, n) {
  const o = n.liquid, s = e.getObjectByName("liquid-body"), l = _l.get(t), a = Mr(o);
  s.material.dispose(), s.material = Rr(o, a), s.castShadow = !0;
  const c = Sr(o.slosh), i = { cloud: l, heights: new Float32Array(l.length / 3), level: o.level, slosh: c, uniforms: a };
  return s.onBeforeRender = () => wr(s, i), { mesh: s, state: i, tick: (r, d) => c.tick(r, d) };
}
const Rs = /* @__PURE__ */ new WeakMap(), Ys = /* @__PURE__ */ new WeakSet();
function $l(e) {
  let t = Rs.get(e);
  return t || (t = Tt(e.hull), t.faces.some((o, s) => t.normals[s].dot(t.points[o[0]]) <= 0) && !Ys.has(e) && (Ys.add(e), console.warn(`open-dice-dnd: the hull of model "${e.src}" does not contain its centre of mass (the origin); analyse the model with analyzeModelDie.`)), Rs.set(e, t)), t;
}
const ws = /* @__PURE__ */ new WeakMap();
function Kr(e) {
  e.traverse((t) => {
    if (t.isMesh) {
      for (const n of Array.isArray(t.material) ? t.material : [t.material])
        if (n)
          for (const o of ["map", "emissiveMap"]) {
            const s = n[o];
            s && s.colorSpace === p.SRGBColorSpace && (s.colorSpace = p.NoColorSpace, n.needsUpdate = !0);
          }
    }
  });
}
function Fr(e) {
  const t = Dl(e.src);
  if (!t) return null;
  let n = ws.get(t);
  n || (n = /* @__PURE__ */ new WeakMap(), ws.set(t, n));
  let o = n.get(e);
  if (!o) {
    const s = new p.Group();
    s.scale.setScalar(e.transform.scale), s.quaternion.fromArray(e.transform.rotation), s.position.fromArray(e.transform.position), s.add(t.clone(!0)), Kr(s), o = new p.Group(), o.add(s), e.liquid && kr(o, e, $l(e)), o.updateMatrixWorld(!0), n.set(e, o);
  }
  return o;
}
function Nr(e, t, n, o) {
  const s = t.faces.map((u) => u.value), l = e === "d10" && n === 10, a = l ? 0 : n;
  if (!(a != null && o != null && o >= 0 && o < s.length && s.includes(a))) return { values: s, swap: (u) => u };
  const i = s[o], r = (u) => u === i ? a : u === a ? i : u, d = s.map(r);
  return { values: l ? d.map((u) => u === 0 ? 10 : u) : d, swap: r };
}
function Tr(e) {
  e.traverse((t) => {
    t.isMesh && (t.material = Array.isArray(t.material) ? t.material.map((n) => n.clone()) : t.material.clone(), t.castShadow = !0, t.receiveShadow = !0);
  });
}
function Hr(e, t, n) {
  const o = n.get(t.src);
  if (o) {
    e.map = fs(o, t);
    return;
  }
  Promise.resolve(n.load(t.src)).then((s) => {
    s && (e.map = fs(s, t), e.needsUpdate = !0);
  }).catch(() => {
  });
}
function Pr({ type: e, model: t, set: n, visible: o = !0, targetNumber: s, foundClosestIndex: l, isSecret: a = !1, material: c = null, decals: i = null, decalRegistry: r = null }) {
  const d = new F.Body({ mass: 1, shape: Cl($l(t)), material: c || void 0 });
  d.modelDie = !0;
  const { values: u, swap: m } = Nr(e, t, s, l), b = new p.Group(), h = o ? Fr(t) : null;
  if (h) {
    const y = h.clone(!0);
    Tr(y), b.add(y);
    const f = pr(n, t), Z = a ? ["?"] : ne[e].map(String);
    for (const X of t.labels) {
      const L = Zr(h, X);
      if (!L) continue;
      const V = m(X.value), W = a ? "?" : String(V), x = !a && i && r ? i[V] : null, S = $(p.MeshStandardMaterial, {
        map: br(W, f, Z),
        transparent: !0,
        depthWrite: !1,
        polygonOffset: !0,
        polygonOffsetFactor: -4,
        polygonOffsetUnits: -4,
        roughness: 0.45,
        metalness: 0
      });
      x && x.src && Hr(S, x, r);
      const R = new p.Mesh(L, S);
      R.userData.label = !0, R.renderOrder = 2, b.add(R);
    }
  }
  const G = { mesh: b, body: d, type: e, model: t, faceValues: u };
  return h && t.liquid && (G.liquid = vr(b.children[0], h, t)), G;
}
const Jr = new p.Quaternion();
function Ur(e, t) {
  const n = t.clone().applyQuaternion(Jr.copy(e.mesh.quaternion).invert());
  let o = 0, s = -1 / 0;
  return e.model.faces.forEach((l, a) => {
    const c = n.x * l.up[0] + n.y * l.up[1] + n.z * l.up[2];
    c > s && (s = c, o = a);
  }), [e.faceValues[o], o];
}
function en(e) {
  const t = [];
  if (!e || !e.mesh) return t;
  const n = (o) => {
    o.material && t.push(...Array.isArray(o.material) ? o.material : [o.material]);
  };
  return typeof e.mesh.traverse == "function" ? e.mesh.traverse(n) : n(e.mesh), t;
}
function Cs(e) {
  return typeof e == "string" ? /^#([A-Fa-f0-9]{6}|[A-Fa-f0-9]{3})$/.test(e) : !1;
}
function Qr(e) {
  return typeof e == "number" && e >= 0 && e <= 16777215;
}
function Kn(e, t = !0, n = !0, o, s, l = null, a = null, c = null, i = null, r = null, d = null, u = !1, m = null, b = null, h = {}) {
  const G = l || new F.Material("dice"), y = a, f = c, Z = { set: h.set, visible: t, classicTextures: h.classicTextures };
  h.set && (m = ur(oe(h.set), e, m));
  const X = h.set ? oe(h.set) : null, L = X && X.models && h.model !== !1 ? X.models[e] : null;
  if (L && Dl(L.src)) {
    const K = Pr({ type: e, model: L, set: X, visible: t, targetNumber: o, foundClosestIndex: s, isSecret: u, material: G, decals: m, decalRegistry: b });
    return t || (K.mesh.visible = !1), y && y.add(K.mesh), f && f.addBody(K.body), K.body.linearDamping = 0.1, K.body.angularDamping = 0.1, K;
  }
  const V = {
    d4: { diceColor: 15790320, textColor: "#FFFFFF", backgroundColor: "#9b59b6" },
    d6: { diceColor: 15790320, textColor: "#FFFFFF", backgroundColor: "#e74c3c" },
    d8: { diceColor: 15790320, textColor: "#FFFFFF", backgroundColor: "#3498db" },
    d10: { diceColor: 15790320, textColor: "#FFFFFF", backgroundColor: "#2ecc71" },
    d12: { diceColor: 15790320, textColor: "#FFFFFF", backgroundColor: "#f39c12" },
    d20: { diceColor: 15790320, textColor: "#FFFFFF", backgroundColor: "#f39c12" },
    d100: { diceColor: 15790320, textColor: "#FFFFFF", backgroundColor: "#e67e22" }
  }, W = V[e] || V.d6, x = i !== null && Qr(i) ? i : W.diceColor, S = r !== null && Cs(r) ? r : W.textColor, R = d !== null && Cs(d) ? d : W.backgroundColor;
  let z, v;
  const g = 1;
  switch (e) {
    case "d4":
      z = _i(g, o, s, x, S, R, u, m, b, Z), v = $i(g, G);
      break;
    case "d6":
      z = bs(g, o, s, x, S, R, u, m, b, Z), v = new F.Body({ mass: 1, shape: new F.Box(new F.Vec3(g / 2, g / 2, g / 2)), material: G });
      break;
    case "d8":
      z = tr(g, o, s, x, S, R, u, m, b, Z), v = er(g, G);
      break;
    case "d10":
      z = nr(g, o, s, x, S, R, u, m, b, Z), v = or(g, G);
      break;
    case "d12":
      z = sr(g, o, s, x, S, R, u, m, b, Z), v = lr(g, G);
      break;
    case "d20":
      z = ar(g, o, s, x, S, R, u, m, b, Z), v = cr(g, G);
      break;
    case "d100":
      z = rr(g, o, s, n, x, S, R, u, m, b, Z), v = dr(g, G);
      break;
    default:
      z = bs(g, o, s, x, S, R, u, m, b, Z), v = new F.Body({ mass: 1, shape: new F.Box(new F.Vec3(g / 2, g / 2, g / 2)), material: G });
      break;
  }
  return t ? z.castShadow = !0 : z.visible = !1, y && y.add(z), f && f.addBody(v), v.linearDamping = 0.1, v.angularDamping = 0.1, { mesh: z, body: v, type: e };
}
function Fn(e, t, n, o) {
  if (e.model) return Ur(e, t);
  let s = -1 / 0, l = 0;
  if (e.type === "d4") {
    let a = 1 / 0;
    const c = e.mesh.geometry, i = ["", 1, 2, 3, 4];
    n != null && o != null && o >= 0 && o < i.length && (i[o] = n);
    for (let r = 0; r < c.groups.length; r++) {
      const d = c.groups[r];
      if (d.materialIndex === 0) continue;
      const u = c.attributes.position, m = d.start, b = new p.Vector3().fromBufferAttribute(u, m), h = new p.Vector3().fromBufferAttribute(u, m + 1), G = new p.Vector3().fromBufferAttribute(u, m + 2), Z = new p.Vector3().subVectors(h, b).cross(new p.Vector3().subVectors(G, b)).normalize().clone().applyQuaternion(e.mesh.quaternion).dot(t);
      Z < a && (a = Z, l = d.materialIndex - 1);
    }
    return [parseInt(i[l]), l];
  } else if (e.type === "d6") {
    const a = e.mesh.geometry, c = ["", 1, 2, 3, 4, 5, 6];
    n != null && o != null && o >= 0 && o < c.length && (c[o] = n);
    for (let i = 0; i < a.groups.length; i++) {
      const r = a.groups[i];
      if (r.materialIndex === 0) continue;
      const d = a.attributes.position, u = r.start, m = new p.Vector3().fromBufferAttribute(d, u), b = new p.Vector3().fromBufferAttribute(d, u + 1), h = new p.Vector3().fromBufferAttribute(d, u + 2), f = new p.Vector3().subVectors(b, m).cross(new p.Vector3().subVectors(h, m)).normalize().clone().applyQuaternion(e.mesh.quaternion).dot(t);
      f > s && (s = f, l = r.materialIndex - 1);
    }
    return [parseInt(c[l]), l];
  } else if (e.type === "d8") {
    const a = e.mesh.geometry, c = ["", 1, 2, 3, 4, 5, 6, 7, 8];
    n != null && o != null && o >= 0 && o < c.length && (c[o] = n);
    for (let i = 0; i < a.groups.length; i++) {
      const r = a.groups[i];
      if (r.materialIndex === 0) continue;
      const d = a.attributes.position, u = r.start, m = new p.Vector3().fromBufferAttribute(d, u), b = new p.Vector3().fromBufferAttribute(d, u + 1), h = new p.Vector3().fromBufferAttribute(d, u + 2), f = new p.Vector3().subVectors(b, m).cross(new p.Vector3().subVectors(h, m)).normalize().clone().applyQuaternion(e.mesh.quaternion).dot(t);
      f > s && (s = f, l = r.materialIndex - 1);
    }
    return [parseInt(c[l]), l];
  } else if (e.type === "d12") {
    const a = e.mesh.geometry, c = ["", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12];
    n != null && o != null && o >= 0 && o < c.length && (c[o] = n);
    for (let i = 0; i < a.groups.length; i++) {
      const r = a.groups[i];
      if (r.materialIndex === 0) continue;
      const d = a.attributes.position, u = r.start, m = new p.Vector3().fromBufferAttribute(d, u), b = new p.Vector3().fromBufferAttribute(d, u + 1), h = new p.Vector3().fromBufferAttribute(d, u + 2), f = new p.Vector3().subVectors(b, m).cross(new p.Vector3().subVectors(h, m)).normalize().clone().applyQuaternion(e.mesh.quaternion).dot(t);
      f > s && (s = f, l = r.materialIndex - 1);
    }
    return [parseInt(c[l]), l];
  } else if (e.type === "d20") {
    const a = e.mesh.geometry, c = ["", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20];
    n != null && o != null && o >= 0 && o < c.length && (c[o] = n);
    for (let i = 0; i < a.groups.length; i++) {
      const r = a.groups[i];
      if (r.materialIndex === 0) continue;
      const d = a.attributes.position, u = r.start, m = new p.Vector3().fromBufferAttribute(d, u), b = new p.Vector3().fromBufferAttribute(d, u + 1), h = new p.Vector3().fromBufferAttribute(d, u + 2), f = new p.Vector3().subVectors(b, m).cross(new p.Vector3().subVectors(h, m)).normalize().clone().applyQuaternion(e.mesh.quaternion).dot(t);
      f > s && (s = f, l = r.materialIndex - 1);
    }
    return [parseInt(c[l]), l];
  } else if (e.type === "d10") {
    const a = e.mesh.geometry, c = ["", 1, 0, 2, 9, 3, 8, 4, 7, 5, 6];
    n != null && o != null && o >= 0 && o < c.length && (c[o] = n === 0 ? 10 : n);
    for (let i = 0; i < a.groups.length; i++) {
      const r = a.groups[i];
      if (r.materialIndex === 0 || r.materialIndex === _n) continue;
      const d = a.attributes.position, u = r.start, m = new p.Vector3().fromBufferAttribute(d, u), b = new p.Vector3().fromBufferAttribute(d, u + 1), h = new p.Vector3().fromBufferAttribute(d, u + 2), f = new p.Vector3().subVectors(b, m).cross(new p.Vector3().subVectors(h, m)).normalize().clone().applyQuaternion(e.mesh.quaternion).dot(t);
      f > s && (s = f, l = r.materialIndex);
    }
    return [parseInt(c[l]), l];
  } else if (e.type === "d100") {
    const a = e.mesh.geometry;
    let c = [];
    if (e.isFirst ? c = ["", 1, 0, 2, 9, 3, 8, 4, 7, 5, 6] : c = ["", 10, "00", 20, 90, 30, 80, 40, 70, 50, 60], n != null && o != null) {
      const i = e.isFirst ? n % 10 : n - n % 10;
      o >= 0 && o < c.length && (c[o] = i);
    }
    for (let i = 0; i < a.groups.length; i++) {
      const r = a.groups[i];
      if (r.materialIndex === 0 || r.materialIndex === _n) continue;
      const d = a.attributes.position, u = r.start, m = new p.Vector3().fromBufferAttribute(d, u), b = new p.Vector3().fromBufferAttribute(d, u + 1), h = new p.Vector3().fromBufferAttribute(d, u + 2), f = new p.Vector3().subVectors(b, m).cross(new p.Vector3().subVectors(h, m)).normalize().clone().applyQuaternion(e.mesh.quaternion).dot(t);
      f > s && (s = f, l = r.materialIndex);
    }
    return [parseInt(c[l]), l];
  }
  return [1, 1];
}
class Br {
  constructor() {
    this.cache = /* @__PURE__ */ new Map(), this.loading = /* @__PURE__ */ new Map();
  }
  get(t) {
    return this.cache.get(t);
  }
  has(t) {
    return this.cache.has(t);
  }
  /**
   * Load an image and cache it. Returns the same promise for concurrent calls with the
   * same src, and a resolved promise once cached.
   */
  load(t) {
    if (this.cache.has(t))
      return Promise.resolve(this.cache.get(t));
    if (this.loading.has(t))
      return this.loading.get(t);
    const n = new Promise((o, s) => {
      const l = new Image();
      l.crossOrigin = "anonymous", l.onload = () => {
        this.cache.set(t, l), this.loading.delete(t), o(l);
      }, l.onerror = (a) => {
        this.loading.delete(t), s(a);
      }, l.src = t;
    });
    return this.loading.set(t, n), n;
  }
  /**
   * Preload an array of decal sources. Failures are logged but do not reject — the
   * caller gets a single promise that resolves once every src has either loaded or failed.
   */
  preload(t) {
    return Promise.all(t.map((n) => this.load(n).catch((o) => (console.warn(`DecalRegistry: failed to preload "${n}"`, o), null))));
  }
}
let Ft = null;
const yn = /* @__PURE__ */ new Set(), ta = ["pointerdown", "keydown", "touchend"];
let Zn = !1;
function ea() {
  return typeof window > "u" ? null : window.AudioContext || window.webkitAudioContext || null;
}
function Ir() {
  return typeof navigator > "u" ? !1 : /iPad|iPhone|iPod/.test(navigator.userAgent || "") || navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
}
function ks() {
  const e = typeof navigator < "u" ? navigator.userActivation : void 0;
  return e ? !!e.hasBeenActive : null;
}
function na() {
  if (Ft) return Ft;
  const e = ea();
  if (!e) return null;
  try {
    Ft = new e();
  } catch {
    return null;
  }
  for (const t of yn) t._decodeAll(Ft);
  return yn.clear(), Ft;
}
function oa() {
  const e = na();
  e && e.state !== "running" && e.resume().catch(() => {
  }), e && e.state === "running" && Er();
}
function jr() {
  if (!(Zn || typeof window > "u" || !window.addEventListener)) {
    Zn = !0;
    for (const e of ta) window.addEventListener(e, oa, { capture: !0, passive: !0 });
  }
}
function Er() {
  if (Zn && (Zn = !1, !(typeof window > "u" || !window.removeEventListener)))
    for (const e of ta) window.removeEventListener(e, oa, !0);
}
function Ar(e, t) {
  return new Promise((n, o) => {
    const s = e.decodeAudioData(t, n, o);
    s && typeof s.then == "function" && s.then(n, o);
  });
}
class Dr {
  constructor({ volume: t = 1 } = {}) {
    this.sounds = [], this.enabled = !0, this.volume = t;
  }
  async preload(t) {
    const n = !!ea() && !Ir() && typeof fetch == "function";
    this.sounds = (await Promise.all(t.map((o) => this._load(o, n)))).filter(Boolean), !(!n || !this.sounds.some((o) => o.data)) && (Ft ? this._decodeAll(Ft) : (yn.add(this), jr()));
  }
  /**
   * One sound: fetched once, kept for decoding once audio may start, with an `<audio>` element
   * over the same bytes for playback until then. When it cannot be fetched (a cross-origin
   * file without CORS, say), or without Web Audio, the element loads `src` itself, as it
   * always did.
   */
  async _load(t, n) {
    if (n) {
      let s = null;
      try {
        const l = await fetch(t);
        l.ok && (s = await l.arrayBuffer());
      } catch {
        s = null;
      }
      if (s) {
        const l = URL.createObjectURL(new Blob([s], { type: Or(t) })), a = await this._loadAudio(l, t);
        return a ? { element: a, data: s, buffer: null } : null;
      }
    }
    const o = await this._loadAudio(t);
    return o ? { element: o, data: null, buffer: null } : null;
  }
  /** Decode every sound that waits for it; a file Web Audio cannot decode keeps its element. */
  _decodeAll(t) {
    for (const n of this.sounds) {
      if (!n.data) continue;
      const o = n.data;
      n.data = null, Ar(t, o).then((s) => {
        n.buffer = s;
      }, () => {
      });
    }
  }
  _loadAudio(t, n = t) {
    return new Promise((o) => {
      const s = new Audio(t);
      s.preload = "auto";
      const l = (a) => o(a);
      s.addEventListener("canplaythrough", () => l(s), { once: !0 }), s.addEventListener("error", () => {
        console.warn(`SoundManager: failed to load "${n}"`), l(null);
      }, { once: !0 }), s.load();
    });
  }
  play(t = 1) {
    if (!this.enabled || this.sounds.length === 0) return;
    const n = this.sounds[Math.floor(Math.random() * this.sounds.length)], o = Math.max(0, Math.min(1, this.volume * t));
    !Ft && yn.has(this) && ks() && na();
    const s = Ft;
    if (n.buffer && s && s.state === "running") {
      const a = s.createBufferSource();
      a.buffer = n.buffer;
      const c = s.createGain();
      c.gain.value = o, a.connect(c), c.connect(s.destination), a.start();
      return;
    }
    if (s && s.state === "suspended" && ks() !== !1 && s.resume().catch(() => {
    }), !n.element) return;
    const l = n.element.cloneNode();
    l.volume = o, l.play().catch(() => {
    });
  }
  setEnabled(t) {
    this.enabled = t;
  }
  setVolume(t) {
    this.volume = Math.max(0, Math.min(1, t));
  }
}
function Or(e) {
  const t = String(e).split(/[?#]/)[0].split(".").pop().toLowerCase();
  return { ogg: "audio/ogg", oga: "audio/ogg", mp3: "audio/mpeg", wav: "audio/wav", m4a: "audio/mp4", aac: "audio/aac", webm: "audio/webm", opus: "audio/ogg" }[t] || "";
}
function fn(e) {
  return 1 - Math.pow(1 - e, 3);
}
const vs = new p.Color();
function qr(e, t, n, o) {
  vs.copy(n).multiplyScalar(Math.max(0, o)), e.emissive.copy(t).add(vs), e.emissiveIntensity = 1;
}
function Yt(e = {}) {
  const { color: t = 16765286, duration: n = 900, intensity: o = 1.2 } = e;
  return {
    scope: "die",
    create(s) {
      const { die: l } = s, a = en(l).filter((m) => m.emissive), c = a.map((m) => m.emissive.clone()), i = a.map((m) => m.emissiveIntensity ?? 1), r = a.map((m, b) => m.emissive.clone().multiplyScalar(i[b])), d = Mt(t), u = performance.now();
      return {
        update() {
          const m = Math.min((performance.now() - u) / n, 1), b = m < 0.15 ? m / 0.15 : 1 - fn((m - 0.15) / 0.85), h = Math.max(0, b) * o;
          return a.forEach((G, y) => qr(G, r[y], d, h)), m >= 1 ? (a.forEach((G, y) => {
            G.emissive.copy(c[y]), G.emissiveIntensity = i[y];
          }), !0) : !1;
        }
      };
    }
  };
}
function zo(e = {}) {
  const { peak: t = 1.25, duration: n = 500 } = e;
  return {
    scope: "die",
    create(o) {
      const { die: s } = o, l = s.mesh.scale.clone(), a = performance.now();
      return {
        update() {
          const c = Math.min((performance.now() - a) / n, 1), i = 1 + (t - 1) * Math.sin(c * Math.PI);
          return s.mesh.scale.set(i, i, i), c >= 1 ? (s.mesh.scale.copy(l), !0) : !1;
        }
      };
    }
  };
}
function Xn(e = {}) {
  const {
    color: t = 16765286,
    duration: n = 1100,
    startRadius: o = 0.9,
    endRadius: s = 2.4,
    rise: l = 0.6,
    tubeRadius: a = 0.08
  } = e;
  return {
    scope: "die",
    create(c) {
      const { die: i, roller: r } = c, d = r.scene, u = new p.Mesh(
        new p.TorusGeometry(o, a, 10, 48),
        $(p.MeshBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: 0.9,
          blending: p.AdditiveBlending,
          depthWrite: !1
        })
      );
      u.rotation.x = Math.PI / 2, u.position.copy(i.body.position), d.add(u);
      const m = u.position.y, b = performance.now();
      let h = !1;
      function G() {
        h || (h = !0, d.remove(u), u.geometry.dispose(), u.material.dispose());
      }
      return {
        update() {
          if (h) return !0;
          const y = Math.min((performance.now() - b) / n, 1), f = fn(y);
          u.position.x = i.body.position.x, u.position.z = i.body.position.z, u.position.y = m + l * f;
          const Z = 1 + (s / o - 1) * f;
          return u.scale.setScalar(Z), u.material.opacity = 0.9 * (1 - f), u.rotation.z += 0.04, y >= 1 ? (G(), !0) : !1;
        },
        cleanup: G
      };
    }
  };
}
function sa(e = {}) {
  const { intensity: t = 0.3, duration: n = 500 } = e;
  return {
    scope: "once",
    create(o) {
      const { roller: s } = o, l = s.camera, a = l.position.x, c = l.position.z, i = performance.now();
      return {
        update() {
          const r = Math.min((performance.now() - i) / n, 1), d = 1 - r;
          return l.position.x = a + (Math.random() - 0.5) * t * d, l.position.z = c + (Math.random() - 0.5) * t * d, r >= 1 ? (l.position.x = a, l.position.z = c, !0) : !1;
        }
      };
    }
  };
}
function la(e = {}) {
  const { duration: t = 1200, zoomLevel: n = 1.6, holdRatio: o = 0.4 } = e;
  return {
    scope: "once",
    create(s) {
      const { die: l, roller: a } = s, c = a.camera, i = c.position.clone(), r = c.zoom, d = l.body.position.x, u = l.body.position.z, m = performance.now(), b = (1 - o) / 2;
      return {
        update() {
          const h = Math.min((performance.now() - m) / t, 1);
          let G;
          return h < b ? G = fn(h / b) : h < b + o ? G = 1 : G = 1 - fn((h - b - o) / b), c.position.x = i.x + (d - i.x) * G, c.position.z = i.z + (u - i.z) * G, c.lookAt(c.position.x, 0, c.position.z), c.zoom = r + (n - r) * G, c.updateProjectionMatrix(), h >= 1 ? (c.position.copy(i), c.zoom = r, c.lookAt(0, 0, 0), c.updateProjectionMatrix(), !0) : !1;
        }
      };
    }
  };
}
let qe = null, _e = null;
function aa(e, t) {
  const n = document.createElement("canvas");
  n.width = n.height = e, t(n.getContext("2d"), e);
  const o = new p.CanvasTexture(n);
  return o.minFilter = p.LinearFilter, o.magFilter = p.LinearFilter, o.needsUpdate = !0, o;
}
function _r() {
  return qe || (qe = aa(128, (e, t) => {
    const n = t / 2, o = e.createRadialGradient(n, n, 0, n, n, n);
    o.addColorStop(0, "rgba(255, 255, 255, 1.0)"), o.addColorStop(0.18, "rgba(255, 235, 190, 0.95)"), o.addColorStop(0.45, "rgba(255, 140, 70, 0.55)"), o.addColorStop(0.8, "rgba(180, 40, 0, 0.18)"), o.addColorStop(1, "rgba(0, 0, 0, 0)"), e.fillStyle = o, e.fillRect(0, 0, t, t);
  }), qe);
}
function ca() {
  return _e || (_e = aa(96, (e, t) => {
    const n = t / 2, o = e.createRadialGradient(n, n, 0, n, n, n);
    o.addColorStop(0, "rgba(255, 255, 255, 1.0)"), o.addColorStop(0.12, "rgba(255, 240, 200, 0.9)"), o.addColorStop(0.4, "rgba(255, 160, 80, 0.4)"), o.addColorStop(1, "rgba(255, 80, 0, 0)"), e.fillStyle = o, e.fillRect(0, 0, t, t);
  }), _e);
}
function $r(e = {}) {
  const {
    color: t = 16765286,
    count: n = 40,
    duration: o = 1100,
    spread: s = 3.5,
    gravity: l = 8,
    drag: a = 0.6,
    particleSize: c = 0.4
  } = e;
  return {
    scope: "die",
    create({ die: i, roller: r }) {
      const d = r.scene, u = new p.Group();
      d.add(u);
      const m = ca(), b = [];
      for (let Z = 0; Z < n; Z++) {
        const X = $(p.SpriteMaterial, {
          map: m,
          color: t,
          transparent: !0,
          opacity: 1,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), L = new p.Sprite(X);
        L.position.copy(i.body.position), L.position.y += 0.2;
        const V = c * (0.6 + Math.random() * 0.7);
        L.scale.setScalar(V);
        const W = Math.random() * Math.PI * 2, x = Math.random() * 2 - 1, S = Math.sqrt(1 - x * x), R = (0.4 + Math.random() * 0.6) * s;
        b.push({
          sprite: L,
          material: X,
          baseSize: V,
          vx: S * Math.cos(W) * R,
          vy: Math.abs(x) * R * 1.1,
          vz: S * Math.sin(W) * R
        }), u.add(L);
      }
      const h = performance.now();
      let G = h, y = !1;
      function f() {
        y || (y = !0, d.remove(u), b.forEach((Z) => Z.material.dispose()));
      }
      return {
        update() {
          if (y) return !0;
          const Z = performance.now(), X = (Z - G) / 1e3;
          G = Z;
          const L = Math.min((Z - h) / o, 1);
          let V;
          return L < 0.05 ? V = L / 0.05 : V = 1 - (L - 0.05) / 0.95, b.forEach((W) => {
            W.sprite.position.x += W.vx * X, W.sprite.position.y += W.vy * X, W.sprite.position.z += W.vz * X, W.vx *= 1 - X * a, W.vy -= l * X, W.vz *= 1 - X * a, W.material.opacity = V;
            const x = 1 + Math.sin(L * Math.PI) * 0.25;
            W.sprite.scale.setScalar(W.baseSize * x);
          }), L >= 1 ? (f(), !0) : !1;
        },
        cleanup: f
      };
    }
  };
}
function ho(e = {}) {
  const {
    colors: t = [16436245, 15680580, 4906624, 6333946, 16020150, 10980346],
    count: n = 60,
    duration: o = 2500,
    spread: s = 3,
    gravity: l = 5,
    size: a = 0.15,
    aspect: c = 0.5
  } = e;
  return {
    scope: "die",
    create(i) {
      const { die: r, roller: d } = i, u = d.scene, m = new p.Group(), b = [], h = new p.PlaneGeometry(a, a * c);
      for (let X = 0; X < n; X++) {
        const L = t[Math.floor(Math.random() * t.length)], V = new p.Mesh(
          h,
          $(p.MeshBasicMaterial, {
            color: L,
            side: p.DoubleSide,
            transparent: !0,
            opacity: 1
          })
        );
        V.position.copy(r.body.position);
        const W = Math.random() * Math.PI * 2, x = Math.random(), S = Math.sqrt(1 - x * x), R = (0.6 + Math.random() * 0.6) * s;
        b.push({
          mesh: V,
          vx: S * Math.cos(W) * R,
          vy: x * R * 1.5,
          vz: S * Math.sin(W) * R,
          rx: (Math.random() - 0.5) * 6,
          ry: (Math.random() - 0.5) * 6,
          rz: (Math.random() - 0.5) * 6
        }), m.add(V);
      }
      u.add(m);
      const G = performance.now();
      let y = G, f = !1;
      function Z() {
        f || (f = !0, u.remove(m), b.forEach((X) => X.mesh.material.dispose()), h.dispose());
      }
      return {
        update() {
          if (f) return !0;
          const X = performance.now(), L = (X - y) / 1e3;
          y = X;
          const V = Math.min((X - G) / o, 1), W = V > 0.7 ? 1 - (V - 0.7) / 0.3 : 1;
          return b.forEach((x) => {
            x.mesh.position.x += x.vx * L, x.mesh.position.y += x.vy * L, x.mesh.position.z += x.vz * L, x.vy -= l * L, x.mesh.rotation.x += x.rx * L, x.mesh.rotation.y += x.ry * L, x.mesh.rotation.z += x.rz * L, x.mesh.material.opacity = W;
          }), V >= 1 ? (Z(), !0) : !1;
        },
        cleanup: Z
      };
    }
  };
}
function td(e = {}) {
  const {
    emissionRate: t = 110,
    particleLifetime: n = 700,
    particleSize: o = 0.65,
    spread: s = 0.35,
    rise: l = 2.4,
    wobble: a = 0.5,
    coolFactor: c = 0.6
  } = e;
  return {
    scope: "die",
    create({ die: i, roller: r }) {
      const d = r.scene, u = new p.Group();
      d.add(u);
      const m = _r(), b = [];
      let h = performance.now(), G = 0, y = !0, f = !1;
      function Z() {
        const W = $(p.SpriteMaterial, {
          map: m,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1,
          color: 16777215
        }), x = new p.Sprite(W);
        x.position.copy(i.body.position), x.position.x += (Math.random() - 0.5) * s, x.position.z += (Math.random() - 0.5) * s, x.position.y += 0.15;
        const S = o * (0.7 + Math.random() * 0.6);
        x.scale.setScalar(S), b.push({
          sprite: x,
          material: W,
          age: 0,
          baseSize: S,
          vx: (Math.random() - 0.5) * 0.6,
          vy: l + (Math.random() - 0.5) * 0.8,
          vz: (Math.random() - 0.5) * 0.6,
          wobbleSeed: Math.random() * Math.PI * 2
        }), u.add(x);
      }
      function X() {
        for (const W of b) W.material.dispose();
        b.length = 0, d.remove(u);
      }
      const L = [
        { t: 0, r: 1, g: 1, b: 1 },
        // white core
        { t: 0.18, r: 1, g: 0.95, b: 0.65 },
        // pale yellow
        { t: 0.4, r: 1, g: 0.65, b: 0.25 },
        // saturated orange
        { t: 0.75, r: 0.95, g: 0.3, b: 0.05 },
        // red-orange
        { t: 1, r: 0.55, g: 0.05, b: 0 }
        // dim ember
      ];
      function V(W, x) {
        for (let R = 1; R < L.length; R++)
          if (W <= L[R].t) {
            const z = L[R - 1], v = L[R], g = (W - z.t) / (v.t - z.t);
            x.setRGB(
              z.r + (v.r - z.r) * g,
              z.g + (v.g - z.g) * g,
              z.b + (v.b - z.b) * g
            );
            return;
          }
        const S = L[L.length - 1];
        x.setRGB(S.r, S.g, S.b);
      }
      return {
        update() {
          if (f) return !0;
          const W = performance.now(), x = (W - h) / 1e3;
          if (h = W, y && (i.body.velocity.lengthSquared() > 0.01 || i.body.angularVelocity.lengthSquared() > 0.01 || (y = !1)), y)
            for (G += x * t; G >= 1; )
              Z(), G -= 1;
          const S = W / 1e3;
          for (let R = b.length - 1; R >= 0; R--) {
            const z = b[R];
            if (z.age += x * 1e3, z.age >= n) {
              u.remove(z.sprite), z.material.dispose(), b.splice(R, 1);
              continue;
            }
            const v = z.age / n, g = Math.sin(S * 4.5 + z.wobbleSeed) * a * x, K = Math.cos(S * 4.5 + z.wobbleSeed * 1.3) * a * x;
            z.sprite.position.x += z.vx * x + g, z.sprite.position.y += z.vy * x, z.sprite.position.z += z.vz * x + K, z.vy *= 1 - x * c, V(v, z.material.color);
            const U = 1 + Math.sin(v * Math.PI) * 0.4;
            z.sprite.scale.setScalar(z.baseSize * U);
            let B;
            v < 0.1 ? B = v / 0.1 : v < 0.7 ? B = 1 : B = (1 - v) / 0.3, z.material.opacity = B;
          }
          return !y && b.length === 0 ? (X(), !0) : !1;
        },
        cleanup() {
          f || (f = !0, X());
        }
      };
    }
  };
}
function ed(e = {}) {
  const {
    color: t = 6737151,
    emissionRate: n = 40,
    particleLifetime: o = 450,
    particleSize: s = 0.18,
    startOpacity: l = 0.85
  } = e;
  return {
    scope: "die",
    create({ die: a, roller: c }) {
      const i = c.scene, r = new p.Group();
      i.add(r);
      const d = new p.SphereGeometry(s, 6, 6), u = [];
      let m = performance.now(), b = 0, h = !0, G = !1;
      function y() {
        const Z = $(p.MeshBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: l,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), X = new p.Mesh(d, Z);
        X.position.copy(a.body.position), u.push({ mesh: X, material: Z, age: 0 }), r.add(X);
      }
      function f() {
        for (const Z of u) Z.material.dispose();
        u.length = 0, i.remove(r), d.dispose();
      }
      return {
        update() {
          if (G) return !0;
          const Z = performance.now(), X = (Z - m) / 1e3;
          if (m = Z, h && (a.body.velocity.lengthSquared() > 0.01 || a.body.angularVelocity.lengthSquared() > 0.01 || (h = !1)), h)
            for (b += X * n; b >= 1; )
              y(), b -= 1;
          for (let L = u.length - 1; L >= 0; L--) {
            const V = u[L];
            if (V.age += X * 1e3, V.age >= o) {
              r.remove(V.mesh), V.material.dispose(), u.splice(L, 1);
              continue;
            }
            const W = V.age / o;
            V.material.opacity = l * (1 - W), V.mesh.scale.setScalar(1 - W * 0.7);
          }
          return !h && u.length === 0 ? (f(), !0) : !1;
        },
        cleanup() {
          G || (G = !0, f());
        }
      };
    }
  };
}
const nd = 8;
let Re = null, de = null, Nn = null, Tn = null;
function od() {
  return Nn || (Nn = new p.PlaneGeometry(1, 1)), Nn;
}
function sd(e) {
  return Tn || (Tn = new p.SphereGeometry(e, 6, 6)), Tn;
}
function ld() {
  const t = document.createElement("canvas");
  t.width = t.height = 256;
  const n = t.getContext("2d"), o = 256 / 2;
  n.fillStyle = "white";
  const s = 3 + Math.floor(Math.random() * 2);
  for (let i = 0; i < s; i++) {
    const r = Math.random() * Math.PI * 2, d = (i === 0 ? 0 : 0.04 + Math.random() * 0.1) * 256, u = (0.16 + Math.random() * 0.14) * 256, m = (0.16 + Math.random() * 0.14) * 256, b = Math.random() * Math.PI;
    n.beginPath(), n.ellipse(o + Math.cos(r) * d, o + Math.sin(r) * d, u, m, b, 0, Math.PI * 2), n.fill();
  }
  const l = 6 + Math.floor(Math.random() * 8);
  for (let i = 0; i < l; i++) {
    const r = Math.random() * Math.PI * 2, d = (0.22 + Math.random() * 0.18) * 256, u = (0.015 + Math.random() * 0.055) * 256;
    n.beginPath(), n.ellipse(o + Math.cos(r) * d, o + Math.sin(r) * d, u, u * (0.7 + Math.random() * 0.6), 0, 0, Math.PI * 2), n.fill();
  }
  const a = 10 + Math.floor(Math.random() * 14);
  for (let i = 0; i < a; i++) {
    const r = Math.random() * Math.PI * 2, d = (0.32 + Math.random() * 0.14) * 256, u = (5e-3 + Math.random() * 0.018) * 256;
    n.beginPath(), n.ellipse(o + Math.cos(r) * d, o + Math.sin(r) * d, u, u, 0, 0, Math.PI * 2), n.fill();
  }
  const c = new p.CanvasTexture(t);
  return c.minFilter = p.LinearFilter, c.needsUpdate = !0, c;
}
function ad() {
  if (!Re) {
    Re = [];
    for (let e = 0; e < nd; e++) Re.push(ld());
  }
  return Re[Math.floor(Math.random() * Re.length)];
}
function cd() {
  if (de) return de;
  const e = 128, t = document.createElement("canvas");
  t.width = t.height = e;
  const n = t.getContext("2d"), o = e / 2, s = n.createRadialGradient(o, o, 0, o, o, o);
  return s.addColorStop(0, "rgba(255, 255, 255, 1.0)"), s.addColorStop(0.45, "rgba(220, 220, 220, 0.5)"), s.addColorStop(1, "rgba(0, 0, 0, 0)"), n.fillStyle = s, n.fillRect(0, 0, e, e), de = new p.CanvasTexture(t), de.minFilter = p.LinearFilter, de.needsUpdate = !0, de;
}
function ia(e) {
  const {
    color: t,
    smokeColor: n = null,
    // null disables smoke entirely
    emissionRate: o = 28,
    dripSize: s = 0.11,
    dripGravity: l = 14,
    dripEjectionSpeed: a = 1.6,
    splatBaseSize: c = 0.85,
    splatLifetime: i = 5500,
    smokeRatePerSplat: r = 3.5,
    smokeLifetime: d = 1300,
    smokeSize: u = 0.55,
    floorY: m = 0.05
    // dripping particle is considered "landed" below this
  } = e;
  return {
    scope: "die",
    create({ die: b, roller: h }) {
      const G = h.scene, y = new p.Group(), f = new p.Group(), Z = new p.Group();
      G.add(y, f, Z);
      const X = sd(s), L = od(), V = n != null ? cd() : null, W = [], x = [], S = [];
      let R = performance.now(), z = 0, v = !0, g = !1;
      function K() {
        const A = $(p.MeshBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: 0.95,
          depthWrite: !1
        }), E = new p.Mesh(X, A);
        E.position.copy(b.body.position), E.position.x += (Math.random() - 0.5) * 0.35, E.position.z += (Math.random() - 0.5) * 0.35, W.push({
          mesh: E,
          material: A,
          vx: (Math.random() - 0.5) * 2 * a,
          vy: 0.5 + Math.random() * a,
          vz: (Math.random() - 0.5) * 2 * a
        }), y.add(E);
      }
      function U(A, E) {
        const Y = $(p.MeshBasicMaterial, {
          map: ad(),
          color: t,
          transparent: !0,
          opacity: 0.1,
          depthWrite: !1
        }), T = c * (0.55 + Math.random() * 0.85), M = new p.Mesh(L, Y);
        M.position.set(A, 0.02, E), M.rotation.x = -Math.PI / 2, M.rotation.z = Math.random() * Math.PI * 2, M.scale.setScalar(T * 0.3), f.add(M), x.push({
          mesh: M,
          material: Y,
          baseSize: T,
          age: 0,
          nextSmokeIn: n != null ? Math.random() * (1 / r) : null
        });
      }
      function B(A, E) {
        const Y = $(p.SpriteMaterial, {
          map: V,
          color: n,
          transparent: !0,
          opacity: 0,
          blending: p.NormalBlending,
          depthWrite: !1
        }), T = new p.Sprite(Y);
        T.position.set(
          A + (Math.random() - 0.5) * 0.25,
          0.15,
          E + (Math.random() - 0.5) * 0.25
        );
        const M = u * (0.6 + Math.random() * 0.6);
        T.scale.setScalar(M), Z.add(T), S.push({
          sprite: T,
          material: Y,
          baseScale: M,
          age: 0,
          vy: 0.6 + Math.random() * 0.5,
          wobbleSeed: Math.random() * Math.PI * 2
        });
      }
      function N() {
        for (const A of W) A.material.dispose();
        for (const A of x) A.material.dispose();
        for (const A of S) A.material.dispose();
        W.length = x.length = S.length = 0, G.remove(y), G.remove(f), G.remove(Z);
      }
      return {
        update() {
          if (g) return !0;
          const A = performance.now(), E = (A - R) / 1e3;
          if (R = A, v && (b.body.velocity.lengthSquared() > 0.01 || b.body.angularVelocity.lengthSquared() > 0.01 || (v = !1)), v)
            for (z += E * o; z >= 1; )
              K(), z -= 1;
          for (let T = W.length - 1; T >= 0; T--) {
            const M = W[T];
            M.mesh.position.x += M.vx * E, M.mesh.position.y += M.vy * E, M.mesh.position.z += M.vz * E, M.vy -= l * E, M.mesh.position.y <= m && (U(M.mesh.position.x, M.mesh.position.z), y.remove(M.mesh), M.material.dispose(), W.splice(T, 1));
          }
          for (let T = x.length - 1; T >= 0; T--) {
            const M = x[T];
            if (M.age += E * 1e3, M.age >= i) {
              f.remove(M.mesh), M.material.dispose(), x.splice(T, 1);
              continue;
            }
            const w = M.age / i;
            if (M.age < 120) {
              const C = M.age / 120, I = 1 - Math.pow(1 - C, 3);
              M.mesh.scale.setScalar(M.baseSize * (0.3 + 0.7 * I)), M.material.opacity = 0.9 * I;
            } else if (w > 0.75) {
              const C = (w - 0.75) / 0.25;
              M.material.opacity = 0.9 * (1 - C), M.mesh.scale.setScalar(M.baseSize * (1 - C * 0.2));
            } else
              M.material.opacity = 0.9, M.mesh.scale.setScalar(M.baseSize);
            n != null && M.nextSmokeIn != null && (M.nextSmokeIn -= E, M.nextSmokeIn <= 0 && w < 0.85 && (B(M.mesh.position.x, M.mesh.position.z), M.nextSmokeIn = (0.5 + Math.random()) / r));
          }
          const Y = A / 1e3;
          for (let T = S.length - 1; T >= 0; T--) {
            const M = S[T];
            if (M.age += E * 1e3, M.age >= d) {
              Z.remove(M.sprite), M.material.dispose(), S.splice(T, 1);
              continue;
            }
            const w = M.age / d;
            M.sprite.position.y += M.vy * E, M.sprite.position.x += Math.sin(Y * 2 + M.wobbleSeed) * 0.15 * E, M.sprite.position.z += Math.cos(Y * 2 + M.wobbleSeed * 1.3) * 0.15 * E, M.sprite.scale.setScalar(M.baseScale * (1 + w * 1.6)), M.material.opacity = w < 0.2 ? w / 0.2 * 0.55 : (1 - w) * 0.55;
          }
          return !v && W.length === 0 && x.length === 0 && S.length === 0 ? (N(), !0) : !1;
        },
        cleanup() {
          g || (g = !0, N());
        }
      };
    }
  };
}
function id(e = {}) {
  return ia({
    color: 9109504,
    emissionRate: 26,
    dripSize: 0.11,
    dripEjectionSpeed: 1.7,
    splatBaseSize: 0.85,
    splatLifetime: 5500,
    ...e
  });
}
function rd(e = {}) {
  return ia({
    color: 10210304,
    smokeColor: 11456398,
    emissionRate: 22,
    dripSize: 0.1,
    dripEjectionSpeed: 1.6,
    splatBaseSize: 0.8,
    splatLifetime: 6500,
    smokeRatePerSplat: 3.2,
    smokeLifetime: 1300,
    smokeSize: 0.55,
    ...e
  });
}
const dd = 4, ud = 6;
let Ye = null, we = null, Hn = null, Pn = null, Jn = null;
function md() {
  const t = document.createElement("canvas");
  t.width = t.height = 128;
  const n = t.getContext("2d"), o = 128 / 2;
  n.translate(o, o), n.strokeStyle = "white", n.fillStyle = "white", n.lineWidth = 3.5, n.lineCap = "round";
  const s = 6, l = 128 * 0.42, a = l * 0.55, c = l * 0.28, i = Math.random() * Math.PI;
  n.beginPath();
  for (let d = 0; d < s; d++) {
    const u = i + d / s * Math.PI * 2;
    n.moveTo(0, 0), n.lineTo(Math.cos(u) * l, Math.sin(u) * l);
    const m = Math.cos(u) * a, b = Math.sin(u) * a;
    n.moveTo(m, b), n.lineTo(
      m + Math.cos(u + Math.PI / 3) * c,
      b + Math.sin(u + Math.PI / 3) * c
    ), n.moveTo(m, b), n.lineTo(
      m + Math.cos(u - Math.PI / 3) * c,
      b + Math.sin(u - Math.PI / 3) * c
    );
  }
  n.stroke(), n.beginPath(), n.arc(0, 0, 5, 0, Math.PI * 2), n.fill();
  const r = new p.CanvasTexture(t);
  return r.minFilter = p.LinearFilter, r.needsUpdate = !0, r;
}
function hd() {
  const t = document.createElement("canvas");
  t.width = t.height = 256;
  const n = t.getContext("2d"), o = 256 / 2;
  n.translate(o, o), n.fillStyle = "rgba(255,255,255,0.42)", n.beginPath(), n.ellipse(0, 0, 256 * 0.32, 256 * 0.3, 0, 0, Math.PI * 2), n.fill(), n.strokeStyle = "white", n.lineWidth = 1.8, n.lineCap = "round";
  const s = 9 + Math.floor(Math.random() * 4);
  for (let a = 0; a < s; a++) {
    const c = a / s * Math.PI * 2 + (Math.random() - 0.5) * 0.4, i = 4 + Math.floor(Math.random() * 2), r = 256 * (0.18 + Math.random() * 0.18) / i;
    let d = 0, u = 0;
    n.beginPath(), n.moveTo(0, 0);
    for (let h = 0; h < i; h++)
      d += Math.cos(c) * r + (Math.random() - 0.5) * 4, u += Math.sin(c) * r + (Math.random() - 0.5) * 4, n.lineTo(d, u);
    n.stroke();
    let m = 0, b = 0;
    for (let h = 0; h < i; h++)
      if (m += Math.cos(c) * r, b += Math.sin(c) * r, Math.random() < 0.55) {
        const G = c + (Math.random() < 0.5 ? 1 : -1) * Math.PI / 3, y = r * (0.4 + Math.random() * 0.4);
        n.beginPath(), n.moveTo(m, b), n.lineTo(
          m + Math.cos(G) * y,
          b + Math.sin(G) * y
        ), n.stroke();
      }
  }
  const l = new p.CanvasTexture(t);
  return l.minFilter = p.LinearFilter, l.needsUpdate = !0, l;
}
function pd() {
  const t = document.createElement("canvas");
  t.width = t.height = 128;
  const n = t.getContext("2d"), o = 128 / 2, s = n.createRadialGradient(o, o, 0, o, o, o);
  s.addColorStop(0, "rgba(255, 255, 255, 0.9)"), s.addColorStop(0.45, "rgba(210, 235, 255, 0.4)"), s.addColorStop(1, "rgba(180, 220, 255, 0)"), n.fillStyle = s, n.fillRect(0, 0, 128, 128);
  const l = new p.CanvasTexture(t);
  return l.minFilter = p.LinearFilter, l.needsUpdate = !0, l;
}
function bd() {
  if (!Ye) {
    Ye = [];
    for (let e = 0; e < dd; e++) Ye.push(md());
  }
  return Ye[Math.floor(Math.random() * Ye.length)];
}
function Gd() {
  if (!we) {
    we = [];
    for (let e = 0; e < ud; e++) we.push(hd());
  }
  return we[Math.floor(Math.random() * we.length)];
}
function yd() {
  return Hn || (Hn = pd()), Hn;
}
function Zd() {
  return Pn || (Pn = new p.PlaneGeometry(1, 1)), Pn;
}
function fd() {
  return Jn || (Jn = new p.OctahedronGeometry(1, 0)), Jn;
}
function Xd(e = {}) {
  const {
    crystalColor: t = 12116735,
    mistColor: n = 13823231,
    patchColor: o = 13166335,
    shardColor: s = 13167871,
    shardSpecular: l = 16777215,
    shardEmissive: a = 6724044,
    crystalEmissionRate: c = 14,
    mistEmissionRate: i = 6,
    shardEmissionRate: r = 35,
    crystalSize: d = 0.32,
    mistSize: u = 0.85,
    shardLength: m = 0.32,
    shardWidth: b = 0.07,
    crystalLifetime: h = 1500,
    mistLifetime: G = 1200,
    shardLifetime: y = 520,
    patchLifetime: f = 6500,
    patchBaseSize: Z = 0.85,
    gravity: X = 4,
    shardGravity: L = 12,
    shardEjectionSpeed: V = 4.5
  } = e;
  return {
    scope: "die",
    create({ die: W, roller: x }) {
      const S = x.scene, R = new p.Group(), z = new p.Group(), v = new p.Group(), g = new p.Group();
      S.add(R, z, v, g);
      const K = yd(), U = Zd(), B = fd(), N = [], A = [], E = [], Y = [];
      let T = performance.now(), M = 0, w = 0, C = 0, I = !0, nt = !1;
      function dt() {
        const tt = $(p.SpriteMaterial, {
          map: bd(),
          color: t,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1,
          rotation: Math.random() * Math.PI * 2
        }), J = new p.Sprite(tt);
        J.position.copy(W.body.position), J.position.x += (Math.random() - 0.5) * 0.5, J.position.z += (Math.random() - 0.5) * 0.5, J.position.y += 0.15;
        const j = d * (0.7 + Math.random() * 0.6);
        J.scale.setScalar(j), N.push({
          sprite: J,
          material: tt,
          baseSize: j,
          age: 0,
          vx: (Math.random() - 0.5) * 0.7,
          vy: 0.4 + Math.random() * 0.6,
          vz: (Math.random() - 0.5) * 0.7,
          spin: (Math.random() - 0.5) * 2
        }), R.add(J);
      }
      function it() {
        const tt = $(p.SpriteMaterial, {
          map: K,
          color: n,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), J = new p.Sprite(tt);
        J.position.copy(W.body.position), J.position.x += (Math.random() - 0.5) * 0.55, J.position.z += (Math.random() - 0.5) * 0.55, J.position.y += 0.25;
        const j = u * (0.7 + Math.random() * 0.6);
        J.scale.setScalar(j), A.push({
          sprite: J,
          material: tt,
          baseSize: j,
          age: 0,
          vx: (Math.random() - 0.5) * 0.4,
          vy: 0.15 + Math.random() * 0.25,
          vz: (Math.random() - 0.5) * 0.4
        }), z.add(J);
      }
      function at() {
        const tt = $(p.MeshPhongMaterial, {
          color: s,
          specular: l,
          shininess: 90,
          emissive: a,
          emissiveIntensity: 0.45,
          transparent: !0,
          opacity: 0,
          depthWrite: !1,
          flatShading: !0
        }), J = new p.Mesh(B, tt);
        J.position.copy(W.body.position), J.position.x += (Math.random() - 0.5) * 0.3, J.position.z += (Math.random() - 0.5) * 0.3, J.position.y += 0.15;
        const j = m * (0.7 + Math.random() * 0.6), k = b * (0.7 + Math.random() * 0.6), P = b * (0.6 + Math.random() * 0.7);
        J.scale.set(k, j, P);
        const _ = Math.random() * Math.PI * 2, rt = V * (0.7 + Math.random() * 0.7), O = Math.cos(_) * rt, H = Math.sin(_) * rt, et = 0.6 + Math.random() * 2.6, ot = new p.Vector3(O, et, H).normalize();
        J.quaternion.setFromUnitVectors(new p.Vector3(0, 1, 0), ot), E.push({
          mesh: J,
          material: tt,
          age: 0,
          vx: O,
          vy: et,
          vz: H,
          // Tumbling rotation rates around each local axis (in radians / s).
          // Y-axis spin is faster — gives the "spinning along its length" feel.
          rx: (Math.random() - 0.5) * 5,
          ry: (Math.random() - 0.5) * 8,
          rz: (Math.random() - 0.5) * 5
        }), v.add(J);
      }
      function Q(tt, J) {
        const j = $(p.MeshBasicMaterial, {
          map: Gd(),
          color: o,
          transparent: !0,
          opacity: 0,
          depthWrite: !1
        }), k = Z * (0.55 + Math.random() * 0.85), P = new p.Mesh(U, j);
        P.position.set(tt, 0.025, J), P.rotation.x = -Math.PI / 2, P.rotation.z = Math.random() * Math.PI * 2, P.scale.setScalar(k), g.add(P), Y.push({ mesh: P, material: j, baseSize: k, age: 0 });
      }
      function ut() {
        for (const tt of N) tt.material.dispose();
        for (const tt of A) tt.material.dispose();
        for (const tt of E) tt.material.dispose();
        for (const tt of Y) tt.material.dispose();
        N.length = A.length = E.length = Y.length = 0, S.remove(R), S.remove(z), S.remove(v), S.remove(g);
      }
      return {
        update() {
          if (nt) return !0;
          const tt = performance.now(), J = (tt - T) / 1e3;
          if (T = tt, I && (W.body.velocity.lengthSquared() > 0.01 || W.body.angularVelocity.lengthSquared() > 0.01 || (I = !1)), I) {
            for (M += J * c, w += J * i, C += J * r; M >= 1; )
              dt(), M -= 1;
            for (; w >= 1; )
              it(), w -= 1;
            for (; C >= 1; )
              at(), C -= 1;
          }
          for (let j = N.length - 1; j >= 0; j--) {
            const k = N[j];
            if (k.age += J * 1e3, k.age >= h) {
              R.remove(k.sprite), k.material.dispose(), N.splice(j, 1);
              continue;
            }
            k.sprite.position.x += k.vx * J, k.sprite.position.y += k.vy * J, k.sprite.position.z += k.vz * J, k.vy -= X * J, k.material.rotation += k.spin * J;
            const P = k.age / h;
            k.material.opacity = P < 0.12 ? P / 0.12 * 0.95 : (1 - P) * 0.95, k.sprite.position.y <= 0.1 && P > 0.08 && (Q(k.sprite.position.x, k.sprite.position.z), R.remove(k.sprite), k.material.dispose(), N.splice(j, 1));
          }
          for (let j = A.length - 1; j >= 0; j--) {
            const k = A[j];
            if (k.age += J * 1e3, k.age >= G) {
              z.remove(k.sprite), k.material.dispose(), A.splice(j, 1);
              continue;
            }
            k.sprite.position.x += k.vx * J, k.sprite.position.y += k.vy * J, k.sprite.position.z += k.vz * J;
            const P = k.age / G;
            k.sprite.scale.setScalar(k.baseSize * (1 + P * 0.6)), k.material.opacity = P < 0.2 ? P / 0.2 * 0.5 : (1 - P) * 0.5;
          }
          for (let j = E.length - 1; j >= 0; j--) {
            const k = E[j];
            if (k.age += J * 1e3, k.age >= y || k.mesh.position.y < -0.05) {
              v.remove(k.mesh), k.material.dispose(), E.splice(j, 1);
              continue;
            }
            k.mesh.position.x += k.vx * J, k.mesh.position.y += k.vy * J, k.mesh.position.z += k.vz * J, k.vy -= L * J, k.mesh.rotateX(k.rx * J), k.mesh.rotateY(k.ry * J), k.mesh.rotateZ(k.rz * J);
            const P = k.age / y;
            k.material.opacity = P < 0.08 ? P / 0.08 * 0.92 : P > 0.75 ? (1 - P) / 0.25 * 0.92 : 0.92;
          }
          for (let j = Y.length - 1; j >= 0; j--) {
            const k = Y[j];
            if (k.age += J * 1e3, k.age >= f) {
              g.remove(k.mesh), k.material.dispose(), Y.splice(j, 1);
              continue;
            }
            const P = k.age / f;
            k.age < 200 ? k.material.opacity = k.age / 200 * 0.85 : P > 0.7 ? k.material.opacity = 0.85 * (1 - (P - 0.7) / 0.3) : k.material.opacity = 0.85;
          }
          return !I && N.length === 0 && A.length === 0 && E.length === 0 && Y.length === 0 ? (ut(), !0) : !1;
        },
        cleanup() {
          nt || (nt = !0, ut());
        }
      };
    }
  };
}
const Ce = /* @__PURE__ */ new Map();
let Ld = 0;
function xd(e, t, n, o) {
  const s = new Float32Array((n + 1) * 3);
  s[0] = e.x, s[1] = e.y, s[2] = e.z, s[n * 3] = t.x, s[n * 3 + 1] = t.y, s[n * 3 + 2] = t.z;
  const l = t.x - e.x, a = t.y - e.y, c = t.z - e.z, i = Math.hypot(l, a, c);
  let r, d, u;
  Math.abs(a) < 0.9 * i ? (r = -c, d = 0, u = l) : (r = 0, d = c, u = -a);
  const m = Math.hypot(r, d, u) || 1;
  r /= m, d /= m, u /= m;
  const b = a * u - c * d, h = c * r - l * u, G = l * d - a * r, y = Math.hypot(b, h, G) || 1, f = b / y, Z = h / y, X = G / y;
  for (let V = 1; V < n; V++) {
    const W = V / n, x = Math.sin(W * Math.PI), S = (Math.random() - 0.5) * o * x, R = (Math.random() - 0.5) * o * x;
    s[V * 3] = e.x + l * W + r * S + f * R, s[V * 3 + 1] = e.y + a * W + d * S + Z * R, s[V * 3 + 2] = e.z + c * W + u * S + X * R;
  }
  const L = new p.BufferGeometry();
  return L.setAttribute("position", new p.BufferAttribute(s, 3)), L;
}
function Wd(e = {}) {
  const {
    color: t = 5611775,
    coreColor: n = 16777215,
    boltRate: o = 18,
    boltLifetime: s = 130,
    boltLength: l = 2.2,
    trunkSegments: a = 8,
    trunkJitter: c = 0.4,
    branchProbability: i = 0.45,
    branchLengthRatio: r = 0.55,
    maxDepth: d = 2,
    sparkRate: u = 42,
    sparkSize: m = 0.18,
    sparkLifetime: b = 320,
    crossArcEnabled: h = !0,
    crossArcDistance: G = 6,
    crossArcDelay: y = 500,
    crossArcDelayVariance: f = 400,
    crossArcDuration: Z = 2200,
    crossArcDurationVariance: X = 500,
    crossArcCooldownMin: L = 200,
    crossArcCooldownMax: V = 500,
    crossArcChance: W = 0.55,
    crossArcLifetime: x = 140,
    crossArcSegments: S = 8,
    crossArcJitter: R = 0.5
  } = e;
  return {
    scope: "die",
    create({ die: z, roller: v }) {
      const g = ++Ld, K = v.scene, U = new p.Group(), B = new p.Group(), N = new p.Group();
      K.add(U, B, N);
      const A = ca(), E = [], Y = [], T = [];
      let M = performance.now(), w = 0, C = 0, I = !0, nt = !1, dt = 0, it = 0, at = !1;
      function Q(P, _, rt, O) {
        const H = new Array(rt + 1);
        H[0] = P.clone(), H[rt] = _.clone();
        const et = new p.Vector3().subVectors(_, P), ot = Math.abs(et.y) > 0.9 * et.length() ? new p.Vector3(1, 0, 0) : new p.Vector3(0, 1, 0), ct = new p.Vector3().crossVectors(et, ot).normalize(), pt = new p.Vector3().crossVectors(et, ct).normalize();
        for (let mt = 1; mt < rt; mt++) {
          const Zt = mt / rt, xt = new p.Vector3().lerpVectors(P, _, Zt), ht = Math.sin(Zt * Math.PI), vt = (Math.random() - 0.5) * O * ht, Ot = (Math.random() - 0.5) * O * ht;
          H[mt] = xt.add(ct.clone().multiplyScalar(vt)).add(pt.clone().multiplyScalar(Ot));
        }
        return H;
      }
      function ut(P, _, rt, O, H, et) {
        const ot = Q(_, rt, O, H);
        for (let ht = 0; ht < ot.length - 1; ht++)
          P.push(
            ot[ht].x,
            ot[ht].y,
            ot[ht].z,
            ot[ht + 1].x,
            ot[ht + 1].y,
            ot[ht + 1].z
          );
        if (et >= d) return;
        const ct = new p.Vector3().subVectors(rt, _), pt = Math.abs(ct.y) > 0.9 * ct.length() ? new p.Vector3(1, 0, 0) : new p.Vector3(0, 1, 0), mt = new p.Vector3().crossVectors(ct, pt).normalize(), Zt = new p.Vector3().crossVectors(ct, mt).normalize(), xt = ct.length() * r;
        for (let ht = 2; ht < ot.length - 1; ht++) {
          if (Math.random() > i) continue;
          const vt = ot[ht], Ot = (Math.random() - 0.5) * 2, Be = (Math.random() - 0.5) * 2, ge = 0.3 + Math.random() * 0.4, Se = new p.Vector3().addScaledVector(mt, Ot).addScaledVector(Zt, Be).addScaledVector(ct.clone().normalize(), ge).normalize().multiplyScalar(xt * (0.5 + Math.random() * 0.6)), Ie = vt.clone().add(Se), je = Math.max(3, Math.floor(O * 0.55));
          ut(P, vt, Ie, je, H * 0.8, et + 1);
        }
      }
      function tt() {
        const P = Math.random() * Math.PI * 2, _ = (Math.random() * 2 - 1) * 0.6, rt = Math.sqrt(1 - _ * _), O = l * (0.65 + Math.random() * 0.5), H = new p.Vector3().copy(z.body.position), et = new p.Vector3(
          H.x + rt * Math.cos(P) * O,
          H.y + _ * O,
          H.z + rt * Math.sin(P) * O
        ), ot = [];
        ut(ot, H, et, a, c, 0);
        const ct = new Float32Array(ot), pt = new p.BufferGeometry();
        pt.setAttribute("position", new p.BufferAttribute(ct, 3));
        const mt = $(p.LineBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: 0.9,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), Zt = $(p.LineBasicMaterial, {
          color: n,
          transparent: !0,
          opacity: 1,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), xt = new p.LineSegments(pt, mt), ht = new p.LineSegments(pt, Zt);
        U.add(xt), U.add(ht), E.push({ halo: xt, core: ht, geometry: pt, haloMat: mt, coreMat: Zt, age: 0 });
      }
      function J() {
        const P = $(p.SpriteMaterial, {
          map: A,
          color: n,
          transparent: !0,
          opacity: 1,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), _ = new p.Sprite(P);
        _.position.copy(z.body.position), _.position.x += (Math.random() - 0.5) * 0.3, _.position.z += (Math.random() - 0.5) * 0.3, _.scale.setScalar(m * (0.55 + Math.random() * 0.8)), Y.push({
          sprite: _,
          material: P,
          age: 0,
          vx: (Math.random() - 0.5) * 5,
          vy: 0.6 + Math.random() * 3,
          vz: (Math.random() - 0.5) * 5
        }), B.add(_);
      }
      function j(P) {
        const _ = new p.Vector3(
          z.body.position.x,
          z.body.position.y,
          z.body.position.z
        ), rt = new p.Vector3(
          P.body.position.x,
          P.body.position.y,
          P.body.position.z
        ), O = xd(
          _,
          rt,
          S,
          R
        ), H = $(p.LineBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: 0.9,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), et = $(p.LineBasicMaterial, {
          color: n,
          transparent: !0,
          opacity: 1,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), ot = new p.Line(O, H), ct = new p.Line(O, et);
        N.add(ot, ct), T.push({ halo: ot, core: ct, geometry: O, haloMat: H, coreMat: et, age: 0 });
      }
      function k() {
        for (const P of E)
          P.haloMat.dispose(), P.coreMat.dispose(), P.geometry.dispose();
        for (const P of Y) P.material.dispose();
        for (const P of T)
          P.haloMat.dispose(), P.coreMat.dispose(), P.geometry.dispose();
        E.length = Y.length = T.length = 0, K.remove(U), K.remove(B), K.remove(N), Ce.delete(g);
      }
      return {
        update() {
          if (at) return !0;
          const P = performance.now(), _ = (P - M) / 1e3;
          if (M = P, I && !(z.body.velocity.lengthSquared() > 0.01 || z.body.angularVelocity.lengthSquared() > 0.01)) {
            I = !1, nt = !0;
            const H = y + Math.random() * f;
            dt = P + H, it = P + H + Z + Math.random() * X, Ce.set(g, { die: z });
          }
          if (I) {
            for (w += _ * o, C += _ * u; w >= 1; )
              tt(), w -= 1;
            for (; C >= 1; )
              J(), C -= 1;
          }
          for (let O = E.length - 1; O >= 0; O--) {
            const H = E[O];
            if (H.age += _ * 1e3, H.age >= s) {
              U.remove(H.halo), U.remove(H.core), H.haloMat.dispose(), H.coreMat.dispose(), H.geometry.dispose(), E.splice(O, 1);
              continue;
            }
            const ot = 1 - H.age / s, ct = 0.6 + Math.random() * 0.4;
            H.haloMat.opacity = ot * 0.9 * ct, H.coreMat.opacity = ot * ct;
          }
          for (let O = Y.length - 1; O >= 0; O--) {
            const H = Y[O];
            if (H.age += _ * 1e3, H.age >= b) {
              B.remove(H.sprite), H.material.dispose(), Y.splice(O, 1);
              continue;
            }
            H.sprite.position.x += H.vx * _, H.sprite.position.y += H.vy * _, H.sprite.position.z += H.vz * _, H.vy -= 6 * _;
            const et = H.age / b;
            H.material.opacity = et < 0.1 ? 1 : 1 - (et - 0.1) / 0.9;
          }
          if (h && nt && P >= dt && P < it) {
            for (const [O, H] of Ce) {
              if (O === g) continue;
              const et = H.die.body.position, ot = et.x - z.body.position.x, ct = et.y - z.body.position.y, pt = et.z - z.body.position.z;
              Math.hypot(ot, ct, pt) <= G && Math.random() < W && j(H.die);
            }
            dt = P + L + Math.random() * (V - L);
          }
          nt && it > 0 && P >= it && Ce.has(g) && Ce.delete(g);
          for (let O = T.length - 1; O >= 0; O--) {
            const H = T[O];
            if (H.age += _ * 1e3, H.age >= x) {
              N.remove(H.halo), N.remove(H.core), H.haloMat.dispose(), H.coreMat.dispose(), H.geometry.dispose(), T.splice(O, 1);
              continue;
            }
            const et = H.age / x, ot = 0.6 + Math.random() * 0.4;
            H.haloMat.opacity = (1 - et) * 0.9 * ot, H.coreMat.opacity = (1 - et) * ot;
          }
          const rt = nt ? P >= it && T.length === 0 : !0;
          return !I && E.length === 0 && Y.length === 0 && rt ? (k(), !0) : !1;
        },
        cleanup() {
          at || (at = !0, k());
        }
      };
    }
  };
}
let ue = null, $e = null;
function Vd() {
  if (ue) return ue;
  const e = 128, t = document.createElement("canvas");
  t.width = t.height = e;
  const n = t.getContext("2d"), o = e / 2, s = n.createRadialGradient(o, o, 0, o, o, o);
  return s.addColorStop(0, "rgba(255, 255, 255, 1.0)"), s.addColorStop(0.3, "rgba(225, 195, 255, 0.65)"), s.addColorStop(0.65, "rgba(160, 100, 230, 0.22)"), s.addColorStop(1, "rgba(80, 30, 150, 0)"), n.fillStyle = s, n.fillRect(0, 0, e, e), ue = new p.CanvasTexture(t), ue.minFilter = p.LinearFilter, ue.needsUpdate = !0, ue;
}
function gd() {
  return $e || ($e = new p.TorusGeometry(1, 0.04, 6, 48), $e);
}
function Sd(e = {}) {
  const {
    palette: t = [13017343, 16748502, 8447743, 14729471, 16756464],
    orbRate: n = 16,
    orbSize: o = 0.5,
    orbLifetime: s = 1700,
    ringRate: l = 2.2,
    ringLifetime: a = 1300,
    ringStartRadius: c = 0.6,
    ringEndRadius: i = 2.8,
    spiralStrength: r = 0.5
  } = e;
  return {
    scope: "die",
    create({ die: d, roller: u }) {
      const m = u.scene, b = new p.Group(), h = new p.Group();
      m.add(b, h);
      const G = Vd(), y = gd(), f = [], Z = [];
      let X = performance.now(), L = 0, V = 0, W = !0, x = !1;
      function S() {
        return t[Math.floor(Math.random() * t.length)];
      }
      function R() {
        const g = $(p.SpriteMaterial, {
          map: G,
          color: S(),
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), K = new p.Sprite(g);
        K.position.copy(d.body.position), K.position.x += (Math.random() - 0.5) * 0.4, K.position.z += (Math.random() - 0.5) * 0.4, K.position.y += 0.2;
        const U = o * (0.55 + Math.random() * 0.85);
        K.scale.setScalar(U), f.push({
          sprite: K,
          material: g,
          baseSize: U,
          age: 0,
          // Slow base drift + a per-particle orbital phase that drives spiraling.
          vx: (Math.random() - 0.5) * 0.6,
          vy: 0.25 + Math.random() * 0.5,
          vz: (Math.random() - 0.5) * 0.6,
          spinPhase: Math.random() * Math.PI * 2,
          spinRate: 1.5 + Math.random() * 1.5
        }), b.add(K);
      }
      function z() {
        const g = $(p.MeshBasicMaterial, {
          color: S(),
          transparent: !0,
          opacity: 0.85,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), K = new p.Mesh(y, g);
        K.position.copy(d.body.position), K.rotation.x = Math.PI / 2, K.scale.setScalar(c), h.add(K), Z.push({ mesh: K, material: g, age: 0 });
      }
      function v() {
        for (const g of f) g.material.dispose();
        for (const g of Z) g.material.dispose();
        f.length = Z.length = 0, m.remove(b), m.remove(h);
      }
      return {
        update() {
          if (x) return !0;
          const g = performance.now(), K = (g - X) / 1e3;
          if (X = g, W && (d.body.velocity.lengthSquared() > 0.01 || d.body.angularVelocity.lengthSquared() > 0.01 || (W = !1)), W) {
            for (L += K * n, V += K * l; L >= 1; )
              R(), L -= 1;
            for (; V >= 1; )
              z(), V -= 1;
          }
          const U = g / 1e3;
          for (let B = f.length - 1; B >= 0; B--) {
            const N = f[B];
            if (N.age += K * 1e3, N.age >= s) {
              b.remove(N.sprite), N.material.dispose(), f.splice(B, 1);
              continue;
            }
            const A = Math.sin(U * N.spinRate + N.spinPhase) * r, E = Math.cos(U * N.spinRate + N.spinPhase) * r;
            N.sprite.position.x += (N.vx + A) * K, N.sprite.position.y += N.vy * K, N.sprite.position.z += (N.vz + E) * K;
            const Y = N.age / s, T = 1 + Math.sin(Y * Math.PI * 2.5) * 0.25;
            N.sprite.scale.setScalar(N.baseSize * T), N.material.opacity = Y < 0.18 ? Y / 0.18 * 0.95 : (1 - Y) * 0.95 / 0.82;
          }
          for (let B = Z.length - 1; B >= 0; B--) {
            const N = Z[B];
            if (N.age += K * 1e3, N.age >= a) {
              h.remove(N.mesh), N.material.dispose(), Z.splice(B, 1);
              continue;
            }
            const A = N.age / a, E = 1 - Math.pow(1 - A, 3), Y = c + (i - c) * E;
            N.mesh.scale.setScalar(Y), N.material.opacity = 0.85 * (1 - E);
          }
          return !W && f.length === 0 && Z.length === 0 ? (v(), !0) : !1;
        },
        cleanup() {
          x || (x = !0, v());
        }
      };
    }
  };
}
let Un = null;
function Md() {
  const t = document.createElement("canvas");
  t.width = t.height = 64;
  const n = t.getContext("2d"), o = 64 / 2, s = n.createRadialGradient(o, o, 0, o, o, o);
  s.addColorStop(0, "rgba(255, 255, 255, 1.0)"), s.addColorStop(0.35, "rgba(230, 215, 255, 0.65)"), s.addColorStop(1, "rgba(180, 130, 230, 0)"), n.fillStyle = s, n.fillRect(0, 0, 64, 64);
  const l = new p.CanvasTexture(t);
  return l.minFilter = p.LinearFilter, l.needsUpdate = !0, l;
}
function zd() {
  return Un || (Un = Md()), Un;
}
function Rd(e = {}) {
  const {
    waveColor: t = 10173132,
    soulColor: n = 15259391,
    waveEmissionRate: o = 6,
    soulEmissionRate: s = 20,
    waveTrailLength: l = 20,
    waveSpeed: a = 1.6,
    waveAccel: c = 1.8,
    waveLifetime: i = 1800,
    waveWobble: r = 0.45,
    waveFrequency: d = 4,
    soulSize: u = 0.18,
    soulSpeed: m = 1.5,
    soulAccel: b = 2.2,
    soulLifetime: h = 1500,
    spawnRadius: G = 2,
    consumeRadius: y = 0.22
  } = e;
  return {
    scope: "die",
    create({ die: f, roller: Z }) {
      const X = Z.scene, L = new p.Group(), V = new p.Group();
      X.add(L, V);
      const W = zd(), x = [], S = [];
      let R = performance.now(), z = 0, v = 0, g = !0, K = !1;
      function U(w) {
        const C = Math.random() * Math.PI * 2, I = -0.4 + Math.random() * 1.4, nt = Math.sqrt(Math.max(0, 1 - I * I));
        return w.x = nt * Math.cos(C) * G, w.y = I * G, w.z = nt * Math.sin(C) * G, w;
      }
      const B = new p.Vector3();
      function N() {
        U(B);
        const w = new p.Vector3(
          f.body.position.x + B.x,
          f.body.position.y + B.y,
          f.body.position.z + B.z
        ), C = new Array(l);
        for (let at = 0; at < l; at++) C[at] = w.clone();
        const I = new Float32Array(l * 3), nt = new p.BufferGeometry();
        nt.setAttribute("position", new p.BufferAttribute(I, 3));
        const dt = $(p.LineBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), it = new p.Line(nt, dt);
        L.add(it), x.push({
          head: w.clone(),
          trail: C,
          positions: I,
          geometry: nt,
          material: dt,
          line: it,
          age: 0,
          wobbleSeed: Math.random() * Math.PI * 2
        });
      }
      function A() {
        const w = $(p.SpriteMaterial, {
          map: W,
          color: n,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), C = new p.Sprite(w);
        U(B), C.position.set(
          f.body.position.x + B.x,
          f.body.position.y + B.y,
          f.body.position.z + B.z
        );
        const I = u * (0.6 + Math.random() * 0.8);
        C.scale.setScalar(I), S.push({
          sprite: C,
          material: w,
          baseSize: I,
          age: 0,
          wobbleSeed: Math.random() * Math.PI * 2
        }), V.add(C);
      }
      function E() {
        for (const w of x)
          w.material.dispose(), w.geometry.dispose();
        for (const w of S) w.material.dispose();
        x.length = S.length = 0, X.remove(L), X.remove(V);
      }
      const Y = new p.Vector3(), T = new p.Vector3(), M = new p.Vector3(0, 1, 0);
      return {
        update() {
          if (K) return !0;
          const w = performance.now(), C = (w - R) / 1e3;
          if (R = w, g && (f.body.velocity.lengthSquared() > 0.01 || f.body.angularVelocity.lengthSquared() > 0.01 || (g = !1)), g) {
            for (z += C * o, v += C * s; z >= 1; )
              N(), z -= 1;
            for (; v >= 1; )
              A(), v -= 1;
          }
          const I = w / 1e3, nt = f.body.position.x, dt = f.body.position.y, it = f.body.position.z;
          for (let at = x.length - 1; at >= 0; at--) {
            const Q = x[at];
            Q.age += C * 1e3;
            const ut = nt - Q.head.x, tt = dt - Q.head.y, J = it - Q.head.z, j = Math.hypot(ut, tt, J);
            if (j < y || Q.age >= i) {
              L.remove(Q.line), Q.material.dispose(), Q.geometry.dispose(), x.splice(at, 1);
              continue;
            }
            Y.set(ut / j, tt / j, J / j), T.crossVectors(Y, M), T.lengthSq() < 1e-4 ? T.set(1, 0, 0) : T.normalize();
            const k = Math.max(0, 1 - j / G), P = a * (1 + c * k), _ = Math.sin(I * d + Q.wobbleSeed) * r;
            Q.head.x += Y.x * P * C + T.x * _ * C, Q.head.y += Y.y * P * C + T.y * _ * C, Q.head.z += Y.z * P * C + T.z * _ * C;
            for (let H = Q.trail.length - 1; H > 0; H--)
              Q.trail[H].copy(Q.trail[H - 1]);
            Q.trail[0].copy(Q.head);
            for (let H = 0; H < Q.trail.length; H++) {
              const et = Q.trail[H];
              Q.positions[H * 3] = et.x, Q.positions[H * 3 + 1] = et.y, Q.positions[H * 3 + 2] = et.z;
            }
            Q.geometry.attributes.position.needsUpdate = !0;
            const rt = Q.age / i, O = Math.min(1, j / 0.4);
            Q.material.opacity = rt < 0.12 ? rt / 0.12 * O * 0.95 : O * 0.95;
          }
          for (let at = S.length - 1; at >= 0; at--) {
            const Q = S[at];
            Q.age += C * 1e3;
            const ut = nt - Q.sprite.position.x, tt = dt - Q.sprite.position.y, J = it - Q.sprite.position.z, j = Math.hypot(ut, tt, J);
            if (Q.age >= h || j < y) {
              V.remove(Q.sprite), Q.material.dispose(), S.splice(at, 1);
              continue;
            }
            const k = Math.max(0, 1 - j / G), P = m * (1 + b * k), _ = Math.sin(I * 2.5 + Q.wobbleSeed) * 0.3, rt = -J, O = ut, H = Math.hypot(rt, O) || 1;
            Q.sprite.position.x += ut / j * P * C + rt / H * _ * C, Q.sprite.position.y += tt / j * P * C, Q.sprite.position.z += J / j * P * C + O / H * _ * C;
            const et = Q.age / h, ot = 1 + Math.sin(I * 5 + Q.wobbleSeed) * 0.15;
            Q.sprite.scale.setScalar(Q.baseSize * ot);
            const ct = Math.min(1, j / 0.4);
            Q.material.opacity = et < 0.1 ? et / 0.1 * ct : ct;
          }
          return !g && x.length === 0 && S.length === 0 ? (E(), !0) : !1;
        },
        cleanup() {
          K || (K = !0, E());
        }
      };
    }
  };
}
let Qn = null, Bn = null, In = null, jn = null;
function Yd() {
  const n = document.createElement("canvas");
  n.width = 32, n.height = 256;
  const o = n.getContext("2d"), s = o.createLinearGradient(0, 0, 32, 0);
  s.addColorStop(0, "rgba(255, 255, 255, 0)"), s.addColorStop(0.45, "rgba(255, 255, 255, 1)"), s.addColorStop(0.55, "rgba(255, 255, 255, 1)"), s.addColorStop(1, "rgba(255, 255, 255, 0)"), o.fillStyle = s, o.fillRect(0, 0, 32, 256);
  const l = o.createLinearGradient(0, 0, 0, 256);
  l.addColorStop(0, "rgba(255, 255, 255, 0)"), l.addColorStop(0.55, "rgba(255, 255, 255, 0.85)"), l.addColorStop(1, "rgba(255, 255, 255, 1)"), o.globalCompositeOperation = "destination-in", o.fillStyle = l, o.fillRect(0, 0, 32, 256), o.globalCompositeOperation = "source-over";
  const a = new p.CanvasTexture(n);
  return a.minFilter = p.LinearFilter, a.needsUpdate = !0, a;
}
function wd() {
  const t = document.createElement("canvas");
  t.width = t.height = 64;
  const n = t.getContext("2d"), o = 64 / 2, s = 3, l = n.createLinearGradient(0, o, 64, o);
  l.addColorStop(0, "rgba(255, 255, 255, 0)"), l.addColorStop(0.5, "rgba(255, 255, 255, 1)"), l.addColorStop(1, "rgba(255, 255, 255, 0)"), n.fillStyle = l, n.fillRect(0, o - s / 2, 64, s);
  const a = n.createLinearGradient(o, 0, o, 64);
  a.addColorStop(0, "rgba(255, 255, 255, 0)"), a.addColorStop(0.5, "rgba(255, 255, 255, 1)"), a.addColorStop(1, "rgba(255, 255, 255, 0)"), n.fillStyle = a, n.fillRect(o - s / 2, 0, s, 64);
  const c = 64 * 0.22, i = n.createRadialGradient(o, o, 0, o, o, c);
  i.addColorStop(0, "rgba(255, 255, 255, 1)"), i.addColorStop(1, "rgba(255, 255, 255, 0)"), n.fillStyle = i, n.beginPath(), n.arc(o, o, c, 0, Math.PI * 2), n.fill();
  const r = new p.CanvasTexture(t);
  return r.minFilter = p.LinearFilter, r.needsUpdate = !0, r;
}
function Cd() {
  const t = document.createElement("canvas");
  t.width = t.height = 256;
  const n = t.getContext("2d"), o = 256 / 2, s = n.createRadialGradient(o, o, 0, o, o, o);
  s.addColorStop(0, "rgba(255, 255, 255, 0)"), s.addColorStop(0.6, "rgba(255, 255, 255, 0.1)"), s.addColorStop(0.85, "rgba(255, 255, 255, 0.9)"), s.addColorStop(1, "rgba(255, 255, 255, 0)"), n.fillStyle = s, n.fillRect(0, 0, 256, 256);
  const l = new p.CanvasTexture(t);
  return l.minFilter = p.LinearFilter, l.needsUpdate = !0, l;
}
function kd() {
  return Qn || (Qn = Yd()), Qn;
}
function vd() {
  return Bn || (Bn = wd()), Bn;
}
function Kd() {
  return In || (In = Cd()), In;
}
function Fd() {
  return jn || (jn = new p.PlaneGeometry(1, 1)), jn;
}
function Nd(e = {}) {
  const {
    rayColor: t = 16771488,
    sparkleColor: n = 16777215,
    haloColor: o = 16767088,
    rayEmissionRate: s = 10,
    sparkleEmissionRate: l = 32,
    rayLength: a = 1.9,
    rayWidth: c = 0.13,
    rayLifetime: i = 800,
    sparkleSize: r = 0.3,
    sparkleLifetime: d = 520,
    haloSize: u = 1.6
  } = e;
  return {
    scope: "die",
    create({ die: m, roller: b }) {
      const h = b.scene, G = new p.Group(), y = new p.Group(), f = new p.Group();
      h.add(G, y, f);
      const Z = kd(), X = vd(), L = Kd(), V = Fd(), W = $(p.MeshBasicMaterial, {
        map: L,
        color: o,
        transparent: !0,
        opacity: 0,
        blending: p.AdditiveBlending,
        depthWrite: !1
      }), x = new p.Mesh(V, W);
      x.rotation.x = -Math.PI / 2, x.scale.setScalar(u), f.add(x);
      const S = [], R = [];
      let z = performance.now(), v = 0, g = 0, K = !0, U = !1, B = 0;
      function N() {
        const Y = $(p.SpriteMaterial, {
          map: Z,
          color: t,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), T = new p.Sprite(Y), M = Math.random() * Math.PI * 2, w = a * (0.7 + Math.random() * 0.6), C = c * (0.7 + Math.random() * 0.6);
        T.position.set(
          m.body.position.x + Math.cos(M) * w * 0.5,
          m.body.position.y + 0.2,
          m.body.position.z + Math.sin(M) * w * 0.5
        ), T.scale.set(C, w, 1), Y.rotation = Math.PI / 2 - M, S.push({
          sprite: T,
          material: Y,
          angle: M,
          baseLength: w,
          baseWidth: C,
          age: 0
        }), G.add(T);
      }
      function A() {
        const Y = $(p.SpriteMaterial, {
          map: X,
          color: n,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1,
          rotation: Math.random() * Math.PI
        }), T = new p.Sprite(Y), M = Math.random() * Math.PI * 2, w = Math.random() * 2 - 1, C = Math.sqrt(1 - w * w), I = 0.3 + Math.random() * 0.9;
        T.position.set(
          m.body.position.x + C * Math.cos(M) * I,
          m.body.position.y + w * I * 0.7 + 0.3,
          m.body.position.z + C * Math.sin(M) * I
        );
        const nt = r * (0.6 + Math.random() * 0.8);
        T.scale.setScalar(nt), R.push({ sprite: T, material: Y, baseSize: nt, age: 0 }), y.add(T);
      }
      function E() {
        for (const Y of S) Y.material.dispose();
        for (const Y of R) Y.material.dispose();
        S.length = R.length = 0, W.dispose(), h.remove(G), h.remove(y), h.remove(f);
      }
      return {
        update() {
          if (U) return !0;
          const Y = performance.now(), T = (Y - z) / 1e3;
          if (z = Y, K && (m.body.velocity.lengthSquared() > 0.01 || m.body.angularVelocity.lengthSquared() > 0.01 || (K = !1)), K) {
            for (v += T * s, g += T * l; v >= 1; )
              N(), v -= 1;
            for (; g >= 1; )
              A(), g -= 1;
          }
          x.position.x = m.body.position.x, x.position.z = m.body.position.z, x.position.y = 0.04, K ? B = Math.min(0.65, B + T * 2.2) : B = Math.max(0, B - T * 1.6);
          const M = 1 + Math.sin(Y / 180) * 0.08;
          W.opacity = B * M, x.scale.setScalar(u * M);
          for (let w = S.length - 1; w >= 0; w--) {
            const C = S[w];
            if (C.age += T * 1e3, C.age >= i) {
              G.remove(C.sprite), C.material.dispose(), S.splice(w, 1);
              continue;
            }
            const I = C.age / i, nt = 1 + I * 0.6, dt = 1 - I * 0.35;
            C.sprite.scale.set(C.baseWidth * dt, C.baseLength * nt, 1);
            const it = C.baseLength * nt * 0.5;
            C.sprite.position.x = m.body.position.x + Math.cos(C.angle) * it, C.sprite.position.z = m.body.position.z + Math.sin(C.angle) * it, C.sprite.position.y = m.body.position.y + 0.2, C.material.opacity = I < 0.1 ? I / 0.1 * 0.9 : (1 - I) * 0.9;
          }
          for (let w = R.length - 1; w >= 0; w--) {
            const C = R[w];
            if (C.age += T * 1e3, C.age >= d) {
              y.remove(C.sprite), C.material.dispose(), R.splice(w, 1);
              continue;
            }
            const I = C.age / d, nt = 1 + Math.sin(I * Math.PI) * 0.7;
            C.sprite.scale.setScalar(C.baseSize * nt), C.material.rotation += 3.5 * T, C.material.opacity = I < 0.15 ? I / 0.15 : 1 - (I - 0.15) / 0.85;
          }
          return !K && S.length === 0 && R.length === 0 && B <= 0 ? (E(), !0) : !1;
        },
        cleanup() {
          U || (U = !0, E());
        }
      };
    }
  };
}
let En = null, An = null;
function Td() {
  const t = document.createElement("canvas");
  t.width = t.height = 96;
  const n = t.getContext("2d"), o = 96 / 2, s = n.createRadialGradient(o, o, 0, o, o, o);
  s.addColorStop(0, "rgba(255, 255, 255, 1.0)"), s.addColorStop(0.5, "rgba(220, 220, 220, 0.45)"), s.addColorStop(1, "rgba(0, 0, 0, 0)"), n.fillStyle = s, n.fillRect(0, 0, 96, 96);
  const l = new p.CanvasTexture(t);
  return l.minFilter = p.LinearFilter, l.needsUpdate = !0, l;
}
function Hd() {
  return En || (En = Td()), En;
}
function Pd() {
  return An || (An = new p.TorusGeometry(1, 0.08, 8, 56)), An;
}
function Jd(e = {}) {
  const {
    ringColor: t = 16107645,
    dustColor: n = 13150328,
    ringRate: o = 1.6,
    ringLifetime: s = 750,
    ringStartRadius: l = 0.5,
    ringEndRadius: a = 3.4,
    dustRate: c = 22,
    dustLifetime: i = 950,
    dustSize: r = 0.45
  } = e;
  return {
    scope: "die",
    create({ die: d, roller: u }) {
      const m = u.scene, b = new p.Group(), h = new p.Group();
      m.add(b, h);
      const G = Pd(), y = Hd(), f = [], Z = [];
      let X = performance.now(), L = 0, V = 0, W = !0, x = !1;
      function S() {
        const v = $(p.MeshBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: 0.95,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), g = new p.Mesh(G, v);
        g.position.set(d.body.position.x, 0.04, d.body.position.z), g.rotation.x = Math.PI / 2, g.scale.setScalar(l), b.add(g), f.push({ mesh: g, material: v, age: 0 });
      }
      function R() {
        const v = $(p.SpriteMaterial, {
          map: y,
          color: n,
          transparent: !0,
          opacity: 0,
          blending: p.NormalBlending,
          depthWrite: !1
        }), g = new p.Sprite(v);
        g.position.copy(d.body.position), g.position.x += (Math.random() - 0.5) * 0.6, g.position.z += (Math.random() - 0.5) * 0.6, g.position.y = 0.1 + Math.random() * 0.2;
        const K = r * (0.6 + Math.random() * 0.8);
        g.scale.setScalar(K), Z.push({
          sprite: g,
          material: v,
          baseSize: K,
          age: 0,
          vy: 0.3 + Math.random() * 0.5,
          vx: (Math.random() - 0.5) * 0.4,
          vz: (Math.random() - 0.5) * 0.4
        }), h.add(g);
      }
      function z() {
        for (const v of f) v.material.dispose();
        for (const v of Z) v.material.dispose();
        f.length = Z.length = 0, m.remove(b), m.remove(h);
      }
      return {
        update() {
          if (x) return !0;
          const v = performance.now(), g = (v - X) / 1e3;
          if (X = v, W && (d.body.velocity.lengthSquared() > 0.01 || d.body.angularVelocity.lengthSquared() > 0.01 || (W = !1)), W) {
            for (L += g * o, V += g * c; L >= 1; )
              S(), L -= 1;
            for (; V >= 1; )
              R(), V -= 1;
          }
          for (let K = f.length - 1; K >= 0; K--) {
            const U = f[K];
            if (U.age += g * 1e3, U.age >= s) {
              b.remove(U.mesh), U.material.dispose(), f.splice(K, 1);
              continue;
            }
            const B = U.age / s, N = 1 - Math.pow(1 - B, 3), A = l + (a - l) * N;
            U.mesh.scale.setScalar(A), U.material.opacity = 0.95 * (1 - N);
          }
          for (let K = Z.length - 1; K >= 0; K--) {
            const U = Z[K];
            if (U.age += g * 1e3, U.age >= i) {
              h.remove(U.sprite), U.material.dispose(), Z.splice(K, 1);
              continue;
            }
            U.sprite.position.x += U.vx * g, U.sprite.position.y += U.vy * g, U.sprite.position.z += U.vz * g, U.vy *= 1 - g * 0.8, U.vx *= 1 - g * 0.5, U.vz *= 1 - g * 0.5;
            const B = U.age / i;
            U.sprite.scale.setScalar(U.baseSize * (1 + B * 0.8)), U.material.opacity = B < 0.15 ? B / 0.15 * 0.55 : (1 - B) * 0.55;
          }
          return !W && f.length === 0 && Z.length === 0 ? (z(), !0) : !1;
        },
        cleanup() {
          x || (x = !0, z());
        }
      };
    }
  };
}
function Ud(e = {}) {
  const {
    coreColor: t = 16722500,
    haloColor: n = 11143722,
    strikeRate: o = 2.2,
    singleWeight: s = 1,
    xWeight: l = 1,
    zWeight: a = 1,
    slashLifetime: c = 360,
    xStrokeDelay: i = 80,
    zStrokeDelay: r = 100,
    strikeSize: d = 1.6,
    strikeSizeVariance: u = 0.35,
    singleLength: m = 2,
    singleLengthVariance: b = 0.5,
    coreRadius: h = 0.05,
    haloRadius: G = 0.13,
    tubeSegments: y = 22,
    radialSegments: f = 6,
    centerJitter: Z = 0.25
  } = e;
  return {
    scope: "die",
    create({ die: X, roller: L }) {
      const V = L.scene, W = new p.Group();
      V.add(W);
      const x = [], S = [];
      let R = performance.now(), z = performance.now() + 1e3 / o * (0.5 + Math.random()), v = !0, g = !1;
      function K(Y, T, M) {
        const w = T.x - Y.x, C = T.y - Y.y, I = T.z - Y.z, nt = Math.hypot(w, C, I), dt = w / nt, it = C / nt, at = I / nt;
        let Q = 0, ut = 1, tt = 0;
        Math.abs(it) > 0.9 && (Q = 1, ut = 0, tt = 0);
        let J = it * tt - at * ut, j = at * Q - dt * tt, k = dt * ut - it * Q;
        const P = Math.hypot(J, j, k);
        J /= P, j /= P, k /= P;
        const _ = it * k - at * j, rt = at * J - dt * k, O = dt * j - it * J, H = [], et = [], ot = [];
        for (let pt = 0; pt <= y; pt++) {
          const mt = pt / y, Zt = M * Math.sin(mt * Math.PI), xt = Y.x + w * mt, ht = Y.y + C * mt, vt = Y.z + I * mt;
          for (let Ot = 0; Ot <= f; Ot++) {
            const Be = Ot / f * Math.PI * 2, ge = Math.cos(Be), Se = Math.sin(Be), Ie = ge * J + Se * _, je = ge * j + Se * rt, wo = ge * k + Se * O;
            H.push(
              xt + Zt * Ie,
              ht + Zt * je,
              vt + Zt * wo
            ), et.push(Ie, je, wo);
          }
        }
        for (let pt = 0; pt < y; pt++)
          for (let mt = 0; mt < f; mt++) {
            const Zt = (f + 1) * pt + mt, xt = (f + 1) * (pt + 1) + mt, ht = (f + 1) * (pt + 1) + mt + 1, vt = (f + 1) * pt + mt + 1;
            ot.push(Zt, xt, vt, xt, ht, vt);
          }
        const ct = new p.BufferGeometry();
        return ct.setIndex(ot), ct.setAttribute("position", new p.Float32BufferAttribute(H, 3)), ct.setAttribute("normal", new p.Float32BufferAttribute(et, 3)), ct;
      }
      function U() {
        const Y = s + l + a;
        let T = Math.random() * Y;
        return (T -= s) <= 0 ? "single" : (T -= l) <= 0 ? "X" : "Z";
      }
      function B(Y) {
        const T = U(), w = (d + (Math.random() - 0.5) * 2 * u) * 0.5, C = X.body.position.y + 0.2, I = X.body.position.x + (Math.random() - 0.5) * Z, nt = X.body.position.z + (Math.random() - 0.5) * Z, dt = Math.random() * Math.PI * 2, it = Math.cos(dt), at = Math.sin(dt);
        function Q(ut, tt) {
          return new p.Vector3(
            I + ut * it - tt * at,
            C,
            nt + ut * at + tt * it
          );
        }
        if (T === "single") {
          const ut = (m + (Math.random() - 0.5) * 2 * b) * 0.5;
          x.push({
            spawnAt: Y,
            start: Q(-ut, 0),
            end: Q(ut, 0)
          });
        } else if (T === "X")
          x.push({
            spawnAt: Y,
            start: Q(-w, -w),
            end: Q(w, w)
          }), x.push({
            spawnAt: Y + i,
            start: Q(-w, w),
            end: Q(w, -w)
          });
        else {
          const ut = Q(-w, -w), tt = Q(w, -w), J = Q(-w, w), j = Q(w, w);
          x.push({ spawnAt: Y, start: ut, end: tt }), x.push({ spawnAt: Y + r, start: tt, end: J }), x.push({ spawnAt: Y + r * 2, start: J, end: j });
        }
      }
      function N(Y, T) {
        const M = K(Y, T, h), w = K(Y, T, G), C = $(p.MeshBasicMaterial, {
          color: t,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), I = $(p.MeshBasicMaterial, {
          color: n,
          transparent: !0,
          opacity: 0,
          blending: p.AdditiveBlending,
          depthWrite: !1
        }), nt = new p.Mesh(M, C), dt = new p.Mesh(w, I);
        W.add(dt), W.add(nt), S.push({ core: nt, halo: dt, coreGeo: M, haloGeo: w, coreMat: C, haloMat: I, age: 0 });
      }
      function A(Y) {
        W.remove(Y.core), W.remove(Y.halo), Y.coreMat.dispose(), Y.haloMat.dispose(), Y.coreGeo.dispose(), Y.haloGeo.dispose();
      }
      function E() {
        for (const Y of S) A(Y);
        S.length = x.length = 0, V.remove(W);
      }
      return {
        update() {
          if (g) return !0;
          const Y = performance.now(), T = (Y - R) / 1e3;
          if (R = Y, v && (X.body.velocity.lengthSquared() > 0.01 || X.body.angularVelocity.lengthSquared() > 0.01 || (v = !1)), v && Y >= z) {
            B(Y);
            const M = 1e3 / o;
            z = Y + M * (0.7 + Math.random() * 0.6);
          }
          for (let M = x.length - 1; M >= 0; M--)
            if (x[M].spawnAt <= Y) {
              const w = x[M];
              N(w.start, w.end), x.splice(M, 1);
            }
          for (let M = S.length - 1; M >= 0; M--) {
            const w = S[M];
            if (w.age += T * 1e3, w.age >= c) {
              A(w), S.splice(M, 1);
              continue;
            }
            const C = w.age / c;
            let I;
            C < 0.1 ? I = C / 0.1 : C < 0.32 ? I = 1 : I = 1 - (C - 0.32) / 0.68, w.coreMat.opacity = I, w.haloMat.opacity = I * 0.6;
          }
          return !v && x.length === 0 && S.length === 0 ? (E(), !0) : !1;
        },
        cleanup() {
          g || (g = !0, E());
        }
      };
    }
  };
}
function Qd(e, t, n) {
  if (e == null || e === "any") return !0;
  if (typeof e == "function") return e(t, n);
  if (e === "clean") return t.visible === t.value;
  if (e === "variance") return t.visible !== t.value;
  if (typeof e == "object") {
    for (const o of Object.keys(e))
      if (t[o] !== e[o]) return !1;
    return !0;
  }
  return !1;
}
function ra(e, t, n, o) {
  if (!(!e || e.length === 0))
    for (const s of e) {
      const l = Array.isArray(s.play) ? s.play : [s.play], a = /* @__PURE__ */ new Set();
      for (let c = 0; c < n.results.length; c++) {
        const i = n.results[c], r = t.dice[c];
        if (Qd(s.match, i, r))
          for (const d of l) {
            if (!d || typeof d.create != "function") continue;
            if (d.scope === "once") {
              if (a.has(d)) continue;
              a.add(d);
            }
            const u = d.create({ die: r, result: i, batchResult: n, roller: o });
            u && typeof u.update == "function" && o.effects.push(u);
          }
      }
    }
}
const Bd = {
  /**
   * RPG-style: subtle confirmation on every die, big celebration on d20 nat-20,
   * angry red shake on d20 nat-1.
   */
  classicCrit: [
    { match: { type: "d20", visible: 20 }, play: [
      Yt({ color: 16436245, intensity: 1.6, duration: 1400 }),
      zo({ peak: 1.5, duration: 700 }),
      Xn({ color: 16436245, duration: 1400, endRadius: 2.6 }),
      ho({ count: 70 }),
      la({ duration: 1200, zoomLevel: 1.7 })
    ] },
    { match: { type: "d20", visible: 1 }, play: [
      Yt({ color: 15680580, intensity: 1.3 }),
      Xn({ color: 15680580, duration: 1e3, endRadius: 1.8 }),
      sa({ intensity: 0.6, duration: 500 })
    ] },
    { match: "clean", play: Yt({ color: 4906624, duration: 700, intensity: 0.7 }) },
    { match: "variance", play: Yt({ color: 16486972, intensity: 1 }) }
  ],
  /** Quieter: just a per-die confirmation color, no global theatrics. */
  subtle: [
    { match: "clean", play: Yt({ color: 4906624, duration: 500, intensity: 0.6 }) },
    { match: "variance", play: Yt({ color: 16486972, duration: 600, intensity: 0.7 }) }
  ],
  /** Confetti for everything that matches its target — for a party app. */
  festive: [
    { match: "clean", play: [
      Yt({ color: 16436245, duration: 600, intensity: 0.9 }),
      ho({ count: 30, duration: 1800 })
    ] },
    { match: "variance", play: Yt({ color: 16486972 }) }
  ]
}, Id = /* @__PURE__ */ Object.freeze(/* @__PURE__ */ Object.defineProperty({
  __proto__: null,
  acidSplat: rd,
  bloodSplat: id,
  confetti: ho,
  electric: Wd,
  fire: td,
  frost: Xd,
  glow: Yt,
  haloRing: Xn,
  necrotic: Rd,
  particleBurst: $r,
  presets: Bd,
  psychic: Sd,
  radiant: Nd,
  runEffectsRules: ra,
  scalePulse: zo,
  screenShake: sa,
  slashing: Ud,
  slowMoZoom: la,
  thunder: Jd,
  trail: ed
}, Symbol.toStringTag, { value: "Module" }));
function Ks(e, t) {
  const n = /* @__PURE__ */ new Set();
  return e.map((o) => {
    const s = t(o), l = s && s.models ? s.models[o.dice] : null;
    if (!l || !l.liquid) return !0;
    const a = `${s.id}\0${o.dice}`;
    return n.has(a) ? !1 : (n.add(a), !0);
  });
}
function jd() {
  const e = new p.Scene(), t = new p.BoxGeometry(1, 1, 1), n = new p.Mesh(t, $(p.MeshBasicMaterial, { color: 1315864, side: p.BackSide }));
  n.scale.set(30, 30, 30), e.add(n);
  const o = (s, l, a) => {
    const c = new p.Mesh(t, $(p.MeshBasicMaterial, { color: new p.Color(...s) }));
    c.position.set(...l), c.scale.set(...a), e.add(c);
  };
  return o([1.8, 1.7, 1.55], [0, 14, 0], [10, 0.2, 6]), o([0.9, 1, 1.2], [-14, 6, 4], [0.2, 6, 8]), o([0.7, 0.75, 0.9], [14, 4, -6], [0.2, 5, 7]), o([1.4, 1, 0.6], [2, 3, -14], [8, 4, 0.2]), o([0.5, 0.5, 0.5], [0, -14, 0], [12, 0.2, 12]), o([1.2, 1.1, 1], [6, 11, 10], [3, 0.2, 3]), e;
}
function Ed(e, t, { generatorFactory: n } = {}) {
  if (!t) return null;
  if (t.environment) return t.environment;
  try {
    const s = (n || ((c) => new p.PMREMGenerator(c)))(e), l = jd(), a = s.fromScene(l, 0.04);
    return t.environment = a.texture, s.dispose(), l.traverse((c) => {
      c.isMesh && c.material.dispose();
    }), t.environment;
  } catch (o) {
    return console.warn("open-dice-dnd: could not build the environment map; dice sets render without reflections.", o), null;
  }
}
async function Ad({ renderer: e, scene: t, decalRegistry: n, sets: o } = {}) {
  let s = null, l = null;
  if (Array.isArray(o) && o.length > 0) {
    const c = o.map((i) => oe(i)).filter((i) => i.id !== Ht);
    if (l = Ol(c), n) {
      const i = [...new Set(c.flatMap((r) => [...go(r), ...jl(r)]))];
      i.length > 0 && (s = n.preload(i));
    }
  }
  const a = await Gl();
  return e && e.capabilities && Tl(e.capabilities.getMaxAnisotropy()), e && t && Ed(e, t), s && await s, l && await l, a;
}
function Fs(e, t) {
  if (typeof e == "number" && Number.isFinite(e) && e > 0) return e;
  const n = typeof t == "number" && Number.isFinite(t) && t > 0 ? t : 1;
  return Math.min(n, 2);
}
function Ns(e, t, n, o) {
  if (!(o > 0)) return e;
  const s = Math.max(t || 0, n || 0);
  return s > 0 ? Math.max(1, Math.min(e, o / s)) : e;
}
const Dd = ["default", "high-performance", "low-power"];
function Od(e = {}) {
  const t = { antialias: !0, alpha: !0 };
  return Dd.includes(e.powerPreference) && (t.powerPreference = e.powerPreference), t;
}
function qd(e) {
  var n;
  const t = { gpu: null, powerPreference: null };
  if (!e) return t;
  try {
    const o = e.getExtension("WEBGL_debug_renderer_info"), s = o ? e.getParameter(o.UNMASKED_RENDERER_WEBGL) : e.getParameter(e.RENDERER);
    typeof s == "string" && s && (t.gpu = s);
  } catch {
  }
  try {
    const o = (n = e.getContextAttributes()) == null ? void 0 : n.powerPreference;
    typeof o == "string" && o && (t.powerPreference = o);
  } catch {
  }
  return t;
}
function _d(e = p.REVISION) {
  return parseInt(e, 10) >= 182 ? p.PCFShadowMap : p.PCFSoftShadowMap;
}
class $d {
  constructor() {
    this.entries = /* @__PURE__ */ new Map(), this.keys = /* @__PURE__ */ new Map();
  }
  /** The texture for `key`, painted by `create` if no die holds one; the caller holds a reference. */
  acquire(t, n) {
    let o = this.entries.get(t);
    if (!o) {
      const s = n();
      o = { texture: s, refs: 0 }, this.entries.set(t, o), this.keys.set(s, t);
    }
    return o.refs++, o.texture;
  }
  /** True when `texture` came from this cache. */
  owns(t) {
    return this.keys.has(t);
  }
  /** Drop one reference; the last one disposes the texture. Textures from elsewhere are ignored. */
  release(t) {
    if (!this.owns(t)) return;
    const n = this.keys.get(t), o = this.entries.get(n);
    o.refs--, o.refs <= 0 && (this.entries.delete(n), this.keys.delete(t), t.dispose());
  }
  /** Dispose every texture (the roller is going away). */
  clear() {
    for (const { texture: t } of this.entries.values()) t.dispose();
    this.entries.clear(), this.keys.clear();
  }
  get size() {
    return this.entries.size;
  }
}
const da = -50, ua = 30, nn = Object.freeze({
  diceFloor: Object.freeze({ friction: 0.2, restitution: 0.4 }),
  diceDice: Object.freeze({ friction: 0.1, restitution: 0.5 }),
  diceWall: Object.freeze({ friction: 0.1, restitution: 0.8 })
}), Ts = 0.1, Hs = 0.01, po = 18, Jt = 2, Ut = 20;
function ma(e, t, { aspect: n, throwSpeed: o, throwSpin: s }) {
  const a = po, i = -a * n / 2 + 2 + t.xPos * 4, r = 4 + t.yPos * 4, d = (t.zPos - 0.5) * (a * 0.9);
  e.position.set(i, r, d), e.quaternion.setFromAxisAngle(
    new F.Vec3(t.rotAxis[0], t.rotAxis[1], t.rotAxis[2]).unit(),
    t.rotAngle * Math.PI * 2
  ), e.velocity.set(
    (0.8 + 0.8 * t.vel[0]) * o,
    t.vel[1] * 0.2 * o * 0.5,
    (t.vel[2] - 0.5) * o
  ), e.angularVelocity.set(
    (t.angVel[0] - 0.5) * s * 1.5,
    (t.angVel[1] - 0.5) * s * 1.5,
    (t.angVel[2] - 0.5) * s * 1.5
  );
}
function ha(e) {
  return e.velocity.lengthSquared() < Hs && e.angularVelocity.lengthSquared() < Hs;
}
const tu = 10;
function Ro(e) {
  e.addEventListener("postStep", () => {
    for (const t of e.bodies)
      t.mass !== 0 && (t.restSteps = ha(t) ? (t.restSteps || 0) + 1 : 0);
  });
}
function Yo(e) {
  return e.modelDie ? (e.restSteps || 0) >= tu : ha(e);
}
const eu = 60, nu = 5e3, wt = 14, gt = (e) => [e.x, e.y, e.z], Ps = (e) => [e.x, e.y, e.z, e.w];
function ou(e) {
  if (e instanceof F.Box) return { kind: "box", halfExtents: gt(e.halfExtents) };
  if (e instanceof F.Plane) return { kind: "plane" };
  if (e instanceof F.ConvexPolyhedron)
    return { kind: "convex", vertices: e.vertices.map(gt), faces: e.faces.map((t) => t.slice()) };
  if (e instanceof F.Sphere) return { kind: "sphere", radius: e.radius };
  throw new Error(`open-dice-dnd: cannot describe a ${e.constructor.name} shape for the prediction`);
}
function Js(e) {
  return {
    friction: e.friction,
    restitution: e.restitution,
    contactEquationStiffness: e.contactEquationStiffness,
    contactEquationRelaxation: e.contactEquationRelaxation,
    frictionEquationStiffness: e.frictionEquationStiffness,
    frictionEquationRelaxation: e.frictionEquationRelaxation
  };
}
function su(e, { added: t = [], record: n = [], watch: o = [] } = {}) {
  if (!(e.broadphase instanceof F.NaiveBroadphase)) throw new Error("open-dice-dnd: the prediction expects a NaiveBroadphase");
  if (e.constraints.length > 0 || e.subsystems.length > 0) throw new Error("open-dice-dnd: the prediction does not support constraints");
  const s = [...e.bodies, ...t], l = [], a = (d) => {
    if (!d) return -1;
    let u = l.indexOf(d);
    return u < 0 && (u = l.length, l.push(d)), u;
  }, c = e.contactmaterials.map((d) => ({
    a: a(d.materials[0]),
    b: a(d.materials[1]),
    ...Js(d)
  })), i = s.map((d) => {
    if (d.shapes.length === 0) throw new Error("open-dice-dnd: a body without shapes cannot be predicted");
    return {
      type: d.type,
      mass: d.mass,
      material: a(d.material),
      shapes: d.shapes.map(ou),
      shapeOffsets: d.shapeOffsets.map(gt),
      shapeOrientations: d.shapeOrientations.map(Ps),
      position: gt(d.position),
      quaternion: Ps(d.quaternion),
      velocity: gt(d.velocity),
      angularVelocity: gt(d.angularVelocity),
      force: gt(d.force),
      torque: gt(d.torque),
      invInertiaWorld: d.invInertiaWorld.elements.slice(),
      linearDamping: d.linearDamping,
      angularDamping: d.angularDamping,
      linearFactor: gt(d.linearFactor),
      angularFactor: gt(d.angularFactor),
      fixedRotation: d.fixedRotation,
      collisionFilterGroup: d.collisionFilterGroup,
      collisionFilterMask: d.collisionFilterMask,
      collisionResponse: d.collisionResponse,
      allowSleep: d.allowSleep,
      modelDie: !!d.modelDie,
      restSteps: d.restSteps || 0
    };
  }), r = (d) => {
    const u = s.indexOf(d);
    if (u < 0) throw new Error("open-dice-dnd: a recorded body is not in the world");
    return u;
  };
  return {
    gravity: gt(e.gravity),
    iterations: e.solver.iterations,
    tolerance: e.solver.tolerance,
    quatNormalizeFast: e.quatNormalizeFast,
    quatNormalizeSkip: e.quatNormalizeSkip,
    allowSleep: e.allowSleep,
    defaultContactMaterial: Js(e.defaultContactMaterial),
    materials: l.map((d) => ({ name: d.name, friction: d.friction, restitution: d.restitution })),
    contactMaterials: c,
    bodies: i,
    record: n.map(r),
    watch: o.map(r)
  };
}
function lu(e) {
  switch (e.kind) {
    case "box":
      return new F.Box(new F.Vec3(...e.halfExtents));
    case "plane":
      return new F.Plane();
    case "sphere":
      return new F.Sphere(e.radius);
    case "convex":
      return new F.ConvexPolyhedron({
        vertices: e.vertices.map((t) => new F.Vec3(t[0], t[1], t[2])),
        faces: e.faces.map((t) => t.slice())
      });
    default:
      throw new Error(`open-dice-dnd: unknown shape kind ${e.kind}`);
  }
}
function Us(e, t) {
  e.friction = t.friction, e.restitution = t.restitution, e.contactEquationStiffness = t.contactEquationStiffness, e.contactEquationRelaxation = t.contactEquationRelaxation, e.frictionEquationStiffness = t.frictionEquationStiffness, e.frictionEquationRelaxation = t.frictionEquationRelaxation;
}
function au(e) {
  const t = new F.World({ gravity: new F.Vec3(...e.gravity) });
  t.broadphase = new F.NaiveBroadphase(), t.solver.iterations = e.iterations, t.solver.tolerance = e.tolerance, t.quatNormalizeFast = e.quatNormalizeFast, t.quatNormalizeSkip = e.quatNormalizeSkip, t.allowSleep = e.allowSleep, Us(t.defaultContactMaterial, e.defaultContactMaterial), Ro(t);
  const n = e.materials.map((s) => {
    const l = new F.Material(s.name);
    return l.friction = s.friction, l.restitution = s.restitution, l;
  });
  for (const s of e.contactMaterials) {
    const l = new F.ContactMaterial(n[s.a], n[s.b], {});
    Us(l, s), t.addContactMaterial(l);
  }
  const o = e.bodies.map((s) => {
    const l = new F.Body({ mass: s.mass, type: s.type, material: s.material >= 0 ? n[s.material] : void 0 });
    return s.shapes.forEach((a, c) => l.addShape(lu(a), new F.Vec3(...s.shapeOffsets[c]), new F.Quaternion(...s.shapeOrientations[c]))), l.position.set(...s.position), l.quaternion.set(...s.quaternion), l.velocity.set(...s.velocity), l.angularVelocity.set(...s.angularVelocity), l.force.set(...s.force), l.torque.set(...s.torque), l.invInertiaWorld.elements = s.invInertiaWorld.slice(), l.linearDamping = s.linearDamping, l.angularDamping = s.angularDamping, l.linearFactor.set(...s.linearFactor), l.angularFactor.set(...s.angularFactor), l.fixedRotation = s.fixedRotation, l.collisionFilterGroup = s.collisionFilterGroup, l.collisionFilterMask = s.collisionFilterMask, l.collisionResponse = s.collisionResponse, l.allowSleep = s.allowSleep, s.modelDie && (l.modelDie = !0), l.restSteps = s.restSteps, t.addBody(l), l;
  });
  return { world: t, bodies: o };
}
function cu(e, t, n) {
  const o = e.position, s = e.quaternion, l = e.velocity, a = e.angularVelocity;
  t[n] = o.x, t[n + 1] = o.y, t[n + 2] = o.z, t[n + 3] = s.x, t[n + 4] = s.y, t[n + 5] = s.z, t[n + 6] = s.w, t[n + 7] = l.x, t[n + 8] = l.y, t[n + 9] = l.z, t[n + 10] = a.x, t[n + 11] = a.y, t[n + 12] = a.z, t[n + 13] = e.restSteps || 0;
}
function Dn(e, t, n) {
  e.position.set(t[n], t[n + 1], t[n + 2]), e.quaternion.set(t[n + 3], t[n + 4], t[n + 5], t[n + 6]), e.velocity.set(t[n + 7], t[n + 8], t[n + 9]), e.angularVelocity.set(t[n + 10], t[n + 11], t[n + 12]), e.restSteps = t[n + 13];
}
function iu(e, t, n, { minSteps: o = eu, maxSteps: s = nu } = {}) {
  const l = t.length, a = [], c = [];
  let i = 0;
  const r = t.map((u, m) => {
    const b = (h) => {
      c.push(i + 1, m, Math.abs(h.contact.getImpactVelocityAlongNormal()));
    };
    return u.addEventListener("collide", b), b;
  });
  try {
    for (; i < s; ) {
      e.step(1 / 60);
      const u = new Float64Array(l * wt);
      for (let b = 0; b < l; b++) cu(t[b], u, b * wt);
      a.push(u);
      const m = i;
      if (i++, !(m < o) && n.every((b) => Yo(b)))
        break;
    }
  } finally {
    t.forEach((u, m) => u.removeEventListener("collide", r[m]));
  }
  const d = new Float64Array(i * l * wt);
  return a.forEach((u, m) => d.set(u, m * l * wt)), { steps: i, bodies: l, states: d, events: Float64Array.from(c) };
}
function ru(e, t) {
  const { world: n, bodies: o } = au(e);
  return iu(n, e.record.map((s) => o[s]), e.watch.map((s) => o[s]), t);
}
const pa = "KGZ1bmN0aW9uKCl7InVzZSBzdHJpY3QiO2NsYXNzICR7Y29uc3RydWN0b3IodCl7dD09PXZvaWQgMCYmKHQ9WzAsMCwwLDAsMCwwLDAsMCwwXSksdGhpcy5lbGVtZW50cz10fWlkZW50aXR5KCl7Y29uc3QgdD10aGlzLmVsZW1lbnRzO3RbMF09MSx0WzFdPTAsdFsyXT0wLHRbM109MCx0WzRdPTEsdFs1XT0wLHRbNl09MCx0WzddPTAsdFs4XT0xfXNldFplcm8oKXtjb25zdCB0PXRoaXMuZWxlbWVudHM7dFswXT0wLHRbMV09MCx0WzJdPTAsdFszXT0wLHRbNF09MCx0WzVdPTAsdFs2XT0wLHRbN109MCx0WzhdPTB9c2V0VHJhY2UodCl7Y29uc3QgZT10aGlzLmVsZW1lbnRzO2VbMF09dC54LGVbNF09dC55LGVbOF09dC56fWdldFRyYWNlKHQpe3Q9PT12b2lkIDAmJih0PW5ldyBjKTtjb25zdCBlPXRoaXMuZWxlbWVudHM7cmV0dXJuIHQueD1lWzBdLHQueT1lWzRdLHQuej1lWzhdLHR9dm11bHQodCxlKXtlPT09dm9pZCAwJiYoZT1uZXcgYyk7Y29uc3Qgcz10aGlzLmVsZW1lbnRzLG49dC54LGk9dC55LG89dC56O3JldHVybiBlLng9c1swXSpuK3NbMV0qaStzWzJdKm8sZS55PXNbM10qbitzWzRdKmkrc1s1XSpvLGUuej1zWzZdKm4rc1s3XSppK3NbOF0qbyxlfXNtdWx0KHQpe2ZvcihsZXQgZT0wO2U8dGhpcy5lbGVtZW50cy5sZW5ndGg7ZSsrKXRoaXMuZWxlbWVudHNbZV0qPXR9bW11bHQodCxlKXtlPT09dm9pZCAwJiYoZT1uZXcgJCk7Y29uc3Qgcz10aGlzLmVsZW1lbnRzLG49dC5lbGVtZW50cyxpPWUuZWxlbWVudHMsbz1zWzBdLHI9c1sxXSxsPXNbMl0sYT1zWzNdLHU9c1s0XSxkPXNbNV0saD1zWzZdLHA9c1s3XSxmPXNbOF0seT1uWzBdLG09blsxXSx3PW5bMl0sdj1uWzNdLHg9bls0XSxnPW5bNV0sRT1uWzZdLFM9bls3XSxGPW5bOF07cmV0dXJuIGlbMF09byp5K3IqditsKkUsaVsxXT1vKm0rcip4K2wqUyxpWzJdPW8qdytyKmcrbCpGLGlbM109YSp5K3UqditkKkUsaVs0XT1hKm0rdSp4K2QqUyxpWzVdPWEqdyt1KmcrZCpGLGlbNl09aCp5K3AqditmKkUsaVs3XT1oKm0rcCp4K2YqUyxpWzhdPWgqdytwKmcrZipGLGV9c2NhbGUodCxlKXtlPT09dm9pZCAwJiYoZT1uZXcgJCk7Y29uc3Qgcz10aGlzLmVsZW1lbnRzLG49ZS5lbGVtZW50cztmb3IobGV0IGk9MDtpIT09MztpKyspblszKmkrMF09dC54KnNbMyppKzBdLG5bMyppKzFdPXQueSpzWzMqaSsxXSxuWzMqaSsyXT10Lnoqc1szKmkrMl07cmV0dXJuIGV9c29sdmUodCxlKXtlPT09dm9pZCAwJiYoZT1uZXcgYyk7Y29uc3Qgcz0zLG49NCxpPVtdO2xldCBvLHI7Zm9yKG89MDtvPHMqbjtvKyspaS5wdXNoKDApO2ZvcihvPTA7bzwzO28rKylmb3Iocj0wO3I8MztyKyspaVtvK24qcl09dGhpcy5lbGVtZW50c1tvKzMqcl07aVszKzQqMF09dC54LGlbMys0KjFdPXQueSxpWzMrNCoyXT10Lno7bGV0IGw9Mztjb25zdCBhPWw7bGV0IHU7Y29uc3QgZD00O2xldCBoO2Rve2lmKG89YS1sLGlbbytuKm9dPT09MCl7Zm9yKHI9bysxO3I8YTtyKyspaWYoaVtvK24qcl0hPT0wKXt1PWQ7ZG8gaD1kLXUsaVtoK24qb10rPWlbaCtuKnJdO3doaWxlKC0tdSk7YnJlYWt9fWlmKGlbbytuKm9dIT09MClmb3Iocj1vKzE7cjxhO3IrKyl7Y29uc3QgcD1pW28rbipyXS9pW28rbipvXTt1PWQ7ZG8gaD1kLXUsaVtoK24qcl09aDw9bz8wOmlbaCtuKnJdLWlbaCtuKm9dKnA7d2hpbGUoLS11KX19d2hpbGUoLS1sKTtpZihlLno9aVsyKm4rM10vaVsyKm4rMl0sZS55PShpWzEqbiszXS1pWzEqbisyXSplLnopL2lbMSpuKzFdLGUueD0oaVswKm4rM10taVswKm4rMl0qZS56LWlbMCpuKzFdKmUueSkvaVswKm4rMF0saXNOYU4oZS54KXx8aXNOYU4oZS55KXx8aXNOYU4oZS56KXx8ZS54PT09MS8wfHxlLnk9PT0xLzB8fGUuej09PTEvMCl0aHJvd2BDb3VsZCBub3Qgc29sdmUgZXF1YXRpb24hIEdvdCB4PVske2UudG9TdHJpbmcoKX1dLCBiPVske3QudG9TdHJpbmcoKX1dLCBBPVske3RoaXMudG9TdHJpbmcoKX1dYDtyZXR1cm4gZX1lKHQsZSxzKXtpZihzPT09dm9pZCAwKXJldHVybiB0aGlzLmVsZW1lbnRzW2UrMyp0XTt0aGlzLmVsZW1lbnRzW2UrMyp0XT1zfWNvcHkodCl7Zm9yKGxldCBlPTA7ZTx0LmVsZW1lbnRzLmxlbmd0aDtlKyspdGhpcy5lbGVtZW50c1tlXT10LmVsZW1lbnRzW2VdO3JldHVybiB0aGlzfXRvU3RyaW5nKCl7bGV0IHQ9IiI7Y29uc3QgZT0iLCI7Zm9yKGxldCBzPTA7czw5O3MrKyl0Kz10aGlzLmVsZW1lbnRzW3NdK2U7cmV0dXJuIHR9cmV2ZXJzZSh0KXt0PT09dm9pZCAwJiYodD1uZXcgJCk7Y29uc3QgZT0zLHM9NixuPXllO2xldCBpLG87Zm9yKGk9MDtpPDM7aSsrKWZvcihvPTA7bzwzO28rKyluW2krcypvXT10aGlzLmVsZW1lbnRzW2krMypvXTtuWzMrNiowXT0xLG5bMys2KjFdPTAsblszKzYqMl09MCxuWzQrNiowXT0wLG5bNCs2KjFdPTEsbls0KzYqMl09MCxuWzUrNiowXT0wLG5bNSs2KjFdPTAsbls1KzYqMl09MTtsZXQgcj0zO2NvbnN0IGw9cjtsZXQgYTtjb25zdCB1PXM7bGV0IGQ7ZG97aWYoaT1sLXIsbltpK3MqaV09PT0wKXtmb3Iobz1pKzE7bzxsO28rKylpZihuW2krcypvXSE9PTApe2E9dTtkbyBkPXUtYSxuW2QrcyppXSs9bltkK3Mqb107d2hpbGUoLS1hKTticmVha319aWYobltpK3MqaV0hPT0wKWZvcihvPWkrMTtvPGw7bysrKXtjb25zdCBoPW5baStzKm9dL25baStzKmldO2E9dTtkbyBkPXUtYSxuW2QrcypvXT1kPD1pPzA6bltkK3Mqb10tbltkK3MqaV0qaDt3aGlsZSgtLWEpfX13aGlsZSgtLXIpO2k9Mjtkb3tvPWktMTtkb3tjb25zdCBoPW5baStzKm9dL25baStzKmldO2E9cztkbyBkPXMtYSxuW2QrcypvXT1uW2QrcypvXS1uW2QrcyppXSpoO3doaWxlKC0tYSl9d2hpbGUoby0tKX13aGlsZSgtLWkpO2k9Mjtkb3tjb25zdCBoPTEvbltpK3MqaV07YT1zO2RvIGQ9cy1hLG5bZCtzKmldPW5bZCtzKmldKmg7d2hpbGUoLS1hKX13aGlsZShpLS0pO2k9Mjtkb3tvPTI7ZG97aWYoZD1uW2UrbytzKmldLGlzTmFOKGQpfHxkPT09MS8wKXRocm93YENvdWxkIG5vdCByZXZlcnNlISBBPVske3RoaXMudG9TdHJpbmcoKX1dYDt0LmUoaSxvLGQpfXdoaWxlKG8tLSl9d2hpbGUoaS0tKTtyZXR1cm4gdH1zZXRSb3RhdGlvbkZyb21RdWF0ZXJuaW9uKHQpe2NvbnN0IGU9dC54LHM9dC55LG49dC56LGk9dC53LG89ZStlLHI9cytzLGw9bituLGE9ZSpvLHU9ZSpyLGQ9ZSpsLGg9cypyLHA9cypsLGY9bipsLHk9aSpvLG09aSpyLHc9aSpsLHY9dGhpcy5lbGVtZW50cztyZXR1cm4gdlszKjArMF09MS0oaCtmKSx2WzMqMCsxXT11LXcsdlszKjArMl09ZCttLHZbMyoxKzBdPXUrdyx2WzMqMSsxXT0xLShhK2YpLHZbMyoxKzJdPXAteSx2WzMqMiswXT1kLW0sdlszKjIrMV09cCt5LHZbMyoyKzJdPTEtKGEraCksdGhpc310cmFuc3Bvc2UodCl7dD09PXZvaWQgMCYmKHQ9bmV3ICQpO2NvbnN0IGU9dGhpcy5lbGVtZW50cyxzPXQuZWxlbWVudHM7bGV0IG47cmV0dXJuIHNbMF09ZVswXSxzWzRdPWVbNF0sc1s4XT1lWzhdLG49ZVsxXSxzWzFdPWVbM10sc1szXT1uLG49ZVsyXSxzWzJdPWVbNl0sc1s2XT1uLG49ZVs1XSxzWzVdPWVbN10sc1s3XT1uLHR9fWNvbnN0IHllPVswLDAsMCwwLDAsMCwwLDAsMCwwLDAsMCwwLDAsMCwwLDAsMF07Y2xhc3MgY3tjb25zdHJ1Y3Rvcih0LGUscyl7dD09PXZvaWQgMCYmKHQ9MCksZT09PXZvaWQgMCYmKGU9MCkscz09PXZvaWQgMCYmKHM9MCksdGhpcy54PXQsdGhpcy55PWUsdGhpcy56PXN9Y3Jvc3ModCxlKXtlPT09dm9pZCAwJiYoZT1uZXcgYyk7Y29uc3Qgcz10Lngsbj10LnksaT10Lnosbz10aGlzLngscj10aGlzLnksbD10aGlzLno7cmV0dXJuIGUueD1yKmktbCpuLGUueT1sKnMtbyppLGUuej1vKm4tcipzLGV9c2V0KHQsZSxzKXtyZXR1cm4gdGhpcy54PXQsdGhpcy55PWUsdGhpcy56PXMsdGhpc31zZXRaZXJvKCl7dGhpcy54PXRoaXMueT10aGlzLno9MH12YWRkKHQsZSl7aWYoZSllLng9dC54K3RoaXMueCxlLnk9dC55K3RoaXMueSxlLno9dC56K3RoaXMuejtlbHNlIHJldHVybiBuZXcgYyh0aGlzLngrdC54LHRoaXMueSt0LnksdGhpcy56K3Queil9dnN1Yih0LGUpe2lmKGUpZS54PXRoaXMueC10LngsZS55PXRoaXMueS10LnksZS56PXRoaXMuei10Lno7ZWxzZSByZXR1cm4gbmV3IGModGhpcy54LXQueCx0aGlzLnktdC55LHRoaXMuei10LnopfWNyb3NzbWF0KCl7cmV0dXJuIG5ldyAkKFswLC10aGlzLnosdGhpcy55LHRoaXMueiwwLC10aGlzLngsLXRoaXMueSx0aGlzLngsMF0pfW5vcm1hbGl6ZSgpe2NvbnN0IHQ9dGhpcy54LGU9dGhpcy55LHM9dGhpcy56LG49TWF0aC5zcXJ0KHQqdCtlKmUrcypzKTtpZihuPjApe2NvbnN0IGk9MS9uO3RoaXMueCo9aSx0aGlzLnkqPWksdGhpcy56Kj1pfWVsc2UgdGhpcy54PTAsdGhpcy55PTAsdGhpcy56PTA7cmV0dXJuIG59dW5pdCh0KXt0PT09dm9pZCAwJiYodD1uZXcgYyk7Y29uc3QgZT10aGlzLngscz10aGlzLnksbj10aGlzLno7bGV0IGk9TWF0aC5zcXJ0KGUqZStzKnMrbipuKTtyZXR1cm4gaT4wPyhpPTEvaSx0Lng9ZSppLHQueT1zKmksdC56PW4qaSk6KHQueD0xLHQueT0wLHQuej0wKSx0fWxlbmd0aCgpe2NvbnN0IHQ9dGhpcy54LGU9dGhpcy55LHM9dGhpcy56O3JldHVybiBNYXRoLnNxcnQodCp0K2UqZStzKnMpfWxlbmd0aFNxdWFyZWQoKXtyZXR1cm4gdGhpcy5kb3QodGhpcyl9ZGlzdGFuY2VUbyh0KXtjb25zdCBlPXRoaXMueCxzPXRoaXMueSxuPXRoaXMueixpPXQueCxvPXQueSxyPXQuejtyZXR1cm4gTWF0aC5zcXJ0KChpLWUpKihpLWUpKyhvLXMpKihvLXMpKyhyLW4pKihyLW4pKX1kaXN0YW5jZVNxdWFyZWQodCl7Y29uc3QgZT10aGlzLngscz10aGlzLnksbj10aGlzLnosaT10Lngsbz10Lnkscj10Lno7cmV0dXJuKGktZSkqKGktZSkrKG8tcykqKG8tcykrKHItbikqKHItbil9c2NhbGUodCxlKXtlPT09dm9pZCAwJiYoZT1uZXcgYyk7Y29uc3Qgcz10aGlzLngsbj10aGlzLnksaT10aGlzLno7cmV0dXJuIGUueD10KnMsZS55PXQqbixlLno9dCppLGV9dm11bCh0LGUpe3JldHVybiBlPT09dm9pZCAwJiYoZT1uZXcgYyksZS54PXQueCp0aGlzLngsZS55PXQueSp0aGlzLnksZS56PXQueip0aGlzLnosZX1hZGRTY2FsZWRWZWN0b3IodCxlLHMpe3JldHVybiBzPT09dm9pZCAwJiYocz1uZXcgYykscy54PXRoaXMueCt0KmUueCxzLnk9dGhpcy55K3QqZS55LHMuej10aGlzLnordCplLnosc31kb3QodCl7cmV0dXJuIHRoaXMueCp0LngrdGhpcy55KnQueSt0aGlzLnoqdC56fWlzWmVybygpe3JldHVybiB0aGlzLng9PT0wJiZ0aGlzLnk9PT0wJiZ0aGlzLno9PT0wfW5lZ2F0ZSh0KXtyZXR1cm4gdD09PXZvaWQgMCYmKHQ9bmV3IGMpLHQueD0tdGhpcy54LHQueT0tdGhpcy55LHQuej0tdGhpcy56LHR9dGFuZ2VudHModCxlKXtjb25zdCBzPXRoaXMubGVuZ3RoKCk7aWYocz4wKXtjb25zdCBuPXdlLGk9MS9zO24uc2V0KHRoaXMueCppLHRoaXMueSppLHRoaXMueippKTtjb25zdCBvPXhlO01hdGguYWJzKG4ueCk8Ljk/KG8uc2V0KDEsMCwwKSxuLmNyb3NzKG8sdCkpOihvLnNldCgwLDEsMCksbi5jcm9zcyhvLHQpKSxuLmNyb3NzKHQsZSl9ZWxzZSB0LnNldCgxLDAsMCksZS5zZXQoMCwxLDApfXRvU3RyaW5nKCl7cmV0dXJuYCR7dGhpcy54fSwke3RoaXMueX0sJHt0aGlzLnp9YH10b0FycmF5KCl7cmV0dXJuW3RoaXMueCx0aGlzLnksdGhpcy56XX1jb3B5KHQpe3JldHVybiB0aGlzLng9dC54LHRoaXMueT10LnksdGhpcy56PXQueix0aGlzfWxlcnAodCxlLHMpe2NvbnN0IG49dGhpcy54LGk9dGhpcy55LG89dGhpcy56O3MueD1uKyh0LngtbikqZSxzLnk9aSsodC55LWkpKmUscy56PW8rKHQuei1vKSplfWFsbW9zdEVxdWFscyh0LGUpe3JldHVybiBlPT09dm9pZCAwJiYoZT0xZS02KSwhKE1hdGguYWJzKHRoaXMueC10LngpPmV8fE1hdGguYWJzKHRoaXMueS10LnkpPmV8fE1hdGguYWJzKHRoaXMuei10LnopPmUpfWFsbW9zdFplcm8odCl7cmV0dXJuIHQ9PT12b2lkIDAmJih0PTFlLTYpLCEoTWF0aC5hYnModGhpcy54KT50fHxNYXRoLmFicyh0aGlzLnkpPnR8fE1hdGguYWJzKHRoaXMueik+dCl9aXNBbnRpcGFyYWxsZWxUbyh0LGUpe3JldHVybiB0aGlzLm5lZ2F0ZShrdCksa3QuYWxtb3N0RXF1YWxzKHQsZSl9Y2xvbmUoKXtyZXR1cm4gbmV3IGModGhpcy54LHRoaXMueSx0aGlzLnopfX1jLlpFUk89bmV3IGMoMCwwLDApLGMuVU5JVF9YPW5ldyBjKDEsMCwwKSxjLlVOSVRfWT1uZXcgYygwLDEsMCksYy5VTklUX1o9bmV3IGMoMCwwLDEpO2NvbnN0IHdlPW5ldyBjLHhlPW5ldyBjLGt0PW5ldyBjO2NsYXNzIFh7Y29uc3RydWN0b3IodCl7dD09PXZvaWQgMCYmKHQ9e30pLHRoaXMubG93ZXJCb3VuZD1uZXcgYyx0aGlzLnVwcGVyQm91bmQ9bmV3IGMsdC5sb3dlckJvdW5kJiZ0aGlzLmxvd2VyQm91bmQuY29weSh0Lmxvd2VyQm91bmQpLHQudXBwZXJCb3VuZCYmdGhpcy51cHBlckJvdW5kLmNvcHkodC51cHBlckJvdW5kKX1zZXRGcm9tUG9pbnRzKHQsZSxzLG4pe2NvbnN0IGk9dGhpcy5sb3dlckJvdW5kLG89dGhpcy51cHBlckJvdW5kLHI9cztpLmNvcHkodFswXSksciYmci52bXVsdChpLGkpLG8uY29weShpKTtmb3IobGV0IGw9MTtsPHQubGVuZ3RoO2wrKyl7bGV0IGE9dFtsXTtyJiYoci52bXVsdChhLFd0KSxhPVd0KSxhLng+by54JiYoby54PWEueCksYS54PGkueCYmKGkueD1hLngpLGEueT5vLnkmJihvLnk9YS55KSxhLnk8aS55JiYoaS55PWEueSksYS56Pm8ueiYmKG8uej1hLnopLGEuejxpLnomJihpLno9YS56KX1yZXR1cm4gZSYmKGUudmFkZChpLGkpLGUudmFkZChvLG8pKSxuJiYoaS54LT1uLGkueS09bixpLnotPW4sby54Kz1uLG8ueSs9bixvLnorPW4pLHRoaXN9Y29weSh0KXtyZXR1cm4gdGhpcy5sb3dlckJvdW5kLmNvcHkodC5sb3dlckJvdW5kKSx0aGlzLnVwcGVyQm91bmQuY29weSh0LnVwcGVyQm91bmQpLHRoaXN9Y2xvbmUoKXtyZXR1cm4gbmV3IFgoKS5jb3B5KHRoaXMpfWV4dGVuZCh0KXt0aGlzLmxvd2VyQm91bmQueD1NYXRoLm1pbih0aGlzLmxvd2VyQm91bmQueCx0Lmxvd2VyQm91bmQueCksdGhpcy51cHBlckJvdW5kLng9TWF0aC5tYXgodGhpcy51cHBlckJvdW5kLngsdC51cHBlckJvdW5kLngpLHRoaXMubG93ZXJCb3VuZC55PU1hdGgubWluKHRoaXMubG93ZXJCb3VuZC55LHQubG93ZXJCb3VuZC55KSx0aGlzLnVwcGVyQm91bmQueT1NYXRoLm1heCh0aGlzLnVwcGVyQm91bmQueSx0LnVwcGVyQm91bmQueSksdGhpcy5sb3dlckJvdW5kLno9TWF0aC5taW4odGhpcy5sb3dlckJvdW5kLnosdC5sb3dlckJvdW5kLnopLHRoaXMudXBwZXJCb3VuZC56PU1hdGgubWF4KHRoaXMudXBwZXJCb3VuZC56LHQudXBwZXJCb3VuZC56KX1vdmVybGFwcyh0KXtjb25zdCBlPXRoaXMubG93ZXJCb3VuZCxzPXRoaXMudXBwZXJCb3VuZCxuPXQubG93ZXJCb3VuZCxpPXQudXBwZXJCb3VuZCxvPW4ueDw9cy54JiZzLng8PWkueHx8ZS54PD1pLngmJmkueDw9cy54LHI9bi55PD1zLnkmJnMueTw9aS55fHxlLnk8PWkueSYmaS55PD1zLnksbD1uLno8PXMueiYmcy56PD1pLnp8fGUuejw9aS56JiZpLno8PXMuejtyZXR1cm4gbyYmciYmbH12b2x1bWUoKXtjb25zdCB0PXRoaXMubG93ZXJCb3VuZCxlPXRoaXMudXBwZXJCb3VuZDtyZXR1cm4oZS54LXQueCkqKGUueS10LnkpKihlLnotdC56KX1jb250YWlucyh0KXtjb25zdCBlPXRoaXMubG93ZXJCb3VuZCxzPXRoaXMudXBwZXJCb3VuZCxuPXQubG93ZXJCb3VuZCxpPXQudXBwZXJCb3VuZDtyZXR1cm4gZS54PD1uLngmJnMueD49aS54JiZlLnk8PW4ueSYmcy55Pj1pLnkmJmUuejw9bi56JiZzLno+PWkuen1nZXRDb3JuZXJzKHQsZSxzLG4saSxvLHIsbCl7Y29uc3QgYT10aGlzLmxvd2VyQm91bmQsdT10aGlzLnVwcGVyQm91bmQ7dC5jb3B5KGEpLGUuc2V0KHUueCxhLnksYS56KSxzLnNldCh1LngsdS55LGEueiksbi5zZXQoYS54LHUueSx1LnopLGkuc2V0KHUueCxhLnksdS56KSxvLnNldChhLngsdS55LGEueiksci5zZXQoYS54LGEueSx1LnopLGwuY29weSh1KX10b0xvY2FsRnJhbWUodCxlKXtjb25zdCBzPVZ0LG49c1swXSxpPXNbMV0sbz1zWzJdLHI9c1szXSxsPXNbNF0sYT1zWzVdLHU9c1s2XSxkPXNbN107dGhpcy5nZXRDb3JuZXJzKG4saSxvLHIsbCxhLHUsZCk7Zm9yKGxldCBoPTA7aCE9PTg7aCsrKXtjb25zdCBwPXNbaF07dC5wb2ludFRvTG9jYWwocCxwKX1yZXR1cm4gZS5zZXRGcm9tUG9pbnRzKHMpfXRvV29ybGRGcmFtZSh0LGUpe2NvbnN0IHM9VnQsbj1zWzBdLGk9c1sxXSxvPXNbMl0scj1zWzNdLGw9c1s0XSxhPXNbNV0sdT1zWzZdLGQ9c1s3XTt0aGlzLmdldENvcm5lcnMobixpLG8scixsLGEsdSxkKTtmb3IobGV0IGg9MDtoIT09ODtoKyspe2NvbnN0IHA9c1toXTt0LnBvaW50VG9Xb3JsZChwLHApfXJldHVybiBlLnNldEZyb21Qb2ludHMocyl9b3ZlcmxhcHNSYXkodCl7Y29uc3R7ZGlyZWN0aW9uOmUsZnJvbTpzfT10LG49MS9lLngsaT0xL2UueSxvPTEvZS56LHI9KHRoaXMubG93ZXJCb3VuZC54LXMueCkqbixsPSh0aGlzLnVwcGVyQm91bmQueC1zLngpKm4sYT0odGhpcy5sb3dlckJvdW5kLnktcy55KSppLHU9KHRoaXMudXBwZXJCb3VuZC55LXMueSkqaSxkPSh0aGlzLmxvd2VyQm91bmQuei1zLnopKm8saD0odGhpcy51cHBlckJvdW5kLnotcy56KSpvLHA9TWF0aC5tYXgoTWF0aC5tYXgoTWF0aC5taW4ocixsKSxNYXRoLm1pbihhLHUpKSxNYXRoLm1pbihkLGgpKSxmPU1hdGgubWluKE1hdGgubWluKE1hdGgubWF4KHIsbCksTWF0aC5tYXgoYSx1KSksTWF0aC5tYXgoZCxoKSk7cmV0dXJuIShmPDB8fHA+Zil9fWNvbnN0IFd0PW5ldyBjLFZ0PVtuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgY107Y2xhc3MganR7Y29uc3RydWN0b3IoKXt0aGlzLm1hdHJpeD1bXX1nZXQodCxlKXtsZXR7aW5kZXg6c309dCx7aW5kZXg6bn09ZTtpZihuPnMpe2NvbnN0IGk9bjtuPXMscz1pfXJldHVybiB0aGlzLm1hdHJpeFsocyoocysxKT4+MSkrbi0xXX1zZXQodCxlLHMpe2xldHtpbmRleDpufT10LHtpbmRleDppfT1lO2lmKGk+bil7Y29uc3Qgbz1pO2k9bixuPW99dGhpcy5tYXRyaXhbKG4qKG4rMSk+PjEpK2ktMV09cz8xOjB9cmVzZXQoKXtmb3IobGV0IHQ9MCxlPXRoaXMubWF0cml4Lmxlbmd0aDt0IT09ZTt0KyspdGhpcy5tYXRyaXhbdF09MH1zZXROdW1PYmplY3RzKHQpe3RoaXMubWF0cml4Lmxlbmd0aD10Kih0LTEpPj4xfX1jbGFzcyBHdHthZGRFdmVudExpc3RlbmVyKHQsZSl7dGhpcy5fbGlzdGVuZXJzPT09dm9pZCAwJiYodGhpcy5fbGlzdGVuZXJzPXt9KTtjb25zdCBzPXRoaXMuX2xpc3RlbmVycztyZXR1cm4gc1t0XT09PXZvaWQgMCYmKHNbdF09W10pLHNbdF0uaW5jbHVkZXMoZSl8fHNbdF0ucHVzaChlKSx0aGlzfWhhc0V2ZW50TGlzdGVuZXIodCxlKXtpZih0aGlzLl9saXN0ZW5lcnM9PT12b2lkIDApcmV0dXJuITE7Y29uc3Qgcz10aGlzLl9saXN0ZW5lcnM7cmV0dXJuISEoc1t0XSE9PXZvaWQgMCYmc1t0XS5pbmNsdWRlcyhlKSl9aGFzQW55RXZlbnRMaXN0ZW5lcih0KXtyZXR1cm4gdGhpcy5fbGlzdGVuZXJzPT09dm9pZCAwPyExOnRoaXMuX2xpc3RlbmVyc1t0XSE9PXZvaWQgMH1yZW1vdmVFdmVudExpc3RlbmVyKHQsZSl7aWYodGhpcy5fbGlzdGVuZXJzPT09dm9pZCAwKXJldHVybiB0aGlzO2NvbnN0IHM9dGhpcy5fbGlzdGVuZXJzO2lmKHNbdF09PT12b2lkIDApcmV0dXJuIHRoaXM7Y29uc3Qgbj1zW3RdLmluZGV4T2YoZSk7cmV0dXJuIG4hPT0tMSYmc1t0XS5zcGxpY2UobiwxKSx0aGlzfWRpc3BhdGNoRXZlbnQodCl7aWYodGhpcy5fbGlzdGVuZXJzPT09dm9pZCAwKXJldHVybiB0aGlzO2NvbnN0IHM9dGhpcy5fbGlzdGVuZXJzW3QudHlwZV07aWYocyE9PXZvaWQgMCl7dC50YXJnZXQ9dGhpcztmb3IobGV0IG49MCxpPXMubGVuZ3RoO248aTtuKyspc1tuXS5jYWxsKHRoaXMsdCl9cmV0dXJuIHRoaXN9fWNsYXNzIGp7Y29uc3RydWN0b3IodCxlLHMsbil7dD09PXZvaWQgMCYmKHQ9MCksZT09PXZvaWQgMCYmKGU9MCkscz09PXZvaWQgMCYmKHM9MCksbj09PXZvaWQgMCYmKG49MSksdGhpcy54PXQsdGhpcy55PWUsdGhpcy56PXMsdGhpcy53PW59c2V0KHQsZSxzLG4pe3JldHVybiB0aGlzLng9dCx0aGlzLnk9ZSx0aGlzLno9cyx0aGlzLnc9bix0aGlzfXRvU3RyaW5nKCl7cmV0dXJuYCR7dGhpcy54fSwke3RoaXMueX0sJHt0aGlzLnp9LCR7dGhpcy53fWB9dG9BcnJheSgpe3JldHVyblt0aGlzLngsdGhpcy55LHRoaXMueix0aGlzLnddfXNldEZyb21BeGlzQW5nbGUodCxlKXtjb25zdCBzPU1hdGguc2luKGUqLjUpO3JldHVybiB0aGlzLng9dC54KnMsdGhpcy55PXQueSpzLHRoaXMuej10Lnoqcyx0aGlzLnc9TWF0aC5jb3MoZSouNSksdGhpc310b0F4aXNBbmdsZSh0KXt0PT09dm9pZCAwJiYodD1uZXcgYyksdGhpcy5ub3JtYWxpemUoKTtjb25zdCBlPTIqTWF0aC5hY29zKHRoaXMudykscz1NYXRoLnNxcnQoMS10aGlzLncqdGhpcy53KTtyZXR1cm4gczwuMDAxPyh0Lng9dGhpcy54LHQueT10aGlzLnksdC56PXRoaXMueik6KHQueD10aGlzLngvcyx0Lnk9dGhpcy55L3MsdC56PXRoaXMuei9zKSxbdCxlXX1zZXRGcm9tVmVjdG9ycyh0LGUpe2lmKHQuaXNBbnRpcGFyYWxsZWxUbyhlKSl7Y29uc3Qgcz1nZSxuPWJlO3QudGFuZ2VudHMocyxuKSx0aGlzLnNldEZyb21BeGlzQW5nbGUocyxNYXRoLlBJKX1lbHNle2NvbnN0IHM9dC5jcm9zcyhlKTt0aGlzLng9cy54LHRoaXMueT1zLnksdGhpcy56PXMueix0aGlzLnc9TWF0aC5zcXJ0KHQubGVuZ3RoKCkqKjIqZS5sZW5ndGgoKSoqMikrdC5kb3QoZSksdGhpcy5ub3JtYWxpemUoKX1yZXR1cm4gdGhpc31tdWx0KHQsZSl7ZT09PXZvaWQgMCYmKGU9bmV3IGopO2NvbnN0IHM9dGhpcy54LG49dGhpcy55LGk9dGhpcy56LG89dGhpcy53LHI9dC54LGw9dC55LGE9dC56LHU9dC53O3JldHVybiBlLng9cyp1K28qcituKmEtaSpsLGUueT1uKnUrbypsK2kqci1zKmEsZS56PWkqdStvKmErcypsLW4qcixlLnc9byp1LXMqci1uKmwtaSphLGV9aW52ZXJzZSh0KXt0PT09dm9pZCAwJiYodD1uZXcgaik7Y29uc3QgZT10aGlzLngscz10aGlzLnksbj10aGlzLnosaT10aGlzLnc7dGhpcy5jb25qdWdhdGUodCk7Y29uc3Qgbz0xLyhlKmUrcypzK24qbitpKmkpO3JldHVybiB0LngqPW8sdC55Kj1vLHQueio9byx0LncqPW8sdH1jb25qdWdhdGUodCl7cmV0dXJuIHQ9PT12b2lkIDAmJih0PW5ldyBqKSx0Lng9LXRoaXMueCx0Lnk9LXRoaXMueSx0Lno9LXRoaXMueix0Lnc9dGhpcy53LHR9bm9ybWFsaXplKCl7bGV0IHQ9TWF0aC5zcXJ0KHRoaXMueCp0aGlzLngrdGhpcy55KnRoaXMueSt0aGlzLnoqdGhpcy56K3RoaXMudyp0aGlzLncpO3JldHVybiB0PT09MD8odGhpcy54PTAsdGhpcy55PTAsdGhpcy56PTAsdGhpcy53PTApOih0PTEvdCx0aGlzLngqPXQsdGhpcy55Kj10LHRoaXMueio9dCx0aGlzLncqPXQpLHRoaXN9bm9ybWFsaXplRmFzdCgpe2NvbnN0IHQ9KDMtKHRoaXMueCp0aGlzLngrdGhpcy55KnRoaXMueSt0aGlzLnoqdGhpcy56K3RoaXMudyp0aGlzLncpKS8yO3JldHVybiB0PT09MD8odGhpcy54PTAsdGhpcy55PTAsdGhpcy56PTAsdGhpcy53PTApOih0aGlzLngqPXQsdGhpcy55Kj10LHRoaXMueio9dCx0aGlzLncqPXQpLHRoaXN9dm11bHQodCxlKXtlPT09dm9pZCAwJiYoZT1uZXcgYyk7Y29uc3Qgcz10Lngsbj10LnksaT10Lnosbz10aGlzLngscj10aGlzLnksbD10aGlzLnosYT10aGlzLncsdT1hKnMrcippLWwqbixkPWEqbitsKnMtbyppLGg9YSppK28qbi1yKnMscD0tbypzLXIqbi1sKmk7cmV0dXJuIGUueD11KmErcCotbytkKi1sLWgqLXIsZS55PWQqYStwKi1yK2gqLW8tdSotbCxlLno9aCphK3AqLWwrdSotci1kKi1vLGV9Y29weSh0KXtyZXR1cm4gdGhpcy54PXQueCx0aGlzLnk9dC55LHRoaXMuej10LnosdGhpcy53PXQudyx0aGlzfXRvRXVsZXIodCxlKXtlPT09dm9pZCAwJiYoZT0iWVpYIik7bGV0IHMsbixpO2NvbnN0IG89dGhpcy54LHI9dGhpcy55LGw9dGhpcy56LGE9dGhpcy53O3N3aXRjaChlKXtjYXNlIllaWCI6Y29uc3QgdT1vKnIrbCphO2lmKHU+LjQ5OSYmKHM9MipNYXRoLmF0YW4yKG8sYSksbj1NYXRoLlBJLzIsaT0wKSx1PC0uNDk5JiYocz0tMipNYXRoLmF0YW4yKG8sYSksbj0tTWF0aC5QSS8yLGk9MCkscz09PXZvaWQgMCl7Y29uc3QgZD1vKm8saD1yKnIscD1sKmw7cz1NYXRoLmF0YW4yKDIqciphLTIqbypsLDEtMipoLTIqcCksbj1NYXRoLmFzaW4oMip1KSxpPU1hdGguYXRhbjIoMipvKmEtMipyKmwsMS0yKmQtMipwKX1icmVhaztkZWZhdWx0OnRocm93IG5ldyBFcnJvcihgRXVsZXIgb3JkZXIgJHtlfSBub3Qgc3VwcG9ydGVkIHlldC5gKX10Lnk9cyx0Lno9bix0Lng9aX1zZXRGcm9tRXVsZXIodCxlLHMsbil7bj09PXZvaWQgMCYmKG49IlhZWiIpO2NvbnN0IGk9TWF0aC5jb3ModC8yKSxvPU1hdGguY29zKGUvMikscj1NYXRoLmNvcyhzLzIpLGw9TWF0aC5zaW4odC8yKSxhPU1hdGguc2luKGUvMiksdT1NYXRoLnNpbihzLzIpO3JldHVybiBuPT09IlhZWiI/KHRoaXMueD1sKm8qcitpKmEqdSx0aGlzLnk9aSphKnItbCpvKnUsdGhpcy56PWkqbyp1K2wqYSpyLHRoaXMudz1pKm8qci1sKmEqdSk6bj09PSJZWFoiPyh0aGlzLng9bCpvKnIraSphKnUsdGhpcy55PWkqYSpyLWwqbyp1LHRoaXMuej1pKm8qdS1sKmEqcix0aGlzLnc9aSpvKnIrbCphKnUpOm49PT0iWlhZIj8odGhpcy54PWwqbypyLWkqYSp1LHRoaXMueT1pKmEqcitsKm8qdSx0aGlzLno9aSpvKnUrbCphKnIsdGhpcy53PWkqbypyLWwqYSp1KTpuPT09IlpZWCI/KHRoaXMueD1sKm8qci1pKmEqdSx0aGlzLnk9aSphKnIrbCpvKnUsdGhpcy56PWkqbyp1LWwqYSpyLHRoaXMudz1pKm8qcitsKmEqdSk6bj09PSJZWlgiPyh0aGlzLng9bCpvKnIraSphKnUsdGhpcy55PWkqYSpyK2wqbyp1LHRoaXMuej1pKm8qdS1sKmEqcix0aGlzLnc9aSpvKnItbCphKnUpOm49PT0iWFpZIiYmKHRoaXMueD1sKm8qci1pKmEqdSx0aGlzLnk9aSphKnItbCpvKnUsdGhpcy56PWkqbyp1K2wqYSpyLHRoaXMudz1pKm8qcitsKmEqdSksdGhpc31jbG9uZSgpe3JldHVybiBuZXcgaih0aGlzLngsdGhpcy55LHRoaXMueix0aGlzLncpfXNsZXJwKHQsZSxzKXtzPT09dm9pZCAwJiYocz1uZXcgaik7Y29uc3Qgbj10aGlzLngsaT10aGlzLnksbz10aGlzLnoscj10aGlzLnc7bGV0IGw9dC54LGE9dC55LHU9dC56LGQ9dC53LGgscCxmLHksbTtyZXR1cm4gcD1uKmwraSphK28qdStyKmQscDwwJiYocD0tcCxsPS1sLGE9LWEsdT0tdSxkPS1kKSwxLXA+MWUtNj8oaD1NYXRoLmFjb3MocCksZj1NYXRoLnNpbihoKSx5PU1hdGguc2luKCgxLWUpKmgpL2YsbT1NYXRoLnNpbihlKmgpL2YpOih5PTEtZSxtPWUpLHMueD15Km4rbSpsLHMueT15KmkrbSphLHMuej15Km8rbSp1LHMudz15KnIrbSpkLHN9aW50ZWdyYXRlKHQsZSxzLG4pe249PT12b2lkIDAmJihuPW5ldyBqKTtjb25zdCBpPXQueCpzLngsbz10Lnkqcy55LHI9dC56KnMueixsPXRoaXMueCxhPXRoaXMueSx1PXRoaXMueixkPXRoaXMudyxoPWUqLjU7cmV0dXJuIG4ueCs9aCooaSpkK28qdS1yKmEpLG4ueSs9aCoobypkK3IqbC1pKnUpLG4ueis9aCoocipkK2kqYS1vKmwpLG4udys9aCooLWkqbC1vKmEtcip1KSxufX1jb25zdCBnZT1uZXcgYyxiZT1uZXcgYyxFZT17U1BIRVJFOjEsUExBTkU6MixCT1g6NCxDT01QT1VORDo4LENPTlZFWFBPTFlIRURST046MTYsSEVJR0hURklFTEQ6MzIsUEFSVElDTEU6NjQsQ1lMSU5ERVI6MTI4LFRSSU1FU0g6MjU2fTtjbGFzcyBNe2NvbnN0cnVjdG9yKHQpe3Q9PT12b2lkIDAmJih0PXt9KSx0aGlzLmlkPU0uaWRDb3VudGVyKyssdGhpcy50eXBlPXQudHlwZXx8MCx0aGlzLmJvdW5kaW5nU3BoZXJlUmFkaXVzPTAsdGhpcy5jb2xsaXNpb25SZXNwb25zZT10LmNvbGxpc2lvblJlc3BvbnNlP3QuY29sbGlzaW9uUmVzcG9uc2U6ITAsdGhpcy5jb2xsaXNpb25GaWx0ZXJHcm91cD10LmNvbGxpc2lvbkZpbHRlckdyb3VwIT09dm9pZCAwP3QuY29sbGlzaW9uRmlsdGVyR3JvdXA6MSx0aGlzLmNvbGxpc2lvbkZpbHRlck1hc2s9dC5jb2xsaXNpb25GaWx0ZXJNYXNrIT09dm9pZCAwP3QuY29sbGlzaW9uRmlsdGVyTWFzazotMSx0aGlzLm1hdGVyaWFsPXQubWF0ZXJpYWw/dC5tYXRlcmlhbDpudWxsLHRoaXMuYm9keT1udWxsfXVwZGF0ZUJvdW5kaW5nU3BoZXJlUmFkaXVzKCl7dGhyb3dgY29tcHV0ZUJvdW5kaW5nU3BoZXJlUmFkaXVzKCkgbm90IGltcGxlbWVudGVkIGZvciBzaGFwZSB0eXBlICR7dGhpcy50eXBlfWB9dm9sdW1lKCl7dGhyb3dgdm9sdW1lKCkgbm90IGltcGxlbWVudGVkIGZvciBzaGFwZSB0eXBlICR7dGhpcy50eXBlfWB9Y2FsY3VsYXRlTG9jYWxJbmVydGlhKHQsZSl7dGhyb3dgY2FsY3VsYXRlTG9jYWxJbmVydGlhKCkgbm90IGltcGxlbWVudGVkIGZvciBzaGFwZSB0eXBlICR7dGhpcy50eXBlfWB9Y2FsY3VsYXRlV29ybGRBQUJCKHQsZSxzLG4pe3Rocm93YGNhbGN1bGF0ZVdvcmxkQUFCQigpIG5vdCBpbXBsZW1lbnRlZCBmb3Igc2hhcGUgdHlwZSAke3RoaXMudHlwZX1gfX1NLmlkQ291bnRlcj0wLE0udHlwZXM9RWU7Y2xhc3Mga3tjb25zdHJ1Y3Rvcih0KXt0PT09dm9pZCAwJiYodD17fSksdGhpcy5wb3NpdGlvbj1uZXcgYyx0aGlzLnF1YXRlcm5pb249bmV3IGosdC5wb3NpdGlvbiYmdGhpcy5wb3NpdGlvbi5jb3B5KHQucG9zaXRpb24pLHQucXVhdGVybmlvbiYmdGhpcy5xdWF0ZXJuaW9uLmNvcHkodC5xdWF0ZXJuaW9uKX1wb2ludFRvTG9jYWwodCxlKXtyZXR1cm4gay5wb2ludFRvTG9jYWxGcmFtZSh0aGlzLnBvc2l0aW9uLHRoaXMucXVhdGVybmlvbix0LGUpfXBvaW50VG9Xb3JsZCh0LGUpe3JldHVybiBrLnBvaW50VG9Xb3JsZEZyYW1lKHRoaXMucG9zaXRpb24sdGhpcy5xdWF0ZXJuaW9uLHQsZSl9dmVjdG9yVG9Xb3JsZEZyYW1lKHQsZSl7cmV0dXJuIGU9PT12b2lkIDAmJihlPW5ldyBjKSx0aGlzLnF1YXRlcm5pb24udm11bHQodCxlKSxlfXN0YXRpYyBwb2ludFRvTG9jYWxGcmFtZSh0LGUscyxuKXtyZXR1cm4gbj09PXZvaWQgMCYmKG49bmV3IGMpLHMudnN1Yih0LG4pLGUuY29uanVnYXRlKEh0KSxIdC52bXVsdChuLG4pLG59c3RhdGljIHBvaW50VG9Xb3JsZEZyYW1lKHQsZSxzLG4pe3JldHVybiBuPT09dm9pZCAwJiYobj1uZXcgYyksZS52bXVsdChzLG4pLG4udmFkZCh0LG4pLG59c3RhdGljIHZlY3RvclRvV29ybGRGcmFtZSh0LGUscyl7cmV0dXJuIHM9PT12b2lkIDAmJihzPW5ldyBjKSx0LnZtdWx0KGUscyksc31zdGF0aWMgdmVjdG9yVG9Mb2NhbEZyYW1lKHQsZSxzLG4pe3JldHVybiBuPT09dm9pZCAwJiYobj1uZXcgYyksZS53Kj0tMSxlLnZtdWx0KHMsbiksZS53Kj0tMSxufX1jb25zdCBIdD1uZXcgajtjbGFzcyBsdCBleHRlbmRzIE17Y29uc3RydWN0b3IodCl7dD09PXZvaWQgMCYmKHQ9e30pO2NvbnN0e3ZlcnRpY2VzOmU9W10sZmFjZXM6cz1bXSxub3JtYWxzOm49W10sYXhlczppLGJvdW5kaW5nU3BoZXJlUmFkaXVzOm99PXQ7c3VwZXIoe3R5cGU6TS50eXBlcy5DT05WRVhQT0xZSEVEUk9OfSksdGhpcy52ZXJ0aWNlcz1lLHRoaXMuZmFjZXM9cyx0aGlzLmZhY2VOb3JtYWxzPW4sdGhpcy5mYWNlTm9ybWFscy5sZW5ndGg9PT0wJiZ0aGlzLmNvbXB1dGVOb3JtYWxzKCksbz90aGlzLmJvdW5kaW5nU3BoZXJlUmFkaXVzPW86dGhpcy51cGRhdGVCb3VuZGluZ1NwaGVyZVJhZGl1cygpLHRoaXMud29ybGRWZXJ0aWNlcz1bXSx0aGlzLndvcmxkVmVydGljZXNOZWVkc1VwZGF0ZT0hMCx0aGlzLndvcmxkRmFjZU5vcm1hbHM9W10sdGhpcy53b3JsZEZhY2VOb3JtYWxzTmVlZHNVcGRhdGU9ITAsdGhpcy51bmlxdWVBeGVzPWk/aS5zbGljZSgpOm51bGwsdGhpcy51bmlxdWVFZGdlcz1bXSx0aGlzLmNvbXB1dGVFZGdlcygpfWNvbXB1dGVFZGdlcygpe2NvbnN0IHQ9dGhpcy5mYWNlcyxlPXRoaXMudmVydGljZXMscz10aGlzLnVuaXF1ZUVkZ2VzO3MubGVuZ3RoPTA7Y29uc3Qgbj1uZXcgYztmb3IobGV0IGk9MDtpIT09dC5sZW5ndGg7aSsrKXtjb25zdCBvPXRbaV0scj1vLmxlbmd0aDtmb3IobGV0IGw9MDtsIT09cjtsKyspe2NvbnN0IGE9KGwrMSklcjtlW29bbF1dLnZzdWIoZVtvW2FdXSxuKSxuLm5vcm1hbGl6ZSgpO2xldCB1PSExO2ZvcihsZXQgZD0wO2QhPT1zLmxlbmd0aDtkKyspaWYoc1tkXS5hbG1vc3RFcXVhbHMobil8fHNbZF0uYWxtb3N0RXF1YWxzKG4pKXt1PSEwO2JyZWFrfXV8fHMucHVzaChuLmNsb25lKCkpfX19Y29tcHV0ZU5vcm1hbHMoKXt0aGlzLmZhY2VOb3JtYWxzLmxlbmd0aD10aGlzLmZhY2VzLmxlbmd0aDtmb3IobGV0IHQ9MDt0PHRoaXMuZmFjZXMubGVuZ3RoO3QrKyl7Zm9yKGxldCBuPTA7bjx0aGlzLmZhY2VzW3RdLmxlbmd0aDtuKyspaWYoIXRoaXMudmVydGljZXNbdGhpcy5mYWNlc1t0XVtuXV0pdGhyb3cgbmV3IEVycm9yKGBWZXJ0ZXggJHt0aGlzLmZhY2VzW3RdW25dfSBub3QgZm91bmQhYCk7Y29uc3QgZT10aGlzLmZhY2VOb3JtYWxzW3RdfHxuZXcgYzt0aGlzLmdldEZhY2VOb3JtYWwodCxlKSxlLm5lZ2F0ZShlKSx0aGlzLmZhY2VOb3JtYWxzW3RdPWU7Y29uc3Qgcz10aGlzLnZlcnRpY2VzW3RoaXMuZmFjZXNbdF1bMF1dO2lmKGUuZG90KHMpPDApe2NvbnNvbGUuZXJyb3IoYC5mYWNlTm9ybWFsc1ske3R9XSA9IFZlYzMoJHtlLnRvU3RyaW5nKCl9KSBsb29rcyBsaWtlIGl0IHBvaW50cyBpbnRvIHRoZSBzaGFwZT8gVGhlIHZlcnRpY2VzIGZvbGxvdy4gTWFrZSBzdXJlIHRoZXkgYXJlIG9yZGVyZWQgQ0NXIGFyb3VuZCB0aGUgbm9ybWFsLCB1c2luZyB0aGUgcmlnaHQgaGFuZCBydWxlLmApO2ZvcihsZXQgbj0wO248dGhpcy5mYWNlc1t0XS5sZW5ndGg7bisrKWNvbnNvbGUud2FybihgLnZlcnRpY2VzWyR7dGhpcy5mYWNlc1t0XVtuXX1dID0gVmVjMygke3RoaXMudmVydGljZXNbdGhpcy5mYWNlc1t0XVtuXV0udG9TdHJpbmcoKX0pYCl9fX1nZXRGYWNlTm9ybWFsKHQsZSl7Y29uc3Qgcz10aGlzLmZhY2VzW3RdLG49dGhpcy52ZXJ0aWNlc1tzWzBdXSxpPXRoaXMudmVydGljZXNbc1sxXV0sbz10aGlzLnZlcnRpY2VzW3NbMl1dO2x0LmNvbXB1dGVOb3JtYWwobixpLG8sZSl9c3RhdGljIGNvbXB1dGVOb3JtYWwodCxlLHMsbil7Y29uc3QgaT1uZXcgYyxvPW5ldyBjO2UudnN1Yih0LG8pLHMudnN1YihlLGkpLGkuY3Jvc3MobyxuKSxuLmlzWmVybygpfHxuLm5vcm1hbGl6ZSgpfWNsaXBBZ2FpbnN0SHVsbCh0LGUscyxuLGksbyxyLGwsYSl7Y29uc3QgdT1uZXcgYztsZXQgZD0tMSxoPS1OdW1iZXIuTUFYX1ZBTFVFO2ZvcihsZXQgZj0wO2Y8cy5mYWNlcy5sZW5ndGg7ZisrKXt1LmNvcHkocy5mYWNlTm9ybWFsc1tmXSksaS52bXVsdCh1LHUpO2NvbnN0IHk9dS5kb3Qobyk7eT5oJiYoaD15LGQ9Zil9Y29uc3QgcD1bXTtmb3IobGV0IGY9MDtmPHMuZmFjZXNbZF0ubGVuZ3RoO2YrKyl7Y29uc3QgeT1zLnZlcnRpY2VzW3MuZmFjZXNbZF1bZl1dLG09bmV3IGM7bS5jb3B5KHkpLGkudm11bHQobSxtKSxuLnZhZGQobSxtKSxwLnB1c2gobSl9ZD49MCYmdGhpcy5jbGlwRmFjZUFnYWluc3RIdWxsKG8sdCxlLHAscixsLGEpfWZpbmRTZXBhcmF0aW5nQXhpcyh0LGUscyxuLGksbyxyLGwpe2NvbnN0IGE9bmV3IGMsdT1uZXcgYyxkPW5ldyBjLGg9bmV3IGMscD1uZXcgYyxmPW5ldyBjO2xldCB5PU51bWJlci5NQVhfVkFMVUU7Y29uc3QgbT10aGlzO2lmKG0udW5pcXVlQXhlcylmb3IobGV0IHc9MDt3IT09bS51bmlxdWVBeGVzLmxlbmd0aDt3Kyspe3Mudm11bHQobS51bmlxdWVBeGVzW3ddLGEpO2NvbnN0IHY9bS50ZXN0U2VwQXhpcyhhLHQsZSxzLG4saSk7aWYodj09PSExKXJldHVybiExO3Y8eSYmKHk9dixvLmNvcHkoYSkpfWVsc2V7Y29uc3Qgdz1yP3IubGVuZ3RoOm0uZmFjZXMubGVuZ3RoO2ZvcihsZXQgdj0wO3Y8dzt2Kyspe2NvbnN0IHg9cj9yW3ZdOnY7YS5jb3B5KG0uZmFjZU5vcm1hbHNbeF0pLHMudm11bHQoYSxhKTtjb25zdCBnPW0udGVzdFNlcEF4aXMoYSx0LGUscyxuLGkpO2lmKGc9PT0hMSlyZXR1cm4hMTtnPHkmJih5PWcsby5jb3B5KGEpKX19aWYodC51bmlxdWVBeGVzKWZvcihsZXQgdz0wO3chPT10LnVuaXF1ZUF4ZXMubGVuZ3RoO3crKyl7aS52bXVsdCh0LnVuaXF1ZUF4ZXNbd10sdSk7Y29uc3Qgdj1tLnRlc3RTZXBBeGlzKHUsdCxlLHMsbixpKTtpZih2PT09ITEpcmV0dXJuITE7djx5JiYoeT12LG8uY29weSh1KSl9ZWxzZXtjb25zdCB3PWw/bC5sZW5ndGg6dC5mYWNlcy5sZW5ndGg7Zm9yKGxldCB2PTA7djx3O3YrKyl7Y29uc3QgeD1sP2xbdl06djt1LmNvcHkodC5mYWNlTm9ybWFsc1t4XSksaS52bXVsdCh1LHUpO2NvbnN0IGc9bS50ZXN0U2VwQXhpcyh1LHQsZSxzLG4saSk7aWYoZz09PSExKXJldHVybiExO2c8eSYmKHk9ZyxvLmNvcHkodSkpfX1mb3IobGV0IHc9MDt3IT09bS51bmlxdWVFZGdlcy5sZW5ndGg7dysrKXtzLnZtdWx0KG0udW5pcXVlRWRnZXNbd10saCk7Zm9yKGxldCB2PTA7diE9PXQudW5pcXVlRWRnZXMubGVuZ3RoO3YrKylpZihpLnZtdWx0KHQudW5pcXVlRWRnZXNbdl0scCksaC5jcm9zcyhwLGYpLCFmLmFsbW9zdFplcm8oKSl7Zi5ub3JtYWxpemUoKTtjb25zdCB4PW0udGVzdFNlcEF4aXMoZix0LGUscyxuLGkpO2lmKHg9PT0hMSlyZXR1cm4hMTt4PHkmJih5PXgsby5jb3B5KGYpKX19cmV0dXJuIG4udnN1YihlLGQpLGQuZG90KG8pPjAmJm8ubmVnYXRlKG8pLCEwfXRlc3RTZXBBeGlzKHQsZSxzLG4saSxvKXtjb25zdCByPXRoaXM7bHQucHJvamVjdChyLHQscyxuLE10KSxsdC5wcm9qZWN0KGUsdCxpLG8sRnQpO2NvbnN0IGw9TXRbMF0sYT1NdFsxXSx1PUZ0WzBdLGQ9RnRbMV07aWYobDxkfHx1PGEpcmV0dXJuITE7Y29uc3QgaD1sLWQscD11LWE7cmV0dXJuIGg8cD9oOnB9Y2FsY3VsYXRlTG9jYWxJbmVydGlhKHQsZSl7Y29uc3Qgcz1uZXcgYyxuPW5ldyBjO3RoaXMuY29tcHV0ZUxvY2FsQUFCQihuLHMpO2NvbnN0IGk9cy54LW4ueCxvPXMueS1uLnkscj1zLnotbi56O2UueD0xLzEyKnQqKDIqbyoyKm8rMipyKjIqciksZS55PTEvMTIqdCooMippKjIqaSsyKnIqMipyKSxlLno9MS8xMip0KigyKm8qMipvKzIqaSoyKmkpfWdldFBsYW5lQ29uc3RhbnRPZkZhY2UodCl7Y29uc3QgZT10aGlzLmZhY2VzW3RdLHM9dGhpcy5mYWNlTm9ybWFsc1t0XSxuPXRoaXMudmVydGljZXNbZVswXV07cmV0dXJuLXMuZG90KG4pfWNsaXBGYWNlQWdhaW5zdEh1bGwodCxlLHMsbixpLG8scil7Y29uc3QgbD1uZXcgYyxhPW5ldyBjLHU9bmV3IGMsZD1uZXcgYyxoPW5ldyBjLHA9bmV3IGMsZj1uZXcgYyx5PW5ldyBjLG09dGhpcyx3PVtdLHY9bix4PXc7bGV0IGc9LTEsRT1OdW1iZXIuTUFYX1ZBTFVFO2ZvcihsZXQgQj0wO0I8bS5mYWNlcy5sZW5ndGg7QisrKXtsLmNvcHkobS5mYWNlTm9ybWFsc1tCXSkscy52bXVsdChsLGwpO2NvbnN0IHE9bC5kb3QodCk7cTxFJiYoRT1xLGc9Qil9aWYoZzwwKXJldHVybjtjb25zdCBTPW0uZmFjZXNbZ107Uy5jb25uZWN0ZWRGYWNlcz1bXTtmb3IobGV0IEI9MDtCPG0uZmFjZXMubGVuZ3RoO0IrKylmb3IobGV0IHE9MDtxPG0uZmFjZXNbQl0ubGVuZ3RoO3ErKylTLmluZGV4T2YobS5mYWNlc1tCXVtxXSkhPT0tMSYmQiE9PWcmJlMuY29ubmVjdGVkRmFjZXMuaW5kZXhPZihCKT09PS0xJiZTLmNvbm5lY3RlZEZhY2VzLnB1c2goQik7Y29uc3QgRj1TLmxlbmd0aDtmb3IobGV0IEI9MDtCPEY7QisrKXtjb25zdCBxPW0udmVydGljZXNbU1tCXV0sTD1tLnZlcnRpY2VzW1NbKEIrMSklRl1dO3EudnN1YihMLGEpLHUuY29weShhKSxzLnZtdWx0KHUsdSksZS52YWRkKHUsdSksZC5jb3B5KHRoaXMuZmFjZU5vcm1hbHNbZ10pLHMudm11bHQoZCxkKSxlLnZhZGQoZCxkKSx1LmNyb3NzKGQsaCksaC5uZWdhdGUoaCkscC5jb3B5KHEpLHMudm11bHQocCxwKSxlLnZhZGQocCxwKTtjb25zdCBiPVMuY29ubmVjdGVkRmFjZXNbQl07Zi5jb3B5KHRoaXMuZmFjZU5vcm1hbHNbYl0pO2NvbnN0IE49dGhpcy5nZXRQbGFuZUNvbnN0YW50T2ZGYWNlKGIpO3kuY29weShmKSxzLnZtdWx0KHkseSk7Y29uc3QgQT1OLXkuZG90KGUpO2Zvcih0aGlzLmNsaXBGYWNlQWdhaW5zdFBsYW5lKHYseCx5LEEpO3YubGVuZ3RoOyl2LnNoaWZ0KCk7Zm9yKDt4Lmxlbmd0aDspdi5wdXNoKHguc2hpZnQoKSl9Zi5jb3B5KHRoaXMuZmFjZU5vcm1hbHNbZ10pO2NvbnN0IFA9dGhpcy5nZXRQbGFuZUNvbnN0YW50T2ZGYWNlKGcpO3kuY29weShmKSxzLnZtdWx0KHkseSk7Y29uc3QgUj1QLXkuZG90KGUpO2ZvcihsZXQgQj0wO0I8di5sZW5ndGg7QisrKXtsZXQgcT15LmRvdCh2W0JdKStSO2lmKHE8PWkmJihjb25zb2xlLmxvZyhgY2xhbXBlZDogZGVwdGg9JHtxfSB0byBtaW5EaXN0PSR7aX1gKSxxPWkpLHE8PW8pe2NvbnN0IEw9dltCXTtpZihxPD0xZS02KXtjb25zdCBiPXtwb2ludDpMLG5vcm1hbDp5LGRlcHRoOnF9O3IucHVzaChiKX19fX1jbGlwRmFjZUFnYWluc3RQbGFuZSh0LGUscyxuKXtsZXQgaSxvO2NvbnN0IHI9dC5sZW5ndGg7aWYocjwyKXJldHVybiBlO2xldCBsPXRbdC5sZW5ndGgtMV0sYT10WzBdO2k9cy5kb3QobCkrbjtmb3IobGV0IHU9MDt1PHI7dSsrKXtpZihhPXRbdV0sbz1zLmRvdChhKStuLGk8MClpZihvPDApe2NvbnN0IGQ9bmV3IGM7ZC5jb3B5KGEpLGUucHVzaChkKX1lbHNle2NvbnN0IGQ9bmV3IGM7bC5sZXJwKGEsaS8oaS1vKSxkKSxlLnB1c2goZCl9ZWxzZSBpZihvPDApe2NvbnN0IGQ9bmV3IGM7bC5sZXJwKGEsaS8oaS1vKSxkKSxlLnB1c2goZCksZS5wdXNoKGEpfWw9YSxpPW99cmV0dXJuIGV9Y29tcHV0ZVdvcmxkVmVydGljZXModCxlKXtmb3IoO3RoaXMud29ybGRWZXJ0aWNlcy5sZW5ndGg8dGhpcy52ZXJ0aWNlcy5sZW5ndGg7KXRoaXMud29ybGRWZXJ0aWNlcy5wdXNoKG5ldyBjKTtjb25zdCBzPXRoaXMudmVydGljZXMsbj10aGlzLndvcmxkVmVydGljZXM7Zm9yKGxldCBpPTA7aSE9PXRoaXMudmVydGljZXMubGVuZ3RoO2krKyllLnZtdWx0KHNbaV0sbltpXSksdC52YWRkKG5baV0sbltpXSk7dGhpcy53b3JsZFZlcnRpY2VzTmVlZHNVcGRhdGU9ITF9Y29tcHV0ZUxvY2FsQUFCQih0LGUpe2NvbnN0IHM9dGhpcy52ZXJ0aWNlczt0LnNldChOdW1iZXIuTUFYX1ZBTFVFLE51bWJlci5NQVhfVkFMVUUsTnVtYmVyLk1BWF9WQUxVRSksZS5zZXQoLU51bWJlci5NQVhfVkFMVUUsLU51bWJlci5NQVhfVkFMVUUsLU51bWJlci5NQVhfVkFMVUUpO2ZvcihsZXQgbj0wO248dGhpcy52ZXJ0aWNlcy5sZW5ndGg7bisrKXtjb25zdCBpPXNbbl07aS54PHQueD90Lng9aS54OmkueD5lLngmJihlLng9aS54KSxpLnk8dC55P3QueT1pLnk6aS55PmUueSYmKGUueT1pLnkpLGkuejx0Lno/dC56PWkuejppLno+ZS56JiYoZS56PWkueil9fWNvbXB1dGVXb3JsZEZhY2VOb3JtYWxzKHQpe2NvbnN0IGU9dGhpcy5mYWNlTm9ybWFscy5sZW5ndGg7Zm9yKDt0aGlzLndvcmxkRmFjZU5vcm1hbHMubGVuZ3RoPGU7KXRoaXMud29ybGRGYWNlTm9ybWFscy5wdXNoKG5ldyBjKTtjb25zdCBzPXRoaXMuZmFjZU5vcm1hbHMsbj10aGlzLndvcmxkRmFjZU5vcm1hbHM7Zm9yKGxldCBpPTA7aSE9PWU7aSsrKXQudm11bHQoc1tpXSxuW2ldKTt0aGlzLndvcmxkRmFjZU5vcm1hbHNOZWVkc1VwZGF0ZT0hMX11cGRhdGVCb3VuZGluZ1NwaGVyZVJhZGl1cygpe2xldCB0PTA7Y29uc3QgZT10aGlzLnZlcnRpY2VzO2ZvcihsZXQgcz0wO3MhPT1lLmxlbmd0aDtzKyspe2NvbnN0IG49ZVtzXS5sZW5ndGhTcXVhcmVkKCk7bj50JiYodD1uKX10aGlzLmJvdW5kaW5nU3BoZXJlUmFkaXVzPU1hdGguc3FydCh0KX1jYWxjdWxhdGVXb3JsZEFBQkIodCxlLHMsbil7Y29uc3QgaT10aGlzLnZlcnRpY2VzO2xldCBvLHIsbCxhLHUsZCxoPW5ldyBjO2ZvcihsZXQgcD0wO3A8aS5sZW5ndGg7cCsrKXtoLmNvcHkoaVtwXSksZS52bXVsdChoLGgpLHQudmFkZChoLGgpO2NvbnN0IGY9aDsobz09PXZvaWQgMHx8Zi54PG8pJiYobz1mLngpLChhPT09dm9pZCAwfHxmLng+YSkmJihhPWYueCksKHI9PT12b2lkIDB8fGYueTxyKSYmKHI9Zi55KSwodT09PXZvaWQgMHx8Zi55PnUpJiYodT1mLnkpLChsPT09dm9pZCAwfHxmLno8bCkmJihsPWYueiksKGQ9PT12b2lkIDB8fGYuej5kKSYmKGQ9Zi56KX1zLnNldChvLHIsbCksbi5zZXQoYSx1LGQpfXZvbHVtZSgpe3JldHVybiA0Kk1hdGguUEkqdGhpcy5ib3VuZGluZ1NwaGVyZVJhZGl1cy8zfWdldEF2ZXJhZ2VQb2ludExvY2FsKHQpe3Q9PT12b2lkIDAmJih0PW5ldyBjKTtjb25zdCBlPXRoaXMudmVydGljZXM7Zm9yKGxldCBzPTA7czxlLmxlbmd0aDtzKyspdC52YWRkKGVbc10sdCk7cmV0dXJuIHQuc2NhbGUoMS9lLmxlbmd0aCx0KSx0fXRyYW5zZm9ybUFsbFBvaW50cyh0LGUpe2NvbnN0IHM9dGhpcy52ZXJ0aWNlcy5sZW5ndGgsbj10aGlzLnZlcnRpY2VzO2lmKGUpe2ZvcihsZXQgaT0wO2k8cztpKyspe2NvbnN0IG89bltpXTtlLnZtdWx0KG8sbyl9Zm9yKGxldCBpPTA7aTx0aGlzLmZhY2VOb3JtYWxzLmxlbmd0aDtpKyspe2NvbnN0IG89dGhpcy5mYWNlTm9ybWFsc1tpXTtlLnZtdWx0KG8sbyl9fWlmKHQpZm9yKGxldCBpPTA7aTxzO2krKyl7Y29uc3Qgbz1uW2ldO28udmFkZCh0LG8pfX1wb2ludElzSW5zaWRlKHQpe2NvbnN0IGU9dGhpcy52ZXJ0aWNlcyxzPXRoaXMuZmFjZXMsbj10aGlzLmZhY2VOb3JtYWxzLGk9bmV3IGM7dGhpcy5nZXRBdmVyYWdlUG9pbnRMb2NhbChpKTtmb3IobGV0IG89MDtvPHRoaXMuZmFjZXMubGVuZ3RoO28rKyl7bGV0IHI9bltvXTtjb25zdCBsPWVbc1tvXVswXV0sYT1uZXcgYzt0LnZzdWIobCxhKTtjb25zdCB1PXIuZG90KGEpLGQ9bmV3IGM7aS52c3ViKGwsZCk7Y29uc3QgaD1yLmRvdChkKTtpZih1PDAmJmg+MHx8dT4wJiZoPDApcmV0dXJuITF9cmV0dXJuLTF9c3RhdGljIHByb2plY3QodCxlLHMsbixpKXtjb25zdCBvPXQudmVydGljZXMubGVuZ3RoLHI9emU7bGV0IGw9MCxhPTA7Y29uc3QgdT1DZSxkPXQudmVydGljZXM7dS5zZXRaZXJvKCksay52ZWN0b3JUb0xvY2FsRnJhbWUocyxuLGUsciksay5wb2ludFRvTG9jYWxGcmFtZShzLG4sdSx1KTtjb25zdCBoPXUuZG90KHIpO2E9bD1kWzBdLmRvdChyKTtmb3IobGV0IHA9MTtwPG87cCsrKXtjb25zdCBmPWRbcF0uZG90KHIpO2Y+bCYmKGw9ZiksZjxhJiYoYT1mKX1pZihhLT1oLGwtPWgsYT5sKXtjb25zdCBwPWE7YT1sLGw9cH1pWzBdPWwsaVsxXT1hfX1jb25zdCBNdD1bXSxGdD1bXTtuZXcgYztjb25zdCB6ZT1uZXcgYyxDZT1uZXcgYztjbGFzcyB4dCBleHRlbmRzIE17Y29uc3RydWN0b3IodCl7c3VwZXIoe3R5cGU6TS50eXBlcy5CT1h9KSx0aGlzLmhhbGZFeHRlbnRzPXQsdGhpcy5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb249bnVsbCx0aGlzLnVwZGF0ZUNvbnZleFBvbHloZWRyb25SZXByZXNlbnRhdGlvbigpLHRoaXMudXBkYXRlQm91bmRpbmdTcGhlcmVSYWRpdXMoKX11cGRhdGVDb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24oKXtjb25zdCB0PXRoaXMuaGFsZkV4dGVudHMueCxlPXRoaXMuaGFsZkV4dGVudHMueSxzPXRoaXMuaGFsZkV4dGVudHMueixuPWMsaT1bbmV3IG4oLXQsLWUsLXMpLG5ldyBuKHQsLWUsLXMpLG5ldyBuKHQsZSwtcyksbmV3IG4oLXQsZSwtcyksbmV3IG4oLXQsLWUscyksbmV3IG4odCwtZSxzKSxuZXcgbih0LGUscyksbmV3IG4oLXQsZSxzKV0sbz1bWzMsMiwxLDBdLFs0LDUsNiw3XSxbNSw0LDAsMV0sWzIsMyw3LDZdLFswLDQsNywzXSxbMSwyLDYsNV1dLHI9W25ldyBuKDAsMCwxKSxuZXcgbigwLDEsMCksbmV3IG4oMSwwLDApXSxsPW5ldyBsdCh7dmVydGljZXM6aSxmYWNlczpvLGF4ZXM6cn0pO3RoaXMuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uPWwsbC5tYXRlcmlhbD10aGlzLm1hdGVyaWFsfWNhbGN1bGF0ZUxvY2FsSW5lcnRpYSh0LGUpe3JldHVybiBlPT09dm9pZCAwJiYoZT1uZXcgYykseHQuY2FsY3VsYXRlSW5lcnRpYSh0aGlzLmhhbGZFeHRlbnRzLHQsZSksZX1zdGF0aWMgY2FsY3VsYXRlSW5lcnRpYSh0LGUscyl7Y29uc3Qgbj10O3MueD0xLzEyKmUqKDIqbi55KjIqbi55KzIqbi56KjIqbi56KSxzLnk9MS8xMiplKigyKm4ueCoyKm4ueCsyKm4ueioyKm4ueikscy56PTEvMTIqZSooMipuLnkqMipuLnkrMipuLngqMipuLngpfWdldFNpZGVOb3JtYWxzKHQsZSl7Y29uc3Qgcz10LG49dGhpcy5oYWxmRXh0ZW50cztpZihzWzBdLnNldChuLngsMCwwKSxzWzFdLnNldCgwLG4ueSwwKSxzWzJdLnNldCgwLDAsbi56KSxzWzNdLnNldCgtbi54LDAsMCksc1s0XS5zZXQoMCwtbi55LDApLHNbNV0uc2V0KDAsMCwtbi56KSxlIT09dm9pZCAwKWZvcihsZXQgaT0wO2khPT1zLmxlbmd0aDtpKyspZS52bXVsdChzW2ldLHNbaV0pO3JldHVybiBzfXZvbHVtZSgpe3JldHVybiA4KnRoaXMuaGFsZkV4dGVudHMueCp0aGlzLmhhbGZFeHRlbnRzLnkqdGhpcy5oYWxmRXh0ZW50cy56fXVwZGF0ZUJvdW5kaW5nU3BoZXJlUmFkaXVzKCl7dGhpcy5ib3VuZGluZ1NwaGVyZVJhZGl1cz10aGlzLmhhbGZFeHRlbnRzLmxlbmd0aCgpfWZvckVhY2hXb3JsZENvcm5lcih0LGUscyl7Y29uc3Qgbj10aGlzLmhhbGZFeHRlbnRzLGk9W1tuLngsbi55LG4uel0sWy1uLngsbi55LG4uel0sWy1uLngsLW4ueSxuLnpdLFstbi54LC1uLnksLW4uel0sW24ueCwtbi55LC1uLnpdLFtuLngsbi55LC1uLnpdLFstbi54LG4ueSwtbi56XSxbbi54LC1uLnksbi56XV07Zm9yKGxldCBvPTA7bzxpLmxlbmd0aDtvKyspb3Quc2V0KGlbb11bMF0saVtvXVsxXSxpW29dWzJdKSxlLnZtdWx0KG90LG90KSx0LnZhZGQob3Qsb3QpLHMob3QueCxvdC55LG90LnopfWNhbGN1bGF0ZVdvcmxkQUFCQih0LGUscyxuKXtjb25zdCBpPXRoaXMuaGFsZkV4dGVudHM7WlswXS5zZXQoaS54LGkueSxpLnopLFpbMV0uc2V0KC1pLngsaS55LGkueiksWlsyXS5zZXQoLWkueCwtaS55LGkueiksWlszXS5zZXQoLWkueCwtaS55LC1pLnopLFpbNF0uc2V0KGkueCwtaS55LC1pLnopLFpbNV0uc2V0KGkueCxpLnksLWkueiksWls2XS5zZXQoLWkueCxpLnksLWkueiksWls3XS5zZXQoaS54LC1pLnksaS56KTtjb25zdCBvPVpbMF07ZS52bXVsdChvLG8pLHQudmFkZChvLG8pLG4uY29weShvKSxzLmNvcHkobyk7Zm9yKGxldCByPTE7cjw4O3IrKyl7Y29uc3QgbD1aW3JdO2Uudm11bHQobCxsKSx0LnZhZGQobCxsKTtjb25zdCBhPWwueCx1PWwueSxkPWwuejthPm4ueCYmKG4ueD1hKSx1Pm4ueSYmKG4ueT11KSxkPm4ueiYmKG4uej1kKSxhPHMueCYmKHMueD1hKSx1PHMueSYmKHMueT11KSxkPHMueiYmKHMuej1kKX19fWNvbnN0IG90PW5ldyBjLFo9W25ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjXSxUdD17RFlOQU1JQzoxLFNUQVRJQzoyLEtJTkVNQVRJQzo0fSxCdD17QVdBS0U6MCxTTEVFUFk6MSxTTEVFUElORzoyfTtjbGFzcyBUIGV4dGVuZHMgR3R7Y29uc3RydWN0b3IodCl7dD09PXZvaWQgMCYmKHQ9e30pLHN1cGVyKCksdGhpcy5pZD1ULmlkQ291bnRlcisrLHRoaXMuaW5kZXg9LTEsdGhpcy53b3JsZD1udWxsLHRoaXMudmxhbWJkYT1uZXcgYyx0aGlzLmNvbGxpc2lvbkZpbHRlckdyb3VwPXR5cGVvZiB0LmNvbGxpc2lvbkZpbHRlckdyb3VwPT0ibnVtYmVyIj90LmNvbGxpc2lvbkZpbHRlckdyb3VwOjEsdGhpcy5jb2xsaXNpb25GaWx0ZXJNYXNrPXR5cGVvZiB0LmNvbGxpc2lvbkZpbHRlck1hc2s9PSJudW1iZXIiP3QuY29sbGlzaW9uRmlsdGVyTWFzazotMSx0aGlzLmNvbGxpc2lvblJlc3BvbnNlPXR5cGVvZiB0LmNvbGxpc2lvblJlc3BvbnNlPT0iYm9vbGVhbiI/dC5jb2xsaXNpb25SZXNwb25zZTohMCx0aGlzLnBvc2l0aW9uPW5ldyBjLHRoaXMucHJldmlvdXNQb3NpdGlvbj1uZXcgYyx0aGlzLmludGVycG9sYXRlZFBvc2l0aW9uPW5ldyBjLHRoaXMuaW5pdFBvc2l0aW9uPW5ldyBjLHQucG9zaXRpb24mJih0aGlzLnBvc2l0aW9uLmNvcHkodC5wb3NpdGlvbiksdGhpcy5wcmV2aW91c1Bvc2l0aW9uLmNvcHkodC5wb3NpdGlvbiksdGhpcy5pbnRlcnBvbGF0ZWRQb3NpdGlvbi5jb3B5KHQucG9zaXRpb24pLHRoaXMuaW5pdFBvc2l0aW9uLmNvcHkodC5wb3NpdGlvbikpLHRoaXMudmVsb2NpdHk9bmV3IGMsdC52ZWxvY2l0eSYmdGhpcy52ZWxvY2l0eS5jb3B5KHQudmVsb2NpdHkpLHRoaXMuaW5pdFZlbG9jaXR5PW5ldyBjLHRoaXMuZm9yY2U9bmV3IGM7Y29uc3QgZT10eXBlb2YgdC5tYXNzPT0ibnVtYmVyIj90Lm1hc3M6MDt0aGlzLm1hc3M9ZSx0aGlzLmludk1hc3M9ZT4wPzEvZTowLHRoaXMubWF0ZXJpYWw9dC5tYXRlcmlhbHx8bnVsbCx0aGlzLmxpbmVhckRhbXBpbmc9dHlwZW9mIHQubGluZWFyRGFtcGluZz09Im51bWJlciI/dC5saW5lYXJEYW1waW5nOi4wMSx0aGlzLnR5cGU9ZTw9MD9ULlNUQVRJQzpULkRZTkFNSUMsdHlwZW9mIHQudHlwZT09dHlwZW9mIFQuU1RBVElDJiYodGhpcy50eXBlPXQudHlwZSksdGhpcy5hbGxvd1NsZWVwPXR5cGVvZiB0LmFsbG93U2xlZXA8InUiP3QuYWxsb3dTbGVlcDohMCx0aGlzLnNsZWVwU3RhdGU9VC5BV0FLRSx0aGlzLnNsZWVwU3BlZWRMaW1pdD10eXBlb2YgdC5zbGVlcFNwZWVkTGltaXQ8InUiP3Quc2xlZXBTcGVlZExpbWl0Oi4xLHRoaXMuc2xlZXBUaW1lTGltaXQ9dHlwZW9mIHQuc2xlZXBUaW1lTGltaXQ8InUiP3Quc2xlZXBUaW1lTGltaXQ6MSx0aGlzLnRpbWVMYXN0U2xlZXB5PTAsdGhpcy53YWtlVXBBZnRlck5hcnJvd3BoYXNlPSExLHRoaXMudG9ycXVlPW5ldyBjLHRoaXMucXVhdGVybmlvbj1uZXcgaix0aGlzLmluaXRRdWF0ZXJuaW9uPW5ldyBqLHRoaXMucHJldmlvdXNRdWF0ZXJuaW9uPW5ldyBqLHRoaXMuaW50ZXJwb2xhdGVkUXVhdGVybmlvbj1uZXcgaix0LnF1YXRlcm5pb24mJih0aGlzLnF1YXRlcm5pb24uY29weSh0LnF1YXRlcm5pb24pLHRoaXMuaW5pdFF1YXRlcm5pb24uY29weSh0LnF1YXRlcm5pb24pLHRoaXMucHJldmlvdXNRdWF0ZXJuaW9uLmNvcHkodC5xdWF0ZXJuaW9uKSx0aGlzLmludGVycG9sYXRlZFF1YXRlcm5pb24uY29weSh0LnF1YXRlcm5pb24pKSx0aGlzLmFuZ3VsYXJWZWxvY2l0eT1uZXcgYyx0LmFuZ3VsYXJWZWxvY2l0eSYmdGhpcy5hbmd1bGFyVmVsb2NpdHkuY29weSh0LmFuZ3VsYXJWZWxvY2l0eSksdGhpcy5pbml0QW5ndWxhclZlbG9jaXR5PW5ldyBjLHRoaXMuc2hhcGVzPVtdLHRoaXMuc2hhcGVPZmZzZXRzPVtdLHRoaXMuc2hhcGVPcmllbnRhdGlvbnM9W10sdGhpcy5pbmVydGlhPW5ldyBjLHRoaXMuaW52SW5lcnRpYT1uZXcgYyx0aGlzLmludkluZXJ0aWFXb3JsZD1uZXcgJCx0aGlzLmludk1hc3NTb2x2ZT0wLHRoaXMuaW52SW5lcnRpYVNvbHZlPW5ldyBjLHRoaXMuaW52SW5lcnRpYVdvcmxkU29sdmU9bmV3ICQsdGhpcy5maXhlZFJvdGF0aW9uPXR5cGVvZiB0LmZpeGVkUm90YXRpb248InUiP3QuZml4ZWRSb3RhdGlvbjohMSx0aGlzLmFuZ3VsYXJEYW1waW5nPXR5cGVvZiB0LmFuZ3VsYXJEYW1waW5nPCJ1Ij90LmFuZ3VsYXJEYW1waW5nOi4wMSx0aGlzLmxpbmVhckZhY3Rvcj1uZXcgYygxLDEsMSksdC5saW5lYXJGYWN0b3ImJnRoaXMubGluZWFyRmFjdG9yLmNvcHkodC5saW5lYXJGYWN0b3IpLHRoaXMuYW5ndWxhckZhY3Rvcj1uZXcgYygxLDEsMSksdC5hbmd1bGFyRmFjdG9yJiZ0aGlzLmFuZ3VsYXJGYWN0b3IuY29weSh0LmFuZ3VsYXJGYWN0b3IpLHRoaXMuYWFiYj1uZXcgWCx0aGlzLmFhYmJOZWVkc1VwZGF0ZT0hMCx0aGlzLmJvdW5kaW5nUmFkaXVzPTAsdGhpcy53bGFtYmRhPW5ldyBjLHRoaXMuaXNUcmlnZ2VyPSEhdC5pc1RyaWdnZXIsdC5zaGFwZSYmdGhpcy5hZGRTaGFwZSh0LnNoYXBlKSx0aGlzLnVwZGF0ZU1hc3NQcm9wZXJ0aWVzKCl9d2FrZVVwKCl7Y29uc3QgdD10aGlzLnNsZWVwU3RhdGU7dGhpcy5zbGVlcFN0YXRlPVQuQVdBS0UsdGhpcy53YWtlVXBBZnRlck5hcnJvd3BoYXNlPSExLHQ9PT1ULlNMRUVQSU5HJiZ0aGlzLmRpc3BhdGNoRXZlbnQoVC53YWtldXBFdmVudCl9c2xlZXAoKXt0aGlzLnNsZWVwU3RhdGU9VC5TTEVFUElORyx0aGlzLnZlbG9jaXR5LnNldCgwLDAsMCksdGhpcy5hbmd1bGFyVmVsb2NpdHkuc2V0KDAsMCwwKSx0aGlzLndha2VVcEFmdGVyTmFycm93cGhhc2U9ITF9c2xlZXBUaWNrKHQpe2lmKHRoaXMuYWxsb3dTbGVlcCl7Y29uc3QgZT10aGlzLnNsZWVwU3RhdGUscz10aGlzLnZlbG9jaXR5Lmxlbmd0aFNxdWFyZWQoKSt0aGlzLmFuZ3VsYXJWZWxvY2l0eS5sZW5ndGhTcXVhcmVkKCksbj10aGlzLnNsZWVwU3BlZWRMaW1pdCoqMjtlPT09VC5BV0FLRSYmczxuPyh0aGlzLnNsZWVwU3RhdGU9VC5TTEVFUFksdGhpcy50aW1lTGFzdFNsZWVweT10LHRoaXMuZGlzcGF0Y2hFdmVudChULnNsZWVweUV2ZW50KSk6ZT09PVQuU0xFRVBZJiZzPm4/dGhpcy53YWtlVXAoKTplPT09VC5TTEVFUFkmJnQtdGhpcy50aW1lTGFzdFNsZWVweT50aGlzLnNsZWVwVGltZUxpbWl0JiYodGhpcy5zbGVlcCgpLHRoaXMuZGlzcGF0Y2hFdmVudChULnNsZWVwRXZlbnQpKX19dXBkYXRlU29sdmVNYXNzUHJvcGVydGllcygpe3RoaXMuc2xlZXBTdGF0ZT09PVQuU0xFRVBJTkd8fHRoaXMudHlwZT09PVQuS0lORU1BVElDPyh0aGlzLmludk1hc3NTb2x2ZT0wLHRoaXMuaW52SW5lcnRpYVNvbHZlLnNldFplcm8oKSx0aGlzLmludkluZXJ0aWFXb3JsZFNvbHZlLnNldFplcm8oKSk6KHRoaXMuaW52TWFzc1NvbHZlPXRoaXMuaW52TWFzcyx0aGlzLmludkluZXJ0aWFTb2x2ZS5jb3B5KHRoaXMuaW52SW5lcnRpYSksdGhpcy5pbnZJbmVydGlhV29ybGRTb2x2ZS5jb3B5KHRoaXMuaW52SW5lcnRpYVdvcmxkKSl9cG9pbnRUb0xvY2FsRnJhbWUodCxlKXtyZXR1cm4gZT09PXZvaWQgMCYmKGU9bmV3IGMpLHQudnN1Yih0aGlzLnBvc2l0aW9uLGUpLHRoaXMucXVhdGVybmlvbi5jb25qdWdhdGUoKS52bXVsdChlLGUpLGV9dmVjdG9yVG9Mb2NhbEZyYW1lKHQsZSl7cmV0dXJuIGU9PT12b2lkIDAmJihlPW5ldyBjKSx0aGlzLnF1YXRlcm5pb24uY29uanVnYXRlKCkudm11bHQodCxlKSxlfXBvaW50VG9Xb3JsZEZyYW1lKHQsZSl7cmV0dXJuIGU9PT12b2lkIDAmJihlPW5ldyBjKSx0aGlzLnF1YXRlcm5pb24udm11bHQodCxlKSxlLnZhZGQodGhpcy5wb3NpdGlvbixlKSxlfXZlY3RvclRvV29ybGRGcmFtZSh0LGUpe3JldHVybiBlPT09dm9pZCAwJiYoZT1uZXcgYyksdGhpcy5xdWF0ZXJuaW9uLnZtdWx0KHQsZSksZX1hZGRTaGFwZSh0LGUscyl7Y29uc3Qgbj1uZXcgYyxpPW5ldyBqO3JldHVybiBlJiZuLmNvcHkoZSkscyYmaS5jb3B5KHMpLHRoaXMuc2hhcGVzLnB1c2godCksdGhpcy5zaGFwZU9mZnNldHMucHVzaChuKSx0aGlzLnNoYXBlT3JpZW50YXRpb25zLnB1c2goaSksdGhpcy51cGRhdGVNYXNzUHJvcGVydGllcygpLHRoaXMudXBkYXRlQm91bmRpbmdSYWRpdXMoKSx0aGlzLmFhYmJOZWVkc1VwZGF0ZT0hMCx0LmJvZHk9dGhpcyx0aGlzfXJlbW92ZVNoYXBlKHQpe2NvbnN0IGU9dGhpcy5zaGFwZXMuaW5kZXhPZih0KTtyZXR1cm4gZT09PS0xPyhjb25zb2xlLndhcm4oIlNoYXBlIGRvZXMgbm90IGJlbG9uZyB0byB0aGUgYm9keSIpLHRoaXMpOih0aGlzLnNoYXBlcy5zcGxpY2UoZSwxKSx0aGlzLnNoYXBlT2Zmc2V0cy5zcGxpY2UoZSwxKSx0aGlzLnNoYXBlT3JpZW50YXRpb25zLnNwbGljZShlLDEpLHRoaXMudXBkYXRlTWFzc1Byb3BlcnRpZXMoKSx0aGlzLnVwZGF0ZUJvdW5kaW5nUmFkaXVzKCksdGhpcy5hYWJiTmVlZHNVcGRhdGU9ITAsdC5ib2R5PW51bGwsdGhpcyl9dXBkYXRlQm91bmRpbmdSYWRpdXMoKXtjb25zdCB0PXRoaXMuc2hhcGVzLGU9dGhpcy5zaGFwZU9mZnNldHMscz10Lmxlbmd0aDtsZXQgbj0wO2ZvcihsZXQgaT0wO2khPT1zO2krKyl7Y29uc3Qgbz10W2ldO28udXBkYXRlQm91bmRpbmdTcGhlcmVSYWRpdXMoKTtjb25zdCByPWVbaV0ubGVuZ3RoKCksbD1vLmJvdW5kaW5nU3BoZXJlUmFkaXVzO3IrbD5uJiYobj1yK2wpfXRoaXMuYm91bmRpbmdSYWRpdXM9bn11cGRhdGVBQUJCKCl7Y29uc3QgdD10aGlzLnNoYXBlcyxlPXRoaXMuc2hhcGVPZmZzZXRzLHM9dGhpcy5zaGFwZU9yaWVudGF0aW9ucyxuPXQubGVuZ3RoLGk9U2Usbz1BZSxyPXRoaXMucXVhdGVybmlvbixsPXRoaXMuYWFiYixhPU5lO2ZvcihsZXQgdT0wO3UhPT1uO3UrKyl7Y29uc3QgZD10W3VdO3Iudm11bHQoZVt1XSxpKSxpLnZhZGQodGhpcy5wb3NpdGlvbixpKSxyLm11bHQoc1t1XSxvKSxkLmNhbGN1bGF0ZVdvcmxkQUFCQihpLG8sYS5sb3dlckJvdW5kLGEudXBwZXJCb3VuZCksdT09PTA/bC5jb3B5KGEpOmwuZXh0ZW5kKGEpfXRoaXMuYWFiYk5lZWRzVXBkYXRlPSExfXVwZGF0ZUluZXJ0aWFXb3JsZCh0KXtjb25zdCBlPXRoaXMuaW52SW5lcnRpYTtpZighKGUueD09PWUueSYmZS55PT09ZS56JiYhdCkpe2NvbnN0IHM9TWUsbj1GZTtzLnNldFJvdGF0aW9uRnJvbVF1YXRlcm5pb24odGhpcy5xdWF0ZXJuaW9uKSxzLnRyYW5zcG9zZShuKSxzLnNjYWxlKGUscykscy5tbXVsdChuLHRoaXMuaW52SW5lcnRpYVdvcmxkKX19YXBwbHlGb3JjZSh0LGUpe2lmKGU9PT12b2lkIDAmJihlPW5ldyBjKSx0aGlzLnR5cGUhPT1ULkRZTkFNSUMpcmV0dXJuO3RoaXMuc2xlZXBTdGF0ZT09PVQuU0xFRVBJTkcmJnRoaXMud2FrZVVwKCk7Y29uc3Qgcz1UZTtlLmNyb3NzKHQscyksdGhpcy5mb3JjZS52YWRkKHQsdGhpcy5mb3JjZSksdGhpcy50b3JxdWUudmFkZChzLHRoaXMudG9ycXVlKX1hcHBseUxvY2FsRm9yY2UodCxlKXtpZihlPT09dm9pZCAwJiYoZT1uZXcgYyksdGhpcy50eXBlIT09VC5EWU5BTUlDKXJldHVybjtjb25zdCBzPUJlLG49UGU7dGhpcy52ZWN0b3JUb1dvcmxkRnJhbWUodCxzKSx0aGlzLnZlY3RvclRvV29ybGRGcmFtZShlLG4pLHRoaXMuYXBwbHlGb3JjZShzLG4pfWFwcGx5VG9ycXVlKHQpe3RoaXMudHlwZT09PVQuRFlOQU1JQyYmKHRoaXMuc2xlZXBTdGF0ZT09PVQuU0xFRVBJTkcmJnRoaXMud2FrZVVwKCksdGhpcy50b3JxdWUudmFkZCh0LHRoaXMudG9ycXVlKSl9YXBwbHlJbXB1bHNlKHQsZSl7aWYoZT09PXZvaWQgMCYmKGU9bmV3IGMpLHRoaXMudHlwZSE9PVQuRFlOQU1JQylyZXR1cm47dGhpcy5zbGVlcFN0YXRlPT09VC5TTEVFUElORyYmdGhpcy53YWtlVXAoKTtjb25zdCBzPWUsbj1JZTtuLmNvcHkodCksbi5zY2FsZSh0aGlzLmludk1hc3MsbiksdGhpcy52ZWxvY2l0eS52YWRkKG4sdGhpcy52ZWxvY2l0eSk7Y29uc3QgaT1xZTtzLmNyb3NzKHQsaSksdGhpcy5pbnZJbmVydGlhV29ybGQudm11bHQoaSxpKSx0aGlzLmFuZ3VsYXJWZWxvY2l0eS52YWRkKGksdGhpcy5hbmd1bGFyVmVsb2NpdHkpfWFwcGx5TG9jYWxJbXB1bHNlKHQsZSl7aWYoZT09PXZvaWQgMCYmKGU9bmV3IGMpLHRoaXMudHlwZSE9PVQuRFlOQU1JQylyZXR1cm47Y29uc3Qgcz1SZSxuPV9lO3RoaXMudmVjdG9yVG9Xb3JsZEZyYW1lKHQscyksdGhpcy52ZWN0b3JUb1dvcmxkRnJhbWUoZSxuKSx0aGlzLmFwcGx5SW1wdWxzZShzLG4pfXVwZGF0ZU1hc3NQcm9wZXJ0aWVzKCl7Y29uc3QgdD1MZTt0aGlzLmludk1hc3M9dGhpcy5tYXNzPjA/MS90aGlzLm1hc3M6MDtjb25zdCBlPXRoaXMuaW5lcnRpYSxzPXRoaXMuZml4ZWRSb3RhdGlvbjt0aGlzLnVwZGF0ZUFBQkIoKSx0LnNldCgodGhpcy5hYWJiLnVwcGVyQm91bmQueC10aGlzLmFhYmIubG93ZXJCb3VuZC54KS8yLCh0aGlzLmFhYmIudXBwZXJCb3VuZC55LXRoaXMuYWFiYi5sb3dlckJvdW5kLnkpLzIsKHRoaXMuYWFiYi51cHBlckJvdW5kLnotdGhpcy5hYWJiLmxvd2VyQm91bmQueikvMikseHQuY2FsY3VsYXRlSW5lcnRpYSh0LHRoaXMubWFzcyxlKSx0aGlzLmludkluZXJ0aWEuc2V0KGUueD4wJiYhcz8xL2UueDowLGUueT4wJiYhcz8xL2UueTowLGUuej4wJiYhcz8xL2UuejowKSx0aGlzLnVwZGF0ZUluZXJ0aWFXb3JsZCghMCl9Z2V0VmVsb2NpdHlBdFdvcmxkUG9pbnQodCxlKXtjb25zdCBzPW5ldyBjO3JldHVybiB0LnZzdWIodGhpcy5wb3NpdGlvbixzKSx0aGlzLmFuZ3VsYXJWZWxvY2l0eS5jcm9zcyhzLGUpLHRoaXMudmVsb2NpdHkudmFkZChlLGUpLGV9aW50ZWdyYXRlKHQsZSxzKXtpZih0aGlzLnByZXZpb3VzUG9zaXRpb24uY29weSh0aGlzLnBvc2l0aW9uKSx0aGlzLnByZXZpb3VzUXVhdGVybmlvbi5jb3B5KHRoaXMucXVhdGVybmlvbiksISh0aGlzLnR5cGU9PT1ULkRZTkFNSUN8fHRoaXMudHlwZT09PVQuS0lORU1BVElDKXx8dGhpcy5zbGVlcFN0YXRlPT09VC5TTEVFUElORylyZXR1cm47Y29uc3Qgbj10aGlzLnZlbG9jaXR5LGk9dGhpcy5hbmd1bGFyVmVsb2NpdHksbz10aGlzLnBvc2l0aW9uLHI9dGhpcy5mb3JjZSxsPXRoaXMudG9ycXVlLGE9dGhpcy5xdWF0ZXJuaW9uLHU9dGhpcy5pbnZNYXNzLGQ9dGhpcy5pbnZJbmVydGlhV29ybGQsaD10aGlzLmxpbmVhckZhY3RvcixwPXUqdDtuLngrPXIueCpwKmgueCxuLnkrPXIueSpwKmgueSxuLnorPXIueipwKmguejtjb25zdCBmPWQuZWxlbWVudHMseT10aGlzLmFuZ3VsYXJGYWN0b3IsbT1sLngqeS54LHc9bC55KnkueSx2PWwueip5Lno7aS54Kz10KihmWzBdKm0rZlsxXSp3K2ZbMl0qdiksaS55Kz10KihmWzNdKm0rZls0XSp3K2ZbNV0qdiksaS56Kz10KihmWzZdKm0rZls3XSp3K2ZbOF0qdiksby54Kz1uLngqdCxvLnkrPW4ueSp0LG8ueis9bi56KnQsYS5pbnRlZ3JhdGUodGhpcy5hbmd1bGFyVmVsb2NpdHksdCx0aGlzLmFuZ3VsYXJGYWN0b3IsYSksZSYmKHM/YS5ub3JtYWxpemVGYXN0KCk6YS5ub3JtYWxpemUoKSksdGhpcy5hYWJiTmVlZHNVcGRhdGU9ITAsdGhpcy51cGRhdGVJbmVydGlhV29ybGQoKX19VC5pZENvdW50ZXI9MCxULkNPTExJREVfRVZFTlRfTkFNRT0iY29sbGlkZSIsVC5EWU5BTUlDPVR0LkRZTkFNSUMsVC5TVEFUSUM9VHQuU1RBVElDLFQuS0lORU1BVElDPVR0LktJTkVNQVRJQyxULkFXQUtFPUJ0LkFXQUtFLFQuU0xFRVBZPUJ0LlNMRUVQWSxULlNMRUVQSU5HPUJ0LlNMRUVQSU5HLFQud2FrZXVwRXZlbnQ9e3R5cGU6Indha2V1cCJ9LFQuc2xlZXB5RXZlbnQ9e3R5cGU6InNsZWVweSJ9LFQuc2xlZXBFdmVudD17dHlwZToic2xlZXAifTtjb25zdCBTZT1uZXcgYyxBZT1uZXcgaixOZT1uZXcgWCxNZT1uZXcgJCxGZT1uZXcgJDtuZXcgJDtjb25zdCBUZT1uZXcgYyxCZT1uZXcgYyxQZT1uZXcgYyxJZT1uZXcgYyxxZT1uZXcgYyxSZT1uZXcgYyxfZT1uZXcgYyxMZT1uZXcgYztjbGFzcyBPZXtjb25zdHJ1Y3Rvcigpe3RoaXMud29ybGQ9bnVsbCx0aGlzLnVzZUJvdW5kaW5nQm94ZXM9ITEsdGhpcy5kaXJ0eT0hMH1jb2xsaXNpb25QYWlycyh0LGUscyl7dGhyb3cgbmV3IEVycm9yKCJjb2xsaXNpb25QYWlycyBub3QgaW1wbGVtZW50ZWQgZm9yIHRoaXMgQnJvYWRQaGFzZSBjbGFzcyEiKX1uZWVkQnJvYWRwaGFzZUNvbGxpc2lvbih0LGUpe3JldHVybiEoISh0LmNvbGxpc2lvbkZpbHRlckdyb3VwJmUuY29sbGlzaW9uRmlsdGVyTWFzayl8fCEoZS5jb2xsaXNpb25GaWx0ZXJHcm91cCZ0LmNvbGxpc2lvbkZpbHRlck1hc2spfHwodC50eXBlJlQuU1RBVElDfHx0LnNsZWVwU3RhdGU9PT1ULlNMRUVQSU5HKSYmKGUudHlwZSZULlNUQVRJQ3x8ZS5zbGVlcFN0YXRlPT09VC5TTEVFUElORykpfWludGVyc2VjdGlvblRlc3QodCxlLHMsbil7dGhpcy51c2VCb3VuZGluZ0JveGVzP3RoaXMuZG9Cb3VuZGluZ0JveEJyb2FkcGhhc2UodCxlLHMsbik6dGhpcy5kb0JvdW5kaW5nU3BoZXJlQnJvYWRwaGFzZSh0LGUscyxuKX1kb0JvdW5kaW5nU3BoZXJlQnJvYWRwaGFzZSh0LGUscyxuKXtjb25zdCBpPWtlO2UucG9zaXRpb24udnN1Yih0LnBvc2l0aW9uLGkpO2NvbnN0IG89KHQuYm91bmRpbmdSYWRpdXMrZS5ib3VuZGluZ1JhZGl1cykqKjI7aS5sZW5ndGhTcXVhcmVkKCk8byYmKHMucHVzaCh0KSxuLnB1c2goZSkpfWRvQm91bmRpbmdCb3hCcm9hZHBoYXNlKHQsZSxzLG4pe3QuYWFiYk5lZWRzVXBkYXRlJiZ0LnVwZGF0ZUFBQkIoKSxlLmFhYmJOZWVkc1VwZGF0ZSYmZS51cGRhdGVBQUJCKCksdC5hYWJiLm92ZXJsYXBzKGUuYWFiYikmJihzLnB1c2godCksbi5wdXNoKGUpKX1tYWtlUGFpcnNVbmlxdWUodCxlKXtjb25zdCBzPVdlLG49VmUsaT1qZSxvPXQubGVuZ3RoO2ZvcihsZXQgcj0wO3IhPT1vO3IrKyluW3JdPXRbcl0saVtyXT1lW3JdO3QubGVuZ3RoPTAsZS5sZW5ndGg9MDtmb3IobGV0IHI9MDtyIT09bztyKyspe2NvbnN0IGw9bltyXS5pZCxhPWlbcl0uaWQsdT1sPGE/YCR7bH0sJHthfWA6YCR7YX0sJHtsfWA7c1t1XT1yLHMua2V5cy5wdXNoKHUpfWZvcihsZXQgcj0wO3IhPT1zLmtleXMubGVuZ3RoO3IrKyl7Y29uc3QgbD1zLmtleXMucG9wKCksYT1zW2xdO3QucHVzaChuW2FdKSxlLnB1c2goaVthXSksZGVsZXRlIHNbbF19fXNldFdvcmxkKHQpe31zdGF0aWMgYm91bmRpbmdTcGhlcmVDaGVjayh0LGUpe2NvbnN0IHM9bmV3IGM7dC5wb3NpdGlvbi52c3ViKGUucG9zaXRpb24scyk7Y29uc3Qgbj10LnNoYXBlc1swXSxpPWUuc2hhcGVzWzBdO3JldHVybiBNYXRoLnBvdyhuLmJvdW5kaW5nU3BoZXJlUmFkaXVzK2kuYm91bmRpbmdTcGhlcmVSYWRpdXMsMik+cy5sZW5ndGhTcXVhcmVkKCl9YWFiYlF1ZXJ5KHQsZSxzKXtyZXR1cm4gY29uc29sZS53YXJuKCIuYWFiYlF1ZXJ5IGlzIG5vdCBpbXBsZW1lbnRlZCBpbiB0aGlzIEJyb2FkcGhhc2Ugc3ViY2xhc3MuIiksW119fWNvbnN0IGtlPW5ldyBjO25ldyBjLG5ldyBqLG5ldyBjO2NvbnN0IFdlPXtrZXlzOltdfSxWZT1bXSxqZT1bXTtuZXcgYyxuZXcgYyxuZXcgYztjbGFzcyBEdCBleHRlbmRzIE9le2NvbnN0cnVjdG9yKCl7c3VwZXIoKX1jb2xsaXNpb25QYWlycyh0LGUscyl7Y29uc3Qgbj10LmJvZGllcyxpPW4ubGVuZ3RoO2xldCBvLHI7Zm9yKGxldCBsPTA7bCE9PWk7bCsrKWZvcihsZXQgYT0wO2EhPT1sO2ErKylvPW5bbF0scj1uW2FdLHRoaXMubmVlZEJyb2FkcGhhc2VDb2xsaXNpb24obyxyKSYmdGhpcy5pbnRlcnNlY3Rpb25UZXN0KG8scixlLHMpfWFhYmJRdWVyeSh0LGUscyl7cz09PXZvaWQgMCYmKHM9W10pO2ZvcihsZXQgbj0wO248dC5ib2RpZXMubGVuZ3RoO24rKyl7Y29uc3QgaT10LmJvZGllc1tuXTtpLmFhYmJOZWVkc1VwZGF0ZSYmaS51cGRhdGVBQUJCKCksaS5hYWJiLm92ZXJsYXBzKGUpJiZzLnB1c2goaSl9cmV0dXJuIHN9fWNsYXNzIGd0e2NvbnN0cnVjdG9yKCl7dGhpcy5yYXlGcm9tV29ybGQ9bmV3IGMsdGhpcy5yYXlUb1dvcmxkPW5ldyBjLHRoaXMuaGl0Tm9ybWFsV29ybGQ9bmV3IGMsdGhpcy5oaXRQb2ludFdvcmxkPW5ldyBjLHRoaXMuaGFzSGl0PSExLHRoaXMuc2hhcGU9bnVsbCx0aGlzLmJvZHk9bnVsbCx0aGlzLmhpdEZhY2VJbmRleD0tMSx0aGlzLmRpc3RhbmNlPS0xLHRoaXMuc2hvdWxkU3RvcD0hMX1yZXNldCgpe3RoaXMucmF5RnJvbVdvcmxkLnNldFplcm8oKSx0aGlzLnJheVRvV29ybGQuc2V0WmVybygpLHRoaXMuaGl0Tm9ybWFsV29ybGQuc2V0WmVybygpLHRoaXMuaGl0UG9pbnRXb3JsZC5zZXRaZXJvKCksdGhpcy5oYXNIaXQ9ITEsdGhpcy5zaGFwZT1udWxsLHRoaXMuYm9keT1udWxsLHRoaXMuaGl0RmFjZUluZGV4PS0xLHRoaXMuZGlzdGFuY2U9LTEsdGhpcy5zaG91bGRTdG9wPSExfWFib3J0KCl7dGhpcy5zaG91bGRTdG9wPSEwfXNldCh0LGUscyxuLGksbyxyKXt0aGlzLnJheUZyb21Xb3JsZC5jb3B5KHQpLHRoaXMucmF5VG9Xb3JsZC5jb3B5KGUpLHRoaXMuaGl0Tm9ybWFsV29ybGQuY29weShzKSx0aGlzLmhpdFBvaW50V29ybGQuY29weShuKSx0aGlzLnNoYXBlPWksdGhpcy5ib2R5PW8sdGhpcy5kaXN0YW5jZT1yfX1sZXQgWXQsVXQsWHQsJHQsS3QsWnQsSnQ7Y29uc3QgUHQ9e0NMT1NFU1Q6MSxBTlk6MixBTEw6NH07WXQ9TS50eXBlcy5TUEhFUkUsVXQ9TS50eXBlcy5QTEFORSxYdD1NLnR5cGVzLkJPWCwkdD1NLnR5cGVzLkNZTElOREVSLEt0PU0udHlwZXMuQ09OVkVYUE9MWUhFRFJPTixadD1NLnR5cGVzLkhFSUdIVEZJRUxELEp0PU0udHlwZXMuVFJJTUVTSDtjbGFzcyBHe2dldFtZdF0oKXtyZXR1cm4gdGhpcy5faW50ZXJzZWN0U3BoZXJlfWdldFtVdF0oKXtyZXR1cm4gdGhpcy5faW50ZXJzZWN0UGxhbmV9Z2V0W1h0XSgpe3JldHVybiB0aGlzLl9pbnRlcnNlY3RCb3h9Z2V0WyR0XSgpe3JldHVybiB0aGlzLl9pbnRlcnNlY3RDb252ZXh9Z2V0W0t0XSgpe3JldHVybiB0aGlzLl9pbnRlcnNlY3RDb252ZXh9Z2V0W1p0XSgpe3JldHVybiB0aGlzLl9pbnRlcnNlY3RIZWlnaHRmaWVsZH1nZXRbSnRdKCl7cmV0dXJuIHRoaXMuX2ludGVyc2VjdFRyaW1lc2h9Y29uc3RydWN0b3IodCxlKXt0PT09dm9pZCAwJiYodD1uZXcgYyksZT09PXZvaWQgMCYmKGU9bmV3IGMpLHRoaXMuZnJvbT10LmNsb25lKCksdGhpcy50bz1lLmNsb25lKCksdGhpcy5kaXJlY3Rpb249bmV3IGMsdGhpcy5wcmVjaXNpb249MWUtNCx0aGlzLmNoZWNrQ29sbGlzaW9uUmVzcG9uc2U9ITAsdGhpcy5za2lwQmFja2ZhY2VzPSExLHRoaXMuY29sbGlzaW9uRmlsdGVyTWFzaz0tMSx0aGlzLmNvbGxpc2lvbkZpbHRlckdyb3VwPS0xLHRoaXMubW9kZT1HLkFOWSx0aGlzLnJlc3VsdD1uZXcgZ3QsdGhpcy5oYXNIaXQ9ITEsdGhpcy5jYWxsYmFjaz1zPT57fX1pbnRlcnNlY3RXb3JsZCh0LGUpe3JldHVybiB0aGlzLm1vZGU9ZS5tb2RlfHxHLkFOWSx0aGlzLnJlc3VsdD1lLnJlc3VsdHx8bmV3IGd0LHRoaXMuc2tpcEJhY2tmYWNlcz0hIWUuc2tpcEJhY2tmYWNlcyx0aGlzLmNvbGxpc2lvbkZpbHRlck1hc2s9dHlwZW9mIGUuY29sbGlzaW9uRmlsdGVyTWFzazwidSI/ZS5jb2xsaXNpb25GaWx0ZXJNYXNrOi0xLHRoaXMuY29sbGlzaW9uRmlsdGVyR3JvdXA9dHlwZW9mIGUuY29sbGlzaW9uRmlsdGVyR3JvdXA8InUiP2UuY29sbGlzaW9uRmlsdGVyR3JvdXA6LTEsdGhpcy5jaGVja0NvbGxpc2lvblJlc3BvbnNlPXR5cGVvZiBlLmNoZWNrQ29sbGlzaW9uUmVzcG9uc2U8InUiP2UuY2hlY2tDb2xsaXNpb25SZXNwb25zZTohMCxlLmZyb20mJnRoaXMuZnJvbS5jb3B5KGUuZnJvbSksZS50byYmdGhpcy50by5jb3B5KGUudG8pLHRoaXMuY2FsbGJhY2s9ZS5jYWxsYmFja3x8KCgpPT57fSksdGhpcy5oYXNIaXQ9ITEsdGhpcy5yZXN1bHQucmVzZXQoKSx0aGlzLnVwZGF0ZURpcmVjdGlvbigpLHRoaXMuZ2V0QUFCQihRdCksSXQubGVuZ3RoPTAsdC5icm9hZHBoYXNlLmFhYmJRdWVyeSh0LFF0LEl0KSx0aGlzLmludGVyc2VjdEJvZGllcyhJdCksdGhpcy5oYXNIaXR9aW50ZXJzZWN0Qm9keSh0LGUpe2UmJih0aGlzLnJlc3VsdD1lLHRoaXMudXBkYXRlRGlyZWN0aW9uKCkpO2NvbnN0IHM9dGhpcy5jaGVja0NvbGxpc2lvblJlc3BvbnNlO2lmKHMmJiF0LmNvbGxpc2lvblJlc3BvbnNlfHwhKHRoaXMuY29sbGlzaW9uRmlsdGVyR3JvdXAmdC5jb2xsaXNpb25GaWx0ZXJNYXNrKXx8ISh0LmNvbGxpc2lvbkZpbHRlckdyb3VwJnRoaXMuY29sbGlzaW9uRmlsdGVyTWFzaykpcmV0dXJuO2NvbnN0IG49R2UsaT1IZTtmb3IobGV0IG89MCxyPXQuc2hhcGVzLmxlbmd0aDtvPHI7bysrKXtjb25zdCBsPXQuc2hhcGVzW29dO2lmKCEocyYmIWwuY29sbGlzaW9uUmVzcG9uc2UpJiYodC5xdWF0ZXJuaW9uLm11bHQodC5zaGFwZU9yaWVudGF0aW9uc1tvXSxpKSx0LnF1YXRlcm5pb24udm11bHQodC5zaGFwZU9mZnNldHNbb10sbiksbi52YWRkKHQucG9zaXRpb24sbiksdGhpcy5pbnRlcnNlY3RTaGFwZShsLGksbix0KSx0aGlzLnJlc3VsdC5zaG91bGRTdG9wKSlicmVha319aW50ZXJzZWN0Qm9kaWVzKHQsZSl7ZSYmKHRoaXMucmVzdWx0PWUsdGhpcy51cGRhdGVEaXJlY3Rpb24oKSk7Zm9yKGxldCBzPTAsbj10Lmxlbmd0aDshdGhpcy5yZXN1bHQuc2hvdWxkU3RvcCYmczxuO3MrKyl0aGlzLmludGVyc2VjdEJvZHkodFtzXSl9dXBkYXRlRGlyZWN0aW9uKCl7dGhpcy50by52c3ViKHRoaXMuZnJvbSx0aGlzLmRpcmVjdGlvbiksdGhpcy5kaXJlY3Rpb24ubm9ybWFsaXplKCl9aW50ZXJzZWN0U2hhcGUodCxlLHMsbil7Y29uc3QgaT10aGlzLmZyb207aWYoaXMoaSx0aGlzLmRpcmVjdGlvbixzKT50LmJvdW5kaW5nU3BoZXJlUmFkaXVzKXJldHVybjtjb25zdCByPXRoaXNbdC50eXBlXTtyJiZyLmNhbGwodGhpcyx0LGUscyxuLHQpfV9pbnRlcnNlY3RCb3godCxlLHMsbixpKXtyZXR1cm4gdGhpcy5faW50ZXJzZWN0Q29udmV4KHQuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLGUscyxuLGkpfV9pbnRlcnNlY3RQbGFuZSh0LGUscyxuLGkpe2NvbnN0IG89dGhpcy5mcm9tLHI9dGhpcy50byxsPXRoaXMuZGlyZWN0aW9uLGE9bmV3IGMoMCwwLDEpO2Uudm11bHQoYSxhKTtjb25zdCB1PW5ldyBjO28udnN1YihzLHUpO2NvbnN0IGQ9dS5kb3QoYSk7ci52c3ViKHMsdSk7Y29uc3QgaD11LmRvdChhKTtpZihkKmg+MHx8by5kaXN0YW5jZVRvKHIpPGQpcmV0dXJuO2NvbnN0IHA9YS5kb3QobCk7aWYoTWF0aC5hYnMocCk8dGhpcy5wcmVjaXNpb24pcmV0dXJuO2NvbnN0IGY9bmV3IGMseT1uZXcgYyxtPW5ldyBjO28udnN1YihzLGYpO2NvbnN0IHc9LWEuZG90KGYpL3A7bC5zY2FsZSh3LHkpLG8udmFkZCh5LG0pLHRoaXMucmVwb3J0SW50ZXJzZWN0aW9uKGEsbSxpLG4sLTEpfWdldEFBQkIodCl7Y29uc3R7bG93ZXJCb3VuZDplLHVwcGVyQm91bmQ6c309dCxuPXRoaXMudG8saT10aGlzLmZyb207ZS54PU1hdGgubWluKG4ueCxpLngpLGUueT1NYXRoLm1pbihuLnksaS55KSxlLno9TWF0aC5taW4obi56LGkueikscy54PU1hdGgubWF4KG4ueCxpLngpLHMueT1NYXRoLm1heChuLnksaS55KSxzLno9TWF0aC5tYXgobi56LGkueil9X2ludGVyc2VjdEhlaWdodGZpZWxkKHQsZSxzLG4saSl7dC5kYXRhLHQuZWxlbWVudFNpemU7Y29uc3Qgbz1EZTtvLmZyb20uY29weSh0aGlzLmZyb20pLG8udG8uY29weSh0aGlzLnRvKSxrLnBvaW50VG9Mb2NhbEZyYW1lKHMsZSxvLmZyb20sby5mcm9tKSxrLnBvaW50VG9Mb2NhbEZyYW1lKHMsZSxvLnRvLG8udG8pLG8udXBkYXRlRGlyZWN0aW9uKCk7Y29uc3Qgcj1ZZTtsZXQgbCxhLHUsZDtsPWE9MCx1PWQ9dC5kYXRhLmxlbmd0aC0xO2NvbnN0IGg9bmV3IFg7by5nZXRBQUJCKGgpLHQuZ2V0SW5kZXhPZlBvc2l0aW9uKGgubG93ZXJCb3VuZC54LGgubG93ZXJCb3VuZC55LHIsITApLGw9TWF0aC5tYXgobCxyWzBdKSxhPU1hdGgubWF4KGEsclsxXSksdC5nZXRJbmRleE9mUG9zaXRpb24oaC51cHBlckJvdW5kLngsaC51cHBlckJvdW5kLnksciwhMCksdT1NYXRoLm1pbih1LHJbMF0rMSksZD1NYXRoLm1pbihkLHJbMV0rMSk7Zm9yKGxldCBwPWw7cDx1O3ArKylmb3IobGV0IGY9YTtmPGQ7ZisrKXtpZih0aGlzLnJlc3VsdC5zaG91bGRTdG9wKXJldHVybjtpZih0LmdldEFhYmJBdEluZGV4KHAsZixoKSwhIWgub3ZlcmxhcHNSYXkobykpe2lmKHQuZ2V0Q29udmV4VHJpYW5nbGVQaWxsYXIocCxmLCExKSxrLnBvaW50VG9Xb3JsZEZyYW1lKHMsZSx0LnBpbGxhck9mZnNldCxidCksdGhpcy5faW50ZXJzZWN0Q29udmV4KHQucGlsbGFyQ29udmV4LGUsYnQsbixpLHRlKSx0aGlzLnJlc3VsdC5zaG91bGRTdG9wKXJldHVybjt0LmdldENvbnZleFRyaWFuZ2xlUGlsbGFyKHAsZiwhMCksay5wb2ludFRvV29ybGRGcmFtZShzLGUsdC5waWxsYXJPZmZzZXQsYnQpLHRoaXMuX2ludGVyc2VjdENvbnZleCh0LnBpbGxhckNvbnZleCxlLGJ0LG4saSx0ZSl9fX1faW50ZXJzZWN0U3BoZXJlKHQsZSxzLG4saSl7Y29uc3Qgbz10aGlzLmZyb20scj10aGlzLnRvLGw9dC5yYWRpdXMsYT0oci54LW8ueCkqKjIrKHIueS1vLnkpKioyKyhyLnotby56KSoqMix1PTIqKChyLngtby54KSooby54LXMueCkrKHIueS1vLnkpKihvLnktcy55KSsoci56LW8ueikqKG8uei1zLnopKSxkPShvLngtcy54KSoqMisoby55LXMueSkqKjIrKG8uei1zLnopKioyLWwqKjIsaD11KioyLTQqYSpkLHA9VWUsZj1YZTtpZighKGg8MCkpaWYoaD09PTApby5sZXJwKHIsaCxwKSxwLnZzdWIocyxmKSxmLm5vcm1hbGl6ZSgpLHRoaXMucmVwb3J0SW50ZXJzZWN0aW9uKGYscCxpLG4sLTEpO2Vsc2V7Y29uc3QgeT0oLXUtTWF0aC5zcXJ0KGgpKS8oMiphKSxtPSgtdStNYXRoLnNxcnQoaCkpLygyKmEpO2lmKHk+PTAmJnk8PTEmJihvLmxlcnAocix5LHApLHAudnN1YihzLGYpLGYubm9ybWFsaXplKCksdGhpcy5yZXBvcnRJbnRlcnNlY3Rpb24oZixwLGksbiwtMSkpLHRoaXMucmVzdWx0LnNob3VsZFN0b3ApcmV0dXJuO20+PTAmJm08PTEmJihvLmxlcnAocixtLHApLHAudnN1YihzLGYpLGYubm9ybWFsaXplKCksdGhpcy5yZXBvcnRJbnRlcnNlY3Rpb24oZixwLGksbiwtMSkpfX1faW50ZXJzZWN0Q29udmV4KHQsZSxzLG4saSxvKXtjb25zdCByPSRlLGw9ZWUsYT1vJiZvLmZhY2VMaXN0fHxudWxsLHU9dC5mYWNlcyxkPXQudmVydGljZXMsaD10LmZhY2VOb3JtYWxzLHA9dGhpcy5kaXJlY3Rpb24sZj10aGlzLmZyb20seT10aGlzLnRvLG09Zi5kaXN0YW5jZVRvKHkpLHc9YT9hLmxlbmd0aDp1Lmxlbmd0aCx2PXRoaXMucmVzdWx0O2ZvcihsZXQgeD0wOyF2LnNob3VsZFN0b3AmJng8dzt4Kyspe2NvbnN0IGc9YT9hW3hdOngsRT11W2ddLFM9aFtnXSxGPWUsUD1zO2wuY29weShkW0VbMF1dKSxGLnZtdWx0KGwsbCksbC52YWRkKFAsbCksbC52c3ViKGYsbCksRi52bXVsdChTLHIpO2NvbnN0IFI9cC5kb3Qocik7aWYoTWF0aC5hYnMoUik8dGhpcy5wcmVjaXNpb24pY29udGludWU7Y29uc3QgQj1yLmRvdChsKS9SO2lmKCEoQjwwKSl7cC5zY2FsZShCLFkpLFkudmFkZChmLFkpLEsuY29weShkW0VbMF1dKSxGLnZtdWx0KEssSyksUC52YWRkKEssSyk7Zm9yKGxldCBxPTE7IXYuc2hvdWxkU3RvcCYmcTxFLmxlbmd0aC0xO3ErKyl7Si5jb3B5KGRbRVtxXV0pLFEuY29weShkW0VbcSsxXV0pLEYudm11bHQoSixKKSxGLnZtdWx0KFEsUSksUC52YWRkKEosSiksUC52YWRkKFEsUSk7Y29uc3QgTD1ZLmRpc3RhbmNlVG8oZik7IShHLnBvaW50SW5UcmlhbmdsZShZLEssSixRKXx8Ry5wb2ludEluVHJpYW5nbGUoWSxKLEssUSkpfHxMPm18fHRoaXMucmVwb3J0SW50ZXJzZWN0aW9uKHIsWSxpLG4sZyl9fX19X2ludGVyc2VjdFRyaW1lc2godCxlLHMsbixpLG8pe2NvbnN0IHI9S2UsbD1zcyxhPW5zLHU9ZWUsZD1aZSxoPUplLHA9UWUsZj1lcyx5PXRzLG09dC5pbmRpY2VzO3QudmVydGljZXM7Y29uc3Qgdz10aGlzLmZyb20sdj10aGlzLnRvLHg9dGhpcy5kaXJlY3Rpb247YS5wb3NpdGlvbi5jb3B5KHMpLGEucXVhdGVybmlvbi5jb3B5KGUpLGsudmVjdG9yVG9Mb2NhbEZyYW1lKHMsZSx4LGQpLGsucG9pbnRUb0xvY2FsRnJhbWUocyxlLHcsaCksay5wb2ludFRvTG9jYWxGcmFtZShzLGUsdixwKSxwLngqPXQuc2NhbGUueCxwLnkqPXQuc2NhbGUueSxwLnoqPXQuc2NhbGUueixoLngqPXQuc2NhbGUueCxoLnkqPXQuc2NhbGUueSxoLnoqPXQuc2NhbGUueixwLnZzdWIoaCxkKSxkLm5vcm1hbGl6ZSgpO2NvbnN0IGc9aC5kaXN0YW5jZVNxdWFyZWQocCk7dC50cmVlLnJheVF1ZXJ5KHRoaXMsYSxsKTtmb3IobGV0IEU9MCxTPWwubGVuZ3RoOyF0aGlzLnJlc3VsdC5zaG91bGRTdG9wJiZFIT09UztFKyspe2NvbnN0IEY9bFtFXTt0LmdldE5vcm1hbChGLHIpLHQuZ2V0VmVydGV4KG1bRiozXSxLKSxLLnZzdWIoaCx1KTtjb25zdCBQPWQuZG90KHIpLFI9ci5kb3QodSkvUDtpZihSPDApY29udGludWU7ZC5zY2FsZShSLFkpLFkudmFkZChoLFkpLHQuZ2V0VmVydGV4KG1bRiozKzFdLEopLHQuZ2V0VmVydGV4KG1bRiozKzJdLFEpO2NvbnN0IEI9WS5kaXN0YW5jZVNxdWFyZWQoaCk7IShHLnBvaW50SW5UcmlhbmdsZShZLEosSyxRKXx8Ry5wb2ludEluVHJpYW5nbGUoWSxLLEosUSkpfHxCPmd8fChrLnZlY3RvclRvV29ybGRGcmFtZShlLHIseSksay5wb2ludFRvV29ybGRGcmFtZShzLGUsWSxmKSx0aGlzLnJlcG9ydEludGVyc2VjdGlvbih5LGYsaSxuLEYpKX1sLmxlbmd0aD0wfXJlcG9ydEludGVyc2VjdGlvbih0LGUscyxuLGkpe2NvbnN0IG89dGhpcy5mcm9tLHI9dGhpcy50byxsPW8uZGlzdGFuY2VUbyhlKSxhPXRoaXMucmVzdWx0O2lmKCEodGhpcy5za2lwQmFja2ZhY2VzJiZ0LmRvdCh0aGlzLmRpcmVjdGlvbik+MCkpc3dpdGNoKGEuaGl0RmFjZUluZGV4PXR5cGVvZiBpPCJ1Ij9pOi0xLHRoaXMubW9kZSl7Y2FzZSBHLkFMTDp0aGlzLmhhc0hpdD0hMCxhLnNldChvLHIsdCxlLHMsbixsKSxhLmhhc0hpdD0hMCx0aGlzLmNhbGxiYWNrKGEpO2JyZWFrO2Nhc2UgRy5DTE9TRVNUOihsPGEuZGlzdGFuY2V8fCFhLmhhc0hpdCkmJih0aGlzLmhhc0hpdD0hMCxhLmhhc0hpdD0hMCxhLnNldChvLHIsdCxlLHMsbixsKSk7YnJlYWs7Y2FzZSBHLkFOWTp0aGlzLmhhc0hpdD0hMCxhLmhhc0hpdD0hMCxhLnNldChvLHIsdCxlLHMsbixsKSxhLnNob3VsZFN0b3A9ITA7YnJlYWt9fXN0YXRpYyBwb2ludEluVHJpYW5nbGUodCxlLHMsbil7bi52c3ViKGUscnQpLHMudnN1YihlLGR0KSx0LnZzdWIoZSxxdCk7Y29uc3QgaT1ydC5kb3QocnQpLG89cnQuZG90KGR0KSxyPXJ0LmRvdChxdCksbD1kdC5kb3QoZHQpLGE9ZHQuZG90KHF0KTtsZXQgdSxkO3JldHVybih1PWwqci1vKmEpPj0wJiYoZD1pKmEtbypyKT49MCYmdStkPGkqbC1vKm99fUcuQ0xPU0VTVD1QdC5DTE9TRVNULEcuQU5ZPVB0LkFOWSxHLkFMTD1QdC5BTEw7Y29uc3QgUXQ9bmV3IFgsSXQ9W10sZHQ9bmV3IGMscXQ9bmV3IGMsR2U9bmV3IGMsSGU9bmV3IGosWT1uZXcgYyxLPW5ldyBjLEo9bmV3IGMsUT1uZXcgYztuZXcgYyxuZXcgZ3Q7Y29uc3QgdGU9e2ZhY2VMaXN0OlswXX0sYnQ9bmV3IGMsRGU9bmV3IEcsWWU9W10sVWU9bmV3IGMsWGU9bmV3IGMsJGU9bmV3IGM7bmV3IGMsbmV3IGM7Y29uc3QgZWU9bmV3IGMsS2U9bmV3IGMsWmU9bmV3IGMsSmU9bmV3IGMsUWU9bmV3IGMsdHM9bmV3IGMsZXM9bmV3IGM7bmV3IFg7Y29uc3Qgc3M9W10sbnM9bmV3IGsscnQ9bmV3IGMsRXQ9bmV3IGM7ZnVuY3Rpb24gaXMoQyx0LGUpe2UudnN1YihDLHJ0KTtjb25zdCBzPXJ0LmRvdCh0KTtyZXR1cm4gdC5zY2FsZShzLEV0KSxFdC52YWRkKEMsRXQpLGUuZGlzdGFuY2VUbyhFdCl9Y2xhc3Mgb3N7c3RhdGljIGRlZmF1bHRzKHQsZSl7dD09PXZvaWQgMCYmKHQ9e30pO2ZvcihsZXQgcyBpbiBlKXMgaW4gdHx8KHRbc109ZVtzXSk7cmV0dXJuIHR9fWNsYXNzIHNle2NvbnN0cnVjdG9yKCl7dGhpcy5zcGF0aWFsPW5ldyBjLHRoaXMucm90YXRpb25hbD1uZXcgY31tdWx0aXBseUVsZW1lbnQodCl7cmV0dXJuIHQuc3BhdGlhbC5kb3QodGhpcy5zcGF0aWFsKSt0LnJvdGF0aW9uYWwuZG90KHRoaXMucm90YXRpb25hbCl9bXVsdGlwbHlWZWN0b3JzKHQsZSl7cmV0dXJuIHQuZG90KHRoaXMuc3BhdGlhbCkrZS5kb3QodGhpcy5yb3RhdGlvbmFsKX19Y2xhc3MgcHR7Y29uc3RydWN0b3IodCxlLHMsbil7cz09PXZvaWQgMCYmKHM9LTFlNiksbj09PXZvaWQgMCYmKG49MWU2KSx0aGlzLmlkPXB0LmlkQ291bnRlcisrLHRoaXMubWluRm9yY2U9cyx0aGlzLm1heEZvcmNlPW4sdGhpcy5iaT10LHRoaXMuYmo9ZSx0aGlzLmE9MCx0aGlzLmI9MCx0aGlzLmVwcz0wLHRoaXMuamFjb2JpYW5FbGVtZW50QT1uZXcgc2UsdGhpcy5qYWNvYmlhbkVsZW1lbnRCPW5ldyBzZSx0aGlzLmVuYWJsZWQ9ITAsdGhpcy5tdWx0aXBsaWVyPTAsdGhpcy5zZXRTcG9va1BhcmFtcygxZTcsNCwxLzYwKX1zZXRTcG9va1BhcmFtcyh0LGUscyl7Y29uc3Qgbj1lLGk9dCxvPXM7dGhpcy5hPTQvKG8qKDErNCpuKSksdGhpcy5iPTQqbi8oMSs0Km4pLHRoaXMuZXBzPTQvKG8qbyppKigxKzQqbikpfWNvbXB1dGVCKHQsZSxzKXtjb25zdCBuPXRoaXMuY29tcHV0ZUdXKCksaT10aGlzLmNvbXB1dGVHcSgpLG89dGhpcy5jb21wdXRlR2lNZigpO3JldHVybi1pKnQtbiplLW8qc31jb21wdXRlR3EoKXtjb25zdCB0PXRoaXMuamFjb2JpYW5FbGVtZW50QSxlPXRoaXMuamFjb2JpYW5FbGVtZW50QixzPXRoaXMuYmksbj10aGlzLmJqLGk9cy5wb3NpdGlvbixvPW4ucG9zaXRpb247cmV0dXJuIHQuc3BhdGlhbC5kb3QoaSkrZS5zcGF0aWFsLmRvdChvKX1jb21wdXRlR1coKXtjb25zdCB0PXRoaXMuamFjb2JpYW5FbGVtZW50QSxlPXRoaXMuamFjb2JpYW5FbGVtZW50QixzPXRoaXMuYmksbj10aGlzLmJqLGk9cy52ZWxvY2l0eSxvPW4udmVsb2NpdHkscj1zLmFuZ3VsYXJWZWxvY2l0eSxsPW4uYW5ndWxhclZlbG9jaXR5O3JldHVybiB0Lm11bHRpcGx5VmVjdG9ycyhpLHIpK2UubXVsdGlwbHlWZWN0b3JzKG8sbCl9Y29tcHV0ZUdXbGFtYmRhKCl7Y29uc3QgdD10aGlzLmphY29iaWFuRWxlbWVudEEsZT10aGlzLmphY29iaWFuRWxlbWVudEIscz10aGlzLmJpLG49dGhpcy5iaixpPXMudmxhbWJkYSxvPW4udmxhbWJkYSxyPXMud2xhbWJkYSxsPW4ud2xhbWJkYTtyZXR1cm4gdC5tdWx0aXBseVZlY3RvcnMoaSxyKStlLm11bHRpcGx5VmVjdG9ycyhvLGwpfWNvbXB1dGVHaU1mKCl7Y29uc3QgdD10aGlzLmphY29iaWFuRWxlbWVudEEsZT10aGlzLmphY29iaWFuRWxlbWVudEIscz10aGlzLmJpLG49dGhpcy5iaixpPXMuZm9yY2Usbz1zLnRvcnF1ZSxyPW4uZm9yY2UsbD1uLnRvcnF1ZSxhPXMuaW52TWFzc1NvbHZlLHU9bi5pbnZNYXNzU29sdmU7cmV0dXJuIGkuc2NhbGUoYSxuZSksci5zY2FsZSh1LGllKSxzLmludkluZXJ0aWFXb3JsZFNvbHZlLnZtdWx0KG8sb2UpLG4uaW52SW5lcnRpYVdvcmxkU29sdmUudm11bHQobCxyZSksdC5tdWx0aXBseVZlY3RvcnMobmUsb2UpK2UubXVsdGlwbHlWZWN0b3JzKGllLHJlKX1jb21wdXRlR2lNR3QoKXtjb25zdCB0PXRoaXMuamFjb2JpYW5FbGVtZW50QSxlPXRoaXMuamFjb2JpYW5FbGVtZW50QixzPXRoaXMuYmksbj10aGlzLmJqLGk9cy5pbnZNYXNzU29sdmUsbz1uLmludk1hc3NTb2x2ZSxyPXMuaW52SW5lcnRpYVdvcmxkU29sdmUsbD1uLmludkluZXJ0aWFXb3JsZFNvbHZlO2xldCBhPWkrbztyZXR1cm4gci52bXVsdCh0LnJvdGF0aW9uYWwsenQpLGErPXp0LmRvdCh0LnJvdGF0aW9uYWwpLGwudm11bHQoZS5yb3RhdGlvbmFsLHp0KSxhKz16dC5kb3QoZS5yb3RhdGlvbmFsKSxhfWFkZFRvV2xhbWJkYSh0KXtjb25zdCBlPXRoaXMuamFjb2JpYW5FbGVtZW50QSxzPXRoaXMuamFjb2JpYW5FbGVtZW50QixuPXRoaXMuYmksaT10aGlzLmJqLG89cnM7bi52bGFtYmRhLmFkZFNjYWxlZFZlY3RvcihuLmludk1hc3NTb2x2ZSp0LGUuc3BhdGlhbCxuLnZsYW1iZGEpLGkudmxhbWJkYS5hZGRTY2FsZWRWZWN0b3IoaS5pbnZNYXNzU29sdmUqdCxzLnNwYXRpYWwsaS52bGFtYmRhKSxuLmludkluZXJ0aWFXb3JsZFNvbHZlLnZtdWx0KGUucm90YXRpb25hbCxvKSxuLndsYW1iZGEuYWRkU2NhbGVkVmVjdG9yKHQsbyxuLndsYW1iZGEpLGkuaW52SW5lcnRpYVdvcmxkU29sdmUudm11bHQocy5yb3RhdGlvbmFsLG8pLGkud2xhbWJkYS5hZGRTY2FsZWRWZWN0b3IodCxvLGkud2xhbWJkYSl9Y29tcHV0ZUMoKXtyZXR1cm4gdGhpcy5jb21wdXRlR2lNR3QoKSt0aGlzLmVwc319cHQuaWRDb3VudGVyPTA7Y29uc3QgbmU9bmV3IGMsaWU9bmV3IGMsb2U9bmV3IGMscmU9bmV3IGMsenQ9bmV3IGMscnM9bmV3IGM7Y2xhc3MgY3MgZXh0ZW5kcyBwdHtjb25zdHJ1Y3Rvcih0LGUscyl7cz09PXZvaWQgMCYmKHM9MWU2KSxzdXBlcih0LGUsMCxzKSx0aGlzLnJlc3RpdHV0aW9uPTAsdGhpcy5yaT1uZXcgYyx0aGlzLnJqPW5ldyBjLHRoaXMubmk9bmV3IGN9Y29tcHV0ZUIodCl7Y29uc3QgZT10aGlzLmEscz10aGlzLmIsbj10aGlzLmJpLGk9dGhpcy5iaixvPXRoaXMucmkscj10aGlzLnJqLGw9bHMsYT1hcyx1PW4udmVsb2NpdHksZD1uLmFuZ3VsYXJWZWxvY2l0eTtuLmZvcmNlLG4udG9ycXVlO2NvbnN0IGg9aS52ZWxvY2l0eSxwPWkuYW5ndWxhclZlbG9jaXR5O2kuZm9yY2UsaS50b3JxdWU7Y29uc3QgZj1ocyx5PXRoaXMuamFjb2JpYW5FbGVtZW50QSxtPXRoaXMuamFjb2JpYW5FbGVtZW50Qix3PXRoaXMubmk7by5jcm9zcyh3LGwpLHIuY3Jvc3ModyxhKSx3Lm5lZ2F0ZSh5LnNwYXRpYWwpLGwubmVnYXRlKHkucm90YXRpb25hbCksbS5zcGF0aWFsLmNvcHkodyksbS5yb3RhdGlvbmFsLmNvcHkoYSksZi5jb3B5KGkucG9zaXRpb24pLGYudmFkZChyLGYpLGYudnN1YihuLnBvc2l0aW9uLGYpLGYudnN1YihvLGYpO2NvbnN0IHY9dy5kb3QoZikseD10aGlzLnJlc3RpdHV0aW9uKzEsZz14KmguZG90KHcpLXgqdS5kb3QodykrcC5kb3QoYSktZC5kb3QobCksRT10aGlzLmNvbXB1dGVHaU1mKCk7cmV0dXJuLXYqZS1nKnMtdCpFfWdldEltcGFjdFZlbG9jaXR5QWxvbmdOb3JtYWwoKXtjb25zdCB0PXVzLGU9ZHMscz1wcyxuPWZzLGk9dnM7cmV0dXJuIHRoaXMuYmkucG9zaXRpb24udmFkZCh0aGlzLnJpLHMpLHRoaXMuYmoucG9zaXRpb24udmFkZCh0aGlzLnJqLG4pLHRoaXMuYmkuZ2V0VmVsb2NpdHlBdFdvcmxkUG9pbnQocyx0KSx0aGlzLmJqLmdldFZlbG9jaXR5QXRXb3JsZFBvaW50KG4sZSksdC52c3ViKGUsaSksdGhpcy5uaS5kb3QoaSl9fWNvbnN0IGxzPW5ldyBjLGFzPW5ldyBjLGhzPW5ldyBjLHVzPW5ldyBjLGRzPW5ldyBjLHBzPW5ldyBjLGZzPW5ldyBjLHZzPW5ldyBjO25ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjO2NsYXNzIGNlIGV4dGVuZHMgcHR7Y29uc3RydWN0b3IodCxlLHMpe3N1cGVyKHQsZSwtcyxzKSx0aGlzLnJpPW5ldyBjLHRoaXMucmo9bmV3IGMsdGhpcy50PW5ldyBjfWNvbXB1dGVCKHQpe3RoaXMuYTtjb25zdCBlPXRoaXMuYjt0aGlzLmJpLHRoaXMuYmo7Y29uc3Qgcz10aGlzLnJpLG49dGhpcy5yaixpPW1zLG89eXMscj10aGlzLnQ7cy5jcm9zcyhyLGkpLG4uY3Jvc3MocixvKTtjb25zdCBsPXRoaXMuamFjb2JpYW5FbGVtZW50QSxhPXRoaXMuamFjb2JpYW5FbGVtZW50QjtyLm5lZ2F0ZShsLnNwYXRpYWwpLGkubmVnYXRlKGwucm90YXRpb25hbCksYS5zcGF0aWFsLmNvcHkociksYS5yb3RhdGlvbmFsLmNvcHkobyk7Y29uc3QgdT10aGlzLmNvbXB1dGVHVygpLGQ9dGhpcy5jb21wdXRlR2lNZigpO3JldHVybi11KmUtdCpkfX1jb25zdCBtcz1uZXcgYyx5cz1uZXcgYztjbGFzcyBmdHtjb25zdHJ1Y3Rvcih0LGUscyl7cz1vcy5kZWZhdWx0cyhzLHtmcmljdGlvbjouMyxyZXN0aXR1dGlvbjouMyxjb250YWN0RXF1YXRpb25TdGlmZm5lc3M6MWU3LGNvbnRhY3RFcXVhdGlvblJlbGF4YXRpb246MyxmcmljdGlvbkVxdWF0aW9uU3RpZmZuZXNzOjFlNyxmcmljdGlvbkVxdWF0aW9uUmVsYXhhdGlvbjozfSksdGhpcy5pZD1mdC5pZENvdW50ZXIrKyx0aGlzLm1hdGVyaWFscz1bdCxlXSx0aGlzLmZyaWN0aW9uPXMuZnJpY3Rpb24sdGhpcy5yZXN0aXR1dGlvbj1zLnJlc3RpdHV0aW9uLHRoaXMuY29udGFjdEVxdWF0aW9uU3RpZmZuZXNzPXMuY29udGFjdEVxdWF0aW9uU3RpZmZuZXNzLHRoaXMuY29udGFjdEVxdWF0aW9uUmVsYXhhdGlvbj1zLmNvbnRhY3RFcXVhdGlvblJlbGF4YXRpb24sdGhpcy5mcmljdGlvbkVxdWF0aW9uU3RpZmZuZXNzPXMuZnJpY3Rpb25FcXVhdGlvblN0aWZmbmVzcyx0aGlzLmZyaWN0aW9uRXF1YXRpb25SZWxheGF0aW9uPXMuZnJpY3Rpb25FcXVhdGlvblJlbGF4YXRpb259fWZ0LmlkQ291bnRlcj0wO2NsYXNzIHZ0e2NvbnN0cnVjdG9yKHQpe3Q9PT12b2lkIDAmJih0PXt9KTtsZXQgZT0iIjt0eXBlb2YgdD09InN0cmluZyImJihlPXQsdD17fSksdGhpcy5uYW1lPWUsdGhpcy5pZD12dC5pZENvdW50ZXIrKyx0aGlzLmZyaWN0aW9uPXR5cGVvZiB0LmZyaWN0aW9uPCJ1Ij90LmZyaWN0aW9uOi0xLHRoaXMucmVzdGl0dXRpb249dHlwZW9mIHQucmVzdGl0dXRpb248InUiP3QucmVzdGl0dXRpb246LTF9fXZ0LmlkQ291bnRlcj0wLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBHLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjKDEsMCwwKSxuZXcgYygwLDEsMCksbmV3IGMoMCwwLDEpLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjLG5ldyBjO2NsYXNzIHdzIGV4dGVuZHMgTXtjb25zdHJ1Y3Rvcih0KXtpZihzdXBlcih7dHlwZTpNLnR5cGVzLlNQSEVSRX0pLHRoaXMucmFkaXVzPXQhPT12b2lkIDA/dDoxLHRoaXMucmFkaXVzPDApdGhyb3cgbmV3IEVycm9yKCJUaGUgc3BoZXJlIHJhZGl1cyBjYW5ub3QgYmUgbmVnYXRpdmUuIik7dGhpcy51cGRhdGVCb3VuZGluZ1NwaGVyZVJhZGl1cygpfWNhbGN1bGF0ZUxvY2FsSW5lcnRpYSh0LGUpe2U9PT12b2lkIDAmJihlPW5ldyBjKTtjb25zdCBzPTIqdCp0aGlzLnJhZGl1cyp0aGlzLnJhZGl1cy81O3JldHVybiBlLng9cyxlLnk9cyxlLno9cyxlfXZvbHVtZSgpe3JldHVybiA0Kk1hdGguUEkqTWF0aC5wb3codGhpcy5yYWRpdXMsMykvM311cGRhdGVCb3VuZGluZ1NwaGVyZVJhZGl1cygpe3RoaXMuYm91bmRpbmdTcGhlcmVSYWRpdXM9dGhpcy5yYWRpdXN9Y2FsY3VsYXRlV29ybGRBQUJCKHQsZSxzLG4pe2NvbnN0IGk9dGhpcy5yYWRpdXMsbz1bIngiLCJ5IiwieiJdO2ZvcihsZXQgcj0wO3I8by5sZW5ndGg7cisrKXtjb25zdCBsPW9bcl07c1tsXT10W2xdLWksbltsXT10W2xdK2l9fX1uZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYztjbGFzcyB4cyBleHRlbmRzIE17Y29uc3RydWN0b3IoKXtzdXBlcih7dHlwZTpNLnR5cGVzLlBMQU5FfSksdGhpcy53b3JsZE5vcm1hbD1uZXcgYyx0aGlzLndvcmxkTm9ybWFsTmVlZHNVcGRhdGU9ITAsdGhpcy5ib3VuZGluZ1NwaGVyZVJhZGl1cz1OdW1iZXIuTUFYX1ZBTFVFfWNvbXB1dGVXb3JsZE5vcm1hbCh0KXtjb25zdCBlPXRoaXMud29ybGROb3JtYWw7ZS5zZXQoMCwwLDEpLHQudm11bHQoZSxlKSx0aGlzLndvcmxkTm9ybWFsTmVlZHNVcGRhdGU9ITF9Y2FsY3VsYXRlTG9jYWxJbmVydGlhKHQsZSl7cmV0dXJuIGU9PT12b2lkIDAmJihlPW5ldyBjKSxlfXZvbHVtZSgpe3JldHVybiBOdW1iZXIuTUFYX1ZBTFVFfWNhbGN1bGF0ZVdvcmxkQUFCQih0LGUscyxuKXt0dC5zZXQoMCwwLDEpLGUudm11bHQodHQsdHQpO2NvbnN0IGk9TnVtYmVyLk1BWF9WQUxVRTtzLnNldCgtaSwtaSwtaSksbi5zZXQoaSxpLGkpLHR0Lng9PT0xP24ueD10Lng6dHQueD09PS0xJiYocy54PXQueCksdHQueT09PTE/bi55PXQueTp0dC55PT09LTEmJihzLnk9dC55KSx0dC56PT09MT9uLno9dC56OnR0Lno9PT0tMSYmKHMuej10LnopfXVwZGF0ZUJvdW5kaW5nU3BoZXJlUmFkaXVzKCl7dGhpcy5ib3VuZGluZ1NwaGVyZVJhZGl1cz1OdW1iZXIuTUFYX1ZBTFVFfX1jb25zdCB0dD1uZXcgYztuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgWCxuZXcgYyxuZXcgWCxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgWCxuZXcgYyxuZXcgayxuZXcgWDtjbGFzcyBnc3tjb25zdHJ1Y3Rvcigpe3RoaXMuZXF1YXRpb25zPVtdfXNvbHZlKHQsZSl7cmV0dXJuIDB9YWRkRXF1YXRpb24odCl7dC5lbmFibGVkJiYhdC5iaS5pc1RyaWdnZXImJiF0LmJqLmlzVHJpZ2dlciYmdGhpcy5lcXVhdGlvbnMucHVzaCh0KX1yZW1vdmVFcXVhdGlvbih0KXtjb25zdCBlPXRoaXMuZXF1YXRpb25zLHM9ZS5pbmRleE9mKHQpO3MhPT0tMSYmZS5zcGxpY2UocywxKX1yZW1vdmVBbGxFcXVhdGlvbnMoKXt0aGlzLmVxdWF0aW9ucy5sZW5ndGg9MH19Y2xhc3MgYnMgZXh0ZW5kcyBnc3tjb25zdHJ1Y3Rvcigpe3N1cGVyKCksdGhpcy5pdGVyYXRpb25zPTEwLHRoaXMudG9sZXJhbmNlPTFlLTd9c29sdmUodCxlKXtsZXQgcz0wO2NvbnN0IG49dGhpcy5pdGVyYXRpb25zLGk9dGhpcy50b2xlcmFuY2UqdGhpcy50b2xlcmFuY2Usbz10aGlzLmVxdWF0aW9ucyxyPW8ubGVuZ3RoLGw9ZS5ib2RpZXMsYT1sLmxlbmd0aCx1PXQ7bGV0IGQsaCxwLGYseSxtO2lmKHIhPT0wKWZvcihsZXQgZz0wO2chPT1hO2crKylsW2ddLnVwZGF0ZVNvbHZlTWFzc1Byb3BlcnRpZXMoKTtjb25zdCB3PXpzLHY9Q3MseD1Fczt3Lmxlbmd0aD1yLHYubGVuZ3RoPXIseC5sZW5ndGg9cjtmb3IobGV0IGc9MDtnIT09cjtnKyspe2NvbnN0IEU9b1tnXTt4W2ddPTAsdltnXT1FLmNvbXB1dGVCKHUpLHdbZ109MS9FLmNvbXB1dGVDKCl9aWYociE9PTApe2ZvcihsZXQgUz0wO1MhPT1hO1MrKyl7Y29uc3QgRj1sW1NdLFA9Ri52bGFtYmRhLFI9Ri53bGFtYmRhO1Auc2V0KDAsMCwwKSxSLnNldCgwLDAsMCl9Zm9yKHM9MDtzIT09bjtzKyspe2Y9MDtmb3IobGV0IFM9MDtTIT09cjtTKyspe2NvbnN0IEY9b1tTXTtkPXZbU10saD13W1NdLG09eFtTXSx5PUYuY29tcHV0ZUdXbGFtYmRhKCkscD1oKihkLXktRi5lcHMqbSksbStwPEYubWluRm9yY2U/cD1GLm1pbkZvcmNlLW06bStwPkYubWF4Rm9yY2UmJihwPUYubWF4Rm9yY2UtbSkseFtTXSs9cCxmKz1wPjA/cDotcCxGLmFkZFRvV2xhbWJkYShwKX1pZihmKmY8aSlicmVha31mb3IobGV0IFM9MDtTIT09YTtTKyspe2NvbnN0IEY9bFtTXSxQPUYudmVsb2NpdHksUj1GLmFuZ3VsYXJWZWxvY2l0eTtGLnZsYW1iZGEudm11bChGLmxpbmVhckZhY3RvcixGLnZsYW1iZGEpLFAudmFkZChGLnZsYW1iZGEsUCksRi53bGFtYmRhLnZtdWwoRi5hbmd1bGFyRmFjdG9yLEYud2xhbWJkYSksUi52YWRkKEYud2xhbWJkYSxSKX1sZXQgZz1vLmxlbmd0aDtjb25zdCBFPTEvdTtmb3IoO2ctLTspb1tnXS5tdWx0aXBsaWVyPXhbZ10qRX1yZXR1cm4gc319Y29uc3QgRXM9W10senM9W10sQ3M9W107Y2xhc3MgU3N7Y29uc3RydWN0b3IoKXt0aGlzLm9iamVjdHM9W10sdGhpcy50eXBlPU9iamVjdH1yZWxlYXNlKCl7Y29uc3QgdD1hcmd1bWVudHMubGVuZ3RoO2ZvcihsZXQgZT0wO2UhPT10O2UrKyl0aGlzLm9iamVjdHMucHVzaChlPDB8fGFyZ3VtZW50cy5sZW5ndGg8PWU/dm9pZCAwOmFyZ3VtZW50c1tlXSk7cmV0dXJuIHRoaXN9Z2V0KCl7cmV0dXJuIHRoaXMub2JqZWN0cy5sZW5ndGg9PT0wP3RoaXMuY29uc3RydWN0T2JqZWN0KCk6dGhpcy5vYmplY3RzLnBvcCgpfWNvbnN0cnVjdE9iamVjdCgpe3Rocm93IG5ldyBFcnJvcigiY29uc3RydWN0T2JqZWN0KCkgbm90IGltcGxlbWVudGVkIGluIHRoaXMgUG9vbCBzdWJjbGFzcyB5ZXQhIil9cmVzaXplKHQpe2NvbnN0IGU9dGhpcy5vYmplY3RzO2Zvcig7ZS5sZW5ndGg+dDspZS5wb3AoKTtmb3IoO2UubGVuZ3RoPHQ7KWUucHVzaCh0aGlzLmNvbnN0cnVjdE9iamVjdCgpKTtyZXR1cm4gdGhpc319Y2xhc3MgQXMgZXh0ZW5kcyBTc3tjb25zdHJ1Y3Rvcigpe3N1cGVyKC4uLmFyZ3VtZW50cyksdGhpcy50eXBlPWN9Y29uc3RydWN0T2JqZWN0KCl7cmV0dXJuIG5ldyBjfX1jb25zdCBXPXtzcGhlcmVTcGhlcmU6TS50eXBlcy5TUEhFUkUsc3BoZXJlUGxhbmU6TS50eXBlcy5TUEhFUkV8TS50eXBlcy5QTEFORSxib3hCb3g6TS50eXBlcy5CT1h8TS50eXBlcy5CT1gsc3BoZXJlQm94Ok0udHlwZXMuU1BIRVJFfE0udHlwZXMuQk9YLHBsYW5lQm94Ok0udHlwZXMuUExBTkV8TS50eXBlcy5CT1gsY29udmV4Q29udmV4Ok0udHlwZXMuQ09OVkVYUE9MWUhFRFJPTixzcGhlcmVDb252ZXg6TS50eXBlcy5TUEhFUkV8TS50eXBlcy5DT05WRVhQT0xZSEVEUk9OLHBsYW5lQ29udmV4Ok0udHlwZXMuUExBTkV8TS50eXBlcy5DT05WRVhQT0xZSEVEUk9OLGJveENvbnZleDpNLnR5cGVzLkJPWHxNLnR5cGVzLkNPTlZFWFBPTFlIRURST04sc3BoZXJlSGVpZ2h0ZmllbGQ6TS50eXBlcy5TUEhFUkV8TS50eXBlcy5IRUlHSFRGSUVMRCxib3hIZWlnaHRmaWVsZDpNLnR5cGVzLkJPWHxNLnR5cGVzLkhFSUdIVEZJRUxELGNvbnZleEhlaWdodGZpZWxkOk0udHlwZXMuQ09OVkVYUE9MWUhFRFJPTnxNLnR5cGVzLkhFSUdIVEZJRUxELHNwaGVyZVBhcnRpY2xlOk0udHlwZXMuUEFSVElDTEV8TS50eXBlcy5TUEhFUkUscGxhbmVQYXJ0aWNsZTpNLnR5cGVzLlBMQU5FfE0udHlwZXMuUEFSVElDTEUsYm94UGFydGljbGU6TS50eXBlcy5CT1h8TS50eXBlcy5QQVJUSUNMRSxjb252ZXhQYXJ0aWNsZTpNLnR5cGVzLlBBUlRJQ0xFfE0udHlwZXMuQ09OVkVYUE9MWUhFRFJPTixjeWxpbmRlckN5bGluZGVyOk0udHlwZXMuQ1lMSU5ERVIsc3BoZXJlQ3lsaW5kZXI6TS50eXBlcy5TUEhFUkV8TS50eXBlcy5DWUxJTkRFUixwbGFuZUN5bGluZGVyOk0udHlwZXMuUExBTkV8TS50eXBlcy5DWUxJTkRFUixib3hDeWxpbmRlcjpNLnR5cGVzLkJPWHxNLnR5cGVzLkNZTElOREVSLGNvbnZleEN5bGluZGVyOk0udHlwZXMuQ09OVkVYUE9MWUhFRFJPTnxNLnR5cGVzLkNZTElOREVSLGhlaWdodGZpZWxkQ3lsaW5kZXI6TS50eXBlcy5IRUlHSFRGSUVMRHxNLnR5cGVzLkNZTElOREVSLHBhcnRpY2xlQ3lsaW5kZXI6TS50eXBlcy5QQVJUSUNMRXxNLnR5cGVzLkNZTElOREVSLHNwaGVyZVRyaW1lc2g6TS50eXBlcy5TUEhFUkV8TS50eXBlcy5UUklNRVNILHBsYW5lVHJpbWVzaDpNLnR5cGVzLlBMQU5FfE0udHlwZXMuVFJJTUVTSH07Y2xhc3MgTnN7Z2V0W1cuc3BoZXJlU3BoZXJlXSgpe3JldHVybiB0aGlzLnNwaGVyZVNwaGVyZX1nZXRbVy5zcGhlcmVQbGFuZV0oKXtyZXR1cm4gdGhpcy5zcGhlcmVQbGFuZX1nZXRbVy5ib3hCb3hdKCl7cmV0dXJuIHRoaXMuYm94Qm94fWdldFtXLnNwaGVyZUJveF0oKXtyZXR1cm4gdGhpcy5zcGhlcmVCb3h9Z2V0W1cucGxhbmVCb3hdKCl7cmV0dXJuIHRoaXMucGxhbmVCb3h9Z2V0W1cuY29udmV4Q29udmV4XSgpe3JldHVybiB0aGlzLmNvbnZleENvbnZleH1nZXRbVy5zcGhlcmVDb252ZXhdKCl7cmV0dXJuIHRoaXMuc3BoZXJlQ29udmV4fWdldFtXLnBsYW5lQ29udmV4XSgpe3JldHVybiB0aGlzLnBsYW5lQ29udmV4fWdldFtXLmJveENvbnZleF0oKXtyZXR1cm4gdGhpcy5ib3hDb252ZXh9Z2V0W1cuc3BoZXJlSGVpZ2h0ZmllbGRdKCl7cmV0dXJuIHRoaXMuc3BoZXJlSGVpZ2h0ZmllbGR9Z2V0W1cuYm94SGVpZ2h0ZmllbGRdKCl7cmV0dXJuIHRoaXMuYm94SGVpZ2h0ZmllbGR9Z2V0W1cuY29udmV4SGVpZ2h0ZmllbGRdKCl7cmV0dXJuIHRoaXMuY29udmV4SGVpZ2h0ZmllbGR9Z2V0W1cuc3BoZXJlUGFydGljbGVdKCl7cmV0dXJuIHRoaXMuc3BoZXJlUGFydGljbGV9Z2V0W1cucGxhbmVQYXJ0aWNsZV0oKXtyZXR1cm4gdGhpcy5wbGFuZVBhcnRpY2xlfWdldFtXLmJveFBhcnRpY2xlXSgpe3JldHVybiB0aGlzLmJveFBhcnRpY2xlfWdldFtXLmNvbnZleFBhcnRpY2xlXSgpe3JldHVybiB0aGlzLmNvbnZleFBhcnRpY2xlfWdldFtXLmN5bGluZGVyQ3lsaW5kZXJdKCl7cmV0dXJuIHRoaXMuY29udmV4Q29udmV4fWdldFtXLnNwaGVyZUN5bGluZGVyXSgpe3JldHVybiB0aGlzLnNwaGVyZUNvbnZleH1nZXRbVy5wbGFuZUN5bGluZGVyXSgpe3JldHVybiB0aGlzLnBsYW5lQ29udmV4fWdldFtXLmJveEN5bGluZGVyXSgpe3JldHVybiB0aGlzLmJveENvbnZleH1nZXRbVy5jb252ZXhDeWxpbmRlcl0oKXtyZXR1cm4gdGhpcy5jb252ZXhDb252ZXh9Z2V0W1cuaGVpZ2h0ZmllbGRDeWxpbmRlcl0oKXtyZXR1cm4gdGhpcy5oZWlnaHRmaWVsZEN5bGluZGVyfWdldFtXLnBhcnRpY2xlQ3lsaW5kZXJdKCl7cmV0dXJuIHRoaXMucGFydGljbGVDeWxpbmRlcn1nZXRbVy5zcGhlcmVUcmltZXNoXSgpe3JldHVybiB0aGlzLnNwaGVyZVRyaW1lc2h9Z2V0W1cucGxhbmVUcmltZXNoXSgpe3JldHVybiB0aGlzLnBsYW5lVHJpbWVzaH1jb25zdHJ1Y3Rvcih0KXt0aGlzLmNvbnRhY3RQb2ludFBvb2w9W10sdGhpcy5mcmljdGlvbkVxdWF0aW9uUG9vbD1bXSx0aGlzLnJlc3VsdD1bXSx0aGlzLmZyaWN0aW9uUmVzdWx0PVtdLHRoaXMudjNwb29sPW5ldyBBcyx0aGlzLndvcmxkPXQsdGhpcy5jdXJyZW50Q29udGFjdE1hdGVyaWFsPXQuZGVmYXVsdENvbnRhY3RNYXRlcmlhbCx0aGlzLmVuYWJsZUZyaWN0aW9uUmVkdWN0aW9uPSExfWNyZWF0ZUNvbnRhY3RFcXVhdGlvbih0LGUscyxuLGksbyl7bGV0IHI7dGhpcy5jb250YWN0UG9pbnRQb29sLmxlbmd0aD8ocj10aGlzLmNvbnRhY3RQb2ludFBvb2wucG9wKCksci5iaT10LHIuYmo9ZSk6cj1uZXcgY3ModCxlKSxyLmVuYWJsZWQ9dC5jb2xsaXNpb25SZXNwb25zZSYmZS5jb2xsaXNpb25SZXNwb25zZSYmcy5jb2xsaXNpb25SZXNwb25zZSYmbi5jb2xsaXNpb25SZXNwb25zZTtjb25zdCBsPXRoaXMuY3VycmVudENvbnRhY3RNYXRlcmlhbDtyLnJlc3RpdHV0aW9uPWwucmVzdGl0dXRpb24sci5zZXRTcG9va1BhcmFtcyhsLmNvbnRhY3RFcXVhdGlvblN0aWZmbmVzcyxsLmNvbnRhY3RFcXVhdGlvblJlbGF4YXRpb24sdGhpcy53b3JsZC5kdCk7Y29uc3QgYT1zLm1hdGVyaWFsfHx0Lm1hdGVyaWFsLHU9bi5tYXRlcmlhbHx8ZS5tYXRlcmlhbDtyZXR1cm4gYSYmdSYmYS5yZXN0aXR1dGlvbj49MCYmdS5yZXN0aXR1dGlvbj49MCYmKHIucmVzdGl0dXRpb249YS5yZXN0aXR1dGlvbip1LnJlc3RpdHV0aW9uKSxyLnNpPWl8fHMsci5zaj1vfHxuLHJ9Y3JlYXRlRnJpY3Rpb25FcXVhdGlvbnNGcm9tQ29udGFjdCh0LGUpe2NvbnN0IHM9dC5iaSxuPXQuYmosaT10LnNpLG89dC5zaixyPXRoaXMud29ybGQsbD10aGlzLmN1cnJlbnRDb250YWN0TWF0ZXJpYWw7bGV0IGE9bC5mcmljdGlvbjtjb25zdCB1PWkubWF0ZXJpYWx8fHMubWF0ZXJpYWwsZD1vLm1hdGVyaWFsfHxuLm1hdGVyaWFsO2lmKHUmJmQmJnUuZnJpY3Rpb24+PTAmJmQuZnJpY3Rpb24+PTAmJihhPXUuZnJpY3Rpb24qZC5mcmljdGlvbiksYT4wKXtjb25zdCBoPWEqKHIuZnJpY3Rpb25HcmF2aXR5fHxyLmdyYXZpdHkpLmxlbmd0aCgpO2xldCBwPXMuaW52TWFzcytuLmludk1hc3M7cD4wJiYocD0xL3ApO2NvbnN0IGY9dGhpcy5mcmljdGlvbkVxdWF0aW9uUG9vbCx5PWYubGVuZ3RoP2YucG9wKCk6bmV3IGNlKHMsbixoKnApLG09Zi5sZW5ndGg/Zi5wb3AoKTpuZXcgY2UocyxuLGgqcCk7cmV0dXJuIHkuYmk9bS5iaT1zLHkuYmo9bS5iaj1uLHkubWluRm9yY2U9bS5taW5Gb3JjZT0taCpwLHkubWF4Rm9yY2U9bS5tYXhGb3JjZT1oKnAseS5yaS5jb3B5KHQucmkpLHkucmouY29weSh0LnJqKSxtLnJpLmNvcHkodC5yaSksbS5yai5jb3B5KHQucmopLHQubmkudGFuZ2VudHMoeS50LG0udCkseS5zZXRTcG9va1BhcmFtcyhsLmZyaWN0aW9uRXF1YXRpb25TdGlmZm5lc3MsbC5mcmljdGlvbkVxdWF0aW9uUmVsYXhhdGlvbixyLmR0KSxtLnNldFNwb29rUGFyYW1zKGwuZnJpY3Rpb25FcXVhdGlvblN0aWZmbmVzcyxsLmZyaWN0aW9uRXF1YXRpb25SZWxheGF0aW9uLHIuZHQpLHkuZW5hYmxlZD1tLmVuYWJsZWQ9dC5lbmFibGVkLGUucHVzaCh5LG0pLCEwfXJldHVybiExfWNyZWF0ZUZyaWN0aW9uRnJvbUF2ZXJhZ2UodCl7bGV0IGU9dGhpcy5yZXN1bHRbdGhpcy5yZXN1bHQubGVuZ3RoLTFdO2lmKCF0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3QoZSx0aGlzLmZyaWN0aW9uUmVzdWx0KXx8dD09PTEpcmV0dXJuO2NvbnN0IHM9dGhpcy5mcmljdGlvblJlc3VsdFt0aGlzLmZyaWN0aW9uUmVzdWx0Lmxlbmd0aC0yXSxuPXRoaXMuZnJpY3Rpb25SZXN1bHRbdGhpcy5mcmljdGlvblJlc3VsdC5sZW5ndGgtMV07Y3Quc2V0WmVybygpLGF0LnNldFplcm8oKSxodC5zZXRaZXJvKCk7Y29uc3QgaT1lLmJpO2UuYmo7Zm9yKGxldCByPTA7ciE9PXQ7cisrKWU9dGhpcy5yZXN1bHRbdGhpcy5yZXN1bHQubGVuZ3RoLTEtcl0sZS5iaSE9PWk/KGN0LnZhZGQoZS5uaSxjdCksYXQudmFkZChlLnJpLGF0KSxodC52YWRkKGUucmosaHQpKTooY3QudnN1YihlLm5pLGN0KSxhdC52YWRkKGUucmosYXQpLGh0LnZhZGQoZS5yaSxodCkpO2NvbnN0IG89MS90O2F0LnNjYWxlKG8scy5yaSksaHQuc2NhbGUobyxzLnJqKSxuLnJpLmNvcHkocy5yaSksbi5yai5jb3B5KHMucmopLGN0Lm5vcm1hbGl6ZSgpLGN0LnRhbmdlbnRzKHMudCxuLnQpfWdldENvbnRhY3RzKHQsZSxzLG4saSxvLHIpe3RoaXMuY29udGFjdFBvaW50UG9vbD1pLHRoaXMuZnJpY3Rpb25FcXVhdGlvblBvb2w9cix0aGlzLnJlc3VsdD1uLHRoaXMuZnJpY3Rpb25SZXN1bHQ9bztjb25zdCBsPVRzLGE9QnMsdT1NcyxkPUZzO2ZvcihsZXQgaD0wLHA9dC5sZW5ndGg7aCE9PXA7aCsrKXtjb25zdCBmPXRbaF0seT1lW2hdO2xldCBtPW51bGw7Zi5tYXRlcmlhbCYmeS5tYXRlcmlhbCYmKG09cy5nZXRDb250YWN0TWF0ZXJpYWwoZi5tYXRlcmlhbCx5Lm1hdGVyaWFsKXx8bnVsbCk7Y29uc3Qgdz1mLnR5cGUmVC5LSU5FTUFUSUMmJnkudHlwZSZULlNUQVRJQ3x8Zi50eXBlJlQuU1RBVElDJiZ5LnR5cGUmVC5LSU5FTUFUSUN8fGYudHlwZSZULktJTkVNQVRJQyYmeS50eXBlJlQuS0lORU1BVElDO2ZvcihsZXQgdj0wO3Y8Zi5zaGFwZXMubGVuZ3RoO3YrKyl7Zi5xdWF0ZXJuaW9uLm11bHQoZi5zaGFwZU9yaWVudGF0aW9uc1t2XSxsKSxmLnF1YXRlcm5pb24udm11bHQoZi5zaGFwZU9mZnNldHNbdl0sdSksdS52YWRkKGYucG9zaXRpb24sdSk7Y29uc3QgeD1mLnNoYXBlc1t2XTtmb3IobGV0IGc9MDtnPHkuc2hhcGVzLmxlbmd0aDtnKyspe3kucXVhdGVybmlvbi5tdWx0KHkuc2hhcGVPcmllbnRhdGlvbnNbZ10sYSkseS5xdWF0ZXJuaW9uLnZtdWx0KHkuc2hhcGVPZmZzZXRzW2ddLGQpLGQudmFkZCh5LnBvc2l0aW9uLGQpO2NvbnN0IEU9eS5zaGFwZXNbZ107aWYoISh4LmNvbGxpc2lvbkZpbHRlck1hc2smRS5jb2xsaXNpb25GaWx0ZXJHcm91cCYmRS5jb2xsaXNpb25GaWx0ZXJNYXNrJnguY29sbGlzaW9uRmlsdGVyR3JvdXApfHx1LmRpc3RhbmNlVG8oZCk+eC5ib3VuZGluZ1NwaGVyZVJhZGl1cytFLmJvdW5kaW5nU3BoZXJlUmFkaXVzKWNvbnRpbnVlO2xldCBTPW51bGw7eC5tYXRlcmlhbCYmRS5tYXRlcmlhbCYmKFM9cy5nZXRDb250YWN0TWF0ZXJpYWwoeC5tYXRlcmlhbCxFLm1hdGVyaWFsKXx8bnVsbCksdGhpcy5jdXJyZW50Q29udGFjdE1hdGVyaWFsPVN8fG18fHMuZGVmYXVsdENvbnRhY3RNYXRlcmlhbDtjb25zdCBGPXgudHlwZXxFLnR5cGUsUD10aGlzW0ZdO2lmKFApe2xldCBSPSExO3gudHlwZTxFLnR5cGU/Uj1QLmNhbGwodGhpcyx4LEUsdSxkLGwsYSxmLHkseCxFLHcpOlI9UC5jYWxsKHRoaXMsRSx4LGQsdSxhLGwseSxmLHgsRSx3KSxSJiZ3JiYocy5zaGFwZU92ZXJsYXBLZWVwZXIuc2V0KHguaWQsRS5pZCkscy5ib2R5T3ZlcmxhcEtlZXBlci5zZXQoZi5pZCx5LmlkKSl9fX19fXNwaGVyZVNwaGVyZSh0LGUscyxuLGksbyxyLGwsYSx1LGQpe2lmKGQpcmV0dXJuIHMuZGlzdGFuY2VTcXVhcmVkKG4pPCh0LnJhZGl1cytlLnJhZGl1cykqKjI7Y29uc3QgaD10aGlzLmNyZWF0ZUNvbnRhY3RFcXVhdGlvbihyLGwsdCxlLGEsdSk7bi52c3ViKHMsaC5uaSksaC5uaS5ub3JtYWxpemUoKSxoLnJpLmNvcHkoaC5uaSksaC5yai5jb3B5KGgubmkpLGgucmkuc2NhbGUodC5yYWRpdXMsaC5yaSksaC5yai5zY2FsZSgtZS5yYWRpdXMsaC5yaiksaC5yaS52YWRkKHMsaC5yaSksaC5yaS52c3ViKHIucG9zaXRpb24saC5yaSksaC5yai52YWRkKG4saC5yaiksaC5yai52c3ViKGwucG9zaXRpb24saC5yaiksdGhpcy5yZXN1bHQucHVzaChoKSx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3QoaCx0aGlzLmZyaWN0aW9uUmVzdWx0KX1zcGhlcmVQbGFuZSh0LGUscyxuLGksbyxyLGwsYSx1LGQpe2NvbnN0IGg9dGhpcy5jcmVhdGVDb250YWN0RXF1YXRpb24ocixsLHQsZSxhLHUpO2lmKGgubmkuc2V0KDAsMCwxKSxvLnZtdWx0KGgubmksaC5uaSksaC5uaS5uZWdhdGUoaC5uaSksaC5uaS5ub3JtYWxpemUoKSxoLm5pLnNjYWxlKHQucmFkaXVzLGgucmkpLHMudnN1YihuLEN0KSxoLm5pLnNjYWxlKGgubmkuZG90KEN0KSxsZSksQ3QudnN1YihsZSxoLnJqKSwtQ3QuZG90KGgubmkpPD10LnJhZGl1cyl7aWYoZClyZXR1cm4hMDtjb25zdCBwPWgucmksZj1oLnJqO3AudmFkZChzLHApLHAudnN1YihyLnBvc2l0aW9uLHApLGYudmFkZChuLGYpLGYudnN1YihsLnBvc2l0aW9uLGYpLHRoaXMucmVzdWx0LnB1c2goaCksdGhpcy5jcmVhdGVGcmljdGlvbkVxdWF0aW9uc0Zyb21Db250YWN0KGgsdGhpcy5mcmljdGlvblJlc3VsdCl9fWJveEJveCh0LGUscyxuLGksbyxyLGwsYSx1LGQpe3JldHVybiB0LmNvbnZleFBvbHloZWRyb25SZXByZXNlbnRhdGlvbi5tYXRlcmlhbD10Lm1hdGVyaWFsLGUuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLm1hdGVyaWFsPWUubWF0ZXJpYWwsdC5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24uY29sbGlzaW9uUmVzcG9uc2U9dC5jb2xsaXNpb25SZXNwb25zZSxlLmNvbnZleFBvbHloZWRyb25SZXByZXNlbnRhdGlvbi5jb2xsaXNpb25SZXNwb25zZT1lLmNvbGxpc2lvblJlc3BvbnNlLHRoaXMuY29udmV4Q29udmV4KHQuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLGUuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLHMsbixpLG8scixsLHQsZSxkKX1zcGhlcmVCb3godCxlLHMsbixpLG8scixsLGEsdSxkKXtjb25zdCBoPXRoaXMudjNwb29sLHA9bm47cy52c3ViKG4sU3QpLGUuZ2V0U2lkZU5vcm1hbHMocCxvKTtjb25zdCBmPXQucmFkaXVzO2xldCB5PSExO2NvbnN0IG09cm4sdz1jbix2PWxuO2xldCB4PW51bGwsZz0wLEU9MCxTPTAsRj1udWxsO2ZvcihsZXQgej0wLFY9cC5sZW5ndGg7eiE9PVYmJnk9PT0hMTt6Kyspe2NvbnN0IF89dG47Xy5jb3B5KHBbel0pO2NvbnN0IE89Xy5sZW5ndGgoKTtfLm5vcm1hbGl6ZSgpO2NvbnN0IFU9U3QuZG90KF8pO2lmKFU8TytmJiZVPjApe2NvbnN0IEQ9ZW4sST1zbjtELmNvcHkocFsoeisxKSUzXSksSS5jb3B5KHBbKHorMiklM10pO2NvbnN0IHV0PUQubGVuZ3RoKCksTnQ9SS5sZW5ndGgoKTtELm5vcm1hbGl6ZSgpLEkubm9ybWFsaXplKCk7Y29uc3QgTHQ9U3QuZG90KEQpLE90PVN0LmRvdChJKTtpZihMdDx1dCYmTHQ+LXV0JiZPdDxOdCYmT3Q+LU50KXtjb25zdCBtZT1NYXRoLmFicyhVLU8tZik7aWYoKEY9PT1udWxsfHxtZTxGKSYmKEY9bWUsRT1MdCxTPU90LHg9TyxtLmNvcHkoXyksdy5jb3B5KEQpLHYuY29weShJKSxnKyssZCkpcmV0dXJuITB9fX1pZihnKXt5PSEwO2NvbnN0IHo9dGhpcy5jcmVhdGVDb250YWN0RXF1YXRpb24ocixsLHQsZSxhLHUpO20uc2NhbGUoLWYsei5yaSksei5uaS5jb3B5KG0pLHoubmkubmVnYXRlKHoubmkpLG0uc2NhbGUoeCxtKSx3LnNjYWxlKEUsdyksbS52YWRkKHcsbSksdi5zY2FsZShTLHYpLG0udmFkZCh2LHoucmopLHoucmkudmFkZChzLHoucmkpLHoucmkudnN1YihyLnBvc2l0aW9uLHoucmkpLHoucmoudmFkZChuLHoucmopLHoucmoudnN1YihsLnBvc2l0aW9uLHoucmopLHRoaXMucmVzdWx0LnB1c2goeiksdGhpcy5jcmVhdGVGcmljdGlvbkVxdWF0aW9uc0Zyb21Db250YWN0KHosdGhpcy5mcmljdGlvblJlc3VsdCl9bGV0IFA9aC5nZXQoKTtjb25zdCBSPW9uO2ZvcihsZXQgej0wO3ohPT0yJiYheTt6KyspZm9yKGxldCBWPTA7ViE9PTImJiF5O1YrKylmb3IobGV0IF89MDtfIT09MiYmIXk7XysrKWlmKFAuc2V0KDAsMCwwKSx6P1AudmFkZChwWzBdLFApOlAudnN1YihwWzBdLFApLFY/UC52YWRkKHBbMV0sUCk6UC52c3ViKHBbMV0sUCksXz9QLnZhZGQocFsyXSxQKTpQLnZzdWIocFsyXSxQKSxuLnZhZGQoUCxSKSxSLnZzdWIocyxSKSxSLmxlbmd0aFNxdWFyZWQoKTxmKmYpe2lmKGQpcmV0dXJuITA7eT0hMDtjb25zdCBPPXRoaXMuY3JlYXRlQ29udGFjdEVxdWF0aW9uKHIsbCx0LGUsYSx1KTtPLnJpLmNvcHkoUiksTy5yaS5ub3JtYWxpemUoKSxPLm5pLmNvcHkoTy5yaSksTy5yaS5zY2FsZShmLE8ucmkpLE8ucmouY29weShQKSxPLnJpLnZhZGQocyxPLnJpKSxPLnJpLnZzdWIoci5wb3NpdGlvbixPLnJpKSxPLnJqLnZhZGQobixPLnJqKSxPLnJqLnZzdWIobC5wb3NpdGlvbixPLnJqKSx0aGlzLnJlc3VsdC5wdXNoKE8pLHRoaXMuY3JlYXRlRnJpY3Rpb25FcXVhdGlvbnNGcm9tQ29udGFjdChPLHRoaXMuZnJpY3Rpb25SZXN1bHQpfWgucmVsZWFzZShQKSxQPW51bGw7Y29uc3QgQj1oLmdldCgpLHE9aC5nZXQoKSxMPWguZ2V0KCksYj1oLmdldCgpLE49aC5nZXQoKSxBPXAubGVuZ3RoO2ZvcihsZXQgej0wO3ohPT1BJiYheTt6KyspZm9yKGxldCBWPTA7ViE9PUEmJiF5O1YrKylpZih6JTMhPT1WJTMpe3BbVl0uY3Jvc3MocFt6XSxCKSxCLm5vcm1hbGl6ZSgpLHBbel0udmFkZChwW1ZdLHEpLEwuY29weShzKSxMLnZzdWIocSxMKSxMLnZzdWIobixMKTtjb25zdCBfPUwuZG90KEIpO0Iuc2NhbGUoXyxiKTtsZXQgTz0wO2Zvcig7Tz09PXolM3x8Tz09PVYlMzspTysrO04uY29weShzKSxOLnZzdWIoYixOKSxOLnZzdWIocSxOKSxOLnZzdWIobixOKTtjb25zdCBVPU1hdGguYWJzKF8pLEQ9Ti5sZW5ndGgoKTtpZihVPHBbT10ubGVuZ3RoKCkmJkQ8Zil7aWYoZClyZXR1cm4hMDt5PSEwO2NvbnN0IEk9dGhpcy5jcmVhdGVDb250YWN0RXF1YXRpb24ocixsLHQsZSxhLHUpO3EudmFkZChiLEkucmopLEkucmouY29weShJLnJqKSxOLm5lZ2F0ZShJLm5pKSxJLm5pLm5vcm1hbGl6ZSgpLEkucmkuY29weShJLnJqKSxJLnJpLnZhZGQobixJLnJpKSxJLnJpLnZzdWIocyxJLnJpKSxJLnJpLm5vcm1hbGl6ZSgpLEkucmkuc2NhbGUoZixJLnJpKSxJLnJpLnZhZGQocyxJLnJpKSxJLnJpLnZzdWIoci5wb3NpdGlvbixJLnJpKSxJLnJqLnZhZGQobixJLnJqKSxJLnJqLnZzdWIobC5wb3NpdGlvbixJLnJqKSx0aGlzLnJlc3VsdC5wdXNoKEkpLHRoaXMuY3JlYXRlRnJpY3Rpb25FcXVhdGlvbnNGcm9tQ29udGFjdChJLHRoaXMuZnJpY3Rpb25SZXN1bHQpfX1oLnJlbGVhc2UoQixxLEwsYixOKX1wbGFuZUJveCh0LGUscyxuLGksbyxyLGwsYSx1LGQpe3JldHVybiBlLmNvbnZleFBvbHloZWRyb25SZXByZXNlbnRhdGlvbi5tYXRlcmlhbD1lLm1hdGVyaWFsLGUuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLmNvbGxpc2lvblJlc3BvbnNlPWUuY29sbGlzaW9uUmVzcG9uc2UsZS5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24uaWQ9ZS5pZCx0aGlzLnBsYW5lQ29udmV4KHQsZS5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24scyxuLGksbyxyLGwsdCxlLGQpfWNvbnZleENvbnZleCh0LGUscyxuLGksbyxyLGwsYSx1LGQsaCxwKXtjb25zdCBmPXpuO2lmKCEocy5kaXN0YW5jZVRvKG4pPnQuYm91bmRpbmdTcGhlcmVSYWRpdXMrZS5ib3VuZGluZ1NwaGVyZVJhZGl1cykmJnQuZmluZFNlcGFyYXRpbmdBeGlzKGUscyxpLG4sbyxmLGgscCkpe2NvbnN0IHk9W10sbT1Dbjt0LmNsaXBBZ2FpbnN0SHVsbChzLGksZSxuLG8sZiwtMTAwLDEwMCx5KTtsZXQgdz0wO2ZvcihsZXQgdj0wO3YhPT15Lmxlbmd0aDt2Kyspe2lmKGQpcmV0dXJuITA7Y29uc3QgeD10aGlzLmNyZWF0ZUNvbnRhY3RFcXVhdGlvbihyLGwsdCxlLGEsdSksZz14LnJpLEU9eC5yajtmLm5lZ2F0ZSh4Lm5pKSx5W3ZdLm5vcm1hbC5uZWdhdGUobSksbS5zY2FsZSh5W3ZdLmRlcHRoLG0pLHlbdl0ucG9pbnQudmFkZChtLGcpLEUuY29weSh5W3ZdLnBvaW50KSxnLnZzdWIocyxnKSxFLnZzdWIobixFKSxnLnZhZGQocyxnKSxnLnZzdWIoci5wb3NpdGlvbixnKSxFLnZhZGQobixFKSxFLnZzdWIobC5wb3NpdGlvbixFKSx0aGlzLnJlc3VsdC5wdXNoKHgpLHcrKyx0aGlzLmVuYWJsZUZyaWN0aW9uUmVkdWN0aW9ufHx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3QoeCx0aGlzLmZyaWN0aW9uUmVzdWx0KX10aGlzLmVuYWJsZUZyaWN0aW9uUmVkdWN0aW9uJiZ3JiZ0aGlzLmNyZWF0ZUZyaWN0aW9uRnJvbUF2ZXJhZ2Uodyl9fXNwaGVyZUNvbnZleCh0LGUscyxuLGksbyxyLGwsYSx1LGQpe2NvbnN0IGg9dGhpcy52M3Bvb2w7cy52c3ViKG4sYW4pO2NvbnN0IHA9ZS5mYWNlTm9ybWFscyxmPWUuZmFjZXMseT1lLnZlcnRpY2VzLG09dC5yYWRpdXM7bGV0IHc9ITE7Zm9yKGxldCB2PTA7diE9PXkubGVuZ3RoO3YrKyl7Y29uc3QgeD15W3ZdLGc9cG47by52bXVsdCh4LGcpLG4udmFkZChnLGcpO2NvbnN0IEU9ZG47aWYoZy52c3ViKHMsRSksRS5sZW5ndGhTcXVhcmVkKCk8bSptKXtpZihkKXJldHVybiEwO3c9ITA7Y29uc3QgUz10aGlzLmNyZWF0ZUNvbnRhY3RFcXVhdGlvbihyLGwsdCxlLGEsdSk7Uy5yaS5jb3B5KEUpLFMucmkubm9ybWFsaXplKCksUy5uaS5jb3B5KFMucmkpLFMucmkuc2NhbGUobSxTLnJpKSxnLnZzdWIobixTLnJqKSxTLnJpLnZhZGQocyxTLnJpKSxTLnJpLnZzdWIoci5wb3NpdGlvbixTLnJpKSxTLnJqLnZhZGQobixTLnJqKSxTLnJqLnZzdWIobC5wb3NpdGlvbixTLnJqKSx0aGlzLnJlc3VsdC5wdXNoKFMpLHRoaXMuY3JlYXRlRnJpY3Rpb25FcXVhdGlvbnNGcm9tQ29udGFjdChTLHRoaXMuZnJpY3Rpb25SZXN1bHQpO3JldHVybn19Zm9yKGxldCB2PTAseD1mLmxlbmd0aDt2IT09eCYmdz09PSExO3YrKyl7Y29uc3QgZz1wW3ZdLEU9Zlt2XSxTPWZuO28udm11bHQoZyxTKTtjb25zdCBGPXZuO28udm11bHQoeVtFWzBdXSxGKSxGLnZhZGQobixGKTtjb25zdCBQPW1uO1Muc2NhbGUoLW0sUCkscy52YWRkKFAsUCk7Y29uc3QgUj15bjtQLnZzdWIoRixSKTtjb25zdCBCPVIuZG90KFMpLHE9d247aWYocy52c3ViKEYscSksQjwwJiZxLmRvdChTKT4wKXtjb25zdCBMPVtdO2ZvcihsZXQgYj0wLE49RS5sZW5ndGg7YiE9PU47YisrKXtjb25zdCBBPWguZ2V0KCk7by52bXVsdCh5W0VbYl1dLEEpLG4udmFkZChBLEEpLEwucHVzaChBKX1pZihRcyhMLFMscykpe2lmKGQpcmV0dXJuITA7dz0hMDtjb25zdCBiPXRoaXMuY3JlYXRlQ29udGFjdEVxdWF0aW9uKHIsbCx0LGUsYSx1KTtTLnNjYWxlKC1tLGIucmkpLFMubmVnYXRlKGIubmkpO2NvbnN0IE49aC5nZXQoKTtTLnNjYWxlKC1CLE4pO2NvbnN0IEE9aC5nZXQoKTtTLnNjYWxlKC1tLEEpLHMudnN1YihuLGIucmopLGIucmoudmFkZChBLGIucmopLGIucmoudmFkZChOLGIucmopLGIucmoudmFkZChuLGIucmopLGIucmoudnN1YihsLnBvc2l0aW9uLGIucmopLGIucmkudmFkZChzLGIucmkpLGIucmkudnN1YihyLnBvc2l0aW9uLGIucmkpLGgucmVsZWFzZShOKSxoLnJlbGVhc2UoQSksdGhpcy5yZXN1bHQucHVzaChiKSx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3QoYix0aGlzLmZyaWN0aW9uUmVzdWx0KTtmb3IobGV0IHo9MCxWPUwubGVuZ3RoO3ohPT1WO3orKyloLnJlbGVhc2UoTFt6XSk7cmV0dXJufWVsc2UgZm9yKGxldCBiPTA7YiE9PUUubGVuZ3RoO2IrKyl7Y29uc3QgTj1oLmdldCgpLEE9aC5nZXQoKTtvLnZtdWx0KHlbRVsoYisxKSVFLmxlbmd0aF1dLE4pLG8udm11bHQoeVtFWyhiKzIpJUUubGVuZ3RoXV0sQSksbi52YWRkKE4sTiksbi52YWRkKEEsQSk7Y29uc3Qgej1objtBLnZzdWIoTix6KTtjb25zdCBWPXVuO3oudW5pdChWKTtjb25zdCBfPWguZ2V0KCksTz1oLmdldCgpO3MudnN1YihOLE8pO2NvbnN0IFU9Ty5kb3QoVik7Vi5zY2FsZShVLF8pLF8udmFkZChOLF8pO2NvbnN0IEQ9aC5nZXQoKTtpZihfLnZzdWIocyxEKSxVPjAmJlUqVTx6Lmxlbmd0aFNxdWFyZWQoKSYmRC5sZW5ndGhTcXVhcmVkKCk8bSptKXtpZihkKXJldHVybiEwO2NvbnN0IEk9dGhpcy5jcmVhdGVDb250YWN0RXF1YXRpb24ocixsLHQsZSxhLHUpO18udnN1YihuLEkucmopLF8udnN1YihzLEkubmkpLEkubmkubm9ybWFsaXplKCksSS5uaS5zY2FsZShtLEkucmkpLEkucmoudmFkZChuLEkucmopLEkucmoudnN1YihsLnBvc2l0aW9uLEkucmopLEkucmkudmFkZChzLEkucmkpLEkucmkudnN1YihyLnBvc2l0aW9uLEkucmkpLHRoaXMucmVzdWx0LnB1c2goSSksdGhpcy5jcmVhdGVGcmljdGlvbkVxdWF0aW9uc0Zyb21Db250YWN0KEksdGhpcy5mcmljdGlvblJlc3VsdCk7Zm9yKGxldCB1dD0wLE50PUwubGVuZ3RoO3V0IT09TnQ7dXQrKyloLnJlbGVhc2UoTFt1dF0pO2gucmVsZWFzZShOKSxoLnJlbGVhc2UoQSksaC5yZWxlYXNlKF8pLGgucmVsZWFzZShEKSxoLnJlbGVhc2UoTyk7cmV0dXJufWgucmVsZWFzZShOKSxoLnJlbGVhc2UoQSksaC5yZWxlYXNlKF8pLGgucmVsZWFzZShEKSxoLnJlbGVhc2UoTyl9Zm9yKGxldCBiPTAsTj1MLmxlbmd0aDtiIT09TjtiKyspaC5yZWxlYXNlKExbYl0pfX19cGxhbmVDb252ZXgodCxlLHMsbixpLG8scixsLGEsdSxkKXtjb25zdCBoPXhuLHA9Z247cC5zZXQoMCwwLDEpLGkudm11bHQocCxwKTtsZXQgZj0wO2NvbnN0IHk9Ym47Zm9yKGxldCBtPTA7bSE9PWUudmVydGljZXMubGVuZ3RoO20rKylpZihoLmNvcHkoZS52ZXJ0aWNlc1ttXSksby52bXVsdChoLGgpLG4udmFkZChoLGgpLGgudnN1YihzLHkpLHAuZG90KHkpPD0wKXtpZihkKXJldHVybiEwO2NvbnN0IHY9dGhpcy5jcmVhdGVDb250YWN0RXF1YXRpb24ocixsLHQsZSxhLHUpLHg9RW47cC5zY2FsZShwLmRvdCh5KSx4KSxoLnZzdWIoeCx4KSx4LnZzdWIocyx2LnJpKSx2Lm5pLmNvcHkocCksaC52c3ViKG4sdi5yaiksdi5yaS52YWRkKHMsdi5yaSksdi5yaS52c3ViKHIucG9zaXRpb24sdi5yaSksdi5yai52YWRkKG4sdi5yaiksdi5yai52c3ViKGwucG9zaXRpb24sdi5yaiksdGhpcy5yZXN1bHQucHVzaCh2KSxmKyssdGhpcy5lbmFibGVGcmljdGlvblJlZHVjdGlvbnx8dGhpcy5jcmVhdGVGcmljdGlvbkVxdWF0aW9uc0Zyb21Db250YWN0KHYsdGhpcy5mcmljdGlvblJlc3VsdCl9dGhpcy5lbmFibGVGcmljdGlvblJlZHVjdGlvbiYmZiYmdGhpcy5jcmVhdGVGcmljdGlvbkZyb21BdmVyYWdlKGYpfWJveENvbnZleCh0LGUscyxuLGksbyxyLGwsYSx1LGQpe3JldHVybiB0LmNvbnZleFBvbHloZWRyb25SZXByZXNlbnRhdGlvbi5tYXRlcmlhbD10Lm1hdGVyaWFsLHQuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLmNvbGxpc2lvblJlc3BvbnNlPXQuY29sbGlzaW9uUmVzcG9uc2UsdGhpcy5jb252ZXhDb252ZXgodC5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24sZSxzLG4saSxvLHIsbCx0LGUsZCl9c3BoZXJlSGVpZ2h0ZmllbGQodCxlLHMsbixpLG8scixsLGEsdSxkKXtjb25zdCBoPWUuZGF0YSxwPXQucmFkaXVzLGY9ZS5lbGVtZW50U2l6ZSx5PV9uLG09Um47ay5wb2ludFRvTG9jYWxGcmFtZShuLG8scyxtKTtsZXQgdz1NYXRoLmZsb29yKChtLngtcCkvZiktMSx2PU1hdGguY2VpbCgobS54K3ApL2YpKzEseD1NYXRoLmZsb29yKChtLnktcCkvZiktMSxnPU1hdGguY2VpbCgobS55K3ApL2YpKzE7aWYodjwwfHxnPDB8fHc+aC5sZW5ndGh8fHg+aFswXS5sZW5ndGgpcmV0dXJuO3c8MCYmKHc9MCksdjwwJiYodj0wKSx4PDAmJih4PTApLGc8MCYmKGc9MCksdz49aC5sZW5ndGgmJih3PWgubGVuZ3RoLTEpLHY+PWgubGVuZ3RoJiYodj1oLmxlbmd0aC0xKSxnPj1oWzBdLmxlbmd0aCYmKGc9aFswXS5sZW5ndGgtMSkseD49aFswXS5sZW5ndGgmJih4PWhbMF0ubGVuZ3RoLTEpO2NvbnN0IEU9W107ZS5nZXRSZWN0TWluTWF4KHcseCx2LGcsRSk7Y29uc3QgUz1FWzBdLEY9RVsxXTtpZihtLnotcD5GfHxtLnorcDxTKXJldHVybjtjb25zdCBQPXRoaXMucmVzdWx0O2ZvcihsZXQgUj13O1I8djtSKyspZm9yKGxldCBCPXg7QjxnO0IrKyl7Y29uc3QgcT1QLmxlbmd0aDtsZXQgTD0hMTtpZihlLmdldENvbnZleFRyaWFuZ2xlUGlsbGFyKFIsQiwhMSksay5wb2ludFRvV29ybGRGcmFtZShuLG8sZS5waWxsYXJPZmZzZXQseSkscy5kaXN0YW5jZVRvKHkpPGUucGlsbGFyQ29udmV4LmJvdW5kaW5nU3BoZXJlUmFkaXVzK3QuYm91bmRpbmdTcGhlcmVSYWRpdXMmJihMPXRoaXMuc3BoZXJlQ29udmV4KHQsZS5waWxsYXJDb252ZXgscyx5LGksbyxyLGwsdCxlLGQpKSxkJiZMfHwoZS5nZXRDb252ZXhUcmlhbmdsZVBpbGxhcihSLEIsITApLGsucG9pbnRUb1dvcmxkRnJhbWUobixvLGUucGlsbGFyT2Zmc2V0LHkpLHMuZGlzdGFuY2VUbyh5KTxlLnBpbGxhckNvbnZleC5ib3VuZGluZ1NwaGVyZVJhZGl1cyt0LmJvdW5kaW5nU3BoZXJlUmFkaXVzJiYoTD10aGlzLnNwaGVyZUNvbnZleCh0LGUucGlsbGFyQ29udmV4LHMseSxpLG8scixsLHQsZSxkKSksZCYmTCkpcmV0dXJuITA7aWYoUC5sZW5ndGgtcT4yKXJldHVybn19Ym94SGVpZ2h0ZmllbGQodCxlLHMsbixpLG8scixsLGEsdSxkKXtyZXR1cm4gdC5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24ubWF0ZXJpYWw9dC5tYXRlcmlhbCx0LmNvbnZleFBvbHloZWRyb25SZXByZXNlbnRhdGlvbi5jb2xsaXNpb25SZXNwb25zZT10LmNvbGxpc2lvblJlc3BvbnNlLHRoaXMuY29udmV4SGVpZ2h0ZmllbGQodC5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24sZSxzLG4saSxvLHIsbCx0LGUsZCl9Y29udmV4SGVpZ2h0ZmllbGQodCxlLHMsbixpLG8scixsLGEsdSxkKXtjb25zdCBoPWUuZGF0YSxwPWUuZWxlbWVudFNpemUsZj10LmJvdW5kaW5nU3BoZXJlUmFkaXVzLHk9SW4sbT1xbix3PVBuO2sucG9pbnRUb0xvY2FsRnJhbWUobixvLHMsdyk7bGV0IHY9TWF0aC5mbG9vcigody54LWYpL3ApLTEseD1NYXRoLmNlaWwoKHcueCtmKS9wKSsxLGc9TWF0aC5mbG9vcigody55LWYpL3ApLTEsRT1NYXRoLmNlaWwoKHcueStmKS9wKSsxO2lmKHg8MHx8RTwwfHx2PmgubGVuZ3RofHxnPmhbMF0ubGVuZ3RoKXJldHVybjt2PDAmJih2PTApLHg8MCYmKHg9MCksZzwwJiYoZz0wKSxFPDAmJihFPTApLHY+PWgubGVuZ3RoJiYodj1oLmxlbmd0aC0xKSx4Pj1oLmxlbmd0aCYmKHg9aC5sZW5ndGgtMSksRT49aFswXS5sZW5ndGgmJihFPWhbMF0ubGVuZ3RoLTEpLGc+PWhbMF0ubGVuZ3RoJiYoZz1oWzBdLmxlbmd0aC0xKTtjb25zdCBTPVtdO2UuZ2V0UmVjdE1pbk1heCh2LGcseCxFLFMpO2NvbnN0IEY9U1swXSxQPVNbMV07aWYoISh3LnotZj5QfHx3LnorZjxGKSlmb3IobGV0IFI9djtSPHg7UisrKWZvcihsZXQgQj1nO0I8RTtCKyspe2xldCBxPSExO2lmKGUuZ2V0Q29udmV4VHJpYW5nbGVQaWxsYXIoUixCLCExKSxrLnBvaW50VG9Xb3JsZEZyYW1lKG4sbyxlLnBpbGxhck9mZnNldCx5KSxzLmRpc3RhbmNlVG8oeSk8ZS5waWxsYXJDb252ZXguYm91bmRpbmdTcGhlcmVSYWRpdXMrdC5ib3VuZGluZ1NwaGVyZVJhZGl1cyYmKHE9dGhpcy5jb252ZXhDb252ZXgodCxlLnBpbGxhckNvbnZleCxzLHksaSxvLHIsbCxudWxsLG51bGwsZCxtLG51bGwpKSxkJiZxfHwoZS5nZXRDb252ZXhUcmlhbmdsZVBpbGxhcihSLEIsITApLGsucG9pbnRUb1dvcmxkRnJhbWUobixvLGUucGlsbGFyT2Zmc2V0LHkpLHMuZGlzdGFuY2VUbyh5KTxlLnBpbGxhckNvbnZleC5ib3VuZGluZ1NwaGVyZVJhZGl1cyt0LmJvdW5kaW5nU3BoZXJlUmFkaXVzJiYocT10aGlzLmNvbnZleENvbnZleCh0LGUucGlsbGFyQ29udmV4LHMseSxpLG8scixsLG51bGwsbnVsbCxkLG0sbnVsbCkpLGQmJnEpKXJldHVybiEwfX1zcGhlcmVQYXJ0aWNsZSh0LGUscyxuLGksbyxyLGwsYSx1LGQpe2NvbnN0IGg9TW47aWYoaC5zZXQoMCwwLDEpLG4udnN1YihzLGgpLGgubGVuZ3RoU3F1YXJlZCgpPD10LnJhZGl1cyp0LnJhZGl1cyl7aWYoZClyZXR1cm4hMDtjb25zdCBmPXRoaXMuY3JlYXRlQ29udGFjdEVxdWF0aW9uKGwscixlLHQsYSx1KTtoLm5vcm1hbGl6ZSgpLGYucmouY29weShoKSxmLnJqLnNjYWxlKHQucmFkaXVzLGYucmopLGYubmkuY29weShoKSxmLm5pLm5lZ2F0ZShmLm5pKSxmLnJpLnNldCgwLDAsMCksdGhpcy5yZXN1bHQucHVzaChmKSx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3QoZix0aGlzLmZyaWN0aW9uUmVzdWx0KX19cGxhbmVQYXJ0aWNsZSh0LGUscyxuLGksbyxyLGwsYSx1LGQpe2NvbnN0IGg9U247aC5zZXQoMCwwLDEpLHIucXVhdGVybmlvbi52bXVsdChoLGgpO2NvbnN0IHA9QW47aWYobi52c3ViKHIucG9zaXRpb24scCksaC5kb3QocCk8PTApe2lmKGQpcmV0dXJuITA7Y29uc3QgeT10aGlzLmNyZWF0ZUNvbnRhY3RFcXVhdGlvbihsLHIsZSx0LGEsdSk7eS5uaS5jb3B5KGgpLHkubmkubmVnYXRlKHkubmkpLHkucmkuc2V0KDAsMCwwKTtjb25zdCBtPU5uO2guc2NhbGUoaC5kb3QobiksbSksbi52c3ViKG0sbSkseS5yai5jb3B5KG0pLHRoaXMucmVzdWx0LnB1c2goeSksdGhpcy5jcmVhdGVGcmljdGlvbkVxdWF0aW9uc0Zyb21Db250YWN0KHksdGhpcy5mcmljdGlvblJlc3VsdCl9fWJveFBhcnRpY2xlKHQsZSxzLG4saSxvLHIsbCxhLHUsZCl7cmV0dXJuIHQuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLm1hdGVyaWFsPXQubWF0ZXJpYWwsdC5jb252ZXhQb2x5aGVkcm9uUmVwcmVzZW50YXRpb24uY29sbGlzaW9uUmVzcG9uc2U9dC5jb2xsaXNpb25SZXNwb25zZSx0aGlzLmNvbnZleFBhcnRpY2xlKHQuY29udmV4UG9seWhlZHJvblJlcHJlc2VudGF0aW9uLGUscyxuLGksbyxyLGwsdCxlLGQpfWNvbnZleFBhcnRpY2xlKHQsZSxzLG4saSxvLHIsbCxhLHUsZCl7bGV0IGg9LTE7Y29uc3QgcD1UbixmPUJuO2xldCB5PW51bGw7Y29uc3QgbT1GbjtpZihtLmNvcHkobiksbS52c3ViKHMsbSksaS5jb25qdWdhdGUoYWUpLGFlLnZtdWx0KG0sbSksdC5wb2ludElzSW5zaWRlKG0pKXt0LndvcmxkVmVydGljZXNOZWVkc1VwZGF0ZSYmdC5jb21wdXRlV29ybGRWZXJ0aWNlcyhzLGkpLHQud29ybGRGYWNlTm9ybWFsc05lZWRzVXBkYXRlJiZ0LmNvbXB1dGVXb3JsZEZhY2VOb3JtYWxzKGkpO2ZvcihsZXQgdz0wLHY9dC5mYWNlcy5sZW5ndGg7dyE9PXY7dysrKXtjb25zdCB4PVt0LndvcmxkVmVydGljZXNbdC5mYWNlc1t3XVswXV1dLGc9dC53b3JsZEZhY2VOb3JtYWxzW3ddO24udnN1Yih4WzBdLGhlKTtjb25zdCBFPS1nLmRvdChoZSk7aWYoeT09PW51bGx8fE1hdGguYWJzKEUpPE1hdGguYWJzKHkpKXtpZihkKXJldHVybiEwO3k9RSxoPXcscC5jb3B5KGcpfX1pZihoIT09LTEpe2NvbnN0IHc9dGhpcy5jcmVhdGVDb250YWN0RXF1YXRpb24obCxyLGUsdCxhLHUpO3Auc2NhbGUoeSxmKSxmLnZhZGQobixmKSxmLnZzdWIocyxmKSx3LnJqLmNvcHkoZikscC5uZWdhdGUody5uaSksdy5yaS5zZXQoMCwwLDApO2NvbnN0IHY9dy5yaSx4PXcucmo7di52YWRkKG4sdiksdi52c3ViKGwucG9zaXRpb24sdikseC52YWRkKHMseCkseC52c3ViKHIucG9zaXRpb24seCksdGhpcy5yZXN1bHQucHVzaCh3KSx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3Qodyx0aGlzLmZyaWN0aW9uUmVzdWx0KX1lbHNlIGNvbnNvbGUud2FybigiUG9pbnQgZm91bmQgaW5zaWRlIGNvbnZleCwgYnV0IGRpZCBub3QgZmluZCBwZW5ldHJhdGluZyBmYWNlISIpfX1oZWlnaHRmaWVsZEN5bGluZGVyKHQsZSxzLG4saSxvLHIsbCxhLHUsZCl7cmV0dXJuIHRoaXMuY29udmV4SGVpZ2h0ZmllbGQoZSx0LG4scyxvLGksbCxyLGEsdSxkKX1wYXJ0aWNsZUN5bGluZGVyKHQsZSxzLG4saSxvLHIsbCxhLHUsZCl7cmV0dXJuIHRoaXMuY29udmV4UGFydGljbGUoZSx0LG4scyxvLGksbCxyLGEsdSxkKX1zcGhlcmVUcmltZXNoKHQsZSxzLG4saSxvLHIsbCxhLHUsZCl7Y29uc3QgaD1rcyxwPVdzLGY9VnMseT1qcyxtPUdzLHc9SHMsdj1Ycyx4PU9zLGc9X3MsRT0kcztrLnBvaW50VG9Mb2NhbEZyYW1lKG4sbyxzLG0pO2NvbnN0IFM9dC5yYWRpdXM7di5sb3dlckJvdW5kLnNldChtLngtUyxtLnktUyxtLnotUyksdi51cHBlckJvdW5kLnNldChtLngrUyxtLnkrUyxtLnorUyksZS5nZXRUcmlhbmdsZXNJbkFBQkIodixFKTtjb25zdCBGPUxzLFA9dC5yYWRpdXMqdC5yYWRpdXM7Zm9yKGxldCBiPTA7YjxFLmxlbmd0aDtiKyspZm9yKGxldCBOPTA7TjwzO04rKylpZihlLmdldFZlcnRleChlLmluZGljZXNbRVtiXSozK05dLEYpLEYudnN1YihtLGcpLGcubGVuZ3RoU3F1YXJlZCgpPD1QKXtpZih4LmNvcHkoRiksay5wb2ludFRvV29ybGRGcmFtZShuLG8seCxGKSxGLnZzdWIocyxnKSxkKXJldHVybiEwO2xldCBBPXRoaXMuY3JlYXRlQ29udGFjdEVxdWF0aW9uKHIsbCx0LGUsYSx1KTtBLm5pLmNvcHkoZyksQS5uaS5ub3JtYWxpemUoKSxBLnJpLmNvcHkoQS5uaSksQS5yaS5zY2FsZSh0LnJhZGl1cyxBLnJpKSxBLnJpLnZhZGQocyxBLnJpKSxBLnJpLnZzdWIoci5wb3NpdGlvbixBLnJpKSxBLnJqLmNvcHkoRiksQS5yai52c3ViKGwucG9zaXRpb24sQS5yaiksdGhpcy5yZXN1bHQucHVzaChBKSx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3QoQSx0aGlzLmZyaWN0aW9uUmVzdWx0KX1mb3IobGV0IGI9MDtiPEUubGVuZ3RoO2IrKylmb3IobGV0IE49MDtOPDM7TisrKXtlLmdldFZlcnRleChlLmluZGljZXNbRVtiXSozK05dLGgpLGUuZ2V0VmVydGV4KGUuaW5kaWNlc1tFW2JdKjMrKE4rMSklM10scCkscC52c3ViKGgsZiksbS52c3ViKHAsdyk7Y29uc3QgQT13LmRvdChmKTttLnZzdWIoaCx3KTtsZXQgej13LmRvdChmKTtpZih6PjAmJkE8MCYmKG0udnN1YihoLHcpLHkuY29weShmKSx5Lm5vcm1hbGl6ZSgpLHo9dy5kb3QoeSkseS5zY2FsZSh6LHcpLHcudmFkZChoLHcpLHcuZGlzdGFuY2VUbyhtKTx0LnJhZGl1cykpe2lmKGQpcmV0dXJuITA7Y29uc3QgXz10aGlzLmNyZWF0ZUNvbnRhY3RFcXVhdGlvbihyLGwsdCxlLGEsdSk7dy52c3ViKG0sXy5uaSksXy5uaS5ub3JtYWxpemUoKSxfLm5pLnNjYWxlKHQucmFkaXVzLF8ucmkpLF8ucmkudmFkZChzLF8ucmkpLF8ucmkudnN1YihyLnBvc2l0aW9uLF8ucmkpLGsucG9pbnRUb1dvcmxkRnJhbWUobixvLHcsdyksdy52c3ViKGwucG9zaXRpb24sXy5yaiksay52ZWN0b3JUb1dvcmxkRnJhbWUobyxfLm5pLF8ubmkpLGsudmVjdG9yVG9Xb3JsZEZyYW1lKG8sXy5yaSxfLnJpKSx0aGlzLnJlc3VsdC5wdXNoKF8pLHRoaXMuY3JlYXRlRnJpY3Rpb25FcXVhdGlvbnNGcm9tQ29udGFjdChfLHRoaXMuZnJpY3Rpb25SZXN1bHQpfX1jb25zdCBSPURzLEI9WXMscT1VcyxMPVJzO2ZvcihsZXQgYj0wLE49RS5sZW5ndGg7YiE9PU47YisrKXtlLmdldFRyaWFuZ2xlVmVydGljZXMoRVtiXSxSLEIscSksZS5nZXROb3JtYWwoRVtiXSxMKSxtLnZzdWIoUix3KTtsZXQgQT13LmRvdChMKTtpZihMLnNjYWxlKEEsdyksbS52c3ViKHcsdyksQT13LmRpc3RhbmNlVG8obSksRy5wb2ludEluVHJpYW5nbGUodyxSLEIscSkmJkE8dC5yYWRpdXMpe2lmKGQpcmV0dXJuITA7bGV0IHo9dGhpcy5jcmVhdGVDb250YWN0RXF1YXRpb24ocixsLHQsZSxhLHUpO3cudnN1YihtLHoubmkpLHoubmkubm9ybWFsaXplKCksei5uaS5zY2FsZSh0LnJhZGl1cyx6LnJpKSx6LnJpLnZhZGQocyx6LnJpKSx6LnJpLnZzdWIoci5wb3NpdGlvbix6LnJpKSxrLnBvaW50VG9Xb3JsZEZyYW1lKG4sbyx3LHcpLHcudnN1YihsLnBvc2l0aW9uLHoucmopLGsudmVjdG9yVG9Xb3JsZEZyYW1lKG8sei5uaSx6Lm5pKSxrLnZlY3RvclRvV29ybGRGcmFtZShvLHoucmksei5yaSksdGhpcy5yZXN1bHQucHVzaCh6KSx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3Qoeix0aGlzLmZyaWN0aW9uUmVzdWx0KX19RS5sZW5ndGg9MH1wbGFuZVRyaW1lc2godCxlLHMsbixpLG8scixsLGEsdSxkKXtjb25zdCBoPW5ldyBjLHA9UHM7cC5zZXQoMCwwLDEpLGkudm11bHQocCxwKTtmb3IobGV0IGY9MDtmPGUudmVydGljZXMubGVuZ3RoLzM7ZisrKXtlLmdldFZlcnRleChmLGgpO2NvbnN0IHk9bmV3IGM7eS5jb3B5KGgpLGsucG9pbnRUb1dvcmxkRnJhbWUobixvLHksaCk7Y29uc3QgbT1JcztpZihoLnZzdWIocyxtKSxwLmRvdChtKTw9MCl7aWYoZClyZXR1cm4hMDtjb25zdCB2PXRoaXMuY3JlYXRlQ29udGFjdEVxdWF0aW9uKHIsbCx0LGUsYSx1KTt2Lm5pLmNvcHkocCk7Y29uc3QgeD1xcztwLnNjYWxlKG0uZG90KHApLHgpLGgudnN1Yih4LHgpLHYucmkuY29weSh4KSx2LnJpLnZzdWIoci5wb3NpdGlvbix2LnJpKSx2LnJqLmNvcHkoaCksdi5yai52c3ViKGwucG9zaXRpb24sdi5yaiksdGhpcy5yZXN1bHQucHVzaCh2KSx0aGlzLmNyZWF0ZUZyaWN0aW9uRXF1YXRpb25zRnJvbUNvbnRhY3Qodix0aGlzLmZyaWN0aW9uUmVzdWx0KX19fX1jb25zdCBjdD1uZXcgYyxhdD1uZXcgYyxodD1uZXcgYyxNcz1uZXcgYyxGcz1uZXcgYyxUcz1uZXcgaixCcz1uZXcgaixQcz1uZXcgYyxJcz1uZXcgYyxxcz1uZXcgYyxScz1uZXcgYyxfcz1uZXcgYztuZXcgYztjb25zdCBMcz1uZXcgYyxPcz1uZXcgYyxrcz1uZXcgYyxXcz1uZXcgYyxWcz1uZXcgYyxqcz1uZXcgYyxHcz1uZXcgYyxIcz1uZXcgYyxEcz1uZXcgYyxZcz1uZXcgYyxVcz1uZXcgYyxYcz1uZXcgWCwkcz1bXSxDdD1uZXcgYyxsZT1uZXcgYyxLcz1uZXcgYyxacz1uZXcgYyxKcz1uZXcgYztmdW5jdGlvbiBRcyhDLHQsZSl7bGV0IHM9bnVsbDtjb25zdCBuPUMubGVuZ3RoO2ZvcihsZXQgaT0wO2khPT1uO2krKyl7Y29uc3Qgbz1DW2ldLHI9S3M7Q1soaSsxKSVuXS52c3ViKG8scik7Y29uc3QgbD1acztyLmNyb3NzKHQsbCk7Y29uc3QgYT1KcztlLnZzdWIobyxhKTtjb25zdCB1PWwuZG90KGEpO2lmKHM9PT1udWxsfHx1PjAmJnM9PT0hMHx8dTw9MCYmcz09PSExKXtzPT09bnVsbCYmKHM9dT4wKTtjb250aW51ZX1lbHNlIHJldHVybiExfXJldHVybiEwfWNvbnN0IFN0PW5ldyBjLHRuPW5ldyBjLGVuPW5ldyBjLHNuPW5ldyBjLG5uPVtuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgYyxuZXcgY10sb249bmV3IGMscm49bmV3IGMsY249bmV3IGMsbG49bmV3IGMsYW49bmV3IGMsaG49bmV3IGMsdW49bmV3IGMsZG49bmV3IGMscG49bmV3IGMsZm49bmV3IGMsdm49bmV3IGMsbW49bmV3IGMseW49bmV3IGMsd249bmV3IGM7bmV3IGMsbmV3IGM7Y29uc3QgeG49bmV3IGMsZ249bmV3IGMsYm49bmV3IGMsRW49bmV3IGMsem49bmV3IGMsQ249bmV3IGMsU249bmV3IGMsQW49bmV3IGMsTm49bmV3IGMsTW49bmV3IGMsYWU9bmV3IGosRm49bmV3IGM7bmV3IGM7Y29uc3QgVG49bmV3IGMsaGU9bmV3IGMsQm49bmV3IGMsUG49bmV3IGMsSW49bmV3IGMscW49WzBdLFJuPW5ldyBjLF9uPW5ldyBjO2NsYXNzIHVle2NvbnN0cnVjdG9yKCl7dGhpcy5jdXJyZW50PVtdLHRoaXMucHJldmlvdXM9W119Z2V0S2V5KHQsZSl7aWYoZTx0KXtjb25zdCBzPWU7ZT10LHQ9c31yZXR1cm4gdDw8MTZ8ZX1zZXQodCxlKXtjb25zdCBzPXRoaXMuZ2V0S2V5KHQsZSksbj10aGlzLmN1cnJlbnQ7bGV0IGk9MDtmb3IoO3M+bltpXTspaSsrO2lmKHMhPT1uW2ldKXtmb3IobGV0IG89bi5sZW5ndGgtMTtvPj1pO28tLSluW28rMV09bltvXTtuW2ldPXN9fXRpY2soKXtjb25zdCB0PXRoaXMuY3VycmVudDt0aGlzLmN1cnJlbnQ9dGhpcy5wcmV2aW91cyx0aGlzLnByZXZpb3VzPXQsdGhpcy5jdXJyZW50Lmxlbmd0aD0wfWdldERpZmYodCxlKXtjb25zdCBzPXRoaXMuY3VycmVudCxuPXRoaXMucHJldmlvdXMsaT1zLmxlbmd0aCxvPW4ubGVuZ3RoO2xldCByPTA7Zm9yKGxldCBsPTA7bDxpO2wrKyl7bGV0IGE9ITE7Y29uc3QgdT1zW2xdO2Zvcig7dT5uW3JdOylyKys7YT11PT09bltyXSxhfHxkZSh0LHUpfXI9MDtmb3IobGV0IGw9MDtsPG87bCsrKXtsZXQgYT0hMTtjb25zdCB1PW5bbF07Zm9yKDt1PnNbcl07KXIrKzthPXNbcl09PT11LGF8fGRlKGUsdSl9fX1mdW5jdGlvbiBkZShDLHQpe0MucHVzaCgodCY0Mjk0OTAxNzYwKT4+MTYsdCY2NTUzNSl9Y29uc3QgUnQ9KEMsdCk9PkM8dD9gJHtDfS0ke3R9YDpgJHt0fS0ke0N9YDtjbGFzcyBMbntjb25zdHJ1Y3Rvcigpe3RoaXMuZGF0YT17a2V5czpbXX19Z2V0KHQsZSl7Y29uc3Qgcz1SdCh0LGUpO3JldHVybiB0aGlzLmRhdGFbc119c2V0KHQsZSxzKXtjb25zdCBuPVJ0KHQsZSk7dGhpcy5nZXQodCxlKXx8dGhpcy5kYXRhLmtleXMucHVzaChuKSx0aGlzLmRhdGFbbl09c31kZWxldGUodCxlKXtjb25zdCBzPVJ0KHQsZSksbj10aGlzLmRhdGEua2V5cy5pbmRleE9mKHMpO24hPT0tMSYmdGhpcy5kYXRhLmtleXMuc3BsaWNlKG4sMSksZGVsZXRlIHRoaXMuZGF0YVtzXX1yZXNldCgpe2NvbnN0IHQ9dGhpcy5kYXRhLGU9dC5rZXlzO2Zvcig7ZS5sZW5ndGg+MDspe2NvbnN0IHM9ZS5wb3AoKTtkZWxldGUgdFtzXX19fWNsYXNzIE9uIGV4dGVuZHMgR3R7Y29uc3RydWN0b3IodCl7dD09PXZvaWQgMCYmKHQ9e30pLHN1cGVyKCksdGhpcy5kdD0tMSx0aGlzLmFsbG93U2xlZXA9ISF0LmFsbG93U2xlZXAsdGhpcy5jb250YWN0cz1bXSx0aGlzLmZyaWN0aW9uRXF1YXRpb25zPVtdLHRoaXMucXVhdE5vcm1hbGl6ZVNraXA9dC5xdWF0Tm9ybWFsaXplU2tpcCE9PXZvaWQgMD90LnF1YXROb3JtYWxpemVTa2lwOjAsdGhpcy5xdWF0Tm9ybWFsaXplRmFzdD10LnF1YXROb3JtYWxpemVGYXN0IT09dm9pZCAwP3QucXVhdE5vcm1hbGl6ZUZhc3Q6ITEsdGhpcy50aW1lPTAsdGhpcy5zdGVwbnVtYmVyPTAsdGhpcy5kZWZhdWx0X2R0PTEvNjAsdGhpcy5uZXh0SWQ9MCx0aGlzLmdyYXZpdHk9bmV3IGMsdC5ncmF2aXR5JiZ0aGlzLmdyYXZpdHkuY29weSh0LmdyYXZpdHkpLHQuZnJpY3Rpb25HcmF2aXR5JiYodGhpcy5mcmljdGlvbkdyYXZpdHk9bmV3IGMsdGhpcy5mcmljdGlvbkdyYXZpdHkuY29weSh0LmZyaWN0aW9uR3Jhdml0eSkpLHRoaXMuYnJvYWRwaGFzZT10LmJyb2FkcGhhc2UhPT12b2lkIDA/dC5icm9hZHBoYXNlOm5ldyBEdCx0aGlzLmJvZGllcz1bXSx0aGlzLmhhc0FjdGl2ZUJvZGllcz0hMSx0aGlzLnNvbHZlcj10LnNvbHZlciE9PXZvaWQgMD90LnNvbHZlcjpuZXcgYnMsdGhpcy5jb25zdHJhaW50cz1bXSx0aGlzLm5hcnJvd3BoYXNlPW5ldyBOcyh0aGlzKSx0aGlzLmNvbGxpc2lvbk1hdHJpeD1uZXcganQsdGhpcy5jb2xsaXNpb25NYXRyaXhQcmV2aW91cz1uZXcganQsdGhpcy5ib2R5T3ZlcmxhcEtlZXBlcj1uZXcgdWUsdGhpcy5zaGFwZU92ZXJsYXBLZWVwZXI9bmV3IHVlLHRoaXMuY29udGFjdG1hdGVyaWFscz1bXSx0aGlzLmNvbnRhY3RNYXRlcmlhbFRhYmxlPW5ldyBMbix0aGlzLmRlZmF1bHRNYXRlcmlhbD1uZXcgdnQoImRlZmF1bHQiKSx0aGlzLmRlZmF1bHRDb250YWN0TWF0ZXJpYWw9bmV3IGZ0KHRoaXMuZGVmYXVsdE1hdGVyaWFsLHRoaXMuZGVmYXVsdE1hdGVyaWFsLHtmcmljdGlvbjouMyxyZXN0aXR1dGlvbjowfSksdGhpcy5kb1Byb2ZpbGluZz0hMSx0aGlzLnByb2ZpbGU9e3NvbHZlOjAsbWFrZUNvbnRhY3RDb25zdHJhaW50czowLGJyb2FkcGhhc2U6MCxpbnRlZ3JhdGU6MCxuYXJyb3dwaGFzZTowfSx0aGlzLmFjY3VtdWxhdG9yPTAsdGhpcy5zdWJzeXN0ZW1zPVtdLHRoaXMuYWRkQm9keUV2ZW50PXt0eXBlOiJhZGRCb2R5Iixib2R5Om51bGx9LHRoaXMucmVtb3ZlQm9keUV2ZW50PXt0eXBlOiJyZW1vdmVCb2R5Iixib2R5Om51bGx9LHRoaXMuaWRUb0JvZHlNYXA9e30sdGhpcy5icm9hZHBoYXNlLnNldFdvcmxkKHRoaXMpfWdldENvbnRhY3RNYXRlcmlhbCh0LGUpe3JldHVybiB0aGlzLmNvbnRhY3RNYXRlcmlhbFRhYmxlLmdldCh0LmlkLGUuaWQpfWNvbGxpc2lvbk1hdHJpeFRpY2soKXtjb25zdCB0PXRoaXMuY29sbGlzaW9uTWF0cml4UHJldmlvdXM7dGhpcy5jb2xsaXNpb25NYXRyaXhQcmV2aW91cz10aGlzLmNvbGxpc2lvbk1hdHJpeCx0aGlzLmNvbGxpc2lvbk1hdHJpeD10LHRoaXMuY29sbGlzaW9uTWF0cml4LnJlc2V0KCksdGhpcy5ib2R5T3ZlcmxhcEtlZXBlci50aWNrKCksdGhpcy5zaGFwZU92ZXJsYXBLZWVwZXIudGljaygpfWFkZENvbnN0cmFpbnQodCl7dGhpcy5jb25zdHJhaW50cy5wdXNoKHQpfXJlbW92ZUNvbnN0cmFpbnQodCl7Y29uc3QgZT10aGlzLmNvbnN0cmFpbnRzLmluZGV4T2YodCk7ZSE9PS0xJiZ0aGlzLmNvbnN0cmFpbnRzLnNwbGljZShlLDEpfXJheVRlc3QodCxlLHMpe3MgaW5zdGFuY2VvZiBndD90aGlzLnJheWNhc3RDbG9zZXN0KHQsZSx7c2tpcEJhY2tmYWNlczohMH0scyk6dGhpcy5yYXljYXN0QWxsKHQsZSx7c2tpcEJhY2tmYWNlczohMH0scyl9cmF5Y2FzdEFsbCh0LGUscyxuKXtyZXR1cm4gcz09PXZvaWQgMCYmKHM9e30pLHMubW9kZT1HLkFMTCxzLmZyb209dCxzLnRvPWUscy5jYWxsYmFjaz1uLF90LmludGVyc2VjdFdvcmxkKHRoaXMscyl9cmF5Y2FzdEFueSh0LGUscyxuKXtyZXR1cm4gcz09PXZvaWQgMCYmKHM9e30pLHMubW9kZT1HLkFOWSxzLmZyb209dCxzLnRvPWUscy5yZXN1bHQ9bixfdC5pbnRlcnNlY3RXb3JsZCh0aGlzLHMpfXJheWNhc3RDbG9zZXN0KHQsZSxzLG4pe3JldHVybiBzPT09dm9pZCAwJiYocz17fSkscy5tb2RlPUcuQ0xPU0VTVCxzLmZyb209dCxzLnRvPWUscy5yZXN1bHQ9bixfdC5pbnRlcnNlY3RXb3JsZCh0aGlzLHMpfWFkZEJvZHkodCl7dGhpcy5ib2RpZXMuaW5jbHVkZXModCl8fCh0LmluZGV4PXRoaXMuYm9kaWVzLmxlbmd0aCx0aGlzLmJvZGllcy5wdXNoKHQpLHQud29ybGQ9dGhpcyx0LmluaXRQb3NpdGlvbi5jb3B5KHQucG9zaXRpb24pLHQuaW5pdFZlbG9jaXR5LmNvcHkodC52ZWxvY2l0eSksdC50aW1lTGFzdFNsZWVweT10aGlzLnRpbWUsdCBpbnN0YW5jZW9mIFQmJih0LmluaXRBbmd1bGFyVmVsb2NpdHkuY29weSh0LmFuZ3VsYXJWZWxvY2l0eSksdC5pbml0UXVhdGVybmlvbi5jb3B5KHQucXVhdGVybmlvbikpLHRoaXMuY29sbGlzaW9uTWF0cml4LnNldE51bU9iamVjdHModGhpcy5ib2RpZXMubGVuZ3RoKSx0aGlzLmFkZEJvZHlFdmVudC5ib2R5PXQsdGhpcy5pZFRvQm9keU1hcFt0LmlkXT10LHRoaXMuZGlzcGF0Y2hFdmVudCh0aGlzLmFkZEJvZHlFdmVudCkpfXJlbW92ZUJvZHkodCl7dC53b3JsZD1udWxsO2NvbnN0IGU9dGhpcy5ib2RpZXMubGVuZ3RoLTEscz10aGlzLmJvZGllcyxuPXMuaW5kZXhPZih0KTtpZihuIT09LTEpe3Muc3BsaWNlKG4sMSk7Zm9yKGxldCBpPTA7aSE9PXMubGVuZ3RoO2krKylzW2ldLmluZGV4PWk7dGhpcy5jb2xsaXNpb25NYXRyaXguc2V0TnVtT2JqZWN0cyhlKSx0aGlzLnJlbW92ZUJvZHlFdmVudC5ib2R5PXQsZGVsZXRlIHRoaXMuaWRUb0JvZHlNYXBbdC5pZF0sdGhpcy5kaXNwYXRjaEV2ZW50KHRoaXMucmVtb3ZlQm9keUV2ZW50KX19Z2V0Qm9keUJ5SWQodCl7cmV0dXJuIHRoaXMuaWRUb0JvZHlNYXBbdF19Z2V0U2hhcGVCeUlkKHQpe2NvbnN0IGU9dGhpcy5ib2RpZXM7Zm9yKGxldCBzPTA7czxlLmxlbmd0aDtzKyspe2NvbnN0IG49ZVtzXS5zaGFwZXM7Zm9yKGxldCBpPTA7aTxuLmxlbmd0aDtpKyspe2NvbnN0IG89bltpXTtpZihvLmlkPT09dClyZXR1cm4gb319cmV0dXJuIG51bGx9YWRkQ29udGFjdE1hdGVyaWFsKHQpe3RoaXMuY29udGFjdG1hdGVyaWFscy5wdXNoKHQpLHRoaXMuY29udGFjdE1hdGVyaWFsVGFibGUuc2V0KHQubWF0ZXJpYWxzWzBdLmlkLHQubWF0ZXJpYWxzWzFdLmlkLHQpfXJlbW92ZUNvbnRhY3RNYXRlcmlhbCh0KXtjb25zdCBlPXRoaXMuY29udGFjdG1hdGVyaWFscy5pbmRleE9mKHQpO2UhPT0tMSYmKHRoaXMuY29udGFjdG1hdGVyaWFscy5zcGxpY2UoZSwxKSx0aGlzLmNvbnRhY3RNYXRlcmlhbFRhYmxlLmRlbGV0ZSh0Lm1hdGVyaWFsc1swXS5pZCx0Lm1hdGVyaWFsc1sxXS5pZCkpfWZpeGVkU3RlcCh0LGUpe3Q9PT12b2lkIDAmJih0PTEvNjApLGU9PT12b2lkIDAmJihlPTEwKTtjb25zdCBzPUgubm93KCkvMWUzO2lmKCF0aGlzLmxhc3RDYWxsVGltZSl0aGlzLnN0ZXAodCx2b2lkIDAsZSk7ZWxzZXtjb25zdCBuPXMtdGhpcy5sYXN0Q2FsbFRpbWU7dGhpcy5zdGVwKHQsbixlKX10aGlzLmxhc3RDYWxsVGltZT1zfXN0ZXAodCxlLHMpe2lmKHM9PT12b2lkIDAmJihzPTEwKSxlPT09dm9pZCAwKXRoaXMuaW50ZXJuYWxTdGVwKHQpLHRoaXMudGltZSs9dDtlbHNle3RoaXMuYWNjdW11bGF0b3IrPWU7Y29uc3Qgbj1ILm5vdygpO2xldCBpPTA7Zm9yKDt0aGlzLmFjY3VtdWxhdG9yPj10JiZpPHMmJih0aGlzLmludGVybmFsU3RlcCh0KSx0aGlzLmFjY3VtdWxhdG9yLT10LGkrKywhKEgubm93KCktbj50KjFlMykpOyk7dGhpcy5hY2N1bXVsYXRvcj10aGlzLmFjY3VtdWxhdG9yJXQ7Y29uc3Qgbz10aGlzLmFjY3VtdWxhdG9yL3Q7Zm9yKGxldCByPTA7ciE9PXRoaXMuYm9kaWVzLmxlbmd0aDtyKyspe2NvbnN0IGw9dGhpcy5ib2RpZXNbcl07bC5wcmV2aW91c1Bvc2l0aW9uLmxlcnAobC5wb3NpdGlvbixvLGwuaW50ZXJwb2xhdGVkUG9zaXRpb24pLGwucHJldmlvdXNRdWF0ZXJuaW9uLnNsZXJwKGwucXVhdGVybmlvbixvLGwuaW50ZXJwb2xhdGVkUXVhdGVybmlvbiksbC5wcmV2aW91c1F1YXRlcm5pb24ubm9ybWFsaXplKCl9dGhpcy50aW1lKz1lfX1pbnRlcm5hbFN0ZXAodCl7dGhpcy5kdD10O2NvbnN0IGU9dGhpcy5jb250YWN0cyxzPUduLG49SG4saT10aGlzLmJvZGllcy5sZW5ndGgsbz10aGlzLmJvZGllcyxyPXRoaXMuc29sdmVyLGw9dGhpcy5ncmF2aXR5LGE9dGhpcy5kb1Byb2ZpbGluZyx1PXRoaXMucHJvZmlsZSxkPVQuRFlOQU1JQztsZXQgaD0tMS8wO2NvbnN0IHA9dGhpcy5jb25zdHJhaW50cyxmPWpuO2wubGVuZ3RoKCk7Y29uc3QgeT1sLngsbT1sLnksdz1sLno7bGV0IHY9MDtmb3IoYSYmKGg9SC5ub3coKSksdj0wO3YhPT1pO3YrKyl7Y29uc3QgYj1vW3ZdO2lmKGIudHlwZT09PWQpe2NvbnN0IE49Yi5mb3JjZSxBPWIubWFzcztOLngrPUEqeSxOLnkrPUEqbSxOLnorPUEqd319Zm9yKGxldCBiPTAsTj10aGlzLnN1YnN5c3RlbXMubGVuZ3RoO2IhPT1OO2IrKyl0aGlzLnN1YnN5c3RlbXNbYl0udXBkYXRlKCk7YSYmKGg9SC5ub3coKSkscy5sZW5ndGg9MCxuLmxlbmd0aD0wLHRoaXMuYnJvYWRwaGFzZS5jb2xsaXNpb25QYWlycyh0aGlzLHMsbiksYSYmKHUuYnJvYWRwaGFzZT1ILm5vdygpLWgpO2xldCB4PXAubGVuZ3RoO2Zvcih2PTA7diE9PXg7disrKXtjb25zdCBiPXBbdl07aWYoIWIuY29sbGlkZUNvbm5lY3RlZClmb3IobGV0IE49cy5sZW5ndGgtMTtOPj0wO04tPTEpKGIuYm9keUE9PT1zW05dJiZiLmJvZHlCPT09bltOXXx8Yi5ib2R5Qj09PXNbTl0mJmIuYm9keUE9PT1uW05dKSYmKHMuc3BsaWNlKE4sMSksbi5zcGxpY2UoTiwxKSl9dGhpcy5jb2xsaXNpb25NYXRyaXhUaWNrKCksYSYmKGg9SC5ub3coKSk7Y29uc3QgZz1WbixFPWUubGVuZ3RoO2Zvcih2PTA7diE9PUU7disrKWcucHVzaChlW3ZdKTtlLmxlbmd0aD0wO2NvbnN0IFM9dGhpcy5mcmljdGlvbkVxdWF0aW9ucy5sZW5ndGg7Zm9yKHY9MDt2IT09Uzt2KyspZi5wdXNoKHRoaXMuZnJpY3Rpb25FcXVhdGlvbnNbdl0pO2Zvcih0aGlzLmZyaWN0aW9uRXF1YXRpb25zLmxlbmd0aD0wLHRoaXMubmFycm93cGhhc2UuZ2V0Q29udGFjdHMocyxuLHRoaXMsZSxnLHRoaXMuZnJpY3Rpb25FcXVhdGlvbnMsZiksYSYmKHUubmFycm93cGhhc2U9SC5ub3coKS1oKSxhJiYoaD1ILm5vdygpKSx2PTA7djx0aGlzLmZyaWN0aW9uRXF1YXRpb25zLmxlbmd0aDt2Kyspci5hZGRFcXVhdGlvbih0aGlzLmZyaWN0aW9uRXF1YXRpb25zW3ZdKTtjb25zdCBGPWUubGVuZ3RoO2ZvcihsZXQgYj0wO2IhPT1GO2IrKyl7Y29uc3QgTj1lW2JdLEE9Ti5iaSx6PU4uYmosVj1OLnNpLF89Ti5zajtsZXQgTztpZihBLm1hdGVyaWFsJiZ6Lm1hdGVyaWFsP089dGhpcy5nZXRDb250YWN0TWF0ZXJpYWwoQS5tYXRlcmlhbCx6Lm1hdGVyaWFsKXx8dGhpcy5kZWZhdWx0Q29udGFjdE1hdGVyaWFsOk89dGhpcy5kZWZhdWx0Q29udGFjdE1hdGVyaWFsLE8uZnJpY3Rpb24sQS5tYXRlcmlhbCYmei5tYXRlcmlhbCYmKEEubWF0ZXJpYWwuZnJpY3Rpb24+PTAmJnoubWF0ZXJpYWwuZnJpY3Rpb24+PTAmJkEubWF0ZXJpYWwuZnJpY3Rpb24qei5tYXRlcmlhbC5mcmljdGlvbixBLm1hdGVyaWFsLnJlc3RpdHV0aW9uPj0wJiZ6Lm1hdGVyaWFsLnJlc3RpdHV0aW9uPj0wJiYoTi5yZXN0aXR1dGlvbj1BLm1hdGVyaWFsLnJlc3RpdHV0aW9uKnoubWF0ZXJpYWwucmVzdGl0dXRpb24pKSxyLmFkZEVxdWF0aW9uKE4pLEEuYWxsb3dTbGVlcCYmQS50eXBlPT09VC5EWU5BTUlDJiZBLnNsZWVwU3RhdGU9PT1ULlNMRUVQSU5HJiZ6LnNsZWVwU3RhdGU9PT1ULkFXQUtFJiZ6LnR5cGUhPT1ULlNUQVRJQyl7Y29uc3QgVT16LnZlbG9jaXR5Lmxlbmd0aFNxdWFyZWQoKSt6LmFuZ3VsYXJWZWxvY2l0eS5sZW5ndGhTcXVhcmVkKCksRD16LnNsZWVwU3BlZWRMaW1pdCoqMjtVPj1EKjImJihBLndha2VVcEFmdGVyTmFycm93cGhhc2U9ITApfWlmKHouYWxsb3dTbGVlcCYmei50eXBlPT09VC5EWU5BTUlDJiZ6LnNsZWVwU3RhdGU9PT1ULlNMRUVQSU5HJiZBLnNsZWVwU3RhdGU9PT1ULkFXQUtFJiZBLnR5cGUhPT1ULlNUQVRJQyl7Y29uc3QgVT1BLnZlbG9jaXR5Lmxlbmd0aFNxdWFyZWQoKStBLmFuZ3VsYXJWZWxvY2l0eS5sZW5ndGhTcXVhcmVkKCksRD1BLnNsZWVwU3BlZWRMaW1pdCoqMjtVPj1EKjImJih6Lndha2VVcEFmdGVyTmFycm93cGhhc2U9ITApfXRoaXMuY29sbGlzaW9uTWF0cml4LnNldChBLHosITApLHRoaXMuY29sbGlzaW9uTWF0cml4UHJldmlvdXMuZ2V0KEEseil8fChtdC5ib2R5PXosbXQuY29udGFjdD1OLEEuZGlzcGF0Y2hFdmVudChtdCksbXQuYm9keT1BLHouZGlzcGF0Y2hFdmVudChtdCkpLHRoaXMuYm9keU92ZXJsYXBLZWVwZXIuc2V0KEEuaWQsei5pZCksdGhpcy5zaGFwZU92ZXJsYXBLZWVwZXIuc2V0KFYuaWQsXy5pZCl9Zm9yKHRoaXMuZW1pdENvbnRhY3RFdmVudHMoKSxhJiYodS5tYWtlQ29udGFjdENvbnN0cmFpbnRzPUgubm93KCktaCxoPUgubm93KCkpLHY9MDt2IT09aTt2Kyspe2NvbnN0IGI9b1t2XTtiLndha2VVcEFmdGVyTmFycm93cGhhc2UmJihiLndha2VVcCgpLGIud2FrZVVwQWZ0ZXJOYXJyb3dwaGFzZT0hMSl9Zm9yKHg9cC5sZW5ndGgsdj0wO3YhPT14O3YrKyl7Y29uc3QgYj1wW3ZdO2IudXBkYXRlKCk7Zm9yKGxldCBOPTAsQT1iLmVxdWF0aW9ucy5sZW5ndGg7TiE9PUE7TisrKXtjb25zdCB6PWIuZXF1YXRpb25zW05dO3IuYWRkRXF1YXRpb24oeil9fXIuc29sdmUodCx0aGlzKSxhJiYodS5zb2x2ZT1ILm5vdygpLWgpLHIucmVtb3ZlQWxsRXF1YXRpb25zKCk7Y29uc3QgUD1NYXRoLnBvdztmb3Iodj0wO3YhPT1pO3YrKyl7Y29uc3QgYj1vW3ZdO2lmKGIudHlwZSZkKXtjb25zdCBOPVAoMS1iLmxpbmVhckRhbXBpbmcsdCksQT1iLnZlbG9jaXR5O0Euc2NhbGUoTixBKTtjb25zdCB6PWIuYW5ndWxhclZlbG9jaXR5O2lmKHope2NvbnN0IFY9UCgxLWIuYW5ndWxhckRhbXBpbmcsdCk7ei5zY2FsZShWLHopfX19dGhpcy5kaXNwYXRjaEV2ZW50KFduKSxhJiYoaD1ILm5vdygpKTtjb25zdCBCPXRoaXMuc3RlcG51bWJlciUodGhpcy5xdWF0Tm9ybWFsaXplU2tpcCsxKT09PTAscT10aGlzLnF1YXROb3JtYWxpemVGYXN0O2Zvcih2PTA7diE9PWk7disrKW9bdl0uaW50ZWdyYXRlKHQsQixxKTt0aGlzLmNsZWFyRm9yY2VzKCksdGhpcy5icm9hZHBoYXNlLmRpcnR5PSEwLGEmJih1LmludGVncmF0ZT1ILm5vdygpLWgpLHRoaXMuc3RlcG51bWJlcis9MSx0aGlzLmRpc3BhdGNoRXZlbnQoa24pO2xldCBMPSEwO2lmKHRoaXMuYWxsb3dTbGVlcClmb3IoTD0hMSx2PTA7diE9PWk7disrKXtjb25zdCBiPW9bdl07Yi5zbGVlcFRpY2sodGhpcy50aW1lKSxiLnNsZWVwU3RhdGUhPT1ULlNMRUVQSU5HJiYoTD0hMCl9dGhpcy5oYXNBY3RpdmVCb2RpZXM9TH1lbWl0Q29udGFjdEV2ZW50cygpe2NvbnN0IHQ9dGhpcy5oYXNBbnlFdmVudExpc3RlbmVyKCJiZWdpbkNvbnRhY3QiKSxlPXRoaXMuaGFzQW55RXZlbnRMaXN0ZW5lcigiZW5kQ29udGFjdCIpO2lmKCh0fHxlKSYmdGhpcy5ib2R5T3ZlcmxhcEtlZXBlci5nZXREaWZmKGV0LHN0KSx0KXtmb3IobGV0IGk9MCxvPWV0Lmxlbmd0aDtpPG87aSs9Mil5dC5ib2R5QT10aGlzLmdldEJvZHlCeUlkKGV0W2ldKSx5dC5ib2R5Qj10aGlzLmdldEJvZHlCeUlkKGV0W2krMV0pLHRoaXMuZGlzcGF0Y2hFdmVudCh5dCk7eXQuYm9keUE9eXQuYm9keUI9bnVsbH1pZihlKXtmb3IobGV0IGk9MCxvPXN0Lmxlbmd0aDtpPG87aSs9Mil3dC5ib2R5QT10aGlzLmdldEJvZHlCeUlkKHN0W2ldKSx3dC5ib2R5Qj10aGlzLmdldEJvZHlCeUlkKHN0W2krMV0pLHRoaXMuZGlzcGF0Y2hFdmVudCh3dCk7d3QuYm9keUE9d3QuYm9keUI9bnVsbH1ldC5sZW5ndGg9c3QubGVuZ3RoPTA7Y29uc3Qgcz10aGlzLmhhc0FueUV2ZW50TGlzdGVuZXIoImJlZ2luU2hhcGVDb250YWN0Iiksbj10aGlzLmhhc0FueUV2ZW50TGlzdGVuZXIoImVuZFNoYXBlQ29udGFjdCIpO2lmKChzfHxuKSYmdGhpcy5zaGFwZU92ZXJsYXBLZWVwZXIuZ2V0RGlmZihldCxzdCkscyl7Zm9yKGxldCBpPTAsbz1ldC5sZW5ndGg7aTxvO2krPTIpe2NvbnN0IHI9dGhpcy5nZXRTaGFwZUJ5SWQoZXRbaV0pLGw9dGhpcy5nZXRTaGFwZUJ5SWQoZXRbaSsxXSk7bnQuc2hhcGVBPXIsbnQuc2hhcGVCPWwsciYmKG50LmJvZHlBPXIuYm9keSksbCYmKG50LmJvZHlCPWwuYm9keSksdGhpcy5kaXNwYXRjaEV2ZW50KG50KX1udC5ib2R5QT1udC5ib2R5Qj1udC5zaGFwZUE9bnQuc2hhcGVCPW51bGx9aWYobil7Zm9yKGxldCBpPTAsbz1zdC5sZW5ndGg7aTxvO2krPTIpe2NvbnN0IHI9dGhpcy5nZXRTaGFwZUJ5SWQoc3RbaV0pLGw9dGhpcy5nZXRTaGFwZUJ5SWQoc3RbaSsxXSk7aXQuc2hhcGVBPXIsaXQuc2hhcGVCPWwsciYmKGl0LmJvZHlBPXIuYm9keSksbCYmKGl0LmJvZHlCPWwuYm9keSksdGhpcy5kaXNwYXRjaEV2ZW50KGl0KX1pdC5ib2R5QT1pdC5ib2R5Qj1pdC5zaGFwZUE9aXQuc2hhcGVCPW51bGx9fWNsZWFyRm9yY2VzKCl7Y29uc3QgdD10aGlzLmJvZGllcyxlPXQubGVuZ3RoO2ZvcihsZXQgcz0wO3MhPT1lO3MrKyl7Y29uc3Qgbj10W3NdO24uZm9yY2Usbi50b3JxdWUsbi5mb3JjZS5zZXQoMCwwLDApLG4udG9ycXVlLnNldCgwLDAsMCl9fX1uZXcgWDtjb25zdCBfdD1uZXcgRyxIPWdsb2JhbFRoaXMucGVyZm9ybWFuY2V8fHt9O2lmKCFILm5vdyl7bGV0IEM9RGF0ZS5ub3coKTtILnRpbWluZyYmSC50aW1pbmcubmF2aWdhdGlvblN0YXJ0JiYoQz1ILnRpbWluZy5uYXZpZ2F0aW9uU3RhcnQpLEgubm93PSgpPT5EYXRlLm5vdygpLUN9bmV3IGM7Y29uc3Qga249e3R5cGU6InBvc3RTdGVwIn0sV249e3R5cGU6InByZVN0ZXAifSxtdD17dHlwZTpULkNPTExJREVfRVZFTlRfTkFNRSxib2R5Om51bGwsY29udGFjdDpudWxsfSxWbj1bXSxqbj1bXSxHbj1bXSxIbj1bXSxldD1bXSxzdD1bXSx5dD17dHlwZToiYmVnaW5Db250YWN0Iixib2R5QTpudWxsLGJvZHlCOm51bGx9LHd0PXt0eXBlOiJlbmRDb250YWN0Iixib2R5QTpudWxsLGJvZHlCOm51bGx9LG50PXt0eXBlOiJiZWdpblNoYXBlQ29udGFjdCIsYm9keUE6bnVsbCxib2R5QjpudWxsLHNoYXBlQTpudWxsLHNoYXBlQjpudWxsfSxpdD17dHlwZToiZW5kU2hhcGVDb250YWN0Iixib2R5QTpudWxsLGJvZHlCOm51bGwsc2hhcGVBOm51bGwsc2hhcGVCOm51bGx9LHBlPS4wMTtmdW5jdGlvbiBmZShDKXtyZXR1cm4gQy52ZWxvY2l0eS5sZW5ndGhTcXVhcmVkKCk8cGUmJkMuYW5ndWxhclZlbG9jaXR5Lmxlbmd0aFNxdWFyZWQoKTxwZX1jb25zdCBEbj0xMDtmdW5jdGlvbiBZbihDKXtDLmFkZEV2ZW50TGlzdGVuZXIoInBvc3RTdGVwIiwoKT0+e2Zvcihjb25zdCB0IG9mIEMuYm9kaWVzKXQubWFzcyE9PTAmJih0LnJlc3RTdGVwcz1mZSh0KT8odC5yZXN0U3RlcHN8fDApKzE6MCl9KX1mdW5jdGlvbiBVbihDKXtyZXR1cm4gQy5tb2RlbERpZT8oQy5yZXN0U3RlcHN8fDApPj1EbjpmZShDKX1jb25zdCBYbj02MCwkbj01ZTMsQXQ9MTQ7ZnVuY3Rpb24gS24oQyl7c3dpdGNoKEMua2luZCl7Y2FzZSJib3giOnJldHVybiBuZXcgeHQobmV3IGMoLi4uQy5oYWxmRXh0ZW50cykpO2Nhc2UicGxhbmUiOnJldHVybiBuZXcgeHM7Y2FzZSJzcGhlcmUiOnJldHVybiBuZXcgd3MoQy5yYWRpdXMpO2Nhc2UiY29udmV4IjpyZXR1cm4gbmV3IGx0KHt2ZXJ0aWNlczpDLnZlcnRpY2VzLm1hcCh0PT5uZXcgYyh0WzBdLHRbMV0sdFsyXSkpLGZhY2VzOkMuZmFjZXMubWFwKHQ9PnQuc2xpY2UoKSl9KTtkZWZhdWx0OnRocm93IG5ldyBFcnJvcihgb3Blbi1kaWNlLWRuZDogdW5rbm93biBzaGFwZSBraW5kICR7Qy5raW5kfWApfX1mdW5jdGlvbiB2ZShDLHQpe0MuZnJpY3Rpb249dC5mcmljdGlvbixDLnJlc3RpdHV0aW9uPXQucmVzdGl0dXRpb24sQy5jb250YWN0RXF1YXRpb25TdGlmZm5lc3M9dC5jb250YWN0RXF1YXRpb25TdGlmZm5lc3MsQy5jb250YWN0RXF1YXRpb25SZWxheGF0aW9uPXQuY29udGFjdEVxdWF0aW9uUmVsYXhhdGlvbixDLmZyaWN0aW9uRXF1YXRpb25TdGlmZm5lc3M9dC5mcmljdGlvbkVxdWF0aW9uU3RpZmZuZXNzLEMuZnJpY3Rpb25FcXVhdGlvblJlbGF4YXRpb249dC5mcmljdGlvbkVxdWF0aW9uUmVsYXhhdGlvbn1mdW5jdGlvbiBabihDKXtjb25zdCB0PW5ldyBPbih7Z3Jhdml0eTpuZXcgYyguLi5DLmdyYXZpdHkpfSk7dC5icm9hZHBoYXNlPW5ldyBEdCx0LnNvbHZlci5pdGVyYXRpb25zPUMuaXRlcmF0aW9ucyx0LnNvbHZlci50b2xlcmFuY2U9Qy50b2xlcmFuY2UsdC5xdWF0Tm9ybWFsaXplRmFzdD1DLnF1YXROb3JtYWxpemVGYXN0LHQucXVhdE5vcm1hbGl6ZVNraXA9Qy5xdWF0Tm9ybWFsaXplU2tpcCx0LmFsbG93U2xlZXA9Qy5hbGxvd1NsZWVwLHZlKHQuZGVmYXVsdENvbnRhY3RNYXRlcmlhbCxDLmRlZmF1bHRDb250YWN0TWF0ZXJpYWwpLFluKHQpO2NvbnN0IGU9Qy5tYXRlcmlhbHMubWFwKG49Pntjb25zdCBpPW5ldyB2dChuLm5hbWUpO3JldHVybiBpLmZyaWN0aW9uPW4uZnJpY3Rpb24saS5yZXN0aXR1dGlvbj1uLnJlc3RpdHV0aW9uLGl9KTtmb3IoY29uc3QgbiBvZiBDLmNvbnRhY3RNYXRlcmlhbHMpe2NvbnN0IGk9bmV3IGZ0KGVbbi5hXSxlW24uYl0se30pO3ZlKGksbiksdC5hZGRDb250YWN0TWF0ZXJpYWwoaSl9Y29uc3Qgcz1DLmJvZGllcy5tYXAobj0+e2NvbnN0IGk9bmV3IFQoe21hc3M6bi5tYXNzLHR5cGU6bi50eXBlLG1hdGVyaWFsOm4ubWF0ZXJpYWw+PTA/ZVtuLm1hdGVyaWFsXTp2b2lkIDB9KTtyZXR1cm4gbi5zaGFwZXMuZm9yRWFjaCgobyxyKT0+aS5hZGRTaGFwZShLbihvKSxuZXcgYyguLi5uLnNoYXBlT2Zmc2V0c1tyXSksbmV3IGooLi4ubi5zaGFwZU9yaWVudGF0aW9uc1tyXSkpKSxpLnBvc2l0aW9uLnNldCguLi5uLnBvc2l0aW9uKSxpLnF1YXRlcm5pb24uc2V0KC4uLm4ucXVhdGVybmlvbiksaS52ZWxvY2l0eS5zZXQoLi4ubi52ZWxvY2l0eSksaS5hbmd1bGFyVmVsb2NpdHkuc2V0KC4uLm4uYW5ndWxhclZlbG9jaXR5KSxpLmZvcmNlLnNldCguLi5uLmZvcmNlKSxpLnRvcnF1ZS5zZXQoLi4ubi50b3JxdWUpLGkuaW52SW5lcnRpYVdvcmxkLmVsZW1lbnRzPW4uaW52SW5lcnRpYVdvcmxkLnNsaWNlKCksaS5saW5lYXJEYW1waW5nPW4ubGluZWFyRGFtcGluZyxpLmFuZ3VsYXJEYW1waW5nPW4uYW5ndWxhckRhbXBpbmcsaS5saW5lYXJGYWN0b3Iuc2V0KC4uLm4ubGluZWFyRmFjdG9yKSxpLmFuZ3VsYXJGYWN0b3Iuc2V0KC4uLm4uYW5ndWxhckZhY3RvciksaS5maXhlZFJvdGF0aW9uPW4uZml4ZWRSb3RhdGlvbixpLmNvbGxpc2lvbkZpbHRlckdyb3VwPW4uY29sbGlzaW9uRmlsdGVyR3JvdXAsaS5jb2xsaXNpb25GaWx0ZXJNYXNrPW4uY29sbGlzaW9uRmlsdGVyTWFzayxpLmNvbGxpc2lvblJlc3BvbnNlPW4uY29sbGlzaW9uUmVzcG9uc2UsaS5hbGxvd1NsZWVwPW4uYWxsb3dTbGVlcCxuLm1vZGVsRGllJiYoaS5tb2RlbERpZT0hMCksaS5yZXN0U3RlcHM9bi5yZXN0U3RlcHMsdC5hZGRCb2R5KGkpLGl9KTtyZXR1cm57d29ybGQ6dCxib2RpZXM6c319ZnVuY3Rpb24gSm4oQyx0LGUpe2NvbnN0IHM9Qy5wb3NpdGlvbixuPUMucXVhdGVybmlvbixpPUMudmVsb2NpdHksbz1DLmFuZ3VsYXJWZWxvY2l0eTt0W2VdPXMueCx0W2UrMV09cy55LHRbZSsyXT1zLnosdFtlKzNdPW4ueCx0W2UrNF09bi55LHRbZSs1XT1uLnosdFtlKzZdPW4udyx0W2UrN109aS54LHRbZSs4XT1pLnksdFtlKzldPWkueix0W2UrMTBdPW8ueCx0W2UrMTFdPW8ueSx0W2UrMTJdPW8ueix0W2UrMTNdPUMucmVzdFN0ZXBzfHwwfWZ1bmN0aW9uIFFuKEMsdCxlLHttaW5TdGVwczpzPVhuLG1heFN0ZXBzOm49JG59PXt9KXtjb25zdCBpPXQubGVuZ3RoLG89W10scj1bXTtsZXQgbD0wO2NvbnN0IGE9dC5tYXAoKGQsaCk9Pntjb25zdCBwPWY9PntyLnB1c2gobCsxLGgsTWF0aC5hYnMoZi5jb250YWN0LmdldEltcGFjdFZlbG9jaXR5QWxvbmdOb3JtYWwoKSkpfTtyZXR1cm4gZC5hZGRFdmVudExpc3RlbmVyKCJjb2xsaWRlIixwKSxwfSk7dHJ5e2Zvcig7bDxuOyl7Qy5zdGVwKDEvNjApO2NvbnN0IGQ9bmV3IEZsb2F0NjRBcnJheShpKkF0KTtmb3IobGV0IHA9MDtwPGk7cCsrKUpuKHRbcF0sZCxwKkF0KTtvLnB1c2goZCk7Y29uc3QgaD1sO2lmKGwrKywhKGg8cykmJmUuZXZlcnkocD0+VW4ocCkpKWJyZWFrfX1maW5hbGx5e3QuZm9yRWFjaCgoZCxoKT0+ZC5yZW1vdmVFdmVudExpc3RlbmVyKCJjb2xsaWRlIixhW2hdKSl9Y29uc3QgdT1uZXcgRmxvYXQ2NEFycmF5KGwqaSpBdCk7cmV0dXJuIG8uZm9yRWFjaCgoZCxoKT0+dS5zZXQoZCxoKmkqQXQpKSx7c3RlcHM6bCxib2RpZXM6aSxzdGF0ZXM6dSxldmVudHM6RmxvYXQ2NEFycmF5LmZyb20ocil9fWZ1bmN0aW9uIHRpKEMsdCl7Y29uc3R7d29ybGQ6ZSxib2RpZXM6c309Wm4oQyk7cmV0dXJuIFFuKGUsQy5yZWNvcmQubWFwKG49PnNbbl0pLEMud2F0Y2gubWFwKG49PnNbbl0pLHQpfXNlbGYub25tZXNzYWdlPUM9Pntjb25zdHtpZDp0LGRlc2M6ZX09Qy5kYXRhO3RyeXtjb25zdCBzPXRpKGUpO3NlbGYucG9zdE1lc3NhZ2Uoe2lkOnQscmVzdWx0OnN9LFtzLnN0YXRlcy5idWZmZXIscy5ldmVudHMuYnVmZmVyXSl9Y2F0Y2gocyl7c2VsZi5wb3N0TWVzc2FnZSh7aWQ6dCxlcnJvcjpTdHJpbmcocyYmcy5tZXNzYWdlfHxzKX0pfX19KSgpOwo=", du = (e) => Uint8Array.from(atob(e), (t) => t.charCodeAt(0)), Qs = typeof self < "u" && self.Blob && new Blob([du(pa)], { type: "text/javascript;charset=utf-8" });
function uu(e) {
  let t;
  try {
    if (t = Qs && (self.URL || self.webkitURL).createObjectURL(Qs), !t) throw "";
    const n = new Worker(t, {
      name: e == null ? void 0 : e.name
    });
    return n.addEventListener("error", () => {
      (self.URL || self.webkitURL).revokeObjectURL(t);
    }), n;
  } catch {
    return new Worker(
      "data:text/javascript;base64," + pa,
      {
        name: e == null ? void 0 : e.name
      }
    );
  } finally {
    t && (self.URL || self.webkitURL).revokeObjectURL(t);
  }
}
const Bs = 1e4;
let Kt = null, Ln = !1, mu = 1;
const te = /* @__PURE__ */ new Map();
let hu = () => new uu();
function bo(e) {
  if (!Ln && e && console.warn(`open-dice-dnd: roll prediction runs on the main thread (${e}).`), Ln = !0, Kt) {
    try {
      Kt.terminate();
    } catch {
    }
    Kt = null;
  }
  for (const [t, n] of [...te])
    te.delete(t), clearTimeout(n.timer), xn(n);
}
function xn({ desc: e, resolve: t, reject: n }) {
  try {
    t(ru(e));
  } catch (o) {
    n(o);
  }
}
function ba() {
  if (Kt || Ln) return Kt;
  if (typeof Worker > "u")
    return Ln = !0, null;
  try {
    Kt = hu();
  } catch (e) {
    return bo(e && e.message || "the worker could not start"), null;
  }
  return Kt.onmessage = (e) => {
    const { id: t, result: n, error: o } = e.data || {}, s = te.get(t);
    s && (te.delete(t), clearTimeout(s.timer), o ? xn(s) : s.resolve(n));
  }, Kt.onerror = (e) => {
    e && typeof e.preventDefault == "function" && e.preventDefault(), bo(e && e.message || "the worker failed");
  }, Kt;
}
function pu() {
  ba();
}
function bu(e) {
  return new Promise((t, n) => {
    const o = { desc: e, resolve: t, reject: n }, s = ba();
    if (!s) {
      xn(o);
      return;
    }
    const l = mu++;
    te.set(l, o);
    try {
      s.postMessage({ id: l, desc: e });
    } catch {
      te.delete(l), xn(o);
      return;
    }
    o.timer = setTimeout(() => {
      te.has(l) && bo(`the worker did not answer within ${Bs / 1e3} s`);
    }, Bs);
  });
}
const Gu = ["d4", "d6", "d8", "d10", "d12", "d20", "d100"], Ga = () => ({ total: 0, variances: [], results: [] }), On = () => ({ ...Ga(), cancelled: !0 });
function yu() {
  return new Promise((e) => {
    typeof requestIdleCallback == "function" ? requestIdleCallback(() => e(), { timeout: 1e3 }) : setTimeout(e, 0);
  });
}
const Zu = 1.5, fu = 12, Xu = 60;
class Au {
  /**
   * Creates a new DiceRoller instance
   * @param {Object} options - Configuration options
   * @param {HTMLElement} options.container - The DOM element to render the canvas in
   * @param {number} [options.width] - Canvas width (defaults to container width)
   * @param {number} [options.height] - Canvas height (defaults to container height)
   * @param {number} [options.throwSpeed=15] - Initial throw speed
   * @param {number} [options.throwSpin=20] - Initial throw spin
   * @param {Function} [options.onRollComplete] - Callback when dice settle (main rolls only)
   * @param {string} [options.set] - Default dice set id for every die (see setDefaultSet)
   * @param {number} [options.pixelRatio] - Canvas pixel ratio; defaults to the device ratio capped at 2. Pass 1 to opt out. Change it later with setPixelRatio().
   * @param {string} [options.powerPreference] - WebGL power preference: 'high-performance' asks for the faster GPU on machines with two; 'default' or 'low-power' otherwise. Left to the browser when unset.
   */
  constructor(t = {}) {
    if (!t.container)
      throw new Error("DiceRoller requires a container element");
    this.container = t.container, this.width = t.width || this.container.clientWidth, this.height = t.height || this.container.clientHeight, this.throwSpeed = t.throwSpeed || 15, this.throwSpin = t.throwSpin || 20, this._pixelRatioOption = t.pixelRatio, this._powerPreference = t.powerPreference, this.pixelRatio = Fs(t.pixelRatio, typeof window < "u" ? window.devicePixelRatio : 1), this._animationHolds = 0, this.onRollComplete = t.onRollComplete || null, this.onBatchSettled = t.onBatchSettled || null, this.effectRules = t.effects || null, this.effects = [], this.defaultSet = t.set || null, this._setAssetsReady = !1, this._setAssetsPromise = null, this._rollGeneration = 0, this._pendingSetRolls = 0, this._destroyed = !1, this._pendingPredictions = 0, this._predictionQueue = Promise.resolve(), this._pendingAdds = 0, this._tableEpoch = 0, this._replay = null, this._fadingDice = [], this._classicTextures = new $d(), this._retiredTextures = [], this.dice = [], this.diceBatches = [], this.lastTime = void 0, this.animationFrameId = null, this.isAnimating = !1, this.decalRegistry = new Br(), this.soundManager = new Dr({ volume: t.soundVolume ?? 1 }), t.sounds && t.sounds.length > 0 && this.soundManager.preload(t.sounds), this._initScene(), this._initPhysics(), pu(), this._boundResizeHandler = this._handleResize.bind(this), window.addEventListener("resize", this._boundResizeHandler), this._observeContainer();
  }
  /**
   * Follow the container's own size (a side panel opening, a layout change), not only the
   * window's. The window `resize` listener stays: it also catches a change of display
   * density. The first report, at the size the roller started with, changes nothing (an
   * explicit `width`/`height` option holds until the container changes), and a container
   * with no size (hidden) is ignored until it shows again.
   * @private
   */
  _observeContainer() {
    if (this._resizeObserver = null, typeof ResizeObserver > "u") return;
    let t = this.container.clientWidth, n = this.container.clientHeight;
    this._resizeObserver = new ResizeObserver(() => {
      const o = this.container.clientWidth, s = this.container.clientHeight;
      o === 0 || s === 0 || o === t && s === n || (t = o, n = s, this._handleResize());
    }), this._resizeObserver.observe(this.container);
  }
  /**
   * Initialize Three.js scene
   * @private
   */
  _initScene() {
    this.scene = new p.Scene();
    const t = 18, n = this.width / this.height;
    let o = -t * n / 2, s = t * n / 2, l = t / 2, a = -t / 2;
    this.up = new p.Vector3(0, 1, 0), this.camera = new p.OrthographicCamera(
      o,
      s,
      l,
      a,
      1,
      100
    ), this.camera.position.set(0, 30, 0), this.camera.up.set(0, 0, -1), this.camera.lookAt(0, 0, 0), this.camera.updateProjectionMatrix(), this.renderer = new p.WebGLRenderer(Od({ powerPreference: this._powerPreference })), this.renderer.outputColorSpace = lo, this.pixelRatio = Ns(this.pixelRatio, this.width, this.height, this.renderer.capabilities.maxTextureSize), this.renderer.setPixelRatio(this.pixelRatio), this.renderer.setSize(this.width, this.height), Tl(this.renderer.capabilities.getMaxAnisotropy()), this.renderer.shadowMap.enabled = !0, this.renderer.shadowMap.type = _d(), this.renderer.domElement.style.display = "block", this.container.appendChild(this.renderer.domElement);
    const c = new p.AmbientLight(16777215, 0.8 * Math.PI);
    this.scene.add(c), this.directionalLight = new p.DirectionalLight(16777215, 0.8 * Math.PI), this.directionalLight.position.set(5, 10, 12), this.directionalLight.castShadow = !0, this.directionalLight.shadow.mapSize.width = 2048, this.directionalLight.shadow.mapSize.height = 2048, this.directionalLight.shadow.bias = -1e-4, this.directionalLight.shadow.camera.left = o, this.directionalLight.shadow.camera.right = s, this.directionalLight.shadow.camera.top = l, this.directionalLight.shadow.camera.bottom = a, this.directionalLight.shadow.camera.near = 0.5, this.directionalLight.shadow.camera.far = 100, this.scene.add(this.directionalLight);
    const i = new p.PlaneGeometry(50, 50, 1, 1), r = $(p.ShadowMaterial, { opacity: 0.5 });
    this.floor = new p.Mesh(i, r), this.floor.rotation.x = -Math.PI / 2, this.floor.position.y = -0.05, this.floor.receiveShadow = !0, this.scene.add(this.floor);
  }
  /**
   * Initialize Cannon.js physics world
   * @private
   */
  _initPhysics() {
    this.world = new F.World({ gravity: new F.Vec3(0, da, 0) }), this.world.broadphase = new F.NaiveBroadphase(), this.world.solver.iterations = ua, Ro(this.world), this.world.addEventListener("postStep", () => this._replayStep()), this.diceMaterial = new F.Material("dice");
    const t = new F.Material("floor");
    this.world.addContactMaterial(new F.ContactMaterial(
      this.diceMaterial,
      t,
      { ...nn.diceFloor }
    )), this.world.addContactMaterial(new F.ContactMaterial(
      this.diceMaterial,
      this.diceMaterial,
      { ...nn.diceDice }
    )), this.world.addContactMaterial(new F.ContactMaterial(
      this.diceMaterial,
      new F.Material("wall"),
      { ...nn.diceWall }
    ));
    const n = new F.Body({
      mass: 0,
      material: t,
      shape: new F.Plane()
    });
    n.quaternion.setFromAxisAngle(new F.Vec3(1, 0, 0), -Math.PI / 2), this.world.addBody(n);
    const o = 18, s = this.width / this.height, l = o / 2, a = -o / 2;
    this._updatePhysicsWalls(o, s, l, a);
  }
  /**
   * Update physics walls based on viewport
   * @private
   */
  _updatePhysicsWalls(t, n, o, s) {
    this.walls && this.walls.forEach((u) => this.world.removeBody(u)), this.walls = [];
    const l = 2, a = 20, c = new F.Material("wall"), i = -t * n / 2, r = t * n / 2, d = (u, m) => {
      const b = new F.Body({
        mass: 0,
        shape: new F.Box(new F.Vec3(m[0], m[1], m[2])),
        material: c
      });
      b.position.set(u[0], u[1], u[2]), this.world.addBody(b), this.walls.push(b);
    };
    d(
      [i - l / 2, a / 2, 0],
      [l / 2, a / 2, t / 2]
    ), d(
      [r + l / 2, a / 2, 0],
      [l / 2, a / 2, t / 2]
    ), d(
      [0, a / 2, o + l / 2],
      [t * n / 2, a / 2, l / 2]
    ), d(
      [0, a / 2, s - l / 2],
      [t * n / 2, a / 2, l / 2]
    );
  }
  /**
   * Handle window resize
   * @private
   */
  _handleResize() {
    if (!this.container.clientWidth || !this.container.clientHeight) return;
    this.width = this.container.clientWidth, this.height = this.container.clientHeight;
    const t = 18;
    let n = this.width / this.height, o = -t * n / 2, s = t * n / 2, l = t / 2, a = -t / 2;
    this.camera.left = o, this.camera.right = s, this.camera.top = l, this.camera.bottom = a, this.camera.updateProjectionMatrix(), this.directionalLight && (this.directionalLight.shadow.camera.left = o, this.directionalLight.shadow.camera.right = s, this.directionalLight.shadow.camera.top = l, this.directionalLight.shadow.camera.bottom = a, this.directionalLight.shadow.camera.updateProjectionMatrix()), this._applyPixelRatio(), this._updatePhysicsWalls(t, n, l, a), this.isAnimating || this.renderer.render(this.scene, this.camera);
  }
  /**
   * Resolve the pixel ratio option against the device ratio and the GPU's buffer limit, and
   * size the canvas with it.
   * @private
   */
  _applyPixelRatio() {
    const t = typeof window < "u" ? window.devicePixelRatio : 1;
    this.pixelRatio = Ns(Fs(this._pixelRatioOption, t), this.width, this.height, this.renderer.capabilities.maxTextureSize), this.renderer.setPixelRatio(this.pixelRatio), this.renderer.setSize(this.width, this.height);
  }
  /**
   * Change the canvas pixel ratio while the roller runs, for example to draw fewer pixels on
   * a GPU that cannot keep up. Same rules as the `pixelRatio` option: undefined goes back to
   * the device ratio capped at 2. Later window resizes keep the new value.
   * @param {number} [ratio]
   * @returns {number} The pixel ratio now in use.
   */
  setPixelRatio(t) {
    return this._pixelRatioOption = t, this.renderer ? (this._applyPixelRatio(), this.isAnimating || this.renderer.render(this.scene, this.camera), this.pixelRatio) : this.pixelRatio;
  }
  /**
   * The GPU this roller draws on, and the power preference its WebGL context got. Either is
   * null when the browser hides it.
   * @returns {{gpu: string|null, powerPreference: string|null}}
   */
  getGpuInfo() {
    var t, n;
    return qd((n = (t = this.renderer) == null ? void 0 : t.getContext) == null ? void 0 : n.call(t));
  }
  /**
   * Roll dice — clears any existing dice and starts a new roll.
   *
   * The prediction steps an exact copy of the live physics world (same
   * bodies in the same order, same RNG seeds the visible dice use) to
   * rest, off the main thread when Web Workers are available, and records
   * every step. The resting face is captured, the visible dice are spawned
   * with the target painted on it, and the recording is played back step
   * by step: the visible dice move exactly as the prediction did, so the
   * predicted face is the face that lands up. Variances are zero by
   * construction on a plain roll() — the v1.1 contract.
   *
   * @param {Array<Object>} diceConfig - Array of dice configurations
   * @param {string} diceConfig[].dice - Type of die (d4, d6, d8, d10, d12, d20, d100)
   * @param {number} [diceConfig[].rolled] - Optional target number for the roll
   * @returns {Promise<number>} Resolves with the total of this batch (backward compatible)
   */
  roll(t) {
    this._clearDice(), this.floor && (this.floor.material.opacity = 0.5), this.lastTime = void 0;
    const n = ++this._rollGeneration;
    return this._needsSetAssets(t) ? (this._pendingSetRolls++, Promise.all([this._ensureSetAssets(), this._ensureModels(t)]).then(() => (this._pendingSetRolls--, this._destroyed || n !== this._rollGeneration ? new Promise(() => {
    }) : this._startRoll(t)))) : this._startRoll(t);
  }
  /** Predict, spawn and resolve one main batch. @private */
  _startRoll(t) {
    const n = this._tableEpoch;
    return this._predictAndSpawn(t, n, (o) => new Promise((s) => {
      this.lastTime = void 0, this._spawnBatch(t, "main", o, (l) => {
        if (this.onRollComplete)
          try {
            this.onRollComplete(l.total, l);
          } catch (a) {
            console.error("onRollComplete threw:", a);
          }
        s(l.total);
      }), this._ensureAnimating();
    }));
  }
  /**
   * Queue a prediction for `diceConfig` behind any earlier one, then spawn with `spawn`
   * (which returns the batch's promise). `epoch` is the table the dice are meant for (null:
   * whatever table is there when the prediction starts). If the table is wiped or the
   * roller destroyed before the dice spawn, they never do, and the promise is `dropped()`:
   * pending by default, as a wiped roll()'s promise always has been. A failed prediction
   * rejects.
   * @private
   */
  _predictAndSpawn(t, n, o, s = () => new Promise(() => {
  })) {
    this._pendingPredictions++;
    const l = this._predictionQueue.then(async () => {
      try {
        if (this._destroyed || n !== null && n !== this._tableEpoch) return null;
        const a = this._tableEpoch, c = await this._predict(t);
        return this._destroyed || a !== this._tableEpoch ? null : { done: o(c) };
      } finally {
        this._pendingPredictions--;
      }
    });
    return this._predictionQueue = l.catch(() => {
    }), l.then((a) => a ? a.done : s());
  }
  /**
   * Re-evaluate every die currently in the scene (across all batches) and return the
   * combined results. Useful after `addDice()` to detect dice that were knocked off
   * their authoritative orientation by the new dice's collisions.
   *
   * @returns {{total: number, variances: Array, results: Array}}
   */
  getCurrentResults() {
    return this._computeBatchResults(this.dice);
  }
  /**
   * True if any batch is still unresolved — i.e. there are dice in the scene that
   * haven't settled yet. Callers can use this to decide whether a fresh `roll()` (which
   * wipes everything) is appropriate, or whether to add to the in-flight scene via
   * `addDice()` instead.
   */
  isRolling() {
    return this._pendingSetRolls > 0 || this._pendingAdds > 0 || this._pendingPredictions > 0 || this.diceBatches.some((t) => !t.resolved && t.dice.length > 0);
  }
  /**
   * Schedule an effect using an effect spec from the effects module. Most callers will
   * want to use `effects: [...]` constructor rules instead — this is for ad-hoc, "fire
   * this effect now in response to something the engine doesn't know about" cases.
   *
   * @param {Object}  spec - An effect spec (e.g. `glow({ color: 0xff0000 })`).
   * @param {Object}  [die] - The die to apply the effect to. May be omitted for
   *                          'once'-scoped effects like screenShake.
   * @param {Object}  [extras] - Optional per-die or batch result, for effects that read
   *                             from `ctx.result` or `ctx.batchResult`.
   */
  playEffect(t, n, o = {}) {
    if (!t || typeof t.create != "function") return null;
    const s = { die: n, result: o.result, batchResult: o.batchResult, roller: this }, l = t.create(s);
    return l && typeof l.update == "function" ? (this.effects.push(l), this._ensureAnimating(), l) : null;
  }
  /** Convenience imperative shortcuts that wrap their factories. */
  glow(t, n) {
    return this.playEffect(Yt(n), t);
  }
  scalePulse(t, n) {
    return this.playEffect(zo(n), t);
  }
  haloRing(t, n) {
    return this.playEffect(Xn(n), t);
  }
  /**
   * Replace the active rule set at runtime.
   */
  setEffectRules(t) {
    this.effectRules = t;
  }
  /** Change the default dice set for later rolls. Pass null to return to classic dice. */
  setDefaultSet(t) {
    this.defaultSet = t || null;
  }
  /**
   * Prepare dice sets ahead of the first roll: loads the numeral font, installs the
   * environment map, loads every image the listed sets reference (body, normal and
   * decoration images) and paints every face of every die type for them, so the first
   * roll does no painting and never shows an image's fallback. Optional; rolls work without it.
   * Only the listed sets are loaded. The painting runs one die type at a time in idle
   * time (requestIdleCallback, else a timeout), so preloading never holds up the page.
   * @param {string[]} ids
   */
  async preloadSets(t = []) {
    await this._ensureSetAssets();
    const n = t.map((s) => oe(s)).filter((s) => s.id !== Ht);
    await Ol(n);
    const o = [...new Set(n.flatMap((s) => [...go(s), ...jl(s)]))];
    o.length > 0 && await this.decalRegistry.preload(o);
    for (const s of n)
      for (const l of Gu) {
        const a = l === "d100" ? [!0, !1] : [!0];
        for (const c of a) {
          if (await yu(), this._destroyed) return;
          const i = Kn(
            l,
            !0,
            c,
            void 0,
            void 0,
            this.diceMaterial,
            null,
            null,
            null,
            null,
            null,
            !1,
            null,
            this.decalRegistry,
            { set: s }
          );
          en(i).forEach((r) => r.dispose());
        }
      }
  }
  /** Resolved set for one die config: die.set, then the roller default, then classic. @private */
  _setFor(t) {
    return oe(t.set || this.defaultSet);
  }
  /** The model entries the dice of this config roll as (a design's model for the die's type). @private */
  _modelsFor(t) {
    const n = [];
    for (const o of t) {
      const s = this._setFor(o), l = s.models ? s.models[o.dice] : null;
      l && n.push(l);
    }
    return n;
  }
  /**
   * True when this config has a non-classic die and the font/environment are not ready, or
   * a model die whose model has not finished loading. @private
   */
  _needsSetAssets(t) {
    return this._modelsFor(t).some((n) => !mr(n.src)) ? !0 : this._setAssetsReady ? !1 : t.some((n) => this._setFor(n).id !== Ht);
  }
  /** Load the models this config's dice roll as; resolves when each has loaded or failed. @private */
  _ensureModels(t) {
    return Promise.all(this._modelsFor(t).map((n) => Al(n.src)));
  }
  /** Load the numeral font and install the environment map, once per roller. @private */
  _ensureSetAssets() {
    return this._setAssetsPromise || (this._setAssetsPromise = Ad({ renderer: this.renderer, scene: this.scene }).then(() => {
      this._setAssetsReady = !0;
    })), this._setAssetsPromise;
  }
  /**
   * Add dice to a scene that may already contain previously-rolled dice.
   *
   * Waits for any unresolved batches to settle first, then predicts the
   * new batch in a copy of the live world with the existing dice present,
   * so the prediction collides with them realistically. The recording
   * covers the existing dice too, and the playback moves them exactly as
   * the prediction did, so `variances` is empty by construction —
   * equivalent guarantee to roll() but without wiping the scene.
   *
   * isRolling() is true as soon as addDice() returns. If a later `roll()` or `reset()`
   * wipes the table, or the roller is destroyed, before these dice settle, the promise
   * resolves with `{ total: 0, variances: [], results: [], cancelled: true }`. A call still
   * waiting for its turn when roll() is called is not wiped: it throws onto the new table
   * once that roll settles. An empty config resolves with an empty result.
   *
   * @param {Array<Object>} diceConfig - Array of dice configurations
   * @returns {Promise<{total: number, variances: Array, results: Array, cancelled?: boolean}>}
   */
  async addDice(t) {
    this._pendingAdds++;
    let n = !0;
    const o = () => {
      n && (n = !1, this._pendingAdds--);
    };
    try {
      if (await this._waitForAllBatchesResolved(), this._needsSetAssets(t) && await Promise.all([this._ensureSetAssets(), this._ensureModels(t)]), this._destroyed) return On();
      const s = this._predictAndSpawn(t, null, (l) => new Promise((a) => {
        this._spawnBatch(t, "added", l, a, () => a(On())), this._ensureAnimating();
      }), On);
      return o(), await s;
    } finally {
      o();
    }
  }
  /**
   * Resolves once every batch with dice in `this.diceBatches` is marked
   * resolved (i.e. its dice have all settled and its callback has fired)
   * and no prediction is in flight (its dice are about to spawn). A batch
   * with no dice never blocks, as in isRolling(). No-op when the scene is
   * idle. Polls at 50ms — cheap, and the typical wait is ~1-2s while live
   * dice come to rest.
   * @private
   */
  _waitForAllBatchesResolved() {
    const t = () => this._pendingPredictions > 0 || this.diceBatches.some((n) => !n.resolved && n.dice.length > 0);
    return t() ? new Promise((n) => {
      const o = () => {
        t() ? setTimeout(o, 50) : n();
      };
      o();
    }) : Promise.resolve();
  }
  /**
   * Preload decal images so they render on the first roll without a brief text fallback.
   * Recommended to await before calling `roll()` with decals.
   *
   * @param {string[]} srcs - Array of image URLs/paths to preload.
   * @returns {Promise} Resolves once every src has either loaded or failed.
   */
  preloadDecals(t) {
    return this.decalRegistry.preload(t);
  }
  /**
   * Spawn visible dice into the live world, track as a batch, and play the
   * prediction back. `prediction` comes from `_predict`: `closestIndexes`
   * (face index each die will land on), `seeds` (RNG seeds used by
   * `_applyDiePhysics` to put each die in its predicted starting state),
   * and the `recording` of the throw with the dice it covers.
   * @private
   */
  _spawnBatch(t, n, o, s, l = null) {
    const { closestIndexes: a, seeds: c } = o;
    o.live && this._applyPredictionSideEffects(o);
    const i = [], r = o.recorded ? o.recorded.slice() : null;
    let d = 0;
    const u = Ks(t, (b) => this._setFor(b));
    if (t.forEach((b, h) => {
      const G = b.dice === "d100" ? 2 : 1;
      for (let y = 0; y < G; y++) {
        const f = a[d], Z = Kn(
          b.dice,
          !0,
          y === 0,
          b.rolled,
          f,
          this.diceMaterial,
          this.scene,
          this.world,
          b.diceColor,
          b.textColor,
          b.backgroundColor,
          b.isSecret,
          b.decals,
          this.decalRegistry,
          { set: this._setFor(b), model: u[h], classicTextures: this._classicTextures }
        );
        if (!Z) {
          d++;
          continue;
        }
        if (Z.isFirst = !(y > 0 && b.dice === "d100"), Z.closestIndex = f, Z.targetNumber = b.rolled, this._applyDiePhysics(Z, c[d]), this._attachCollisionSound(Z), this.dice.push(Z), i.push(Z), r && o.slots[d] != null && (r[o.slots[d]] = Z), Array.isArray(b.effects))
          for (const X of b.effects)
            this.playEffect(X, Z);
        d++;
      }
    }), i.length === 0) {
      const b = { dice: i, type: n, resolved: !0, resolve: s };
      return this._releaseRetiredTextures(), s(Ga()), b;
    }
    const m = { dice: i, type: n, resolved: !1, resolve: s, cancel: l };
    return this.diceBatches.push(m), r && this._startReplay(o.recording, r), this._releaseRetiredTextures(), m;
  }
  /**
   * Free what dice that left the table own on the GPU: their materials (classic, design and
   * model-die materials, labels, liquid) are disposed now; the classic face textures they
   * hold are released after the next batch is built (_releaseRetiredTextures), so dice of the
   * same look reuse them. Nothing shared is disposed: the shared geometry of each die type,
   * the placeholder material, design and label textures (texture-cache.js) and a model's own
   * geometry and textures stay. Only call it once the dice are out of the scene.
   * @private
   */
  _retireDice(t) {
    for (const n of t)
      for (const o of en(n))
        o !== Jl && (o.map && this._classicTextures.owns(o.map) && this._retiredTextures.push(o.map), o.dispose());
  }
  /** Drop the retired dice's references to classic textures; a texture no die holds is disposed. @private */
  _releaseRetiredTextures() {
    const t = this._retiredTextures;
    this._retiredTextures = [];
    for (const n of t) this._classicTextures.release(n);
  }
  /**
   * Predict a throw of `diceConfig`. Hidden prediction dice are built with
   * the same bodies the visible dice will have and thrown with fresh seeds;
   * the live world, those bodies and the dice already on the table are
   * described as plain data (physics-sim.js) and stepped to rest, in a Web
   * Worker when available, recording every step. Any replay still running
   * finishes first, so its dice join the description where they are now.
   * The live world itself is never stepped by a prediction.
   *
   * Resolves with `{ closestIndexes, seeds, recording, recorded, slots }`:
   * `recorded` are the dice already on the table, in recording order, and
   * `slots[cidx]` is the recording index of the cidx-th new die (null for
   * a die that could not be built).
   * @private
   */
  _predict(t) {
    this._finishReplay();
    const n = [], o = [], s = Ks(t, (u) => this._setFor(u));
    t.forEach((u, m) => {
      const b = u.dice === "d100" ? 2 : 1;
      for (let h = 0; h < b; h++) {
        const G = Kn(
          u.dice,
          !1,
          h === 0,
          u.rolled,
          null,
          this.diceMaterial,
          null,
          null,
          u.diceColor,
          u.textColor,
          u.backgroundColor,
          u.isSecret,
          null,
          null,
          { set: this._setFor(u), model: s[m] }
        ), y = this._generateRandomSeed();
        if (o.push(y), !G) {
          n.push(null);
          continue;
        }
        G.isFirst = !(h > 0 && u.dice === "d100"), this._applyDiePhysics(G, y), n.push(G);
      }
    });
    const l = this.world.bodies.filter((u) => u.type === F.Body.DYNAMIC), a = l.length > 0, c = n.filter(Boolean).map((u) => u.body), i = [];
    let r = l.length;
    for (const u of n) i.push(u ? r++ : null);
    const d = su(this.world, {
      added: c,
      record: [...l, ...c],
      watch: c
    });
    return bu(d).then((u) => {
      const m = (u.steps - 1) * u.bodies * wt;
      return { closestIndexes: n.map((h, G) => h ? (Dn(h.body, u.states, m + i[G] * wt), h.mesh.quaternion.copy(h.body.quaternion), Fn(h, this.up)[1]) : null), seeds: o, recording: u, slots: i, live: a, onTable: l, recorded: a ? null : [] };
    });
  }
  /**
   * A live throw (dice already moving in the world) starts from the world the old in-world
   * prediction left behind, so the visible dice move exactly as they always did:
   * - dice on the table were put back where they were, but kept the world inertia and the
   *   rest count the prediction's last step gave them;
   * - dice fading out after reset() were not put back: they stay where the prediction
   *   pushed them, at rest;
   * - the collisions those dice took during the prediction played their sounds at once.
   * @private
   */
  _applyPredictionSideEffects(t) {
    const { recording: n, onTable: o } = t, s = n.states, l = (n.steps - 1) * n.bodies * wt, a = new Map([...this.dice, ...this._fadingDice].map((r) => [r.body, r])), c = new F.Quaternion();
    o.forEach((r, d) => {
      const u = l + d * wt, m = a.get(r);
      m && this.dice.includes(m) ? (c.copy(r.quaternion), r.quaternion.set(s[u + 3], s[u + 4], s[u + 5], s[u + 6]), r.updateInertiaWorld(), r.quaternion.copy(c), r.restSteps = s[u + 13]) : (Dn(r, s, u), r.updateInertiaWorld(), r.force.setZero(), r.torque.setZero());
    });
    const i = n.events;
    for (let r = 0; r < i.length; r += 3) {
      const d = o[i[r + 1]], u = d ? a.get(d) : null;
      u && u._lastCollideSound !== void 0 && this._playImpact(u, i[r + 2]);
    }
  }
  /**
   * Play a recorded throw: the dice leave the live world and, after every
   * physics step the live world takes (so pacing, substeps and frame timing
   * are what they always were), take their next recorded state and play the
   * collision sounds recorded for that step. `dice[i]` is the die of the
   * recording's i-th body. @private
   */
  _startReplay(t, n) {
    this._finishReplay();
    for (const o of n)
      o && o.body.world && this.world.removeBody(o.body);
    this._replay = { recording: t, dice: n, cursor: 0, event: 0 }, t.steps === 0 && this._finishReplay();
  }
  /** One physics step of the replay (the live world's postStep). @private */
  _replayStep() {
    const t = this._replay;
    if (!t) return;
    const { recording: n, dice: o } = t, s = t.cursor++, l = s * n.bodies * wt;
    for (let c = 0; c < o.length; c++)
      o[c] && Dn(o[c].body, n.states, l + c * wt);
    const a = n.events;
    for (; t.event < a.length && a[t.event] === s + 1; ) {
      const c = o[a[t.event + 1]];
      c && this._playImpact(c, a[t.event + 2]), t.event += 3;
    }
    t.cursor >= n.steps && this._finishReplay();
  }
  /**
   * End the replay: its dice still on the table rejoin the live world, in
   * their recorded order and state, and simulate on from there, exactly as
   * the prediction's world would have. @private
   */
  _finishReplay() {
    const t = this._replay;
    if (t) {
      this._replay = null;
      for (const n of t.dice)
        !n || n.body.world || !this.dice.includes(n) || (n.body.updateInertiaWorld(), n.body.aabbNeedsUpdate = !0, this.world.addBody(n.body));
    }
  }
  /**
   * Wire up a per-die `collide` listener that plays a randomized impact sound, scaled by
   * the contact's impact velocity and throttled so a settling die doesn't buzz.
   * @private
   */
  _attachCollisionSound(t) {
    t._lastCollideSound = 0, t.body.addEventListener("collide", (n) => {
      this._playImpact(t, Math.abs(n.contact.getImpactVelocityAlongNormal()));
    });
  }
  /** The collision sound for one impact of `die` (live, or replayed from a recording). @private */
  _playImpact(t, n) {
    if (this.soundManager.sounds.length === 0) return;
    const o = performance.now();
    if (o - t._lastCollideSound < Xu || n < Zu) return;
    t._lastCollideSound = o;
    const s = Math.min(1, n / fu);
    this.soundManager.play(s);
  }
  /** @private */
  _generateRandomSeed() {
    return {
      xPos: Math.random(),
      yPos: Math.random(),
      zPos: Math.random(),
      rotAxis: [Math.random(), Math.random(), Math.random()],
      rotAngle: Math.random(),
      vel: [Math.random(), Math.random(), Math.random()],
      angVel: [Math.random(), Math.random(), Math.random()]
    };
  }
  /** @private */
  _isBodySettled(t) {
    return Yo(t);
  }
  /**
   * Apply throw physics (position, orientation, velocity, angular velocity) to a die
   * based on a deterministic seed.
   * @private
   */
  _applyDiePhysics(t, n) {
    ma(t.body, n, { aspect: this.width / this.height, throwSpeed: this.throwSpeed, throwSpin: this.throwSpin }), t.mesh.position.copy(t.body.position), t.mesh.quaternion.copy(t.body.quaternion);
  }
  /**
   * Clear all dice from scene/world and drop any unresolved batches.
   * @private
   */
  _clearDice() {
    this._tableEpoch++, this._replay = null, this.dice.forEach((t) => {
      this.scene.remove(t.mesh), this.world.removeBody(t.body);
    }), this._retireDice(this.dice), this.dice.length = 0, this._cancelBatches(), this.diceBatches.length = 0;
    for (const t of this.effects)
      typeof t.cleanup == "function" && t.cleanup();
    this.effects.length = 0;
  }
  /**
   * Settle the promise of every batch the table is about to lose before it settled: an
   * addDice() batch resolves as cancelled; a roll() batch has no `cancel` and stays pending.
   * @private
   */
  _cancelBatches() {
    for (const t of this.diceBatches)
      t.resolved || !t.cancel || (t.resolved = !0, t.cancel());
  }
  /**
   * Reset dice with fade animation. Dice added with addDice() that had not settled resolve
   * as cancelled.
   */
  reset() {
    return new Promise((t) => {
      this._finishReplay(), this._tableEpoch++;
      const n = [...this.dice];
      if (this.dice.length = 0, this._cancelBatches(), this.diceBatches.length = 0, this._fadingDice.push(...n), n.length === 0) {
        this.floor && (this.floor.material.opacity = 0), !this.isAnimating && this.renderer && this.renderer.render(this.scene, this.camera), t();
        return;
      }
      this._animationHolds++, this._ensureAnimating();
      const o = 500, s = performance.now(), l = () => {
        const a = performance.now() - s, c = Math.min(a / o, 1), i = 1 - Math.pow(1 - c, 3), r = 1 - i;
        this.floor && (this.floor.material.opacity = 0.5 * (1 - i)), n.forEach((d) => {
          en(d).forEach((u) => {
            u.userData.baseOpacity === void 0 && (u.userData.baseOpacity = u.opacity), u.transparent = !0, u.opacity = u.userData.baseOpacity * r;
          });
        }), c < 1 ? requestAnimationFrame(l) : (n.forEach((d) => {
          this.scene.remove(d.mesh), this.world.removeBody(d.body);
        }), this._fadingDice = this._fadingDice.filter((d) => !n.includes(d)), this._destroyed || this._retireDice(n), this._animationHolds--, t());
      };
      l();
    });
  }
  /**
   * Compute authoritative + visible result for a batch.
   * - authoritative: predetermined target value (what was painted on the die's closestIndex face)
   * - visible: the value reported by `getDieValue` based on the actual settled orientation
   * Variances are emitted when collisions with other live dice rotated the die so a face
   * other than the predetermined one is up.
   * @private
   */
  _computeBatchResults(t) {
    let n = 0;
    const o = [], s = [];
    return t.forEach((l) => {
      const a = this._authoritativeValue(l), c = Fn(l, this.up, l.targetNumber, l.closestIndex)[0];
      n += a, s.push({
        type: l.type,
        value: a,
        visible: c,
        target: l.targetNumber
      }), c !== a && o.push({ type: l.type, expected: a, visible: c });
    }), { total: n, variances: o, results: s };
  }
  /**
   * Value the die would report if its predetermined face were up — i.e. the
   * server-authoritative result regardless of how the live animation settled.
   * @private
   */
  _authoritativeValue(t) {
    return t.targetNumber == null ? Fn(t, this.up)[0] : t.type === "d100" ? t.isFirst ? t.targetNumber % 10 : t.targetNumber - t.targetNumber % 10 : t.targetNumber;
  }
  /**
   * True when nothing on the table can change: every die at rest, every batch resolved,
   * no effect running, no roll waiting for assets and no fade in progress. The loop stops
   * then; the canvas keeps its last frame, and roll(), addDice(), playEffect() and reset()
   * start it again. Before this the loop ran for the life of the page.
   * @private
   */
  _shouldIdle() {
    return this._pendingSetRolls > 0 || this._animationHolds > 0 || this.effects.length > 0 || this.diceBatches.some((t) => !t.resolved && t.dice.length > 0) ? !1 : this.dice.every((t) => this._isBodySettled(t.body));
  }
  /** @private */
  _ensureAnimating() {
    this._destroyed || this.isAnimating || (this.isAnimating = !0, this.lastTime = void 0, this._animate());
  }
  /**
   * Single-phase animation loop. Steps physics, syncs meshes, and checks each pending
   * batch independently — so a batch resolves when its own dice settle, regardless of
   * dice added later.
   * @private
   */
  _animate(t) {
    if (!this.isAnimating) return;
    let n = 0;
    this.lastTime !== void 0 && (n = (t - this.lastTime) / 1e3, this._pendingPredictions === 0 && this.world.step(1 / 60, n, 2)), this.lastTime = t, this.dice.forEach((s) => {
      s.mesh.position.copy(s.body.position), s.mesh.quaternion.copy(s.body.quaternion), s.liquid && s.liquid.tick(s.body, n);
    });
    for (const s of this.diceBatches) {
      if (s.resolved || s.dice.length === 0) continue;
      if (s.dice.every((a) => this._isBodySettled(a.body))) {
        s.resolved = !0;
        const a = this._computeBatchResults(s.dice);
        if (this.effectRules && ra(this.effectRules, s, a, this), this.onBatchSettled)
          try {
            this.onBatchSettled(s, a, this);
          } catch (c) {
            console.error("onBatchSettled threw:", c);
          }
        s.resolve(a);
      }
    }
    if (this.effects.length > 0 && (this.effects = this.effects.filter((s) => !s.update())), this._pendingPredictions > 0 && this.dice.length === 0 && this.effects.length === 0 && this._animationHolds === 0 || this.renderer.render(this.scene, this.camera), this._shouldIdle()) {
      this.isAnimating = !1, this.animationFrameId = null;
      return;
    }
    this.animationFrameId = requestAnimationFrame(this._animate.bind(this));
  }
  /**
   * Change the collision sound volume while the roller runs (the `soundVolume` option sets
   * it at construction).
   * @param {number} volume - 0 (silent) to 1, clamped.
   */
  setSoundVolume(t) {
    this.soundManager.setVolume(t);
  }
  /**
   * Mute or unmute the collision sounds while the roller runs. The volume is kept.
   * @param {boolean} enabled
   */
  setSoundEnabled(t) {
    this.soundManager.setEnabled(!!t);
  }
  /**
   * Update throw speed
   * @param {number} speed - New throw speed
   */
  setThrowSpeed(t) {
    this.throwSpeed = t;
  }
  /**
   * Update throw spin
   * @param {number} spin - New throw spin
   */
  setThrowSpin(t) {
    this.throwSpin = t;
  }
  /**
   * Destroy the dice roller instance and clean up resources
   */
  destroy() {
    this._destroyed = !0, this.isAnimating = !1, this.animationFrameId && cancelAnimationFrame(this.animationFrameId), window.removeEventListener("resize", this._boundResizeHandler), this._resizeObserver && (this._resizeObserver.disconnect(), this._resizeObserver = null), this._clearDice(), this._releaseRetiredTextures(), this._classicTextures.clear(), this.renderer && this.renderer.domElement && this.renderer.domElement.parentNode && this.renderer.domElement.parentNode.removeChild(this.renderer.domElement), this.renderer && this.renderer.dispose();
  }
}
const Lu = { d4: ye, d6: on, d8: Ze, d10: kt, d12: fe, d20: Xe }, ya = { aspect: 16 / 9, throwSpeed: 15, throwSpin: 20 }, xu = 2400, Wu = 60, Vu = Math.cos(12 * Math.PI / 180), gu = Math.cos(25 * Math.PI / 180), Su = 0.5, Mu = 1.25, zu = 0.55, Ru = 1, Yu = 0.05, wu = 0.03, ee = (e) => Math.round(e * 1e6) / 1e6, St = (e) => [ee(e.x), ee(e.y), ee(e.z)];
function Za(e) {
  const t = kl[e], n = Lu[e].vertices.map((o) => new p.Vector3().fromArray(o).normalize().multiplyScalar(t));
  return wl(Tt(n));
}
function fa(e) {
  return {
    xPos: e(),
    yPos: e(),
    zPos: e(),
    rotAxis: [e(), e(), e()],
    rotAngle: e(),
    vel: [e(), e(), e()],
    angVel: [e(), e(), e()]
  };
}
function Xa() {
  const e = new F.World({ gravity: new F.Vec3(0, da, 0) });
  e.broadphase = new F.NaiveBroadphase(), e.solver.iterations = ua, Ro(e);
  const t = new F.Material("dice"), n = new F.Material("floor");
  e.addContactMaterial(new F.ContactMaterial(t, n, { ...nn.diceFloor }));
  const o = new F.Body({ mass: 0, material: n, shape: new F.Plane() });
  o.quaternion.setFromAxisAngle(new F.Vec3(1, 0, 0), -Math.PI / 2), e.addBody(o);
  const s = new F.Material("wall"), l = po / 2, a = po * ya.aspect / 2, c = (i, r) => {
    const d = new F.Body({ mass: 0, material: s, shape: new F.Box(new F.Vec3(...r)) });
    d.position.set(...i), e.addBody(d);
  };
  return c([-a - Jt / 2, Ut / 2, 0], [Jt / 2, Ut / 2, l]), c([a + Jt / 2, Ut / 2, 0], [Jt / 2, Ut / 2, l]), c([0, Ut / 2, l + Jt / 2], [a, Ut / 2, Jt / 2]), c([0, Ut / 2, -l - Jt / 2], [a, Ut / 2, Jt / 2]), { world: e, dice: t };
}
function La({ world: e, dice: t }, n, o) {
  const s = new F.Body({ mass: 1, shape: Cl(n), material: t });
  s.linearDamping = Ts, s.angularDamping = Ts, s.modelDie = !0, ma(s, o, ya), e.addBody(s);
  for (let c = 0; c < xu && (e.step(1 / 60), !(c >= Wu && Yo(s))); c++)
    ;
  e.removeBody(s);
  const l = s.quaternion, a = new F.Quaternion(-l.x, -l.y, -l.z, l.w).vmult(new F.Vec3(0, 1, 0));
  return new p.Vector3(a.x, a.y, a.z).normalize();
}
function Cu(e) {
  const t = [];
  return e.forEach((n, o) => {
    let s = null, l = Vu;
    for (const a of t) {
      const c = a.mean.dot(n);
      c >= l && (l = c, s = a);
    }
    s || (s = { sum: new p.Vector3(), mean: new p.Vector3(), count: 0, first: o }, t.push(s)), s.sum.add(n), s.count++, s.mean.copy(s.sum).normalize();
  }), t.sort((n, o) => o.count - n.count || n.first - o.first);
}
function ku(e, t) {
  let n = null, o = Math.cos(5 * Math.PI / 180);
  for (const s of t.normals) {
    const l = -s.dot(e);
    l > o && (o = l, n = s);
  }
  return n ? n.clone().negate() : e.clone();
}
const Qt = (e) => Math.atan2(e.z, e.x);
function vu(e, t) {
  const n = ne[e], o = n[0], s = n[n.length - 1], l = new Array(t.length), a = (h, G) => t[G].y - t[h].y || Qt(t[h]) - Qt(t[G]), c = t.reduce((h, G, y) => G.y > t[h].y ? y : h, 0);
  if (vl.has(e))
    return l[c] = s, t.map((G, y) => y).filter((G) => G !== c).sort((G, y) => Qt(t[G]) - Qt(t[y])).forEach((G, y) => {
      l[G] = n[y];
    }), l;
  const i = new Array(t.length).fill(-1), r = t.map((h, G) => G).sort(a);
  for (const h of r) {
    if (i[h] !== -1) continue;
    let G = -1, y = -0.8;
    for (let f = 0; f < t.length; f++) {
      if (f === h || i[f] !== -1) continue;
      const Z = t[h].dot(t[f]);
      Z < y && (y = Z, G = f);
    }
    G !== -1 && (i[h] = G, i[G] = h);
  }
  const d = r.filter((h) => i[h] !== -1 && a(h, i[h]) < 0);
  d.sort((h, G) => h === c ? -1 : G === c ? 1 : Qt(t[h]) - Qt(t[G]));
  const u = /* @__PURE__ */ new Set();
  d.forEach((h, G) => {
    l[h] = s - G, l[i[h]] = o + G, u.add(s - G), u.add(o + G);
  });
  const m = n.filter((h) => !u.has(h));
  return t.map((h, G) => G).filter((h) => l[h] === void 0).sort((h, G) => Qt(t[h]) - Qt(t[G])).forEach((h, G) => {
    l[h] = m[G];
  }), l;
}
function Ku(e, t) {
  const n = e.faces[t].map((a) => e.points[a]), o = new p.Vector3();
  let s = 0;
  for (let a = 1; a < n.length - 1; a++) {
    const c = new p.Vector3().subVectors(n[a], n[0]).cross(new p.Vector3().subVectors(n[a + 1], n[0])).length() / 2;
    o.addScaledVector(new p.Vector3().add(n[0]).add(n[a]).add(n[a + 1]), c / 3), s += c;
  }
  o.divideScalar(s);
  let l = 1 / 0;
  for (let a = 0; a < n.length; a++) {
    const c = n[a], i = n[(a + 1) % n.length], r = new p.Vector3().subVectors(i, c), d = p.MathUtils.clamp(new p.Vector3().subVectors(o, c).dot(r) / r.lengthSq(), 0, 1);
    l = Math.min(l, o.distanceTo(c.clone().addScaledVector(r, d)));
  }
  return { centroid: o, inradius: l, points: n, normal: e.normals[t] };
}
function Fu(e, t, n) {
  let o = 1 / 0;
  const s = e.points;
  for (let l = 0; l < s.length; l++) {
    const a = s[l], c = s[(l + 1) % s.length], i = new p.Vector3().subVectors(c, a), r = e.normal, d = new p.Vector3().crossVectors(n, i).dot(r);
    if (Math.abs(d) < 1e-12) continue;
    const u = new p.Vector3().subVectors(a, t), m = new p.Vector3().crossVectors(u, i).dot(r) / d, b = new p.Vector3().crossVectors(u, n).dot(r) / d;
    m > 1e-9 && b >= -1e-9 && b <= 1 + 1e-9 && (o = Math.min(o, m));
  }
  return o;
}
function Is(e, t) {
  let n = 0, o = -1 / 0;
  return e.normals.forEach((s, l) => {
    const a = s.dot(t);
    a > o && (o = a, n = l);
  }), { index: n, cos: o };
}
function Go(e) {
  const t = Math.abs(e.y) > 0.9 ? new p.Vector3(0, 0, -1) : new p.Vector3(0, 1, 0);
  return t.addScaledVector(e, -t.dot(e)).normalize();
}
function Nu(e) {
  const t = [...e].sort((l, a) => l[0] - a[0] || l[1] - a[1]);
  if (t.length < 3) return t;
  const n = (l, a, c) => (a[0] - l[0]) * (c[1] - l[1]) - (a[1] - l[1]) * (c[0] - l[0]), o = [], s = [];
  for (const l of t) {
    for (; o.length >= 2 && n(o[o.length - 2], o[o.length - 1], l) <= 0; ) o.pop();
    o.push(l);
  }
  for (const l of t.slice().reverse()) {
    for (; s.length >= 2 && n(s[s.length - 2], s[s.length - 1], l) <= 0; ) s.pop();
    s.push(l);
  }
  return o.slice(0, -1).concat(s.slice(0, -1));
}
function js(e, t) {
  const n = Math.max(...e.points.map((G) => G.dot(t))), o = Math.max(...e.points.map((G) => G.length())), s = new p.Vector3(), l = /* @__PURE__ */ new Set();
  if (e.faces.forEach((G, y) => {
    const f = e.normals[y];
    f.dot(t) < Math.cos(10 * Math.PI / 180) || G.every((Z) => n - e.points[Z].dot(t) < 0.04 * o) && (G.forEach((Z) => l.add(Z)), s.add(f));
  }), l.size < 3) return null;
  s.normalize();
  const a = Go(s), c = new p.Vector3().crossVectors(s, a), i = Nu([...l].map((G) => [e.points[G].dot(a), e.points[G].dot(c)]));
  if (i.length < 3) return null;
  let r = 0, d = 0, u = 0;
  for (let G = 0; G < i.length; G++) {
    const [y, f] = i[G], [Z, X] = i[(G + 1) % i.length], L = y * X - Z * f;
    r += L, d += (y + Z) * L, u += (f + X) * L;
  }
  r /= 2, d /= 6 * r, u /= 6 * r;
  let m = 1 / 0;
  for (let G = 0; G < i.length; G++) {
    const [y, f] = i[G], [Z, X] = i[(G + 1) % i.length], L = Math.hypot(Z - y, X - f) || 1;
    m = Math.min(m, Math.abs((Z - y) * (f - u) - (y - d) * (X - f)) / L);
  }
  const b = [...l].reduce((G, y) => G + e.points[y].dot(s), 0) / l.size, h = (G, y) => a.clone().multiplyScalar(G).addScaledVector(c, y).addScaledVector(s, b);
  return { centroid: h(d, u), inradius: m, normal: s, points: i.map(([G, y]) => h(G, y)) };
}
function qn(e, t, n, o, s) {
  e.set(n.clone().addScaledVector(o, s), o.clone().negate());
  const l = e.intersectObject(t, !0)[0];
  return l ? l.point : null;
}
function Tu(e, t, n, o, s) {
  const l = new p.Raycaster(), a = 4, c = [];
  if (vl.has(e)) {
    for (const i of n) {
      const r = i.upVector.clone().negate(), d = js(t, r) || Ku(t, Is(t, r).index);
      for (const u of n) {
        if (u === i) continue;
        const m = t.points.reduce((f, Z) => Z.dot(u.upVector) > f.dot(u.upVector) ? Z : f), b = new p.Vector3().subVectors(m, d.centroid);
        b.addScaledVector(d.normal, -b.dot(d.normal)).normalize();
        const h = Fu(d, d.centroid, b), G = d.centroid.clone().addScaledVector(b, zu * (Number.isFinite(h) ? h : d.inradius * 2)), y = qn(l, o, G, d.normal, a);
        y || s.push(`no surface under the ${u.value} label near a corner; it sits on the hull instead`), c.push({
          value: u.value,
          position: St(y || G),
          normal: St(d.normal),
          up: St(b),
          size: ee(p.MathUtils.clamp(Ru * d.inradius, 0.05, 2))
        });
      }
    }
    return c;
  }
  for (const i of n) {
    const { cos: r } = Is(t, i.upVector), d = r >= gu ? js(t, i.upVector) : null;
    if (!d) {
      const m = qn(l, o, new p.Vector3(), i.upVector, a), b = 0.35 * Math.cbrt(Za(e));
      if (!m) {
        s.push(`no surface above the ${i.value} face; it has no label`);
        continue;
      }
      c.push({ value: i.value, position: St(m), normal: St(i.upVector), up: St(Go(i.upVector)), size: ee(b) });
      continue;
    }
    const u = qn(l, o, d.centroid, d.normal, a);
    u || s.push(`no surface under the ${i.value} label; it sits on the hull instead`), c.push({
      value: i.value,
      position: St(u || d.centroid),
      normal: St(d.normal),
      up: St(Go(d.normal)),
      size: ee(p.MathUtils.clamp(Mu * d.inradius, 0.05, 2))
    });
  }
  return c;
}
function xa(e, { values: t, unused: n = 0, type: o = null }) {
  const s = t.reduce((m, b) => m + (e[b] || 0), 0), l = 1 / t.length, a = s * l, c = {};
  let i = 0, r = 0;
  const d = [];
  for (const m of t) {
    const b = e[m] || 0, h = s ? b / s : 0;
    c[m] = h, i += a ? (b - a) ** 2 / a : 0;
    const G = Math.abs(h - l);
    r = Math.max(r, G), G > Yu && d.push(`${m} rolls ${Math.round(h * 100)}% (a fair ${o || "die"} rolls each ${Math.round(l * 100)}%)`);
  }
  const u = s ? n / s : 0;
  return u > wu && d.push(`${Math.round(u * 100)}% of throws came to rest on none of the chosen faces and read as the nearest one`), { throws: s, distribution: c, chiSquare: i, maxDeviation: r, unusedShare: u, warnings: d };
}
function Hu(e) {
  e.updateMatrixWorld(!0);
  const t = e.parent ? e.parent.matrixWorld.clone().invert() : new p.Matrix4(), n = [];
  return e.traverse((o) => {
    const s = o.isMesh && o.geometry ? o.geometry.getAttribute("position") : null;
    if (!s) return;
    const l = new p.Matrix4().multiplyMatrices(t, o.matrixWorld);
    for (let a = 0; a < s.count; a++) n.push(new p.Vector3().fromBufferAttribute(s, a).applyMatrix4(l));
  }), n;
}
const Wa = () => new Promise((e) => setTimeout(e, 0));
async function Du(e, t = {}) {
  const { type: n, throws: o = 300, seed: s = 1, onProgress: l = null } = t;
  if (!Dt.includes(n)) throw new Error(`open-dice-dnd: analyzeModelDie needs a type: one of ${Dt.join(", ")}`);
  const a = Math.min(128, Math.max(4, Math.floor(t.maxHullPoints ?? 48))), c = Hu(e);
  if (c.length < 4) return { ok: !1, reason: "the model has no geometry" };
  let i;
  try {
    i = Tt(c);
  } catch {
    return { ok: !1, reason: "the model is flat: it has no volume to roll" };
  }
  const r = Li(i), d = Math.cbrt(Za(n) / wl(i)), u = i.points.map((N) => N.clone().sub(r).multiplyScalar(d)), m = xi(u, a).map((N) => N.map(ee)), b = Tt(m), h = Xa(), G = So(s), y = [];
  for (let N = 0; N < o; N++)
    y.push(La(h, b, fa(G))), (N + 1) % 10 === 0 && N + 1 < o && (l && l((N + 1) / o), await Wa());
  const f = ne[n].length, Z = Cu(y);
  if (Z.length < f)
    return l && l(1), { ok: !1, reason: `the shape comes to rest in only ${Z.length} distinct ways (resting faces); a ${n} needs ${f}` };
  const X = Z.slice(0, f), L = X.reduce((N, A) => N + A.count, 0) / o;
  if (L < Su)
    return l && l(1), { ok: !1, reason: `the shape has no clear resting faces: its ${f} most common resting positions hold only ${Math.round(L * 100)}% of throws` };
  const V = X.map((N) => ku(N.mean, b)), W = vu(n, V), x = V.map((N, A) => ({ value: W[A], upVector: N })), S = {};
  for (const N of y) {
    let A = x[0], E = -1 / 0;
    for (const Y of x) {
      const T = Y.upVector.dot(N);
      T > E && (E = T, A = Y);
    }
    S[A.value] = (S[A.value] || 0) + 1;
  }
  const R = o - X.reduce((N, A) => N + A.count, 0), z = xa(S, { values: ne[n], unused: R, type: n }), v = { scale: Number(d.toPrecision(9)), position: St(r.clone().multiplyScalar(-d)), rotation: [0, 0, 0, 1] }, g = new p.Group(), K = new p.Group();
  K.scale.setScalar(v.scale), K.position.fromArray(v.position), K.add(e.clone(!0)), g.add(K), g.updateMatrixWorld(!0);
  const U = Tu(n, b, x, g, z.warnings);
  l && l(1);
  const B = {
    transform: v,
    hull: m,
    faces: x.map((N) => ({ value: N.value, up: St(N.upVector) })),
    labels: U
  };
  try {
    Wo({ [n]: { src: "model", ...B } });
  } catch (N) {
    return { ok: !1, reason: `the model cannot be used as it is: ${N.message.replace(/^open-dice-dnd: invalid dice set — /, "")}` };
  }
  return { ok: !0, model: B, report: { ...z, restingFaces: Z.length, coverage: L } };
}
async function Ou(e, t = {}) {
  const { type: n, throws: o = 5e3, seed: s = 1, onProgress: l = null } = t;
  if (!Dt.includes(n)) throw new Error(`open-dice-dnd: testModelDie needs a type: one of ${Dt.join(", ")}`);
  try {
    Wo({ [n]: { src: "model", ...e } });
  } catch (u) {
    throw new Error(`open-dice-dnd: testModelDie: ${u.message.replace(/^open-dice-dnd: invalid dice set — /, "")}`);
  }
  const a = Tt(e.hull), c = e.faces.map((u) => ({ value: u.value, up: new p.Vector3().fromArray(u.up).normalize() })), i = Xa(), r = So(s), d = {};
  for (let u = 0; u < o; u++) {
    const m = La(i, a, fa(r));
    let b = c[0], h = -1 / 0;
    for (const G of c) {
      const y = G.up.dot(m);
      y > h && (h = y, b = G);
    }
    d[b.value] = (d[b.value] || 0) + 1, (u + 1) % 10 === 0 && u + 1 < o && (l && l((u + 1) / o), await Wa());
  }
  return l && l(1), xa(d, { values: ne[n], type: n });
}
function qu(e, t) {
  const n = e.faces.map((l) => l.value), o = n.map((l) => Object.prototype.hasOwnProperty.call(t, l) ? Number(t[l]) : l);
  if (new Set(o).size !== n.length || o.some((l) => !n.includes(l)))
    throw new Error("open-dice-dnd: remapModelValues needs a permutation of the model's values");
  const s = (l) => o[n.indexOf(l)];
  return {
    ...e,
    faces: e.faces.map((l) => ({ ...l, value: s(l.value) })),
    labels: (e.labels || []).map((l) => ({ ...l, value: s(l.value) }))
  };
}
function Pu(e) {
  const t = [], n = [], o = [], s = [], l = [];
  let a = 0;
  const c = (G, y, f) => {
    const Z = new Uint8Array(G.buffer, G.byteOffset, G.byteLength), X = (4 - Z.length % 4) % 4;
    return o.push({ buffer: 0, byteOffset: a, byteLength: Z.length }), t.push(Z), X && t.push(new Uint8Array(X)), a += Z.length + X, n.push({ bufferView: o.length - 1, componentType: 5126, count: y, type: "VEC3", ...f }), n.length - 1;
  };
  e.forEach((G, y) => {
    const f = G.position.length / 3, Z = [1 / 0, 1 / 0, 1 / 0], X = [-1 / 0, -1 / 0, -1 / 0];
    for (let V = 0; V < G.position.length; V++)
      Z[V % 3] = Math.min(Z[V % 3], G.position[V]), X[V % 3] = Math.max(X[V % 3], G.position[V]);
    const L = { POSITION: c(G.position, f, { min: Z, max: X }), NORMAL: c(G.normal, f) };
    s.push({ name: G.name, primitives: [{ attributes: L, mode: 4 }] }), l.push({ name: G.name, mesh: y });
  });
  const i = {
    asset: { version: "2.0", generator: "open-dice-dnd" },
    scene: 0,
    scenes: [{ nodes: l.map((G, y) => y) }],
    nodes: l,
    meshes: s,
    accessors: n,
    bufferViews: o,
    buffers: [{ byteLength: a }]
  }, r = new TextEncoder().encode(JSON.stringify(i)), d = (4 - r.length % 4) % 4, u = 20 + r.length + d + 8 + a, m = new Uint8Array(u), b = new DataView(m.buffer);
  b.setUint32(0, 1179937895, !0), b.setUint32(4, 2, !0), b.setUint32(8, u, !0), b.setUint32(12, r.length + d, !0), b.setUint32(16, 1313821514, !0), m.set(r, 20), m.fill(32, 20 + r.length, 20 + r.length + d);
  let h = 20 + r.length + d;
  b.setUint32(h, a, !0), b.setUint32(h + 4, 5130562, !0), h += 8;
  for (const G of t)
    m.set(G, h), h += G.length;
  return m;
}
const Ju = { d4: ye, d6: on, d8: Ze, d10: kt, d12: fe, d20: Xe };
function _u(e, { rounding: t = 0.06, stopper: n = null } = {}) {
  if (!Dt.includes(e)) throw new Error(`open-dice-dnd: dieShape needs a type: one of ${Dt.join(", ")}`);
  const o = kl[e];
  let s = Ju[e].vertices.map((b) => new p.Vector3().fromArray(b).normalize().multiplyScalar(o));
  if (e === "d4") {
    const b = new p.Quaternion().setFromUnitVectors(s[0].clone().normalize(), new p.Vector3(0, 1, 0));
    s = s.map((h) => h.applyQuaternion(b));
  }
  const l = Tt(s), a = Math.min(...l.faces.map((b, h) => l.normals[h].dot(l.points[b[0]]))), c = Math.max(0, t) * o, i = 1 - c / a, r = c > 0 ? ao(48) : [new p.Vector3()], d = [];
  for (const b of s) {
    const h = b.clone().multiplyScalar(i);
    for (const G of r) d.push(h.clone().addScaledVector(G, c));
  }
  const u = new p.Group(), m = new p.Mesh(new Rl(d), $(p.MeshStandardMaterial, { color: 12105920, roughness: 0.4 }));
  if (m.name = "body", u.add(m), n) {
    const b = Math.max(...d.map((y) => y.y)), h = new p.CylinderGeometry(n.radius * 0.92, n.radius, n.height, 24).toNonIndexed(), G = new p.Mesh(h, $(p.MeshStandardMaterial, { color: 9132587, roughness: 0.8 }));
    G.name = "stopper", G.position.y = b + n.height * 0.05, u.add(G);
  }
  return u;
}
function $u(e) {
  e.updateMatrixWorld(!0);
  const t = e.parent ? e.parent.matrixWorld.clone().invert() : new p.Matrix4(), n = [];
  return e.traverse((o) => {
    if (!o.isMesh || !o.geometry) return;
    const s = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry.clone();
    s.applyMatrix4(new p.Matrix4().multiplyMatrices(t, o.matrixWorld)), s.getAttribute("normal") || s.computeVertexNormals(), n.push({
      name: o.name || `mesh${n.length}`,
      position: Float32Array.from(s.getAttribute("position").array),
      normal: Float32Array.from(s.getAttribute("normal").array)
    }), s.dispose();
  }), Pu(n);
}
const t0 = Ji, e0 = Id;
export {
  Ht as CLASSIC_DICE_SET,
  Br as DecalRegistry,
  Au as DiceRoller,
  Dt as MODEL_DIE_TYPES,
  ne as MODEL_DIE_VALUES,
  lo as RAW,
  Dr as SoundManager,
  rd as acidSplat,
  Du as analyzeModelDie,
  id as bloodSplat,
  Iu as clearDiceSetCaches,
  Eu as clearModelCache,
  ho as confetti,
  Kn as createDie,
  t0 as diceSets,
  en as dieMaterials,
  _u as dieShape,
  e0 as effects,
  Wd as electric,
  Gl as ensureNumeralFont,
  td as fire,
  Xd as frost,
  Pl as getDiceSet,
  Fn as getDieValue,
  Yt as glow,
  Xn as haloRing,
  Ed as installEnvironment,
  Hi as listDiceSets,
  Rd as necrotic,
  $r as particleBurst,
  Ad as prepareDiceSets,
  Bd as presets,
  Sd as psychic,
  Nd as radiant,
  Mt as rawColor,
  $ as rawMaterial,
  Qu as registerDecorArt,
  Ni as registerDiceSet,
  Bu as registerEmblemArt,
  qu as remapModelValues,
  oe as resolveSet,
  ra as runEffectsRules,
  zo as scalePulse,
  sa as screenShake,
  ju as setModelLoader,
  $u as shapeToGlb,
  Ud as slashing,
  la as slowMoZoom,
  Ou as testModelDie,
  Jd as thunder,
  ed as trail,
  Ti as unregisterDiceSet
};
