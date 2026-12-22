// The shell is a marbled endpaper, as in a bound ledger, and its ink moves slowly.
// It carries one signal: the ink warms from cobalt to oxblood when decisions wait for this person.
// Every ink under white text is dark enough to read. tests: contrast is measured on screenshots, see docs/design.md.
const VERTEX = `#version 300 es
in vec2 a; void main(){ gl_Position = vec4(a, 0., 1.); }`;
const FRAGMENT = `#version 300 es
precision highp float;
uniform vec2 size, hand; uniform float time, warm, quiet, scale; out vec4 color;
float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.-2.*f); return mix(mix(hash(i), hash(i+vec2(1,0)), f.x), mix(hash(i+vec2(0,1)), hash(i+vec2(1,1)), f.x), f.y); }
float layers(vec2 p){ float v = 0., a = .5; for (int i = 0; i < 4; i++) { v += a * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p; a *= .5; } return v; }
void main(){
  vec2 px = vec2(gl_FragCoord.x, size.y - gl_FragCoord.y) / scale;            // CSS pixels from the top left
  vec2 p = px / 300.;
  vec2 d = px - hand; p += normalize(d + .001) * .16 * exp(-dot(d, d) / 26000.);   // the pointer parts the ink, like a stylus
  p.y += .20 * sin(p.x * 2.1 + time * .07) + .09 * sin(p.x * 6.3 - time * .05);     // two passes of the comb
  p.x += .13 * sin(p.y * 4.4 + time * .09); p = vec2(p.x * .62, p.y * 1.25);        // long strokes instead of round blots
  vec2 q = vec2(layers(p + time * .021), layers(p + vec2(5.2, 1.3) - time * .017));
  vec2 r = vec2(layers(p + 2.6*q + vec2(1.7, 9.2)), layers(p + 2.6*q + vec2(8.3, 2.8) + time * .013));
  float n = layers(p + 2.4 * r) * 15., edge = min(fwidth(n) * 1.1, .5), step_ = floor(n), into = fract(n);
  vec3 ink[5] = vec3[5](vec3(.075,.150,.390), vec3(.122,.310,.722), vec3(.045,.085,.230), vec3(.085,.345,.400), vec3(.100,.225,.560));
  vec3 hot[5] = vec3[5](vec3(.330,.080,.150), vec3(.122,.310,.722), vec3(.090,.075,.200), vec3(.541,.184,.231), vec3(.100,.225,.560));
  int i = int(mod(step_, 5.)), j = int(mod(step_ + 1., 5.));
  float w = warm * smoothstep(.25, .75, layers(p * .7 + 3.));
  vec3 c = mix(mix(ink[i], hot[i], w), mix(ink[j], hot[j], w), smoothstep(1. - max(edge, .02), 1., into));
  c *= mix(.62, 1.10, smoothstep(0., 1., into));                              // each band runs from deep to clear, so the sheet has depth
  float open = smoothstep(quiet, quiet + 90., px.x);                          // beyond the text, the contrast rises and gold appears
  c = mix(mix(c, vec3(.080,.185,.480), .38), c, open);
  float vein = (1. - smoothstep(0., edge * 1.6, abs(into - .5) )) * step(5.5, mod(step_, 7.));
  c = mix(c, vec3(.949,.717,.020), vein * open);
  c += (hash(gl_FragCoord.xy) - .5) * .022;                                   // paper grain, and no banding
  color = vec4(c, 1.);
}`;
const still = matchMedia("(prefers-reduced-motion: reduce)");
export const paused = () => still.matches || localStorage.getItem("ngont-still") === "1";
export function marble() {
  const canvas = document.createElement("canvas"), gl = canvas.getContext("webgl2", { antialias: false, powerPreference: "low-power" });
  if (!gl) return { set() {}, pause() {} };                                    // the plain cobalt behind it stays
  const make = (type, text) => { const s = gl.createShader(type); gl.shaderSource(s, text); gl.compileShader(s); return s; }, program = gl.createProgram();
  gl.attachShader(program, make(gl.VERTEX_SHADER, VERTEX)); gl.attachShader(program, make(gl.FRAGMENT_SHADER, FRAGMENT)); gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { console.warn(gl.getProgramInfoLog(program)); return { set() {}, pause() {} }; }
  gl.useProgram(program); gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0); gl.bindAttribLocation(program, 0, "a"); gl.vertexAttribPointer(gl.getAttribLocation(program, "a"), 2, gl.FLOAT, false, 0, 0);
  const at = (n) => gl.getUniformLocation(program, n), u = { size: at("size"), hand: at("hand"), time: at("time"), warm: at("warm"), quiet: at("quiet"), scale: at("scale") };
  canvas.id = "marble"; canvas.setAttribute("aria-hidden", "true"); document.body.prepend(canvas);
  let warm = 0, goal = 0, quiet = 0, clock = 40, last = 0, fine = 1.25, slow = 0, hand = [-999, -999], to = [-999, -999], queued = 0;
  const draw = () => {
    const k = Math.min(devicePixelRatio, fine), w = Math.round(innerWidth * k), h = Math.round(innerHeight * k);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h); gl.uniform2f(u.size, w, h); gl.uniform2f(u.hand, ...hand); gl.uniform1f(u.time, clock); gl.uniform1f(u.warm, warm); gl.uniform1f(u.quiet, quiet); gl.uniform1f(u.scale, k); gl.drawArrays(gl.TRIANGLES, 0, 3);
  };
  const frame = (now) => {
    queued = 0; if (document.hidden) return;
    if (paused()) { warm = goal; return draw(); }
    if (last && now - last > 90 && now - last < 1000 && ++slow > 12 && fine > .6) { fine *= .75; slow = 0; }   // a weak machine gets a coarser picture, not a slow page
    if (now - last > 40) { const s = Math.min((now - last) / 1000, .1); last = now; clock += s; warm += (goal - warm) * s * .8; hand = hand.map((v, i) => v + (to[i] - v) * Math.min(1, s * 4)); draw(); }   // 24 frames a second is enough for ink
    next();
  };
  const next = () => { queued ||= requestAnimationFrame(frame); };
  addEventListener("pointermove", (e) => { if (hand[0] < -900) hand = [e.clientX, e.clientY]; to = [e.clientX, e.clientY]; }, { passive: true });
  for (const [t, e] of [[document, "visibilitychange"], [window, "resize"], [still, "change"]]) t.addEventListener(e, next);
  next();
  return { set(waiting, left) { goal = Math.min(1, waiting ? .55 + waiting * .15 : 0); quiet = left; next(); }, pause(on) { localStorage.setItem("ngont-still", on ? "1" : "0"); next(); } };
}
