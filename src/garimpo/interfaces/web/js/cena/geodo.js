/* O geodo: uma pedra cortada ao meio que ocupa a tela inteira.
 *
 *   pedra   um plano com a face polida do corte (basalto, casca verde e faixas de ágata)
 *   forro   ~2 mil ametistas crescendo da parede da cavidade para dentro
 *   nome    GARIMPO escrito com cristais de citrino
 *
 * `Geodo` não sabe nada da página: recebe medidas, a posição do ponteiro e pedidos de animação. */

import * as THREE from "../../vendor/three/three.module.min.js";
import { geometriaCristal, materialCristal, uniformesDeLuz } from "./cristal.js";
import { Revelador } from "./revelador.js";

const CAMERA_Z = 9;
const CAMPO_DE_VISAO = 34;
const FUNDURA = 3.4;

const AMETISTA = { ponta: [0.53, 0.20, 1.08], meio: [0.22, 0.044, 0.66], base: [0.62, 0.52, 0.80] };
const CITRINO = { ponta: [1.35, 0.72, 0.16], meio: [1.15, 0.46, 0.06], base: [1.3, 0.66, 0.14] };

/** Gerador com semente: a mesma pedra em toda visita. */
function sorteador(semente) {
  let a = semente;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Contorno da cavidade em torno de 1. A mesma conta existe no GLSL da pedra. */
const contorno = (a) =>
  1 + 0.045 * Math.sin(a * 2 + 0.7) + 0.035 * Math.sin(a * 3 - 1.1) + 0.02 * Math.sin(a * 5 + 2.3) + 0.011 * Math.sin(a * 9);

export class Geodo {
  constructor(tela, { cristais = 2200, escalaMaxima = 2 } = {}) {
    this.quantidade = cristais;
    this.escalaMaxima = escalaMaxima;
    this.render = new THREE.WebGLRenderer({ canvas: tela, antialias: false, powerPreference: "high-performance" });
    this.render.setClearColor(0x07040c, 1);
    this.revelador = new Revelador(this.render);
    this.cena = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(CAMPO_DE_VISAO, 1, 0.05, 40);
    this.luz = uniformesDeLuz();
    this.ponteiro = new THREE.Vector2(0.25, 0.35);
    this.olhar = new THREE.Vector2();
    this.mergulho = 0;
    this.meia = new THREE.Vector2(1, 1);

    this.matAmetista = materialCristal(this.luz, AMETISTA);
    this.matCitrino = materialCristal(this.luz, CITRINO, { profundidade: 0, brilho: 0.86, teto: 0.64 });
    this.geoCristal = geometriaCristal({ ponta: 0.34 });
    this.geoTraco = geometriaCristal({ ponta: 0.12, duplo: true });
    this.pedra = this.#criarPedra();
    this.cena.add(this.pedra);
    this.poeira = this.#criarPoeira();
    this.cena.add(this.poeira);
  }

  /* -------------------------------------------------------------- medidas */

  redimensionar(largura, altura, dpr = 1) {
    this.render.setPixelRatio(Math.min(dpr, this.escalaMaxima, Math.sqrt(3200000 / (largura * altura))));
    this.render.setSize(largura, altura, false);
    this.revelador.redimensionar(this.render.getDrawingBufferSize(new THREE.Vector2()));
    this.camera.aspect = largura / altura;
    this.camera.updateProjectionMatrix();
    this.medida = { largura, altura };

    const meiaAltura = Math.tan(THREE.MathUtils.degToRad(CAMPO_DE_VISAO / 2)) * CAMERA_Z;
    const meiaLargura = meiaAltura * this.camera.aspect;
    this.tela = new THREE.Vector2(meiaLargura, meiaAltura);
    // a boca do geodo quase encosta na borda da tela; sobra pedra nos cantos
    const nova = new THREE.Vector2(meiaLargura * 0.86, meiaAltura * 0.85);
    if (!this.forro || nova.distanceTo(this.meia) > 0.05) {
      this.meia.copy(nova);
      this.pedra.material.uniforms.uMeia.value.copy(nova);
      this.#plantarForro();
    }
  }

  /** Posiciona o nome sobre um retângulo da página, em pixels. */
  escrever(retangulo) {
    const { largura, altura } = this.medida;
    const escala = (this.tela.y * 2) / altura;
    const z = 0.7;
    const perto = (CAMERA_Z - z) / CAMERA_Z;
    const x = (retangulo.x + retangulo.width / 2 - largura / 2) * escala * perto;
    const y = (altura / 2 - (retangulo.y + retangulo.height / 2)) * escala * perto;
    this.#plantarNome(retangulo.width * escala * perto, retangulo.height * escala * perto);
    this.nome.position.set(x, y, z);
    this.luz.uCentro.value.set(x, y);
    this.luz.uCaixa.value.set(retangulo.width * escala * .54, retangulo.height * escala * .84);
  }

  /* -------------------------------------------------------------- quadros */

  /** Avança `dt` segundos e desenha. */
  desenhar(tempo, dt = 1 / 60) {
    const suave = 1 - Math.exp(-dt * 4);
    this.olhar.lerp(this.ponteiro, suave);
    this.luz.uTempo.value = tempo;
    const m = this.mergulho;
    // a luz fica na mão de quem olha e entra junto no mergulho
    this.luz.uLuz.value.set(
      this.olhar.x * this.meia.x * 0.92 + Math.sin(tempo * 0.4) * 0.15,
      this.olhar.y * this.meia.y * 0.92 + Math.cos(tempo * 0.31) * 0.15,
      1.05 - m * 3.2,
    );
    this.camera.position.set(this.olhar.x * 0.42 * (1 - m), this.olhar.y * 0.28 * (1 - m), CAMERA_Z - m * (CAMERA_Z + 1.1));
    this.camera.lookAt(this.olhar.x * 0.06, this.olhar.y * 0.05, -FUNDURA - 4 * m);
    this.camera.rotation.z += m * 0.35;
    if (this.nome) {
      this.nome.rotation.set(-this.olhar.y * 0.10, this.olhar.x * 0.13, 0);
      this.nome.visible = m < 0.5;
    }
    this.poeira.visible = m < 0.9;
    this.revelador.desenhar(this.cena, this.camera, tempo, m);
  }

  descartar() {
    this.render.dispose();
  }

  /* -------------------------------------------------------------- partes */

  #plantarForro() {
    if (this.forro) { this.cena.remove(this.forro); this.forro.geometry.dispose(); this.forro.dispose(); }
    const sorte = sorteador(7);
    const { x: ax, y: ay } = this.meia;
    const n = this.quantidade;
    const malha = new THREE.InstancedMesh(this.geoCristal.clone(), this.matAmetista, n);
    const semente = new Float32Array(n * 4);
    const eixoY = new THREE.Vector3(0, 1, 0);
    const [pos, dir, q, giro, tam, matriz] = [
      new THREE.Vector3(), new THREE.Vector3(), new THREE.Quaternion(), new THREE.Quaternion(), new THREE.Vector3(), new THREE.Matrix4(),
    ];
    const base = Math.min(ax, ay);
    for (let i = 0; i < n; i += 1) {
      const naBoca = i < n * 0.46;
      const a = sorte() * Math.PI * 2;
      const d = naBoca ? Math.pow(sorte(), 1.6) * 0.16 : 0.08 + Math.pow(sorte(), 0.8) * 0.92;
      const curva = Math.sqrt(Math.max(0, 1 - d * d * 0.985));
      const r = contorno(a) * (curva + 0.012);
      pos.set(Math.cos(a) * r * ax, Math.sin(a) * r * ay, -d * FUNDURA);
      // normal do elipsoide, apontando para o vazio, com folga para parecer crescido e não penteado
      dir.set(-Math.cos(a) * r / ax, -Math.sin(a) * r / ay, (d / FUNDURA) * 1.25).normalize();
      const solto = naBoca ? 0.34 : 0.5;
      dir.x += (sorte() - 0.5) * solto; dir.y += (sorte() - 0.5) * solto; dir.z += (sorte() - 0.25) * solto;
      dir.normalize();
      q.setFromUnitVectors(eixoY, dir);
      q.multiply(giro.setFromAxisAngle(eixoY, sorte() * Math.PI));
      const grande = Math.pow(sorte(), 3.2);
      const comprimento = base * (0.10 + 0.27 * grande) * (naBoca ? 1 : 0.95);
      const grossura = comprimento * (0.17 + sorte() * 0.13);
      tam.set(grossura, comprimento, grossura * (0.8 + sorte() * 0.35));
      malha.setMatrixAt(i, matriz.compose(pos, q, tam));
      semente.set([sorte(), sorte(), a / (Math.PI * 2), d], i * 4);
    }
    malha.geometry.setAttribute("semente", new THREE.InstancedBufferAttribute(semente, 4));
    malha.frustumCulled = false;
    this.forro = malha;
    this.cena.add(malha);
  }

  #plantarNome(largura, altura) {
    if (this.nome) { this.cena.remove(this.nome); this.nome.geometry.dispose(); this.nome.dispose(); }
    const sorte = sorteador(21);
    const { tracos, total } = letreiro("GARIMPO");
    const sx = largura / total;
    const malha = new THREE.InstancedMesh(this.geoTraco.clone(), this.matCitrino, tracos.length);
    const semente = new Float32Array(tracos.length * 4);
    const eixoY = new THREE.Vector3(0, 1, 0);
    const [q, giro, m] = [new THREE.Quaternion(), new THREE.Quaternion(), new THREE.Matrix4()];
    const grossura = altura * (this.medida.largura < 640 ? 0.099 : 0.078);
    tracos.forEach(([x0, y0, x1, y1], i) => {
      const a = new THREE.Vector3((x0 - total / 2) * sx, (y0 - 0.5) * altura, (sorte() - 0.5) * grossura);
      const b = new THREE.Vector3((x1 - total / 2) * sx, (y1 - 0.5) * altura, (sorte() - 0.5) * grossura);
      const dir = b.clone().sub(a);
      const folga = grossura * 0.75;                  // as pontas se atravessam nas quinas
      const comprimento = dir.length() + folga * 2;
      dir.normalize();
      a.addScaledVector(dir, -folga);
      q.setFromUnitVectors(eixoY, dir).multiply(giro.setFromAxisAngle(eixoY, sorte() * 0.5 + 0.2));
      const g = grossura * (0.92 + sorte() * 0.2);
      malha.setMatrixAt(i, m.compose(a, q, new THREE.Vector3(g, comprimento, g)));
      semente.set([sorte(), 0.35 + sorte() * 0.5, (x0 / total) * 0.5, 0], i * 4);
    });
    malha.geometry.setAttribute("semente", new THREE.InstancedBufferAttribute(semente, 4));
    malha.frustumCulled = false;
    this.nome = malha;
    this.cena.add(malha);
  }

  #criarPedra() {
    const material = new THREE.ShaderMaterial({
      uniforms: { ...this.luz, uMeia: { value: new THREE.Vector2(1, 1) } },
      vertexShader: /* glsl */ `
        varying vec3 vPos;
        void main() {
          vPos = position;
          gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.0);
        }`,
      fragmentShader: PEDRA,
    });
    const malha = new THREE.Mesh(new THREE.PlaneGeometry(60, 40), material);
    malha.frustumCulled = false;
    return malha;
  }

  #criarPoeira() {
    const sorte = sorteador(3);
    const n = 170;
    const posicoes = new Float32Array(n * 3);
    for (let i = 0; i < n; i += 1) posicoes.set([(sorte() - 0.5) * 9, (sorte() - 0.5) * 6, sorte() * 5 - 2], i * 3);
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(posicoes, 3));
    const material = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      uniforms: { ...this.luz },
      vertexShader: /* glsl */ `
        uniform float uTempo, uAcender; uniform vec3 uLuz; varying float vF;
        void main() {
          vec3 p = position;
          p.x += sin(uTempo * 0.13 + position.y * 3.0) * 0.4;
          p.y += mod(uTempo * 0.05 + position.z, 6.0) - 3.0;
          float d = distance(p, uLuz);
          vF = uAcender * (0.10 + 0.9 / (0.6 + d * d)) * (0.5 + 0.5 * sin(uTempo * 1.3 + position.x * 40.0));
          vec4 v = viewMatrix * vec4(p, 1.0);
          gl_PointSize = clamp(16.0 / -v.z, 1.0, 9.0);
          gl_Position = projectionMatrix * v;
        }`,
      fragmentShader: /* glsl */ `
        varying float vF;
        void main() {
          float r = length(gl_PointCoord - 0.5);
          gl_FragColor = vec4(vec3(1.0, 0.86, 0.95) * vF * (1.0 - smoothstep(0.0, 0.5, r)), 1.0);
        }`,
    });
    const pontos = new THREE.Points(g, material);
    pontos.frustumCulled = false;
    return pontos;
  }
}

/* Cada letra é uma lista de traços (x0, y0, x1, y1) numa caixa de altura 1. */
const LETRAS = {
  G: { l: 0.74, t: [[0.72, 0.86, 0.5, 1], [0.5, 1, 0.2, 1], [0.2, 1, 0, 0.76], [0, 0.76, 0, 0.24], [0, 0.24, 0.2, 0], [0.2, 0, 0.74, 0], [0.74, 0, 0.74, 0.45], [0.74, 0.45, 0.42, 0.45]] },
  A: { l: 0.8, t: [[0, 0, 0.4, 1], [0.4, 1, 0.8, 0], [0.15, 0.32, 0.65, 0.32]] },
  R: { l: 0.68, t: [[0, 0, 0, 1], [0, 1, 0.46, 1], [0.46, 1, 0.66, 0.77], [0.66, 0.77, 0.46, 0.5], [0.46, 0.5, 0, 0.5], [0.32, 0.5, 0.68, 0]] },
  I: { l: 0, t: [[0, 0, 0, 1]] },
  M: { l: 0.92, t: [[0, 0, 0.05, 1], [0.05, 1, 0.46, 0.32], [0.46, 0.32, 0.87, 1], [0.87, 1, 0.92, 0]] },
  P: { l: 0.66, t: [[0, 0, 0, 1], [0, 1, 0.46, 1], [0.46, 1, 0.66, 0.74], [0.66, 0.74, 0.46, 0.46], [0.46, 0.46, 0, 0.46]] },
  O: { l: 0.8, t: [[0.2, 1, 0.6, 1], [0.6, 1, 0.8, 0.76], [0.8, 0.76, 0.8, 0.24], [0.8, 0.24, 0.6, 0], [0.6, 0, 0.2, 0], [0.2, 0, 0, 0.24], [0, 0.24, 0, 0.76], [0, 0.76, 0.2, 1]] },
};

function letreiro(texto, espaco = 0.3) {
  const tracos = [];
  let x = 0;
  for (const letra of texto) {
    const { l, t } = LETRAS[letra];
    for (const [a, b, c, d] of t) tracos.push([a + x, b, c + x, d]);
    x += l + espaco;
  }
  return { tracos, total: x - espaco };
}

const PEDRA = /* glsl */ `
  precision highp float;
  uniform vec2 uMeia; uniform vec3 uLuz; uniform float uTempo, uPulso, uClarao, uAcender;
  varying vec3 vPos;

  float sorteio(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float ruido(vec2 p) {
    vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
    return mix(mix(sorteio(i), sorteio(i + vec2(1, 0)), f.x), mix(sorteio(i + vec2(0, 1)), sorteio(i + 1.0), f.x), f.y);
  }
  float nuvem(vec2 p) {
    float s = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) { s += a * ruido(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p; a *= 0.5; }
    return s;
  }
  float contorno(float a) {
    return 1.0 + 0.045 * sin(a * 2.0 + 0.7) + 0.035 * sin(a * 3.0 - 1.1) + 0.02 * sin(a * 5.0 + 2.3) + 0.011 * sin(a * 9.0);
  }

  // Ágata: dezenas de camadas finas depositadas uma sobre a outra, da casca para dentro.
  vec3 agata(float t, vec2 p) {
    float camada = pow(t, 0.8) * 15.0 + (nuvem(p * 1.7) - 0.5) * 2.6;
    float i = floor(camada), f = fract(camada);
    float n = sorteio(vec2(i, 4.0));
    vec3 cor = mix(vec3(0.66, 0.56, 0.56), vec3(0.36, 0.33, 0.50), n);
    cor = mix(cor, vec3(0.80, 0.38, 0.14), step(0.74, sorteio(vec2(i, 9.0))) * 0.85);
    cor = mix(cor, vec3(0.90, 0.80, 0.70), step(0.80, sorteio(vec2(i, 2.0))));
    cor = mix(cor, vec3(0.20, 0.36, 0.42), step(0.82, sorteio(vec2(i, 17.0))));
    // dentro de cada camada, um degradê e fios quase invisíveis
    float fio = 0.86 + 0.14 * sin((camada + n * 3.0) * 25.0);
    float largura = fwidth(camada);
    float junta = smoothstep(0.0, 0.08 + largura, f) * (1.0 - smoothstep(0.92 - largura, 1.0, f));
    return cor * cor * mix(0.55, 1.0, junta) * mix(1.0, 0.62, f) * mix(fio, 0.9, smoothstep(0.1, 0.3, largura)) * 1.25;
  }

  void main() {
    vec2 e = vPos.xy / uMeia;
    float a = atan(e.y, e.x);
    float r = length(e) / contorno(a);
    if (r < 1.0) discard;
    vec2 p = vPos.xy;
    float menor = min(uMeia.x, uMeia.y);
    float grossura = 0.17 + 0.05 * sin(a * 2.0 + 2.0) + 0.05 * (nuvem(p * 0.9) - 0.5);
    float t = (r - 1.0) / grossura;

    vec3 cor; float polido = 1.0;
    if (t < 0.16) {
      // quartzo leitoso, onde os cristais se agarram
      cor = mix(vec3(0.58, 0.47, 0.72), vec3(0.80, 0.76, 0.80), t / 0.16) * (0.75 + 0.5 * nuvem(p * 9.0));
    } else if (t < 1.0) {
      cor = agata((t - 0.16) / 0.84, p);
    } else {
      // casca de celadonita e o basalto com bolhas de gás
      float casca = 1.0 - smoothstep(1.0, 1.38, t + (nuvem(p * 5.0) - 0.5) * 0.35);
      float g = nuvem(p * 7.0);
      cor = mix(vec3(0.030, 0.029, 0.036), vec3(0.072, 0.066, 0.076), g);
      cor += vec3(0.05) * step(0.80, ruido(p * 46.0)) * ruido(p * 19.0);
      vec2 celula = floor(p * 3.2), dentro = fract(p * 3.2) - 0.5;
      vec2 desvio = vec2(sorteio(celula), sorteio(celula + 7.0)) - 0.5;
      float bolha = length((dentro - desvio * 0.5) * vec2(1.0, 1.4)) - 0.16 * sorteio(celula + 3.0);
      float tem = step(0.62, sorteio(celula + 11.0));
      cor = mix(cor, vec3(0.012, 0.010, 0.016), tem * (1.0 - smoothstep(-0.015, 0.015, bolha)));
      cor += vec3(0.10, 0.09, 0.12) * tem * (1.0 - smoothstep(0.0, 0.02, abs(bolha))) * step(0.0, dentro.y - desvio.y * 0.5);
      cor = mix(cor, vec3(0.055, 0.13, 0.105) * (0.6 + g), casca);
      polido = 0.55;
    }

    vec3 N = normalize(vec3((ruido(p * 24.0) - 0.5) * 0.05, (ruido(p * 24.0 + 40.0) - 0.5) * 0.05, 1.0));
    vec3 L = uLuz - vPos; float d2 = dot(L, L); L = normalize(L);
    vec3 V = normalize(cameraPosition - vPos);
    float luz = max(dot(N, L), 0.0) / (0.5 + d2 * 0.30);
    float ambiente = 0.20 + 0.10 * smoothstep(-3.0, 3.0, vPos.y);
    vec3 final = cor * (ambiente + luz * 2.1);
    final += vec3(1.0, 0.94, 0.9) * pow(max(dot(reflect(-L, N), V), 0.0), 90.0) * polido * 0.8 / (0.6 + d2 * 0.3);
    // a luz roxa dos cristais vaza na beirada
    final += vec3(0.30, 0.08, 0.60) * exp(-(r - 1.0) * 26.0) * (0.25 + luz);
    final *= mix(0.45, 1.0, smoothstep(0.0, 0.035, r - 1.0));
    float volta = fract(a / 6.2831853 - uTempo * 0.42);
    final += vec3(0.55, 0.25, 0.95) * pow(volta, 9.0) * (1.0 - smoothstep(0.96, 1.0, volta)) * uPulso * exp(-(r - 1.0) * 14.0) * 0.9;
    final += vec3(0.5, 0.25, 0.9) * uClarao * exp(-(r - 1.0) * 9.0) * 0.3;
    gl_FragColor = vec4(final * smoothstep(0.0, 0.5, uAcender) , 1.0);
  }`;
