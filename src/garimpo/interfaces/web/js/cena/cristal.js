/* Material e geometria dos cristais.
 *
 * O quartzo é falso de propósito: nada de ray tracing. Cada faceta reflete um estúdio procedural,
 * enxerga "através" de si com o vetor refratado e ganha brilho nas arestas. Custa pouco e aguenta
 * milhares de cristais numa chamada de desenho só. */

import * as THREE from "../../vendor/three/three.module.min.js";

const LADOS = 6;

/** Prisma hexagonal de altura 1 com ponta. `duplo` põe ponta nos dois lados. */
export function geometriaCristal({ ponta = 0.3, duplo = false } = {}) {
  const posicoes = [];
  const aresta = [];     // distância às três arestas do triângulo; as diagonais internas ficam em 1
  const face = [];
  const y0 = duplo ? ponta : 0;
  const y1 = 1 - ponta;
  const canto = (i, y, raio = 1) => {
    const a = (i / LADOS) * Math.PI * 2;
    return [Math.cos(a) * raio, y, Math.sin(a) * raio];
  };
  const triangulo = (a, b, c, marcas, id) => {
    posicoes.push(...a, ...b, ...c);
    aresta.push(...marcas);
    face.push(id, id, id);
  };
  for (let i = 0; i < LADOS; i += 1) {
    const [a, b] = [canto(i, y0), canto(i + 1, y0)];
    // a base é um pouco mais larga: cristal de verdade não é um cilindro
    const [c, d] = [canto(i + 1, y1, 0.86), canto(i, y1, 0.86)];
    triangulo(a, c, b, [1, 1, 1, 0, 1, 1, 0, 1, 1], i);
    triangulo(a, d, c, [1, 1, 0, 0, 1, 0, 0, 1, 1], i);
    // ponta torta, como no quartzo: três faces grandes e três pequenas
    const cume = [0.1, 1, 0.06];
    triangulo(d, cume, c, [1, 0, 0, 0, 1, 0, 0, 0, 1], i + LADOS);
    if (duplo) triangulo(a, b, [0.06, 0, -0.1], [1, 0, 0, 0, 1, 0, 0, 0, 1], i + LADOS * 2);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(posicoes, 3));
  g.setAttribute("aresta", new THREE.Float32BufferAttribute(aresta, 3));
  g.setAttribute("face", new THREE.Float32BufferAttribute(face, 1));
  g.computeVertexNormals();
  return g;
}

export const uniformesDeLuz = () => ({
  uTempo: { value: 0 },
  uLuz: { value: new THREE.Vector3(0, 0, 2) },
  uPulso: { value: 0 },        // 0 parado, 1 varrendo o site
  uClarao: { value: 0 },       // estouro de luz quando a varredura termina
  uAcender: { value: 0 },      // entrada da cena
});

const ESTUDIO = /* glsl */ `
  float caixa(vec2 p, vec2 meia, float suave) {
    vec2 d = abs(p) - meia;
    return 1.0 - smoothstep(0.0, suave, max(d.x, d.y));
  }
  // Estúdio imaginário em volta da peça: duas janelas de luz, um contraluz frio e o chão escuro.
  vec3 estudio(vec3 d) {
    float alto = d.y * 0.5 + 0.5;
    vec3 cor = mix(vec3(0.012, 0.006, 0.03), vec3(0.10, 0.07, 0.19), alto * alto);
    vec2 p = d.xy / (abs(d.z) + 0.35);
    float frente = smoothstep(-0.1, 0.3, d.z);
    cor += vec3(1.0, 0.93, 0.98) * 3.6 * caixa(p - vec2(-0.75, 0.85), vec2(0.34, 0.5), 0.1) * frente;
    cor += vec3(0.75, 0.82, 1.0) * 1.7 * caixa(p - vec2(1.15, 0.2), vec2(0.13, 0.9), 0.08) * frente;
    cor += vec3(1.0, 0.55, 0.32) * 0.9 * caixa(p - vec2(0.1, -1.2), vec2(0.9, 0.12), 0.25);
    cor += vec3(0.55, 0.35, 1.0) * 0.55 * pow(max(0.0, -d.z), 3.0);
    return cor;
  }`;

/** `paleta`: ponta, meio e base do cristal, em RGB linear. */
export function materialCristal(luz, paleta, { profundidade = 1, brilho = 1, teto = 3 } = {}) {
  return new THREE.ShaderMaterial({
    uniforms: {
      ...luz,
      uPonta: { value: new THREE.Vector3(...paleta.ponta) },
      uMeio: { value: new THREE.Vector3(...paleta.meio) },
      uBase: { value: new THREE.Vector3(...paleta.base) },
      uProfundidade: { value: profundidade },
      uBrilho: { value: brilho },
      uTeto: { value: teto },      // limite da luz de perto, para o nome não estourar
    },
    vertexShader: /* glsl */ `
      attribute vec3 aresta;
      attribute float face;
      attribute vec4 semente;      // sorteio, tom, ângulo na borda, fundura (0 na boca, 1 no fundo)
      varying vec3 vNormal, vPos, vAresta, vLocal;
      flat varying vec4 vSemente;
      flat varying float vFace;
      void main() {
        mat4 m = modelMatrix * instanceMatrix;
        vec4 mundo = m * vec4(position, 1.0);
        mat3 base = mat3(m);
        // normal com escala não uniforme: divide pelo quadrado do tamanho de cada eixo
        vec3 escala = vec3(dot(base[0], base[0]), dot(base[1], base[1]), dot(base[2], base[2]));
        vNormal = normalize(base * (normal / escala));
        vPos = mundo.xyz;
        vAresta = aresta;
        vLocal = position;
        vSemente = semente;
        vFace = face;
        gl_Position = projectionMatrix * viewMatrix * mundo;
      }`,
    fragmentShader: /* glsl */ `
      precision highp float;
      uniform float uTempo, uPulso, uClarao, uAcender, uProfundidade, uBrilho, uTeto;
      uniform vec3 uLuz, uPonta, uMeio, uBase;
      varying vec3 vNormal, vPos, vAresta, vLocal;
      flat varying vec4 vSemente;
      flat varying float vFace;
      ${ESTUDIO}
      float sorteio(float n) { return fract(sin(n * 127.1) * 43758.5453); }

      void main() {
        vec3 V = normalize(cameraPosition - vPos);
        // cada faceta tem uma inclinação própria, minúscula: é o que quebra o reflexo em cacos
        float id = vFace + vSemente.x * 97.0;
        vec3 torto = vec3(sorteio(id), sorteio(id + 3.1), sorteio(id + 7.7)) - 0.5;
        vec3 N = normalize(vNormal + torto * 0.16);
        if (dot(N, V) < 0.0) N = -N;
        float nv = max(dot(N, V), 0.0);
        float fresnel = 0.05 + 0.95 * pow(1.0 - nv, 5.0);

        float h = vLocal.y;
        vec3 corpo = mix(uBase, uMeio, smoothstep(0.02, 0.55, h));
        corpo = mix(corpo, uPonta, smoothstep(0.45, 1.0, h));
        corpo *= 0.6 + 0.7 * vSemente.y;
        // nem toda ametista é igual: umas puxam para o vinho, outras para o azul
        corpo.rb *= mix(vec2(1.45, 0.82), vec2(0.72, 1.08), sorteio(vSemente.x * 31.0)) * uProfundidade + 1.0 - uProfundidade;

        // luz da mão: viaja com o ponteiro dentro da cavidade
        vec3 paraLuz = uLuz - vPos;
        float dist = length(paraLuz);
        vec3 L = paraLuz / dist;
        float alcance = 1.0 / (0.35 + dist * dist * 0.42);
        float difusa = max(dot(N, L), 0.0);
        float atravessa = pow(max(dot(V, -normalize(L + N * 0.35)), 0.0), 2.0);
        float especular = pow(max(dot(reflect(-L, N), V), 0.0), 60.0);

        // o que se vê através da faceta: outra face lá atrás, em cacos
        vec3 R = refract(-V, N, 1.0 / 1.54);
        vec3 cacos = floor(R * 3.0 + vSemente.x * 5.0 + vLocal * vec3(1.4, 2.2, 1.4));
        float dentro = sorteio(dot(cacos, vec3(1.0, 57.0, 113.0)));
        vec3 interior = corpo * (0.18 + 0.95 * dentro * dentro) + corpo * estudio(-R + torto) * 0.6;

        alcance = min(alcance, uTeto);
        vec3 cor = interior * (0.24 + alcance * (0.9 * difusa + 1.5 * atravessa + 0.25));
        cor += estudio(reflect(-V, N)) * (fresnel + 0.055) * (0.35 + alcance * 0.5) * uBrilho;
        cor += vec3(1.0, 0.94, 1.0) * especular * alcance * 5.0 * uBrilho;

        // arestas gastas pegam luz
        float borda = min(min(vAresta.x, vAresta.y), vAresta.z);
        float linha = 1.0 - smoothstep(0.0, fwidth(borda) * 1.5, borda);
        cor += (uPonta * 0.7 + 0.25) * linha * (0.10 + alcance * (0.35 + difusa)) * uBrilho;

        // perto da base um cristal faz sombra no outro; no fundo da cavidade quase não chega luz
        float sombra = mix(0.16, 1.0, smoothstep(0.0, 0.5, h));
        float fundo = mix(1.0, exp(-3.4 * vSemente.w), uProfundidade);
        cor *= sombra * fundo;

        // varrendo: um pulso corre pela boca do geodo
        float volta = fract(vSemente.z - uTempo * 0.42);
        float cauda = pow(volta, 7.0) * smoothstep(1.0, 0.96, volta) + 0.35 * pow(fract(volta + 0.5), 10.0);
        cor += (uPonta + vec3(0.2, 0.1, 0.25)) * cauda * uPulso * 1.6 * smoothstep(0.1, 0.9, h) * fundo;
        cor += uPonta * uClarao * (0.15 + 0.45 * uProfundidade) * fundo * smoothstep(0.0, 0.8, h);

        // entrada: a luz acende da boca para o fundo
        cor *= smoothstep(vSemente.w * 0.6, vSemente.w * 0.6 + 0.4, uAcender);
        gl_FragColor = vec4(cor, 1.0);
      }`,
  });
}
