/* Garimpo: ponto de entrada da interface.
 *
 * Módulos ES nativos, sem framework e sem build:
 *   estado.js    dados e regras de filtro e qualidade (espelho do núcleo Python)
 *   palco.js     liga o geodo 3D (cena/) à página
 *   grade.js     cartões, seleção e teclado
 *   barras.js    filtros e barra de seleção
 *   visor.js     um item em tela cheia
 *   download.js  progresso e resumo
 *   gema.js      a pedra de cada arquivo sem imagem */

import { identificarVideo, mostrarVideo, fecharVideo } from "./video.js?v=6";
import { api } from "./api.js";
import { atualizarBarra, desenharFiltros, iniciarBarras, limparSelecao, selecionarTudo } from "./barras.js";
import { baixarSelecionados, iniciarDownload } from "./download.js";
import { ErroApi } from "./erro-api.js";
import { carregarResultado, estado, ouvir } from "./estado.js";
import { atualizarDetalhes, atualizarGrade, atualizarSelecao, desenharGrade, iniciarGrade } from "./grade.js";
import { Palco } from "./palco.js?v=4";
import { mostrarRecado, recadoInicial } from "./recados.js?v=5";
import { $, ehCampoDeTexto } from "./util.js";
import { abrirVisor, iniciarVisor, sincronizarVisor } from "./visor.js";

const palco = new Palco($("#palco"), $("#nome"));

/* ---------------------------------------------------------------- fases */

/** inicio → varrendo → resultado. O campo do link acompanha: ora no geodo, ora no topo. */
function mudarFase(fase) {
  document.body.dataset.fase = fase;
  const noTopo = fase === "resultado" || fase === "video";
  $("#hero").hidden = noTopo;
  $("#resultado").hidden = fase !== "resultado";
  $("#video").hidden = fase !== "video";
  if (fase === "video") $("#barra").hidden = true;
  $(noTopo ? "#slot-topo" : "#slot-hero").append($("#busca"));
  if (noTopo) scrollTo(0, 0); else $("#barra").hidden = true;
}

const naFase = (fase) => document.body.dataset.fase === fase;

async function voltarAoInicio() {
  if (!naFase("resultado") && !naFase("video")) return;
  fecharVideo();
  mudarFase("inicio");
  recadoInicial({ garimpar: garimparLink });
  history.replaceState(null, "", location.pathname);
  document.title = "Garimpo · baixe as mídias de qualquer página";
  await palco.emergir();
}

async function garimpar(evento) {
  evento?.preventDefault();
  if (naFase("varrendo") || naFase("mergulho")) return;
  const campo = $("#url");
  const url = campo.value.trim();
  if (!url) { campo.focus(); return; }

  const video = identificarVideo(url);
  if (video) {
    const primeira = naFase("inicio");
    if (primeira) {
      mudarFase("mergulho");
      ocupar(true);
      await palco.mergulhar();
      ocupar(false);
    }
    mudarFase("video");
    const parametros = new URLSearchParams({ url: video.url });
    const preferencia = !evento && new URLSearchParams(location.search).get("qualidade");
    if (preferencia && /^\d{3,4}p$/.test(preferencia)) {
      parametros.set("qualidade", preferencia);
      video.preferencia = parseInt(preferencia, 10);
    }
    history.replaceState(null, "", "?" + parametros);
    mostrarVideo(video);
    return;
  }
  if (naFase("resultado") || naFase("video")) voltarAoInicio();
  mudarFase("varrendo");
  $("#opcoes").open = false;
  $("#recado").replaceChildren();
  ocupar(true);
  palco.varrendo(true);
  try {
    const resultado = await api.varrer({
      url, sondar: $("#opt-sondar").checked, respeitarRobots: $("#opt-robots").checked,
      aoEsperar: () => mostrarRecado("Acordando"),
    });
    if (!resultado.itens.length) throw new ErroApi("Vazio", "");
    carregarResultado(resultado);
    document.body.dataset.fase = "mergulho";
    await palco.mergulhar();
    mudarFase("resultado");
    desenharGrade();
    desenharFiltros();
    atualizarBarra();
    $("#avisos").textContent = resultado.avisos.join(" · ");
    $("#avisos").hidden = !resultado.avisos.length;
    history.replaceState(null, "", `?url=${encodeURIComponent(url)}`);
    document.title = `${resultado.titulo || resultado.pagina} · Garimpo`;
  } catch (erro) {
    if (!erro.tipo) console.error(erro);
    palco.varrendo(false);
    mudarFase("inicio");
    mostrarRecado(erro.tipo, erro.message);
    campo.focus();
    campo.select();
  } finally {
    ocupar(false);
  }
}

function garimparLink(url) {
  $("#url").value = url;
  garimpar();
}

function ocupar(sim) {
  const botao = $("#btn-garimpar");
  botao.setAttribute("aria-busy", String(sim));
  $("span", botao).textContent = sim ? "Garimpando" : "Garimpar";
  $("#url").readOnly = sim;
}

/* ---------------------------------------------------------------- reações */

ouvir((motivo) => {
  if (motivo === "selecao") atualizarSelecao();
  else if (motivo === "medidas") atualizarDetalhes();
  else { desenharFiltros(); atualizarGrade(); }
  atualizarBarra();
  sincronizarVisor();
});

function atalhos(e) {
  if (document.querySelector("dialog[open]") || ehCampoDeTexto(e.target)) return;
  const comando = e.ctrlKey || e.metaKey;
  if (comando && e.key.toLowerCase() === "a" && naFase("resultado")) {
    e.preventDefault();
    selecionarTudo();
  } else if (comando) {
    // outros atalhos são do navegador
  } else if (e.key === "Escape" && naFase("resultado")) limparSelecao();
  else if (e.key === "/") { e.preventDefault(); $("#url").focus(); $("#url").select(); }
  else if (e.key === "?") $("#atalhos").showModal();
}

/* ---------------------------------------------------------------- início */

async function iniciar() {
  iniciarGrade({ abrir: abrirVisor });
  iniciarVisor();
  iniciarBarras({ baixar: baixarSelecionados });
  iniciarDownload();
  $("#busca").addEventListener("submit", garimpar);
  $("#btn-inicio").addEventListener("click", voltarAoInicio);
  $("#btn-atalhos").addEventListener("click", () => $("#atalhos").showModal());
  document.addEventListener("keydown", atalhos);

  const pedido = new URLSearchParams(location.search).get("url");
  $("#url").value = pedido ?? "";
  recadoInicial({ garimpar: garimparLink });
  api.saude().then(({ publico }) => {
    // no servidor público o robots.txt é obrigatório: some o botão, para não enganar
    $("#linha-robots").hidden = publico;
  }).catch(() => {});

  await document.fonts.ready;
  await palco.abrir();
  if (pedido) garimpar();
  else if (matchMedia("(pointer: fine)").matches) $("#url").focus();
}

iniciar();
