/* Cada arquivo sem imagem vira um punhado de cristais. O desenho sai do id: é sempre o mesmo. */

import { svg } from "./util.js";

export const CATEGORIAS = {
  imagem: { nome: "Imagens", cor: 268 },
  video: { nome: "Vídeos", cor: 350 },
  audio: { nome: "Áudios", cor: 178 },
  documento: { nome: "Documentos", cor: 146 },
  arquivo: { nome: "Outros arquivos", cor: 24 },
};

function sorteador(texto) {
  let a = 2166136261;
  for (const c of texto) a = Math.imul(a ^ c.charCodeAt(0), 16777619);
  return () => {
    a = Math.imul(a ^ (a >>> 15), 2246822507);
    a = Math.imul(a ^ (a >>> 13), 3266489909);
    return ((a ^= a >>> 16) >>> 0) / 4294967296;
  };
}

let sequencia = 0;

/** Uma drusa: de quatro a seis cristais nascendo do mesmo ponto, os de trás mais escuros. */
export function gema(id, categoria) {
  const sorte = sorteador(id);
  const { cor } = CATEGORIAS[categoria];
  const quantos = 4 + Math.floor(sorte() * 3);
  const cristais = Array.from({ length: quantos }, (_, i) => {
    const lado = (i / (quantos - 1)) * 2 - 1;                    // -1 esquerda, 1 direita
    const meio = 1 - Math.abs(lado);
    return {
      angulo: lado * 44 + (sorte() - 0.5) * 16,
      altura: 42 + meio * 34 + sorte() * 12,
      largura: 9 + meio * 5 + sorte() * 4,
      ordem: meio + sorte() * 0.5,
    };
  }).sort((a, b) => a.ordem - b.ordem);
  // Cada instância precisa de identificadores próprios, inclusive no visor.
  const nome = "quartzo-" + (++sequencia);
  const gradiente = (id, pontos) => svg("linearGradient", { id: nome + id, x1: "0%", y1: "0%", x2: "24%", y2: "100%" },
    pontos.map(([offset, tom, opacidade]) => svg("stop", { offset, "stop-color": tom, "stop-opacity": opacidade })));
  const defs = svg("defs", {},
    gradiente("-luz", [[0, "#fff", .68], [.21, "#fff", .04], [.43, "#fff", .23], [.45, "#fff", .02], [1, "#10051e", .8]]),
    gradiente("-sombra", [[0, "#fff", .26], [.35, "#14072b", .45], [.65, "#10052a", .14], [1, "#090214", .91]]));
  return svg("svg", { viewBox: "0 0 100 100", class: "gema", "aria-hidden": "true" }, defs,
    cristais.map((c, i) => cristal(c, cor + (sorte() - 0.5) * 26, 0.45 + 0.55 * (i / (quantos - 1)), sorte, nome)));
}

/** Prisma hexagonal de lado: três faces do corpo e três da ponta, cada uma com a sua luz. */
function cristal({ angulo, altura, largura: l }, matiz, luz, sorte, nome) {
  const topo = 100 - altura;
  const ombro = topo + l * (1.1 + sorte() * 0.7);
  const quina = l * (0.25 + sorte() * 0.3);                       // onde fica a aresta da frente
  const bico = (sorte() - 0.5) * l * 0.7;
  const x = [-l, -quina, quina * 1.4, l];
  const y = [ombro + l * 0.35, ombro, ombro + l * 0.2, ombro + l * 0.5];
  const claro = [0.40, 0.72, 0.26];
  const face = (pontos, brilho) => svg("polygon", {
    points: pontos.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join(" "),
    fill: `hsl(${matiz.toFixed(0)} ${(88 - brilho * 22).toFixed(0)}% ${(8 + brilho * luz * 66).toFixed(0)}%)`,
  });
  const faces = claro.flatMap((c, i) => [
    face([[x[i], 104], [x[i + 1], 104], [x[i + 1], y[i + 1]], [x[i], y[i]]], c * (0.75 + sorte() * 0.3)),
    face([[x[i], y[i]], [x[i + 1], y[i + 1]], [bico, topo]], Math.min(1.1, c * 1.35 + 0.08)),
  ]);
  const brilho = svg("path", {
    d: `M${bico} ${topo}L${x[1]} ${y[1]}L${x[1]} 104L${x[0]} 104L${x[0]} ${y[0]}Z`,
    fill: `url(#${nome}-sombra)`, stroke: "none",
  });
  const luzInterna = svg("path", {
    d: `M${bico} ${topo}L${x[1]} ${y[1]}V104H${l}V${y[3]}Z`,
    fill: `url(#${nome}-luz)`, stroke: "none",
  });
  const fio = svg("path", {
    d: `M${bico} ${topo}L${x[1]} ${y[1]}L${x[2]} ${y[2]}v${altura * .42}`,
    fill: "none", stroke: "#fff", "stroke-opacity": luz * .85, "stroke-width": ".62",
  });
  return svg("g", { transform: `rotate(${angulo.toFixed(1)} 50 104) translate(50 0)` }, [...faces, brilho, luzInterna, fio]);
}
