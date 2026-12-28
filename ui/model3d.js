// A small GLB viewer in plain WebGL: one lit mesh with vertex colours, drag to turn, wheel to zoom.
const VS = 'attribute vec3 p,n;attribute vec4 c;uniform mat4 m;uniform mat3 r;varying vec3 vn;varying vec4 vc;void main(){gl_Position=m*vec4(p,1.);vn=r*n;vc=c;}';
const FS = 'precision mediump float;varying vec3 vn;varying vec4 vc;void main(){vec3 n=normalize(vn);float l=.35+.55*max(dot(n,normalize(vec3(.4,.7,.8))),0.)+.2*max(dot(n,normalize(vec3(-.7,.1,.4))),0.);gl_FragColor=vec4(pow(vc.rgb,vec3(.4545))*l,1.);}';
const TYPES = { 5121: Uint8Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array }, SIZE = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
function read(buf) {
  const v = new DataView(buf); if (v.getUint32(0, true) !== 0x46546C67) throw new Error('This is not a GLB file.');
  const jl = v.getUint32(12, true), g = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, jl))), base = 20 + jl + 8;
  const acc = i => { const a = g.accessors[i], b = g.bufferViews[a.bufferView], T = TYPES[a.componentType], n = a.count * SIZE[a.type]; return { d: new T(buf.slice(base + (b.byteOffset || 0) + (a.byteOffset || 0), base + (b.byteOffset || 0) + (a.byteOffset || 0) + n * T.BYTES_PER_ELEMENT)), a }; };
  const pr = g.meshes[0].primitives[0], P = acc(pr.attributes.POSITION).d, I = pr.indices != null ? Uint32Array.from(acc(pr.indices).d) : Uint32Array.from(P.subarray(0, P.length / 3), (_, i) => i);
  let N = pr.attributes.NORMAL != null && acc(pr.attributes.NORMAL).d, C = pr.attributes.COLOR_0 != null && acc(pr.attributes.COLOR_0);
  if (!N) { N = new Float32Array(P.length); for (let i = 0; i < I.length; i += 3) { const [a, b, c] = [I[i] * 3, I[i + 1] * 3, I[i + 2] * 3], u = [0, 1, 2].map(k => P[b + k] - P[a + k]), w = [0, 1, 2].map(k => P[c + k] - P[a + k]), n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]]; for (const v of [a, b, c]) for (let k = 0; k < 3; k++) N[v + k] += n[k]; } }
  return { P, N, I, C };
}
export async function show(el) {
  if (el.done) return; el.done = 1;
  const r = await fetch(el.dataset.src), g = read(await r.arrayBuffer()), cv = document.createElement('canvas'); cv.width = 900; cv.height = 620; el.append(cv);
  const gl = cv.getContext('webgl', { antialias: true, preserveDrawingBuffer: true }); gl.getExtension('OES_element_index_uint');
  const pg = gl.createProgram(); for (const [t, s] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]]) { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); gl.attachShader(pg, x); } gl.linkProgram(pg); gl.useProgram(pg);
  const put = (name, d, n, type = gl.FLOAT, norm = false) => { gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW); const l = gl.getAttribLocation(pg, name); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, n, type, norm, 0, 0); };
  put('p', g.P, 3); put('n', g.N, 3); if (g.C) put('c', g.C.d, SIZE[g.C.a.type], g.C.a.componentType, g.C.a.componentType !== 5126); else gl.vertexAttrib4f(gl.getAttribLocation(pg, 'c'), .5, .5, .5, 1);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, g.I, gl.STATIC_DRAW); gl.enable(gl.DEPTH_TEST);
  const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9]; for (let i = 0; i < g.P.length; i++) { lo[i % 3] = Math.min(lo[i % 3], g.P[i]); hi[i % 3] = Math.max(hi[i % 3], g.P[i]); }
  const mid = lo.map((v, i) => (v + hi[i]) / 2), rad = Math.hypot(...hi.map((v, i) => v - lo[i])) / 2; let ax = .25, ay = .5, z = 2.6;
  const draw = () => {
    const [sx, cx, sy, cy] = [Math.sin(ax), Math.cos(ax), Math.sin(ay), Math.cos(ay)], R = [cy, sx * sy, -cx * sy, 0, cx, sx, sy, -sx * cy, cx * cy], f = 2.2 / rad, d = z, t = [0, 1, 2].map(i => -(R[i] * mid[0] + R[3 + i] * mid[1] + R[6 + i] * mid[2])), a = cv.width / cv.height, n = .1, q = 20;
    const M = []; for (let c = 0; c < 3; c++) { const x = R[c * 3] / rad, y = R[c * 3 + 1] / rad, w = R[c * 3 + 2] / rad; M.push(x * 2.2 / a, y * 2.2, -(q + n) / (q - n) * w, -w); } const w = t[2] / rad - d; M.push(t[0] / rad * 2.2 / a, t[1] / rad * 2.2, -(q + n) / (q - n) * w - 2 * q * n / (q - n), -w);
    gl.viewport(0, 0, cv.width, cv.height); gl.clearColor(.078, .078, .078, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.uniformMatrix4fv(gl.getUniformLocation(pg, 'm'), false, M); gl.uniformMatrix3fv(gl.getUniformLocation(pg, 'r'), false, R); gl.drawElements(gl.TRIANGLES, g.I.length, gl.UNSIGNED_INT, 0);
  };
  cv.onpointerdown = e => { cv.setPointerCapture(e.pointerId); cv.onpointermove = m => { ay += m.movementX * .01; ax = Math.max(-1.5, Math.min(1.5, ax + m.movementY * .01)); draw(); }; }; cv.onpointerup = () => { cv.onpointermove = null; };
  cv.onwheel = e => { e.preventDefault(); z = Math.max(1.3, Math.min(8, z * (1 + e.deltaY * .001))); draw(); };
  draw(); el.dataset.faces = g.I.length / 3;
}
