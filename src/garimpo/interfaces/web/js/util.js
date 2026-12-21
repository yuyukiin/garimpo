/* Helpers de DOM e formatação. Todo texto externo entra via textContent (nunca innerHTML). */

export const $ = (seletor, raiz = document) => raiz.querySelector(seletor);
export const $$ = (seletor, raiz = document) => [...raiz.querySelectorAll(seletor)];

const SVG_NS = "http://www.w3.org/2000/svg";

/** Cria um elemento: h("div", { class: "x", onclick: fn }, "texto", outroNo). */
export function h(tag, atributos = {}, ...filhos) {
  return montar(document.createElement(tag), atributos, filhos);
}

export function svg(tag, atributos = {}, ...filhos) {
  return montar(document.createElementNS(SVG_NS, tag), atributos, filhos);
}

function montar(el, atributos, filhos) {
  for (const [chave, valor] of Object.entries(atributos)) {
    if (valor === null || valor === undefined || valor === false) continue;
    if (chave === "style") for (const [prop, v] of Object.entries(valor)) el.style.setProperty(prop, v);
    else if (chave === "dataset") Object.assign(el.dataset, valor);
    else if (chave.startsWith("on")) el.addEventListener(chave.slice(2), valor);
    else el.setAttribute(chave, valor === true ? "" : String(valor));
  }
  el.append(...filhos.flat().filter((f) => f !== null && f !== undefined && f !== false)
    .map((f) => (f instanceof Node ? f : String(f))));
  return el;
}

const TRACOS = {
  check: "M5 12.5l4.5 4.5L19 7.5",
  ver: "M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5",
  tocar: "M8 5.5v13l11-6.5z",
};
export const icone = (nome) =>
  svg("svg", { viewBox: "0 0 24 24", "aria-hidden": "true", class: `i-${nome}` }, svg("path", { d: TRACOS[nome] }));

const NUMERO = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

export function formatarBytes(n) {
  const unidades = ["B", "KB", "MB", "GB"];
  let valor = n;
  let i = 0;
  while (valor >= 1024 && i < unidades.length - 1) { valor /= 1024; i += 1; }
  return `${i < 2 ? Math.round(valor) : NUMERO.format(valor)} ${unidades[i]}`;
}

/** Vídeo costuma informar só a altura ("720p"); imagem, só a largura. */
export function formatarMedida({ largura, altura }) {
  if (largura && altura) return `${largura} × ${altura}`;
  if (altura) return `${altura}p`;
  return largura ? `${largura} px de largura` : "";
}

export const plural = (n, singular, varios = `${singular}s`) => `${n} ${n === 1 ? singular : varios}`;

export function hostDe(url) {
  try { return new URL(url).host; } catch { return url; }
}

export function nomeDoArquivo(url) {
  try {
    const ultimo = new URL(url).pathname.split("/").filter(Boolean).pop();
    return ultimo ? decodeURIComponent(ultimo) : hostDe(url);
  } catch { return url; }
}

export const menosMovimento = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
export const esperar = (ms) => new Promise((pronto) => setTimeout(pronto, ms));

let relogioToast = 0;
export function toast(mensagem) {
  const el = $("#toast");
  el.textContent = mensagem;
  el.classList.add("visivel");
  clearTimeout(relogioToast);
  relogioToast = setTimeout(() => el.classList.remove("visivel"), 2400);
}

export const ehCampoDeTexto = (el) => el instanceof HTMLElement && ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName);
