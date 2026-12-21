/* A página no GitHub Pages. O motor roda num servidor gratuito, que dorme quando ninguém usa.
 *
 * A galeria de exemplo não depende dele: vem varrida e é empacotada pelo navegador (demo.js). */

import { demo } from "./demo.js";
import { ErroApi } from "./erro-api.js";
import { esperar } from "./util.js";

const PRAZO_PARA_ACORDAR_MS = 120_000;
const DEMORA_NORMAL_MS = 2500;

export function comGaleria(servidor) {
  let acordado = null;

  async function acordar() {
    const fim = Date.now() + PRAZO_PARA_ACORDAR_MS;
    while (Date.now() < fim) {
      try { return await servidor.saude(); } catch { await esperar(3000); }
    }
    throw new ErroApi("ServidorFora", "");
  }
  /** Uma tentativa por vez. Se falhar, a próxima busca tenta de novo. */
  const garantirAcordado = () => (acordado ??= acordar().catch((erro) => { acordado = null; throw erro; }));

  return {
    exemplo: demo.exemplo,
    saude: garantirAcordado,           // chamado ao abrir a página: acorda enquanto a pessoa digita
    async varrer({ aoEsperar, ...pedido }) {
      if (demo.conhece(pedido.url)) return demo.varrer(pedido);
      const aviso = setTimeout(aoEsperar, DEMORA_NORMAL_MS);
      try { await garantirAcordado(); } finally { clearTimeout(aviso); }
      try {
        return await servidor.varrer(pedido);
      } catch (erro) {
        if (erro.tipo === "ServidorFora") acordado = null;    // dormiu com a página aberta
        throw erro;
      }
    },
    criarDownload: (pedido) => (demo.conhece(pedido.pagina) ? demo : servidor).criarDownload(pedido),
    statusDownload: (id) => (demo.tem(id) ? demo : servidor).statusDownload(id),
    linksDownload: (id) => (demo.tem(id) ? demo : servidor).linksDownload(id),
  };
}
