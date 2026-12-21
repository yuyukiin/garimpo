/* Versão sem servidor da API, para a página de demonstração.
 *
 * A varredura da galeria de exemplo foi gravada pelo motor em Python (exemplos/montar_demo.py). Aqui o
 * navegador baixa os arquivos, que estão no mesmo site, e monta o .zip com manifest. */

import { ErroApi } from "./erro-api.js";
import { esperar } from "./util.js";
import { criarZip } from "./zip.js";

const GALERIA = new URL("galeria/", document.baseURI).href;
const TEMPO_DE_VARREDURA_MS = 1500;   // sem isso o pulso de luz nem aparece

const absoluta = (caminho) => (caminho ? new URL(caminho, GALERIA).href : caminho);
const semBarra = (url) => url.replace(/^(https?:)?\/\//, "").replace(/(index\.html)?\/?$/, "").toLowerCase();

let falhas = {};
const tarefas = new Map();

async function varrer({ url }) {
  await esperar(TEMPO_DE_VARREDURA_MS);
  if (semBarra(url) !== semBarra(GALERIA)) throw new ErroApi("Demonstracao", "");
  const dados = await (await fetch(`${GALERIA}varredura.json`)).json();
  falhas = Object.fromEntries(Object.entries(dados.falhas).map(([u, motivo]) => [absoluta(u), motivo]));
  return {
    ...dados,
    pagina: GALERIA,
    avisos: [],
    itens: dados.itens.map((item) => ({
      ...item,
      previa: absoluta(item.previa),
      variantes: item.variantes.map((v) => ({ ...v, url: absoluta(v.url) })),
    })),
  };
}

async function criarDownload({ arquivos, pagina }) {
  const tarefa = { id: crypto.randomUUID(), estado: "rodando", total: arquivos.length, feitos: 0, falhas: [], pagina };
  tarefas.set(tarefa.id, tarefa);
  baixar(tarefa, arquivos).catch((erro) => Object.assign(tarefa, { estado: "erro", erro: erro.message }));
  return tarefa;
}

async function baixar(tarefa, arquivos) {
  const registros = [];
  const conteudos = new Map();        // sha256 -> { nome, bytes }
  for (const [i, { url, formato, alt }] of arquivos.entries()) {
    const registro = { indice: i + 1, url, status: "erro", arquivo: null, bytes: null, sha256: null, alt, erro: null };
    registros.push(registro);
    try {
      if (falhas[url]) throw new Error(falhas[url]);
      const resposta = await fetch(url);
      if (!resposta.ok) throw new Error(`HTTP ${resposta.status}`);
      const bytes = new Uint8Array(await resposta.arrayBuffer());
      const sha256 = await hash(bytes);
      const repetido = conteudos.get(sha256);
      const radical = url.split("/").pop().replace(/\.\w+$/, "");
      const nome = repetido?.nome ?? `${String(i + 1).padStart(3, "0")}_${radical}.${formato}`;
      if (!repetido) conteudos.set(sha256, { nome, bytes });
      Object.assign(registro, { status: repetido ? "duplicada" : "ok", arquivo: nome, bytes: bytes.length, sha256 });
    } catch (erro) {
      registro.erro = erro.message;
      tarefa.falhas.push({ url, erro: erro.message });
    }
    tarefa.feitos += 1;
    await esperar(60);
  }

  const ok = registros.filter((r) => r.status === "ok");
  const resumo = {
    ok: ok.length,
    duplicadas: registros.filter((r) => r.status === "duplicada").length,
    filtradas: 0,
    bytes_total: ok.reduce((soma, r) => soma + r.bytes, 0),
  };
  const json = JSON.stringify({ pagina: tarefa.pagina, resumo, arquivos: registros }, null, 2);
  const csv = paraCsv(registros);
  const texto = new TextEncoder();
  const zip = criarZip([
    ...conteudos.values(),
    { nome: "manifest.json", bytes: texto.encode(json) },
    { nome: "manifest.csv", bytes: texto.encode(csv) },
  ]);
  tarefa.links = {
    nome: "garimpo-galeria.zip",
    zip: URL.createObjectURL(zip),
    json: URL.createObjectURL(new Blob([json], { type: "application/json" })),
    csv: URL.createObjectURL(new Blob([csv], { type: "text/csv" })),
  };
  Object.assign(tarefa, { estado: "concluido", resumo });
}

async function hash(bytes) {
  const resultado = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return [...resultado].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function paraCsv(linhas) {
  const celula = (v) => (/[",\n]/.test(v ?? "") ? `"${v.replaceAll('"', '""')}"` : v ?? "");
  const colunas = Object.keys(linhas[0]);
  return [colunas, ...linhas.map((l) => colunas.map((c) => celula(l[c])))].map((l) => l.join()).join("\n");
}

export const demo = {
  demo: true,
  exemplo: GALERIA,
  varrer,
  criarDownload,
  saude: async () => ({ publico: true }),
  statusDownload: async (id) => tarefas.get(id),
  linksDownload: (id) => tarefas.get(id).links,
};
