/* Cliente da API.
 *
 * O `garimpo web` serve a página e a API juntas. No GitHub Pages a página fica num lugar e o motor em
 * outro: a meta `garimpo-api`, posta por exemplos/montar_pagina.py, diz onde. */

import { ErroApi } from "./erro-api.js";

const ENDERECO = document.querySelector('meta[name="garimpo-api"]')?.content ?? "";

async function requisitar(caminho, corpo) {
  let resposta;
  try {
    resposta = await fetch(`${ENDERECO}api/${caminho}`, corpo && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
  } catch {
    throw new ErroApi("ServidorFora", "O servidor do Garimpo não respondeu.");
  }
  if (resposta.ok) return resposta.json();

  const erro = await resposta.json().catch(() => ({}));
  const detalhe = Array.isArray(erro.detail) ? erro.detail.map((d) => d.msg).join("; ") : erro.detail;
  throw new ErroApi(erro.erro ?? "ErroHttp", detalhe ?? `HTTP ${resposta.status}`);
}

const servidor = {
  saude: () => requisitar("saude"),
  varrer: ({ url, sondar, respeitarRobots }) =>
    requisitar("varrer", { url, sondar, respeitar_robots: respeitarRobots }),
  criarDownload: (pedido) => requisitar("downloads", pedido),
  statusDownload: (id) => requisitar(`downloads/${encodeURIComponent(id)}`),
  linksDownload: (id) => {
    const base = `${ENDERECO}api/downloads/${encodeURIComponent(id)}`;
    return { zip: `${base}/zip`, json: `${base}/manifest.json`, csv: `${base}/manifest.csv` };
  },
};

export const api = ENDERECO ? (await import("./pagina-publica.js")).comGaleria(servidor) : servidor;
