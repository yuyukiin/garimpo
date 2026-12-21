/* Download em segundo plano: uma drusa de cristais que acende conforme os arquivos chegam. */

import { api } from "./api.js";
import { ErroApi } from "./erro-api.js";
import { estado, selecionados, versaoEscolhida } from "./estado.js";
import { $, esperar, formatarBytes, h, plural, svg } from "./util.js";

const INTERVALO_MS = 300;
const CRISTAIS = 60;

let dialogo;
let rodando = false;

export function iniciarDownload() {
  dialogo = $("#extracao");
  // enquanto baixa, Esc não fecha: o resultado aparece aqui
  dialogo.addEventListener("cancel", (e) => { if (rodando) e.preventDefault(); });
}

export async function baixarSelecionados() {
  const itens = selecionados();
  if (!itens.length || rodando) return;
  rodando = true;
  const { filtros, qualidade, resultado } = estado;
  const drusa = criarDrusa();
  const titulo = h("h2", { id: "ex-titulo" }, "Baixando");
  const andamento = h("p", { class: "extracao-andamento", role: "status" });
  dialogo.replaceChildren(drusa.el, titulo, andamento);
  dialogo.showModal();

  try {
    let tarefa = await api.criarDownload({
      pagina: resultado.pagina,
      arquivos: itens.map((item) => {
        const v = versaoEscolhida(item);
        return { url: v.url, item_id: item.id, origem: v.origem, alt: item.alt, formato: v.formato };
      }),
      min_largura: filtros.minLargura,
      qualidade,
      respeitar_robots: $("#opt-robots").checked,
    });
    while (tarefa.estado === "rodando") {
      drusa.acender(tarefa.feitos / tarefa.total);
      andamento.textContent = `${tarefa.feitos} de ${plural(tarefa.total, "arquivo")}`;
      await esperar(INTERVALO_MS);
      tarefa = await api.statusDownload(tarefa.id);
    }
    if (tarefa.estado === "erro") throw new ErroApi("ErroDownload", tarefa.erro);
    drusa.acender(1);
    andamento.textContent = "Fechando o .zip";
    await esperar(450);
    concluir(tarefa, drusa);
  } catch (erro) {
    drusa.el.classList.add("apagada");
    titulo.textContent = "O download não terminou";
    andamento.textContent = erro.message || "Erro inesperado.";
    dialogo.append(h("div", { class: "extracao-acoes" }, botaoFechar()));
  } finally {
    rodando = false;
  }
}

function concluir(tarefa, drusa) {
  const { resumo, falhas } = tarefa;
  const links = api.linksDownload(tarefa.id);
  const zip = h("a", { class: "btn btn-ouro", href: links.zip, download: links.nome ?? "" }, h("span", {}, "Baixar de novo"));
  const deFora = [
    resumo.duplicadas && plural(resumo.duplicadas, "arquivo repetido"),
    resumo.filtradas && plural(resumo.filtradas, "imagem menor que o mínimo", "imagens menores que o mínimo"),
  ].filter(Boolean);

  dialogo.replaceChildren(...[
    drusa.el,
    h("h2", { id: "ex-titulo" }, resumo.ok ? `${plural(resumo.ok, "arquivo")} no .zip` : "Nenhum arquivo baixado"),
    h("p", { class: "extracao-andamento" }, resumo.ok ? formatarBytes(resumo.bytes_total) : "Veja abaixo o que aconteceu com cada um."),
    deFora.length > 0 && h("p", { class: "extracao-nota" }, `Ficou de fora: ${deFora.join(" e ")}.`),
    falhas.length > 0 && h("details", { class: "falhas", open: !resumo.ok },
      h("summary", {}, plural(falhas.length, "arquivo não baixou", "arquivos não baixaram")),
      h("ul", {}, falhas.map((f) => h("li", {}, h("span", {}, f.url), h("b", {}, f.erro.replace(/^[A-Z]\w+: /, "")))))),
    h("div", { class: "extracao-acoes" }, botaoFechar(), resumo.ok > 0 && zip),
    h("p", { class: "extracao-manifest" }, "Relatório com origem e hash de cada arquivo: ",
      h("a", { href: links.csv, download: "manifest.csv" }, "CSV"), " ou ", h("a", { href: links.json, download: "manifest.json" }, "JSON"), "."),
  ].filter(Boolean));
  if (resumo.ok) zip.click();
}

const botaoFechar = () => h("button", { type: "button", class: "btn", onclick: () => dialogo.close() }, "Fechar");

/** Anel de cristais visto da boca do geodo. A fração 0..1 diz quantos estão acesos. */
function criarDrusa() {
  const cristais = Array.from({ length: CRISTAIS }, (_, i) => {
    const comprimento = 17 + 13 * Math.abs(Math.sin(i * 2.4) * Math.cos(i * 1.7 + 1));
    const largura = 3.6 + 1.8 * Math.abs(Math.sin(i * 5.1));
    const y = 98 - comprimento;
    const angulo = (i / CRISTAIS) * 360 + Math.sin(i * 9.3) * 3;
    return svg("g", { transform: `rotate(${(angulo + 180).toFixed(1)} 100 100) translate(100 100)` },
      svg("polygon", { class: "lado-a", points: `${-largura},98 ${-largura},${y + 6} 0,${y} 0,98` }),
      svg("polygon", { class: "lado-b", points: `${largura},98 ${largura},${y + 6} 0,${y} 0,98` }));
  });
  const numero = svg("text", { x: 100, y: 100, "text-anchor": "middle", "dominant-baseline": "central" });
  return {
    el: svg("svg", { viewBox: "0 0 200 200", class: "drusa", "aria-hidden": "true" }, cristais, numero),
    acender(fracao) {
      cristais.forEach((c, i) => c.classList.toggle("aceso", i / CRISTAIS < fracao));
      numero.textContent = `${Math.round(fracao * 100)}%`;
    },
  };
}
