/* Visor: um item em tela cheia, com a escolha de versão só dele. */

import {
  emitir, estado, indiceEscolhido, previaDe, tamanhoDe, versaoEscolhida, versoesValidas, visiveis,
} from "./estado.js";
import { gema } from "./gema.js";
import { focar, nomeDe } from "./grade.js";
import { $, formatarBytes, formatarMedida, h, hostDe, nomeDoArquivo, toast } from "./util.js";

let dialogo;
let id = null;

export function iniciarVisor() {
  dialogo = $("#visor");
  $("#vi-fechar").addEventListener("click", () => dialogo.close());
  $("#vi-anterior").addEventListener("click", () => andar(-1));
  $("#vi-proximo").addEventListener("click", () => andar(1));
  $("#vi-marcar").addEventListener("click", () => {
    if (!estado.selecao.delete(id)) estado.selecao.add(id);
    emitir("selecao");
  });
  $("#vi-copiar").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(versaoEscolhida(item()).url);
      toast("Link copiado");
    } catch {
      toast("Não deu para copiar. Use “Abrir original”.");
    }
  });
  $("#vi-versoes").addEventListener("change", (e) => {
    item().escolha = Number(e.target.value);
    mostrar();
    emitir("qualidade");
  });
  dialogo.addEventListener("keydown", (e) => {
    if (e.target.matches("input, video, audio")) return;
    if (e.key === "ArrowLeft") andar(-1);
    else if (e.key === "ArrowRight") andar(1);
  });
  $("#vi-palco").addEventListener("click", (e) => { if (e.target === e.currentTarget) dialogo.close(); });
  dialogo.addEventListener("close", () => {
    $("#vi-palco").replaceChildren(); // para o vídeo ou o áudio que estiver tocando
    focar(id);
  });
}

const item = () => estado.porId.get(id);

export function abrirVisor(novo) {
  id = novo;
  mostrar();
  preencher();
  if (!dialogo.open) dialogo.showModal();
  $("#vi-fechar").focus();
}

export function sincronizarVisor() { if (dialogo.open) preencher(); }

function andar(passo) {
  const lista = visiveis();
  const proximo = lista[lista.findIndex((i) => i.id === id) + passo];
  if (!proximo) return;
  id = proximo.id;
  mostrar();
  preencher();
}

/* ---------------------------------------------------------------- mídia */

function mostrar() {
  const atual = item();
  const v = versaoEscolhida(atual);
  const palco = $("#vi-palco");
  const url = v.previa ?? v.url;
  if (atual.categoria === "video" && v.formato !== "m3u8") {
    palco.replaceChildren(h("video", {
      src: url, poster: atual.previa, controls: true, playsinline: true, preload: "metadata",
      onerror: () => palco.replaceChildren(...pedra(atual, "Este vídeo não toca aqui, mas dá para baixar.")),
    }));
  } else if (atual.categoria === "audio") {
    palco.replaceChildren(...pedra(atual), h("audio", { src: url, controls: true, preload: "metadata" }));
  } else if (atual.categoria === "imagem" && !atual.semPrevia) {
    mostrarImagem(palco, previaDe(atual), url);
  } else {
    const aviso = atual.categoria === "video" ? "Este vídeo vem em partes. O Garimpo junta tudo no download."
      : atual.semPrevia ? "O site não deixou mostrar a imagem aqui, mas dá para baixar." : "";
    palco.replaceChildren(...pedra(atual, aviso));
  }
}

/** Mostra a miniatura, que já está em cache, enquanto a versão grande carrega. */
function mostrarImagem(palco, miniatura, url) {
  const img = h("img", { src: miniatura, alt: nomeDe(item()), referrerpolicy: "no-referrer" });
  palco.replaceChildren(img);
  if (miniatura === url) return;
  const grande = new Image();
  grande.referrerPolicy = "no-referrer";
  grande.onload = () => { img.src = url; };
  grande.src = url;
}

const pedra = (atual, aviso = "") => [
  gema(atual.id, atual.categoria),
  ...(aviso ? [h("p", { class: "visor-aviso" }, aviso)] : []),
];

/* ---------------------------------------------------------------- ficha */

function preencher() {
  const atual = item();
  const v = versaoEscolhida(atual);
  const lista = visiveis();
  const posicao = lista.findIndex((i) => i.id === id);
  $("#vi-posicao").textContent = `${posicao + 1} de ${lista.length}`;
  $("#vi-titulo").textContent = nomeDe(atual);
  $("#vi-anterior").disabled = posicao <= 0;
  $("#vi-proximo").disabled = posicao >= lista.length - 1;

  const marcado = estado.selecao.has(id);
  $("#vi-marcar").setAttribute("aria-pressed", String(marcado));
  $("#vi-marcar span").textContent = marcado ? "Tirar da seleção" : "Selecionar";
  $("#vi-abrir").href = v.previa ?? v.url;

  const linhas = [
    ["Arquivo", nomeDoArquivo(v.url)],
    ["Medida", formatarMedida(v)],
    ["Tamanho", textoTamanho(v)],
    ["Site", hostDe(v.url)],
  ].filter(([, valor]) => valor);
  $("#vi-meta").replaceChildren(...linhas.flatMap(([nome, valor]) => [h("dt", {}, nome), h("dd", {}, valor)]));
  preencherVersoes(atual);
}

function textoTamanho(v) {
  const t = tamanhoDe(v);
  return t ? `${t.exato ? "" : "cerca de "}${formatarBytes(t.bytes)}` : "";
}

function preencherVersoes(atual) {
  $("#vi-qualidades").hidden = atual.variantes.length < 2;
  const validas = versoesValidas(atual);
  const escolhida = indiceEscolhido(atual);
  $("#vi-versoes").replaceChildren(...atual.variantes.map((v, i) =>
    h("label", {},
      h("input", { type: "radio", name: "versao", value: i, checked: i === escolhida, disabled: !validas.includes(i) }),
      h("b", {}, formatarMedida(v) || nomeDoArquivo(v.url)),
      h("span", {}, [v.formato === "m3u8" ? "" : v.formato?.toUpperCase(), textoTamanho(v)].filter(Boolean).join(" · ")))).reverse());
}
