const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const PI2 = Math.PI * 2;

function shader(gl, type, source) {
  const result = gl.createShader(type);
  gl.shaderSource(result, source);
  gl.compileShader(result);
  if (!gl.getShaderParameter(result, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(result));
  return result;
}

export class World {
  constructor(canvas) {
    this.canvas = canvas;
    const gl = canvas.getContext("webgl2", { alpha: false, antialias: true });
    if (!gl) throw new Error("This village needs WebGL2. Enable hardware acceleration or try a current browser.");
    this.gl = gl;
    const program = gl.createProgram();
    const vertex = shader(gl, gl.VERTEX_SHADER, `#version 300 es
      layout(location=0) in vec2 position;
      layout(location=1) in vec3 tint;
      uniform vec2 size;
      out vec3 color;
      void main() {
        gl_Position = vec4(position / size * vec2(2.0, -2.0) + vec2(-1.0, 1.0), 0.0, 1.0);
        color = tint;
      }`);
    const fragment = shader(gl, gl.FRAGMENT_SHADER, `#version 300 es
      precision mediump float;
      in vec3 color;
      out vec4 pixel;
      void main() { pixel = vec4(color, 1.0); }`);
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    gl.deleteShader(vertex);
    gl.deleteShader(fragment);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));

    this.size = gl.getUniformLocation(program, "size");
    gl.useProgram(program);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    this.buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer);
    for (const [index, count, offset] of [[0, 2, 0], [1, 3, 8]]) {
      gl.enableVertexAttribArray(index);
      gl.vertexAttribPointer(index, count, gl.FLOAT, false, 20, offset);
    }
    this.colors = new Map();
    this.points = [];
    this.center();
  }

  center() {
    this.zoom = this.guided ? 1.9 : 1;
    this.pan = [0, 0];
  }

  magnify(factor) { this.zoom = clamp(this.zoom * factor, 0.75, 2.4); }

  move(dx, dy) {
    this.pan[0] = clamp(this.pan[0] + dx, -this.width * .75, this.width * .75);
    this.pan[1] = clamp(this.pan[1] + dy, -this.height * .75, this.height * .75);
  }

  project(x, y, z = 0) {
    const s = Math.min(this.width / 20.8, this.height / 11.6) * this.zoom;
    const a = x - (this.guided ? 3.55 : 5.5), b = y - (this.guided ? 5 : 4.5);
    return [this.width * .5 + this.pan[0] + (a - b * .48) * s,
      this.height * .5 + this.pan[1] + (a * .24 + b * .54 - z) * s];
  }

  marker(site) {
    const lift = { pine: 1.7, home: 1.15, family: .61, spring: .71, bridge: .70 };
    return this.project(site.x, site.y, lift[site.id] ?? .61);
  }

  polygon(points, color) {
    let rgb = this.colors.get(color);
    if (!rgb) {
      rgb = [16, 8, 0].map(shift => ((color >> shift) & 255) / 255);
      this.colors.set(color, rgb);
    }
    const screen = points.map(point => this.project(...point));
    for (let i = 1; i < screen.length - 1; i++) {
      for (const [x, y] of [screen[0], screen[i], screen[i + 1]]) this.points.push(x, y, ...rgb);
    }
  }

  flat(x, y, w, h, z, color) {
    this.polygon([[x, y, z], [x + w, y, z], [x + w, y + h, z], [x, y + h, z]], color);
  }

  oval(x, y, z, rx, ry, color, upright = false) {
    const points = [];
    for (let i = 0; i < 12; i++) {
      const phase = i * PI2 / 12, u = Math.cos(phase) * rx, v = Math.sin(phase) * ry;
      points.push([x + u, y + (upright ? 0 : v), z + (upright ? v : 0)]);
    }
    this.polygon(points, color);
  }

  box(x, y, w, d, z, h, top, near, side) {
    this.flat(x, y, w, d, z + h, top);
    this.polygon([[x, y + d, z], [x + w, y + d, z], [x + w, y + d, z + h], [x, y + d, z + h]], near);
    this.polygon([[x + w, y, z], [x + w, y + d, z], [x + w, y + d, z + h], [x + w, y, z + h]], side);
  }

  tree(x, y, size, warm = false) {
    this.oval(x + .18, y + .13, .012, size * .42, size * .24, 0x496343);
    this.box(x - .07, y - .07, .14, .14, 0, size * .66, 0xb98b57, 0x8b5d3d, 0x724d38);
    for (let i = 0; i < 3; i++) {
      const crown = size * (.57 - i * .10), z = size * (.34 + i * .26);
      this.polygon([[x - crown, y, z], [x + crown, y, z], [x + .06, y, z + size * .68]],
        warm ? [0x557447, 0x638452, 0x87a362][i] : [0x326751, 0x40805a, 0x5b9566][i]);
      this.polygon([[x, y + .02, z], [x + crown, y, z], [x + .06, y, z + size * .68]],
        warm ? 0x456843 : 0x2f6049);
    }
  }

  shrub(x, y, size, bloom) {
    this.oval(x + .09, y + .06, .019, size * .92, size * .52, 0x78955c);
    for (const [dx, dy, scale] of [[-.33, .05, .59], [.28, -.12, .63], [.02, .20, .70]]) {
      this.oval(x + dx * size, y + dy * size, size * .28, size * scale, size * scale * .58, 0x538052);
      this.oval(x + (dx - .09) * size, y + dy * size, size * .40, size * scale * .76, size * scale * .45, 0x76a164);
      if (bloom) this.oval(x + dx * size, y + (dy + .11) * size, size * .46, .045, .036, 0xe8b0a1, true);
    }
  }

  land(time) {
    const greens = [0x83a773, 0x8bb179, 0x80a36b, 0x91af70, 0x97b67a];
    const blues = [0x448786, 0x498e8c, 0x51948d, 0x519997];
    for (let y = -1; y < 11; y++) {
      for (let x = -1; x < 13; x++) {
        const seed = Math.abs(x * 41 + y * 27 + x * y * 11);
        const river = x === 6 || x === 7;
        this.flat(x, y, 1.01, 1.01, river ? -.06 : 0, river ? blues[seed % blues.length] : greens[seed % greens.length]);
        if (river) {
          if (seed % 2 === 0) {
            const wave = .17 + Math.sin(time / 1650 + seed) * .09;
            this.flat(x + wave, y + .45, .58, .026, -.045, 0x71b0a7);
          }
        } else if (seed % 3 === 0) {
          this.flat(x + .24, y + .69, .17, .028, .01, 0x648953);
          this.flat(x + .38, y + .74, .08, .035, .01, 0xc2c587);
        }
      }
    }
    for (const x of [5.84, 8]) {
      this.flat(x, -1, .16, 12, .015, 0xb9ae76);
    }
    for (const [x, y, w, d] of [[1.7, 2, .52, 4.15], [2, 5.45, 2.25, .56],
      [4.23, 3.03, .5, 5.2], [4.4, 3.03, 1.54, .52], [8.01, 3.1, 2.12, .52], [9.65, 1.3, .50, 4.04]]) {
      this.flat(x, y, w, d, .02, 0xcdb788);
    }
  }

  cottage(x, y, built, time, beds = null) {
    this.oval(x + .08, y + .18, .028, .92, .58, 0x789460);
    if (!built && beds === null) {
      this.flat(x - .61, y - .4, 1.22, .8, .045, 0xbfa27a);
      this.flat(x - .54, y - .31, 1.08, .63, .05, 0xcdba90);
      for (const a of [-.57, .54]) for (const b of [-.32, .34])
        this.box(x + a, y + b, .08, .08, .04, .23, 0xe0c38b, 0x8e633f, 0x79543d);
      return;
    }
    this.box(x - .66, y - .43, 1.19, .84, .04, .74, 0xc7a27e, 0xe9c897, 0xb08761);
    this.polygon([[x - .78, y + .53, .73], [x + .65, y + .53, .73], [x + .65, y - .03, 1.24], [x - .78, y - .03, 1.24]], 0xb8624c);
    this.polygon([[x + .65, y - .54, .73], [x + .65, y + .53, .73], [x + .65, y - .03, 1.24]], 0x9c503e);
    this.polygon([[x - .78, y + .53, .73], [x + .65, y + .53, .73], [x + .65, y + .53, .64], [x - .78, y + .53, .64]], 0x854b3d);
    this.polygon([[x - .18, y + .421, .045], [x + .12, y + .421, .045], [x + .12, y + .421, .48], [x - .18, y + .421, .48]], 0x6b4936);
    for (const [index, dx] of [-.5, .28].entries()) {
      this.polygon([[x + dx, y + .428, .33], [x + dx + .15, y + .428, .33],
        [x + dx + .15, y + .428, .53], [x + dx, y + .428, .53]], beds === null || index < beds ? 0xf8d67c : 0x473b34);
    }
    this.box(x + .30, y - .13, .18, .15, .95, .42, 0xe1b187, 0x966850, 0x78503e);
    if (!built) return;
    const smoke = (time % 1800) / 1800;
    this.oval(x + .39 + smoke * .28, y - .09, 1.46 + smoke * .52, .08 + .08 * smoke, .06 + .06 * smoke, 0xb3c4a1, true);
  }

  places(state, time) {
    const items = [
      [-.1, .05, .82], [.75, .65, .61], [3.5, 1.2, .64], [4.75, .58, .97], [5.32, 1.12, 1.23],
      [11.63, -.22, 1.14], [12.3, 1.62, .83], [11.48, 4.4, .89], [10.98, 6.7, .85],
      [2.8, 7.7, .62], [5.23, 8.26, .87], [1.0, 8.8, 1.05], [8.86, 9.52, 1.08],
      [11.92, 9.25, 1.08], [.05, 4.6, .67],
    ].map(([x, y, z], i) => [y + x * .30, () => this.tree(x, y, z, i % 3 === 0)]);
    const add = (x, y, paint) => items.push([y + x * .30, paint]);
    const shrubs = [[.14, 2.77], [3.08, 2.52], [4.00, -.19], [5.38, 7.36], [2.02, 8.34],
      [8.43, .23], [8.31, 4.18], [11.59, 2.42], [11.86, 5.83], [9.07, 7.42], [10.02, 9.70]];
    shrubs.forEach(([x, y], i) => add(x, y, () => this.shrub(x, y, .41 + (i % 3) * .09, i % 2 === 0)));
    add(2, 2, () => {
      this.oval(2, 2, .025, .51, .37, 0xb0b3a2);
      this.oval(2, 2, .035, .37, .26, 0x589598);
      this.oval(2, 1.99, .04, .20, .09, 0x7ebeba);
      this.box(1.63, 2.1, .20, .16, .05, .14, 0xc3c8b7, 0x8e9386, 0x717b76);
    });
    add(1, 6, () => {
      for (const [x, y, r] of [[.65, 5.85, .35], [1.10, 5.99, .44], [1.27, 6.24, .32]]) {
        this.oval(x, y, .10, r, r * .66, 0x4d8155);
        this.oval(x, y, .28, r * .80, r * .57, 0x699c5c);
        for (const dx of [-.18, 0, .16]) this.oval(x + dx, y + .12, .31, .042, .047, 0xac5265, true);
      }
    });
    add(5, 1.35, () => {
      this.box(4.65, 1.19, .58, .18, .03, .15, 0xcd955e, 0x906140, 0xa76f47);
      this.box(4.83, 1.42, .61, .18, .03, .14, 0xd6a06b, 0x906140, 0xa76f47);
    });
    add(4, 5, () => this.cottage(4, 5, state.home, time, state.opening?.housed.length));
    add(6.4, 3, () => {
      const deck = state.crossing ? 17 : 4;
      for (let i = 0; i < deck; i++) {
        const x = 5.69 + .146 * i;
        this.box(x, 2.88, .136, .77, .055, .12, i % 3 === 0 ? 0xc49a63 : 0xb68a59, 0x865f42, 0x76523c);
      }
      for (const x of state.crossing ? [5.72, 8.02] : [5.72, 6.16]) {
        this.box(x, 2.86, .095, .095, .08, .32, 0xe5bd7c, 0x95704c, 0x76523c);
        this.box(x, 3.57, .095, .095, .08, .32, 0xe5bd7c, 0x95704c, 0x76523c);
      }
    });
    add(9, 1, () => {
      this.box(7.84, .94, 1.06, .40, .04, .12, 0xc7a271, 0x8e684d, 0x735439);
      for (const z of [0, .077, .15]) this.oval(7.73 - z, 1.40 + z, -.027, .08 + z, .017, 0x7bb6ae);
    });
    add(10, 5, () => {
      this.flat(9.25, 4.46, 1.47, 1.24, .025, 0xa48360);
      for (let i = 0; i < 5; i++) {
        const x = 9.35 + i * .28;
        this.flat(x, 4.56, .094, 1.04, .036, 0x806347);
        if (state.garden) for (let j = 0; j < 4; j++) {
          this.oval(x + .04, 4.70 + .24 * j, .14, .088, .065, (i + j) % 2 ? 0x73a843 : 0x4d8e46);
          this.oval(x + .05, 4.72 + .24 * j, .156, .043, .035, 0xa8bd58);
        }
      }
    });
    add(4, 8, () => {
      this.oval(4, 8, .02, .49, .37, 0xb9a77c);
      this.oval(4, 8, .04, .28, .20, 0x7c6451);
      this.box(3.84, 7.91, .28, .16, .04, .09, 0x816148, 0x5e483c, 0x5e483c);
      const tip = .41 + Math.sin(time / 130) * .055;
      this.polygon([[3.83, 7.99, .08], [4.19, 7.99, .08], [4.06, 7.99, tip]], 0xf0a353);
      this.polygon([[3.94, 8.01, .08], [4.10, 8.01, .08], [4.01, 8.01, tip * .67]], 0xf5d881);
    });
    return items;
  }

  resident(x, y, color, grown, time, moving) {
    const s = grown ? 1 : .72;
    const feet = moving ? Math.sin(time / 120) * .06 : 0;
    this.oval(x, y, .035, .22 * s, .12 * s, 0x536a4f);
    this.oval(x - .075 * s, y + .02, .04 - feet * s, .061 * s, .07 * s, 0x4c4f42, true);
    this.oval(x + .07 * s, y + .02, .05 + feet * s, .061 * s, .07 * s, 0x4c4f42, true);
    this.polygon([[x - .16 * s, y, .08 * s], [x + .14 * s, y, .08 * s],
      [x + .105 * s, y, .38 * s], [x - .11 * s, y, .38 * s]], color);
    this.oval(x, y, .48 * s, .115 * s, .125 * s, 0xe7bb8a, true);
    this.oval(x - .025 * s, y - .012, .561 * s, .13 * s, .073 * s, 0x73504c, true);
  }

  workIndicator(x, y, work, now) {
    const fraction = clamp((now - work.start) / (work.end - work.start), 0, 1);
    const plane = (left, right, bottom, height, color) => this.polygon([
      [x + left, y, bottom + left * .24], [x + right, y, bottom + right * .24],
      [x + right, y, bottom + right * .24 + height], [x + left, y, bottom + left * .24 + height],
    ], color);
    plane(-.34, .34, .73, .135, 0x274640);
    if (fraction) plane(-.29, -.29 + .58 * fraction, .764, .066, fraction === 1 ? 0xf3ce82 : 0x9bd3bc);
  }

  draw(view, selected, time, now = view.now) {
    const { canvas, gl } = this;
    if (this.guided !== !!view.guide) {
      this.guided = !!view.guide;
      this.center();
    }
    this.width = canvas.clientWidth;
    this.height = canvas.clientHeight;
    if (!this.width || !this.height) return;
    const dpi = Math.min(devicePixelRatio, 2);
    const w = Math.round(this.width * dpi), h = Math.round(this.height * dpi);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
      gl.viewport(0, 0, w, h);
    }
    this.points.length = 0;
    this.land(time);
    const focus = view.guide?.target ?? selected;
    const site = view.sites.find(item => item.id === focus);
    this.oval(site.x, site.y, .025, .82, .57, 0xe6d19b);
    this.oval(site.x, site.y, .029, .73, .48, 0xaabd7a);
    const items = this.places(view.village, time);
    const indicators = [];
    view.village.residents.forEach((resident, i) => {
      const work = view.village.work.find(item => item.resident === resident.id);
      const target = work && view.sites.find(item => item.id === work.site);
      const settled = view.village.opening?.housed.includes(resident.id);
      const homeX = settled ? 3.7 + i * .55 : 3.1 + i * .51;
      const homeY = settled ? 5.85 : 6.55 + i % 2 * .38;
      const walk = target ? clamp((now - work.start) / 950, 0, 1) : 0;
      const x = homeX + ((target?.x ?? homeX) + .40 - homeX) * walk;
      const y = homeY + ((target?.y ?? homeY) + .54 - homeY) * walk;
      const color = [0xbd6f57, 0x477a92, 0xb38434, 0x876d9d][i];
      items.push([y + x * .30, () => this.resident(x, y, color, resident.grownAt <= view.now, time, walk > 0 && walk < 1)]);
      if (work?.job === "draw" && walk === 1 && view.village.opening) {
        items.push([y + x * .30 + .05, () => {
          this.box(x + .18, y, .22, .18, .02, .2, 0xae7545, 0x83502d, 0x603920);
          if (now >= work.end) this.oval(x + .29, y + .08, .23, .09, .07, 0x9ae8ea);
          else this.oval(x + .29, y + .08, .48 - time % 750 / 3000, .034, .053, 0x9ae8ea, true);
        }]);
      }
      if (work) indicators.push([x, y, work]);
    });
    items.sort(([a], [b]) => a - b).forEach(([, paint]) => paint());
    for (const [x, y, work] of indicators) this.workIndicator(x, y, work, now);
    gl.clearColor(.18, .35, .31, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(this.size, this.width, this.height);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(this.points), gl.DYNAMIC_DRAW);
    gl.drawArrays(gl.TRIANGLES, 0, this.points.length / 5);
  }
}
