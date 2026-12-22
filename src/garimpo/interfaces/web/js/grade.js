/* Grade dos achados: alvenaria, seleção e teclado.
 *
 * A alvenaria usa CSS grid com `grid-row-end: span N`, e não colunas CSS, para manter a leitura da
 * esquerda para a direita. É também a ordem do foco do teclado. */

import { emitir, estado, indiceEscolhido, previaDe, tamanhoDe, versaoEscolhida, versoesValidas, visiveis } from "./estado.js";
import { gema } from "./gema.js";
import { $, formatarBytes, formatarMedida, h, icone, nomeDoArquivo } from "./util.js";

const LINHA = 4;                  // = grid-auto-rows no CSS
const LEGENDA = 58;               // altura da legenda embaixo de cada item
const PROPORCAO_PEDRA = 1.25;

const cartoes = new Map();        // id -> { el, alvo, vitrine, detalhe }
let grade;
let aoAbrir;

export function iniciarGrade({ abrir }) {
  grade = $("#grade");
  aoAbrir = abrir;
  new ResizeObserver(agendarLayout).observe(grade);
  grade.addEventListener("keydown", navegar);
}

export const nomeDe = (item) => item.alt || nomeDoArquivo(item.variantes.at(-1).url);

/* ---------------------------------------------------------------- cartões */

export function desenharGrade() {
  cartoes.clear();
  grade.replaceChildren(...estado.itens.map(criarCartao));
  atualizarGrade();
}

function criarCartao(item) {
  const nome = nomeDe(item);
  const alvo = h("button", {
    type: "button", class: "cartao-alvo", tabindex: -1, "aria-pressed": "false", "aria-label": nome,
    "aria-keyshortcuts": "Space Enter",
    onclick: (e) => alternar(item, e.shiftKey),
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); aoAbrir(item.id); } },
  });
  const ver = h("button", {
    type: "button", class: "cartao-ver", tabindex: -1, title: "Abrir (Enter)", "aria-label": `Abrir ${nome}`,
    onclick: () => aoAbrir(item.id),
  }, icone(["video", "audio"].includes(item.categoria) ? "tocar" : "ver"));
  const detalhe = h("span", { class: "cartao-detalhe" });
  const el = h("div", {
    class: "cartao", role: "listitem", dataset: { id: item.id, categoria: item.categoria },
    style: { "--ordem": Math.min(item.indice, 24) },
  },
    alvo,
    h("span", { class: "cartao-marca", "aria-hidden": "true" }, icone("check")),
    ver,
    h("p", { class: "cartao-legenda" }, h("span", { class: "cartao-nome", title: nome }, nome), detalhe));
  let seletor;
  if (item.categoria === "video" && item.variantes.length > 1) {
    seletor = h("select", { class: "cartao-qualidade", "aria-label": "Qualidade de " + nome,
      onchange: (e) => {
        item.escolha = Number(e.target.value);
        estado.selecao.add(item.id);
        emitir("qualidade");
      },
    });
    el.append(seletor);
  }
  cartoes.set(item.id, { el, alvo, detalhe, seletor });

  const previa = previaDe(item);
  if (previa) mostrarImagem(item, previa);
  else if (item.categoria === "video" && item.variantes[0].formato !== "m3u8") mostrarQuadro(item);
  else mostrarPedra(item);
  preencherDetalhe(item);
  return el;
}

function mostrarImagem(item, url) {
  const { alvo } = cartoes.get(item.id);
  const img = h("img", {
    alt: "", loading: "lazy", decoding: "async", referrerpolicy: "no-referrer",
    onload: () => aoCarregar(item, img),
    onerror: () => { item.semPrevia = true; mostrarPedra(item); agendarLayout(); },
  });
  alvo.replaceChildren(img);
  // depois de entrar no cartão: com loading=lazy, src antes disso pode carregar fora de hora
  img.src = url;
  proporcao(item, item.proporcao ?? (item.categoria === "imagem" ? 4 / 3 : 16 / 9));
}

/** Vídeo sem capa: usa um quadro da versão mais leve. */
function mostrarQuadro(item) {
  const quadro = h("video", {
    src: `${item.variantes[0].url}#t=1.5`, muted: true, playsinline: true, preload: "metadata", tabindex: -1,
    onloadeddata: () => quadro.classList.add("pronta"),
    onloadedmetadata: () => { proporcao(item, quadro.videoWidth / quadro.videoHeight || 16 / 9); agendarLayout(); },
    onerror: () => { mostrarPedra(item); agendarLayout(); },
  });
  cartoes.get(item.id).alvo.replaceChildren(quadro);
  proporcao(item, 16 / 9);
}

function mostrarPedra(item, rotulo = item.variantes.at(-1).formato ?? "imagem") {
  cartoes.get(item.id).alvo.replaceChildren(
    gema(item.id, item.categoria),
    h("span", { class: "cartao-formato" }, rotulo === "m3u8" ? "vídeo" : rotulo),
  );
  proporcao(item, PROPORCAO_PEDRA);
}

function preencherDetalhe(item) {
  const v = versaoEscolhida(item);
  const tamanho = tamanhoDe(v);
  const partes = [
    formatarMedida(v),
    v.formato && v.formato !== "m3u8" ? v.formato.toUpperCase() : "",
    tamanho?.exato ? formatarBytes(tamanho.bytes) : "",
  ];
  const { detalhe, seletor } = cartoes.get(item.id);
  detalhe.textContent = partes.filter(Boolean).join(" · ");
  if (seletor) {
    seletor.replaceChildren(...versoesValidas(item).reverse().map((i) => {
      const x = item.variantes[i];
      const qualidade = x.altura ? x.altura + "p" : x.descritor || formatarMedida(x) || "Versão " + (i + 1);
      return h("option", { value: i }, [qualidade, x.formato?.toUpperCase()].filter(Boolean).join(" · "));
    }));
    seletor.value = String(indiceEscolhido(item));
  }
}

function aoCarregar(item, img) {
  const { naturalWidth: largura, naturalHeight: altura } = img;
  if (!largura || !cartoes.has(item.id)) return;
  img.classList.add("pronta");
  if (largura <= 2 && altura <= 2) { mostrarPedra(item, "pixel"); agendarLayout(); return; }
  img.classList.toggle("pequena", largura < 180);
  // logotipo e faixa comprida aparecem inteiros; foto preenche o cartão
  img.classList.toggle("inteira", item.variantes.at(-1).formato === "svg" || largura / altura > 2.4);
  if (item.proporcao == null) {
    item.proporcao = largura / altura;
    proporcao(item, item.proporcao);
    agendarLayout();
  }
  if (item.categoria !== "imagem") return;
  // srcset só informa a largura: a proporção da prévia completa a altura das outras versões
  let mudou = false;
  for (const v of item.variantes) {
    if (v.largura && v.altura == null) { v.altura = Math.round((v.largura * altura) / largura); mudou = true; }
  }
  const [unica, outra] = item.variantes;
  if (!outra && unica.largura == null && unica.formato !== "svg") {
    Object.assign(unica, { largura, altura });
    mudou = true;
  }
  if (mudou) { preencherDetalhe(item); emitir("medidas"); }
}

function proporcao(item, valor) {
  const p = Math.min(2.4, Math.max(0.5, valor));
  const { el } = cartoes.get(item.id);
  el.dataset.proporcao = p;
  el.style.setProperty("--proporcao", p);
}

/* ---------------------------------------------------------------- atualização */

/** Reaplica filtro, ordem e seleção nos cartões que já existem. */
export function atualizarGrade() {
  const lista = visiveis();
  const ids = lista.map((item) => item.id);
  const mostrar = new Set(ids);
  for (const [id, { el }] of cartoes) el.hidden = !mostrar.has(id);
  const atual = [...grade.children].filter((el) => !el.hidden).map((el) => el.dataset.id);
  if (atual.join() !== ids.join()) grade.append(...ids.map((id) => cartoes.get(id).el));
  estado.itens.forEach(preencherDetalhe);
  atualizarSelecao();
  garantirFoco(lista);
  agendarLayout();
}

export function atualizarDetalhes() { estado.itens.forEach(preencherDetalhe); }

export function atualizarSelecao() {
  for (const [id, { alvo }] of cartoes) alvo.setAttribute("aria-pressed", String(estado.selecao.has(id)));
}

function alternar(item, intervalo) {
  const { selecao, ancora } = estado;
  const marcar = !selecao.has(item.id);
  let ids = [item.id];
  if (intervalo && ancora) {
    const lista = visiveis().map((i) => i.id);
    const [a, b] = [lista.indexOf(ancora), lista.indexOf(item.id)].sort((x, y) => x - y);
    if (a >= 0) ids = lista.slice(a, b + 1);
  }
  for (const id of ids) if (marcar) selecao.add(id); else selecao.delete(id);
  estado.ancora = item.id;
  focar(item.id, { rolar: false });
  emitir("selecao");
}

/* ---------------------------------------------------------------- alvenaria */

let quadro = 0;
export function agendarLayout() {
  cancelAnimationFrame(quadro);
  quadro = requestAnimationFrame(() => {
    const visivel = [...grade.children].filter((el) => !el.hidden);
    if (!visivel.length) return;
    const largura = visivel[0].getBoundingClientRect().width;
    const vao = parseFloat(getComputedStyle(grade).columnGap) || 0;
    for (const el of visivel) {
      const altura = largura / Number(el.dataset.proporcao) + LEGENDA + vao + (el.querySelector(".cartao-qualidade") ? 48 : 0);
      el.style.gridRowEnd = `span ${Math.ceil(altura / LINHA)}`;
    }
  });
}

/* ---------------------------------------------------------------- teclado */

function garantirFoco(lista) {
  const atual = grade.querySelector('.cartao:not([hidden]) .cartao-alvo[tabindex="0"]');
  if (!atual && lista[0]) cartoes.get(lista[0].id).alvo.tabIndex = 0;
}

export function focar(id, { rolar = true } = {}) {
  const cartao = cartoes.get(id);
  if (!cartao) return;
  for (const { alvo } of cartoes.values()) alvo.tabIndex = -1;
  cartao.alvo.tabIndex = 0;
  cartao.alvo.focus({ preventScroll: !rolar });
  if (rolar) cartao.el.scrollIntoView({ block: "nearest" });
}

function navegar(e) {
  if (e.target.matches("select")) return;
  const cartao = e.target.closest(".cartao");
  if (!cartao || !e.target.matches(".cartao-alvo")) return;
  const lista = visiveis();
  const i = lista.findIndex((item) => item.id === cartao.dataset.id);
  const destino = {
    ArrowLeft: () => i - 1,
    ArrowRight: () => i + 1,
    ArrowUp: () => vizinho(lista, i, -1),
    ArrowDown: () => vizinho(lista, i, 1),
    Home: () => 0,
    End: () => lista.length - 1,
  }[e.key]?.();
  if (destino === undefined) return;
  e.preventDefault();
  if (lista[destino]) focar(lista[destino].id);
}

/** Na alvenaria as linhas não se alinham: procura o cartão mais perto acima ou abaixo. */
function vizinho(lista, i, sentido) {
  const caixa = (item) => cartoes.get(item.id).el.getBoundingClientRect();
  const origem = caixa(lista[i]);
  const meio = origem.left + origem.width / 2;
  let melhor = { i, distancia: Infinity };
  lista.forEach((item, j) => {
    const r = caixa(item);
    const vao = sentido > 0 ? r.top - origem.bottom : origem.top - r.bottom;
    if (vao < -1) return;
    const distancia = Math.abs(r.left + r.width / 2 - meio) * 3 + vao;
    if (distancia < melhor.distancia) melhor = { i: j, distancia };
  });
  return melhor.i;
}
