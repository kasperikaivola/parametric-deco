/* Surface-atlas renderer. Buffers/textures upload once; animation changes uniforms.
   The effect GLSL is shared verbatim with ISF exports. */
'use strict';
window.decoCreateProjection = function (gl, content, center, requestDraw) {
  let settings = {...content.settings}, ready = false, paused = false;
  let time = 0, last = null, frames = 0, vectors = null, layerCount = 1;
  const textures = [], ranges = [], loc = {};
  const enums = content.enums, STRIDE = enums.vectors;
  // Same order as layer_vectors() in visuals/settings.py and DecoLayer in the shader.
  function layerVectors(c, index) {
    const none = [0, 0, 0, 0], more = c.palette || [];
    return [
      [enums.effect.indexOf(c.effect), enums.coordinate.indexOf(c.coordinate),
        enums.wave.indexOf(c.wave), enums.blend.indexOf(c.blend || 'normal')],
      [c.speed, c.phase, c.repeats, c.width],
      [c.softness, c.brightness, c.opacity === undefined ? 1 : c.opacity,
        c.parts && c.parts.length ? index : 7],
      [c.mirror ? 1 : 0, c.warp, c.warp_scale, c.twist],
      [c.stagger, c.scatter, c.center[0], c.center[1]],
      [c.edge_only ? 1 + enums.edge_style.indexOf(c.edge_style) : 0, c.edge_width,
        c.z_range[0], c.z_range[1]],
      [1 + more.length, enums.color_by.indexOf(c.color_by), c.color_span, c.color_speed],
      c.color, c.background, more[0] || none, more[1] || none, more[2] || none];
  }
  const moves = c => c.speed !== 0 && c.effect !== 'solid' ||
    (c.palette || []).length > 0 && c.color_speed !== 0;
  function compile(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source); gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS))
      throw new Error(gl.getShaderInfoLog(shader) || 'projection shader compilation failed');
    return shader;
  }
  const data = [];
  for (const face of content.faces) {
    const first = data.length / 8, role = face.role;
    let shift = [0, 0, 0];
    if (role === 'spine') shift = [0, Math.sign(face.positions[0][1] - center[1]) * .25, 0];
    if (role === 'rib' || role === 'armour') shift = [0, 0, 1];
    if (['closure', 'cap', 'blade', 'retainer'].includes(role)) shift = [0, 0, 2];
    if (face.explode) shift = face.explode;
    for (let i = 0; i < face.positions.length; i++)
      data.push(...face.positions[i].map((v, k) => v - center[k]), ...face.uv[i], ...shift);
    ranges.push({first, count: data.length / 8 - first, id: face.instance_id});
  }
  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
  const vs = compile(gl.VERTEX_SHADER, `
    attribute vec3 aPosition, aShift;
    attribute vec2 aUV;
    varying vec2 vUV;
    uniform float uYaw, uPitch, uScaleX, uScaleY, uDepth, uExplode;
    void main() {
      vec3 p = aPosition + aShift * uExplode;
      float xx = cos(uYaw) * p.x + sin(uYaw) * p.z;
      float zz = -sin(uYaw) * p.x + cos(uYaw) * p.z;
      float yy = cos(uPitch) * p.y - sin(uPitch) * zz;
      float depth = sin(uPitch) * p.y + cos(uPitch) * zz;
      gl_Position = vec4(xx * uScaleX, yy * uScaleY, -depth * uDepth - 0.00002, 1.0);
      vUV = aUV;
    }`);
  const fs = compile(gl.FRAGMENT_SHADER, `
    precision highp float;
    varying vec2 vUV;
    uniform sampler2D localData, worldData, worldFineData, edgeData, partData;
    uniform float seconds;
    ${content.shader}
    void main() {
      vec4 result = decoEffect(decoPoint(texture2D(localData, vUV), texture2D(worldData, vUV),
        texture2D(worldFineData, vUV), texture2D(edgeData, vUV), texture2D(partData, vUV)), seconds);
      if (result.a < 0.001) discard;
      gl_FragColor = result;
    }`);
  const program = gl.createProgram();
  gl.attachShader(program, vs); gl.attachShader(program, fs); gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS))
    throw new Error(gl.getProgramInfoLog(program) || 'projection shader link failed');
  for (const name of ['uYaw', 'uPitch', 'uScaleX', 'uScaleY', 'uDepth', 'uExplode',
    'uLayers', 'uLayerCount', 'uGrade', 'uRhythm', 'seconds'])
    loc[name] = gl.getUniformLocation(program, name);
  const attributes = ['aPosition', 'aUV', 'aShift'].map(name => gl.getAttribLocation(program, name));
  Promise.all(Object.entries(content.textures).map(([name, url], index) => new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => {
      const texture = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + index); gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
      gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
      textures.push({name, index, texture}); resolve();
    };
    image.onerror = () => reject(new Error('Cannot load projection texture ' + url));
    image.src = url;
  }))).then(() => { ready = true; requestDraw(); }).catch(error => {
    document.getElementById('projectionStatus').textContent = error.message;
  });
  return {
    set(value) { settings = {...settings, ...value}; vectors = null; requestDraw(); },
    pause(value) { paused = value; last = null; requestDraw(); },
    active() {
      return ready && settings.enabled && !paused && ([settings, ...settings.layers].some(moves) ||
        settings.bpm > 0 && settings.beat_flash > 0);
    },
    state() { return {settings, paused, frames, time, ready, renderer: 'webgl', bufferUploads: 1}; },
    draw(camera, hidden, now) {
      if (!ready || !settings.enabled) { last = null; return; }
      if (last !== null && !paused) time += Math.max(0, Math.min((now - last) / 1000, 0.1));
      last = now; frames++;
      gl.useProgram(program); gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      attributes.forEach((attribute, index) => {
        gl.enableVertexAttribArray(attribute);
        gl.vertexAttribPointer(attribute, [3, 2, 3][index], gl.FLOAT, false, 32, [0, 12, 20][index]);
      });
      for (const [name, value] of Object.entries(camera)) gl.uniform1f(loc[name], value);
      if (!vectors) {
        const layers = [settings, ...settings.layers];
        layerCount = layers.length;
        vectors = new Float32Array(layerCount * STRIDE * 4);
        vectors.set(layers.flatMap((c, n) => layerVectors(c, n)).flat());
      }
      gl.uniform4fv(loc.uLayers, vectors);
      gl.uniform1f(loc.uLayerCount, layerCount);
      gl.uniform4f(loc.uGrade, settings.master, settings.gamma, settings.saturation, settings.hue_shift);
      gl.uniform4f(loc.uRhythm, settings.bpm, settings.beat_flash, 0, 0);
      gl.uniform1f(loc.seconds, time);
      for (const {name, index, texture} of textures) {
        gl.activeTexture(gl.TEXTURE0 + index); gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.uniform1i(gl.getUniformLocation(program, name), index);
      }
      // Projected light adds to whatever the room already shows; it never paints black.
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); gl.depthMask(false);
      for (const range of ranges) if (!hidden.has(range.id))
        gl.drawArrays(gl.TRIANGLES, range.first, range.count);
      gl.depthMask(true); gl.disable(gl.BLEND);
    }
  };
};
