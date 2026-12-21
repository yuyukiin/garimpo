/* Filtros em cima da grade e barra de seleção embaixo. */

import { emitir, estado, limparFiltros, selecionados, tamanhoDe, versaoEscolhida, visiveis } from "./estado.js";
import { CATEGORIAS } from "./gema.js";
import { $, $$, formatarBytes, h, plural, toast } from "./util.js";

const QUALIDADES = ["max", "media", "min"];

export function iniciarBarras({ baixar }) {
  const filtrar = (seletor, campo, converter = String) =>
    $(seletor).addEventListener("change", (e) => {
      estado.filtros[campo] = converter(e.target.value);
      emitir("filtros");
    });
  filtrar("#sel-formato", "formato");
  filtrar("#sel-tamanho", "minLargura", Number);
  filtrar("#sel-ordem", "ordem");
  $("#btn-limpar-filtros").addEventListener("click", limparFiltros);

  $("#btn-todos").addEventListener("click", () => (tudoMarcado() ? limparSelecao() : selecionarTudo()));
  $("#btn-limpar").addEventListener("click", limparSelecao);
  $("#btn-baixar").addEventListener("click", baixar);
  $("#qualidade").addEventListener("click", (e) => {
    const botao = e.target.closest("[data-qualidade]");
    if (botao) definirQualidade(botao.dataset.qualidade);
  });
  $("#qualidade").addEventListener("keydown", (e) => {
    const passo = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: 2, ArrowUp: 2 }[e.key];
    if (!passo) return;
    e.preventDefault();
    definirQualidade(QUALIDADES[(QUALIDADES.indexOf(estado.qualidade) + passo) % 3]);
    $('#qualidade [aria-checked="true"]').focus();
  });
}

/* ---------------------------------------------------------------- filtros */

export function desenharFiltros() {
  const { resultado, itens, filtros } = estado;
  $("#titulo-pagina").textContent = resultado.titulo || "Página sem título";
  Object.assign($("#link-pagina"), { href: resultado.pagina, textContent: resultado.pagina });

  const quantos = Map.groupBy(itens, (item) => item.categoria);
  const veio = (valor, nome, n) =>
    h("button", {
      type: "button", class: "veio", dataset: { categoria: valor || "tudo" },
      "aria-pressed": String(filtros.categoria === valor),
      onclick: () => {
        estado.filtros.categoria = valor;
        estado.filtros.formato = "";
        emitir("filtros");
      },
    }, nome, h("b", {}, n));
  const presentes = Object.entries(CATEGORIAS).filter(([c]) => quantos.has(c));
  const focado = document.activeElement?.closest?.(".veio")?.dataset.categoria;
  $("#veios").replaceChildren(
    ...(presentes.length > 1 ? [veio("", "Tudo", itens.length)] : []),
    ...presentes.map(([c, { nome }]) => veio(c, nome, quantos.get(c).length)),
  );
  if (focado) $(`.veio[data-categoria="${focado}"]`)?.focus();

  const daCategoria = itens.filter((i) => !filtros.categoria || i.categoria === filtros.categoria);
  const formatos = new Set(daCategoria.flatMap((i) => i.variantes.map((v) => v.formato)).filter(Boolean));
  const seletor = $("#sel-formato");
  seletor.replaceChildren(
    h("option", { value: "" }, "Todos os formatos"),
    ...[...formatos].sort().map((f) => h("option", { value: f }, f === "m3u8" ? "Vídeo em partes (HLS)" : f.toUpperCase())),
  );
  seletor.value = filtros.formato;
  $("#sel-tamanho").value = String(filtros.minLargura);
  $("#sel-tamanho").parentElement.hidden = !daCategoria.some((i) => i.categoria === "imagem");
  $("#sel-ordem").value = filtros.ordem;

  const n = visiveis().length;
  $("#contador").textContent = `${plural(n, "item visível", "itens visíveis")} de ${itens.length}`;
  $("#vazio").hidden = n > 0;
}

/* ---------------------------------------------------------------- seleção */

const tudoMarcado = () => visiveis().every((item) => estado.selecao.has(item.id));

export function selecionarTudo() {
  const lista = visiveis();
  for (const item of lista) estado.selecao.add(item.id);
  emitir("selecao");
  toast(plural(lista.length, "item selecionado", "itens selecionados"));
}

export function limparSelecao() {
  if (!estado.selecao.size) return;
  estado.selecao.clear();
  emitir("selecao");
}

function definirQualidade(qualidade) {
  estado.qualidade = qualidade;
  for (const item of estado.itens) item.escolha = null; // a escolha geral vale para todos
  for (const botao of $$("#qualidade [data-qualidade]")) {
    const ativo = botao.dataset.qualidade === qualidade;
    botao.setAttribute("aria-checked", String(ativo));
    botao.tabIndex = ativo ? 0 : -1;
  }
  emitir("qualidade");
}

export function atualizarBarra() {
  const lista = selecionados();
  $("#barra").hidden = !lista.length;
  $("#btn-todos").textContent = tudoMarcado() ? "Desmarcar tudo" : "Selecionar tudo";
  if (!lista.length) return;

  const tamanhos = lista.map((item) => tamanhoDe(versaoEscolhida(item)));
  const soma = tamanhos.reduce((total, t) => total + (t?.bytes ?? 0), 0);
  const exato = tamanhos.every((t) => t?.exato);
  $("#qtd-sel").textContent = plural(lista.length, "selecionado");
  $("#tam-sel").textContent = soma ? `${exato ? "" : "cerca de "}${formatarBytes(soma)}` : "";
  $("#qualidade").hidden = !lista.some((item) => item.variantes.length > 1);
  const ocultos = estado.selecao.size - lista.length;
  $("#btn-baixar").title = ocultos ? `${plural(ocultos, "item marcado fica", "itens marcados ficam")} de fora: o filtro está escondendo` : "";
}
