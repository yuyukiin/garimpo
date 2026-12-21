/* Cliente da API. Na página de demonstração, que não tem servidor, usa demo.js com a mesma forma. */

import { ErroApi } from "./erro-api.js";

async function requisitar(caminho, corpo) {
  let resposta;
  try {
    resposta = await fetch(`api/${caminho}`, corpo && {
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
  demo: false,
  saude: () => requisitar("saude"),
  varrer: ({ url, sondar, respeitarRobots }) =>
    requisitar("varrer", { url, sondar, respeitar_robots: respeitarRobots }),
  criarDownload: (pedido) => requisitar("downloads", pedido),
  statusDownload: (id) => requisitar(`downloads/${encodeURIComponent(id)}`),
  linksDownload: (id) => {
    const base = `api/downloads/${encodeURIComponent(id)}`;
    return { zip: `${base}/zip`, json: `${base}/manifest.json`, csv: `${base}/manifest.csv` };
  },
};

const emDemo = document.querySelector('meta[name="garimpo-modo"]')?.content === "demo";
export const api = emDemo ? (await import("./demo.js")).demo : servidor;
