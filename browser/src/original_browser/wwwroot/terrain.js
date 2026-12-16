function shader(gl, type, text) {
  const compiled = gl.createShader(type);
  gl.shaderSource(compiled, text);
  gl.compileShader(compiled);
  if (!gl.getShaderParameter(compiled, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(compiled));
  return compiled;
}

export class Terrain {
  constructor(canvas, frame, getTile, report, positionMarkers, getSprite, getAvatar, getWater, client) {
    const gl = canvas.getContext("webgl2", { alpha: false });
    if (!gl) throw new Error("Enable WebGL2 to display the original terrain.");
    this.gl = gl;
    this.canvas = canvas;
    this.frame = frame;
    this.getTile = getTile;
    this.getSprite = getSprite;
    this.getAvatar = getAvatar;
    this.getWater = getWater;
    this.client = client;
    this.report = report;
    this.positionMarkers = positionMarkers;
    this.visible = new Map();
    this.sprites = new Map();
    this.avatars = new Map();
    this.objects = [];
    this.markerPoints = new Map();
    this.hits = [];
    this.stationIds = new Set();
    this.inFlight = 0;
    this.center = { x: 0, y: 0 };
    this.scale = 1;
    this.scheduled = false;
    this.generation = 0;
    this.program = gl.createProgram();
    const vert = shader(gl, gl.VERTEX_SHADER, `#version 300 es
      layout(location=0) in vec2 point;
      layout(location=1) in vec2 uv;
      uniform vec2 size;
      out vec2 texCoord;
      void main() {
        texCoord = uv;
        gl_Position = vec4(point / size * vec2(2.0, -2.0) + vec2(-1.0, 1.0), 0.0, 1.0);
      }`);
    const frag = shader(gl, gl.FRAGMENT_SHADER, `#version 300 es
      precision mediump float;
      uniform sampler2D tile;
      uniform float opacity;
      in vec2 texCoord;
      out vec4 pixel;
      void main() { pixel = texture(tile, texCoord); pixel.a *= opacity; }`);
    gl.attachShader(this.program, vert);
    gl.attachShader(this.program, frag);
    gl.linkProgram(this.program);
    gl.deleteShader(vert);
    gl.deleteShader(frag);
    if (!gl.getProgramParameter(this.program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(this.program));
    gl.useProgram(this.program);
    this.size = gl.getUniformLocation(this.program, "size");
    this.opacity = gl.getUniformLocation(this.program, "opacity");
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 16, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 16, 8);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 2);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    canvas.addEventListener("webglcontextlost", () => {
      this.lost = true;
      report("WebGL2 was lost. Reload to restore the map.", true);
    });
    new ResizeObserver(() => this.schedule()).observe(frame);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) this.schedule(); });
    this.controls();
  }

  open(view) {
    this.drawWater = view.river;
    this.objects = view.entities.filter(entity => entity.sprites?.length || entity.avatar)
      .sort((a, b) => a.y - b.y);
    this.stationIds = new Set((view.stations ?? []).map(site => site.id));
    this.hasWorkers = this.objects.some(object => object.workPose);
    if (view.terrain) {
      const { columns, rows, tileSize } = view.terrain;
      this.bounds = { left: 0, top: 0, right: columns * tileSize, bottom: rows * tileSize };
    } else {
      // The positions are saved; the ground projection for these areas is not verified.
      this.bounds = null;
      for (const point of [view.camera, ...this.objects]) {
        if (!point) continue;
        this.bounds ??= { left: point.x, top: point.y, right: point.x, bottom: point.y };
        this.bounds.left = Math.min(this.bounds.left, point.x - 256);
        this.bounds.right = Math.max(this.bounds.right, point.x + 256);
        this.bounds.top = Math.min(this.bounds.top, point.y - 256);
        this.bounds.bottom = Math.max(this.bounds.bottom, point.y + 256);
      }
    }
    if (this.bounds) {
      const { left, top, right, bottom } = this.bounds;
      this.setView(this.client.api.SetBounds(left, top, right, bottom));
    }
    if (this.area !== view.area) {
      this.area = view.area;
      this.layout = view.terrain;
      this.generation++;
      for (const tile of this.visible.values()) if (tile.texture) this.gl.deleteTexture(tile.texture);
      this.visible.clear();
      for (const image of this.sprites.values()) if (image.texture) this.gl.deleteTexture(image.texture);
      this.sprites.clear();
      this.avatars.clear();
      this.camera = view.camera;
      this.savedView();
    }
    this.schedule();
  }

  savedView() {
    if (!this.bounds) return this.schedule();
    if (!this.camera) return this.fit();
    this.setView(this.client.api.SavedView(this.camera.x, this.camera.y, this.frame.clientWidth));
  }

  fit() {
    if (!this.bounds) return;
    this.setView(this.client.api.WholeArea(this.frame.clientWidth, this.frame.clientHeight));
  }

  setView([x, y, scale]) {
    this.center = { x, y };
    this.scale = scale;
    this.schedule();
  }

  pan(dx, dy) {
    if (this.bounds) this.setView(this.client.api.Pan(dx, dy));
  }

  zoom(factor, offsetX = 0, offsetY = 0) {
    if (this.bounds) this.setView(this.client.api.Zoom(factor, offsetX, offsetY));
  }

  project(x, y) {
    return [(x - this.center.x) * this.scale + this.frame.clientWidth / 2,
      (y - this.center.y) * this.scale + this.frame.clientHeight / 2];
  }

  controls() {
    const frame = this.frame, api = this.client.api;
    const offsets = event => {
      const bounds = frame.getBoundingClientRect();
      return [event.clientX - bounds.left - bounds.width / 2, event.clientY - bounds.top - bounds.height / 2];
    };
    frame.addEventListener("pointerdown", event => {
      if (!this.bounds || event.button !== 0 || event.target.closest("button")) return;
      if (api.PointerDown(event.pointerId, ...offsets(event))) frame.setPointerCapture(event.pointerId);
    });
    frame.addEventListener("pointermove", event => {
      if (!frame.hasPointerCapture(event.pointerId)) return;
      this.setView(api.PointerMove(event.pointerId, ...offsets(event)));
    });
    frame.addEventListener("pointerup", event => {
      if (!api.PointerUp(event.pointerId, ...offsets(event))) return;
      const bounds = frame.getBoundingClientRect();
      const id = this.pick(event.clientX - bounds.left, event.clientY - bounds.top);
      if (id) frame.dispatchEvent(new CustomEvent("original-select", { detail: id }));
    });
    frame.addEventListener("pointercancel", event => api.CancelPointer(event.pointerId));
    frame.addEventListener("lostpointercapture", event => api.CancelPointer(event.pointerId));
    frame.addEventListener("wheel", event => {
      if (!this.bounds) return;
      this.zoom(event.deltaY > 0 ? 1 / 1.15 : 1.15, ...offsets(event));
      event.preventDefault();
    }, { passive: false });
    frame.addEventListener("keydown", event => {
      if (event.target !== frame) return;
      const moves = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] };
      if (moves[event.key]) this.pan(...moves[event.key]);
      else if (event.key === "+" || event.key === "=") this.zoom(1.2);
      else if (event.key === "-") this.zoom(1 / 1.2);
      else return;
      event.preventDefault();
    });
  }

  pick(x, y) {
    for (let i = this.hits.length - 1; i >= 0; i--) {
      const { id, left, top, ux, uy, vx, vy, image, pose } = this.hits[i];
      const det = ux * vy - uy * vx;
      if (Math.abs(det) < .001) continue;
      const u = ((x - left) * vy - (y - top) * vx) / det;
      const v = ((y - top) * ux - (x - left) * uy) / det;
      if (u < 0 || v < 0 || u >= 1 || v >= 1) continue;
      const texel = Math.floor(v * pose.h) * pose.w + Math.floor(u * pose.w);
      if (image.mask[texel >> 3] & (1 << (texel & 7))) return id;
    }
    return null;
  }

  schedule() {
    if (this.scheduled || this.lost || document.hidden) return;
    this.scheduled = true;
    requestAnimationFrame(() => { this.scheduled = false; this.draw(); });
  }

  async load(cache, id, width, height, rgba, fetchPixels, repeat = false) {
    const gl = this.gl;
    const generation = this.generation, image = {};
    cache.set(id, image);
    this.inFlight++;
    try {
      const data = await fetchPixels();
      if (this.generation !== generation || this.lost) return;
      const sprite = rgba && !repeat;
      const pixels = sprite ? data.rgba : (rgba ? new Uint8Array(data) : new Uint16Array(data));
      if (pixels.byteLength !== width * height * (rgba ? 4 : 2)) throw new Error("Wrong decoded image size.");
      if (sprite) image.mask = data.mask;
      const texture = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.texImage2D(gl.TEXTURE_2D, 0, rgba ? gl.RGBA8 : gl.RGB5_A1, width, height, 0, gl.RGBA,
        rgba ? gl.UNSIGNED_BYTE : gl.UNSIGNED_SHORT_5_5_5_1, pixels);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, repeat ? gl.REPEAT : gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, repeat ? gl.REPEAT : gl.CLAMP_TO_EDGE);
      if (gl.getError() !== gl.NO_ERROR) {
        gl.deleteTexture(texture);
        throw new Error("WebGL2 rejected an original texture.");
      }
      image.texture = texture;
    } catch (error) {
      image.error = error.message;
    } finally {
      this.inFlight--;
      this.schedule();
    }
  }

  async loadAvatar(id) {
    const generation = this.generation, entry = {};
    this.avatars.set(id, entry);
    this.inFlight++;
    try {
      const clip = await this.getAvatar(id);
      if (this.generation !== generation || this.lost) return;
      if (!Array.isArray(clip.frames) || !clip.frames.length || !Array.isArray(clip.images)) {
        throw new Error("Invalid original animation timeline.");
      }
      entry.clip = clip;
    } catch (error) {
      entry.error = error.message;
    } finally {
      this.inFlight--;
      this.schedule();
    }
  }

  quad(texture, x, y, ux, uy, vx, vy, opacity = 1, repeats = 1, u = 0) {
    const gl = this.gl;
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.uniform1f(this.opacity, opacity);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      x, y, u, 0, x + ux, y + uy, u + repeats, 0, x + vx, y + vy, u, repeats,
      x + ux, y + uy, u + repeats, 0, x + ux + vx, y + uy + vy, u + repeats, repeats, x + vx, y + vy, u, repeats,
    ]), gl.STREAM_DRAW);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }

  draw() {
    const gl = this.gl, canvas = this.canvas;
    this.hits.length = 0;
    const width = this.frame.clientWidth, height = this.frame.clientHeight;
    if (!width || !height) return;
    const dpi = Math.min(devicePixelRatio, 2);
    const w = Math.round(width * dpi), h = Math.round(height * dpi);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    gl.viewport(0, 0, w, h);
    gl.clearColor(.12, .19, .13, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    if (!this.bounds) {
      this.report("No mapped scene in this area. Your saved village data is shown.");
      return;
    }
    gl.uniform2f(this.size, width, height);
    let count = 0, complete = 0, error = "";
    const { columns, rows, tileSize } = this.layout ?? { columns: 0, rows: 0, tileSize: 0 };
    const time = this.client.api.AnimationTime(performance.now());
    const water = this.drawWater && this.sprites.get("river"), flow = (time * .00002) % 1;
    if (this.drawWater) {
      count++;
      if (!water && this.inFlight < 6) void this.load(this.sprites, "river", 256, 256, true, this.getWater, true);
      else if (water?.texture) complete++;
      else if (water?.error) error = water.error;
    }
    for (let y = 0; y < rows; y++) for (let x = 0; x < columns; x++) {
      const [left, top] = this.project(x * tileSize, y * tileSize);
      const right = left + tileSize * this.scale, bottom = top + tileSize * this.scale;
      if (right <= 0 || bottom <= 0 || left >= width || top >= height) continue;
      count++;
      const id = `${x}:${y}`, tile = this.visible.get(id);
      if (tile?.error) error = tile.error;
      if (!tile?.texture) {
        if (!tile && this.inFlight < 6) {
          void this.load(this.visible, id, tileSize, tileSize, false, () => this.getTile(this.area, x, y));
        }
        continue;
      }
      complete++;
      if (water?.texture) this.quad(water.texture, left, top, right - left, 0, 0, bottom - top, 1, tileSize / 256, flow);
      this.quad(tile.texture, left, top, right - left, 0, 0, bottom - top);
    }

    let hitId = null;
    const paint = (pose, x, y, ux, uy, vx, vy, opacity = 1) => {
      if (x + Math.max(0, ux) + Math.max(0, vx) <= 0 || x + Math.min(0, ux) + Math.min(0, vx) >= width ||
          y + Math.max(0, uy) + Math.max(0, vy) <= 0 || y + Math.min(0, uy) + Math.min(0, vy) >= height) return;
      const image = this.sprites.get(pose.id);
      if (image?.error) error = image.error;
      count++;
      if (!image?.texture) {
        if (!image && this.inFlight < 6) {
          void this.load(this.sprites, pose.id, pose.w, pose.h, true, () => this.getSprite(pose));
        }
        return;
      }
      this.quad(image.texture, x, y, ux, uy, vx, vy, opacity);
      if (hitId !== null && opacity >= .125) {
        this.hits.push({ id: hitId, left: x, top: y, ux, uy, vx, vy, image, pose });
      }
      complete++;
    };
    const z = this.scale, tick = Math.floor(time * .024);
    const now = this.client.now();
    const scene = this.hasWorkers ? this.objects.map(o => o.workPose?.until > now ? { ...o, ...o.workPose } : o)
      .sort((a, b) => a.y - b.y) : this.objects;
    this.markerPoints.clear();
    let animating = !!water?.texture;
    for (const object of scene) {
      const [x, y] = this.project(object.x, object.y);
      hitId = object.kind === "villager_type" || object.gatherSeconds || this.stationIds.has(object.id)
        || object.kind === "shelter" ? object.id : null;
      if (object.kind === "villager_type") this.markerPoints.set(object.id, [x, y]);
      for (const pose of object.sprites ?? []) {
        paint(pose, x + pose.x * z, y + pose.y * z, pose.w * z, 0, 0, pose.h * z);
      }
      if (!object.avatar) continue;
      const margin = 512 * z;
      if (x < -margin || x > width + margin || y < -margin || y > height + margin) continue;
      const entry = this.avatars.get(object.avatar);
      if (entry?.error) error = entry.error;
      count++;
      if (!entry?.clip) {
        if (!entry && this.inFlight < 6) void this.loadAvatar(object.avatar);
        continue;
      }
      complete++;
      const { frames, images } = entry.clip;
      animating ||= frames.length > 1;
      for (const [image, a, b, c, d, tx, ty, alpha] of frames[tick % frames.length]) {
        const pose = images[image];
        paint(pose, x + (tx + a * pose.x + c * pose.y) * z, y + (ty + b * pose.x + d * pose.y) * z,
          a * pose.w * z, b * pose.w * z, c * pose.h * z, d * pose.h * z, alpha);
      }
    }
    const ready = this.layout ? "Original terrain loaded" : "Original scene loaded; ground artwork is not mapped for this area.";
    this.report(error || (complete === count ? ready : `Loading original scene (${complete}/${count})`), !!error);
    this.positionMarkers();
    if (animating && !document.hidden && !this.timer) {
      this.timer = setTimeout(() => { this.timer = null; this.schedule(); }, 1000 / 24);
    }
  }
}
