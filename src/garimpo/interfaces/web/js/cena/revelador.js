/* Revelação da imagem: brilho em volta das luzes fortes, curva de filme, vinheta e grão. */

import * as THREE from "../../vendor/three/three.module.min.js";

const TELA_CHEIA = /* glsl */ `
  varying vec2 vUv;
  void main() { vUv = position.xy * 0.5 + 0.5; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

const passo = (fragmentShader, uniforms) =>
  new THREE.ShaderMaterial({ vertexShader: TELA_CHEIA, fragmentShader, uniforms, depthTest: false, depthWrite: false });

export class Revelador {
  constructor(render) {
    this.render = render;
    const hdr = render.extensions.has("EXT_color_buffer_float") || render.extensions.has("EXT_color_buffer_half_float");
    const tipo = hdr ? THREE.HalfFloatType : THREE.UnsignedByteType;
    const gl = render.getContext();
    const formatos = gl.getInternalformatParameter(gl.RENDERBUFFER, hdr ? gl.RGBA16F : gl.RGBA8, gl.SAMPLES);
    const amostras = formatos.find((n) => n <= 4) ?? 0;
    const alvo = (extra = {}) => new THREE.WebGLRenderTarget(4, 4, { type: tipo, depthBuffer: false, ...extra });
    this.quadro = alvo({ samples: amostras, depthBuffer: true });
    this.brilhos = [4, 8, 16].map((divisor) => ({ divisor, a: alvo(), b: alvo() }));

    this.borrar = passo(/* glsl */ `
      uniform sampler2D uImagem; uniform vec2 uDirecao; uniform float uCorte; varying vec2 vUv;
      vec3 ler(vec2 uv) {
        vec3 c = min(texture2D(uImagem, uv).rgb, vec3(12.0));
        float l = max(c.r, max(c.g, c.b));
        return c * max(0.0, l - uCorte) / max(l, 1e-4);
      }
      void main() {
        vec3 s = ler(vUv) * 0.227;
        s += (ler(vUv + uDirecao * 1.385) + ler(vUv - uDirecao * 1.385)) * 0.316;
        s += (ler(vUv + uDirecao * 3.231) + ler(vUv - uDirecao * 3.231)) * 0.0703;
        gl_FragColor = vec4(s, 1.0);
      }`, { uImagem: { value: null }, uDirecao: { value: new THREE.Vector2() }, uCorte: { value: 0 } });

    this.compor = passo(/* glsl */ `
      uniform sampler2D uQuadro, uB0, uB1, uB2; uniform float uTempo, uMergulho; varying vec2 vUv;
      vec3 filme(vec3 x) { return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0); }
      void main() {
        vec2 c = vUv - 0.5;
        // no mergulho as cores se separam nas bordas
        vec2 desvio = c * (0.00008 + 0.026 * uMergulho * (1.0 - uMergulho));
        vec3 cor = vec3(texture2D(uQuadro, vUv + desvio).r, texture2D(uQuadro, vUv).g, texture2D(uQuadro, vUv - desvio).b);
        cor += texture2D(uB0, vUv).rgb * 0.32 + texture2D(uB1, vUv).rgb * 0.24 + texture2D(uB2, vUv).rgb * 0.20;
        cor *= 1.0 - dot(c, c) * 0.55;
        cor = pow(filme(cor * 1.04), vec3(1.0 / 2.2));
        cor += (fract(sin(dot(gl_FragCoord.xy + uTempo * 60.0, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) * 0.009;
        gl_FragColor = vec4(cor, 1.0);
      }`, {
      uQuadro: { value: this.quadro.texture }, uTempo: { value: 0 }, uMergulho: { value: 0 },
      uB0: { value: this.brilhos[0].b.texture }, uB1: { value: this.brilhos[1].b.texture }, uB2: { value: this.brilhos[2].b.texture },
    });

    const triangulo = new THREE.BufferGeometry();
    triangulo.setAttribute("position", new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3));
    this.malha = new THREE.Mesh(triangulo, this.compor);
    this.malha.frustumCulled = false;
    this.camera = new THREE.Camera();
  }

  redimensionar({ x, y }) {
    this.quadro.setSize(x, y);
    for (const { divisor, a, b } of this.brilhos) {
      for (const alvo of [a, b]) alvo.setSize(Math.max(1, Math.round(x / divisor)), Math.max(1, Math.round(y / divisor)));
    }
  }

  desenhar(cena, camera, tempo, mergulho) {
    this.render.setRenderTarget(this.quadro);
    this.render.render(cena, camera);

    let origem = this.quadro;
    this.brilhos.forEach(({ a, b }, i) => {
      this.#borrar(origem, a, 1 / a.width, 0, i === 0 ? 0.85 : 0);
      this.#borrar(a, b, 0, 1 / b.height, 0);
      origem = b;
    });

    this.compor.uniforms.uTempo.value = tempo % 10;
    this.compor.uniforms.uMergulho.value = mergulho;
    this.#passar(this.compor, null);
  }

  #borrar(de, para, dx, dy, corte) {
    this.borrar.uniforms.uImagem.value = de.texture;
    this.borrar.uniforms.uDirecao.value.set(dx, dy);
    this.borrar.uniforms.uCorte.value = corte;
    this.#passar(this.borrar, para);
  }

  #passar(material, alvo) {
    this.malha.material = material;
    this.render.setRenderTarget(alvo);
    this.render.render(this.malha, this.camera);
  }
}
