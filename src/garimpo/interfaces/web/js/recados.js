/* Mensagens embaixo do campo: o que deu errado e o que fazer a respeito. */

import { api } from "./api.js";
import { $, h } from "./util.js";

const RECADOS = {
  UrlInvalida: ["Esse link não parece válido.", "Confira se o endereço está completo."],
  UrlBloqueada: ["Esse endereço não pode ser aberto.", "Ele aponta para uma rede interna, e o Garimpo só acessa sites públicos."],
  BloqueadoPorRobots: ["O site não permite robôs nessa página.", "A regra está no robots.txt dele, e o Garimpo respeita."],
  DominioNaoPermitido: ["Este site não está liberado neste servidor.", "Ele só abre os sites de uma lista fechada."],
  LimiteExcedido: ["O Garimpo está no limite agora.", null],
  TamanhoExcedido: ["A página é grande demais.", ""],
  ErroDeRede: ["O site não respondeu.", "Confira o endereço ou tente de novo daqui a pouco."],
  RedirecionamentosDemais: ["O site ficou redirecionando sem parar.", ""],
  ServidorFora: ["O Garimpo não respondeu.", "Tente de novo daqui a pouco."],
  Acordando: ["Ligando o servidor.", "Ele descansa quando ninguém usa. A primeira busca pode levar um minuto."],
  RespostaInvalida: ["O site não entregou a página.", null],
  Vazio: ["Nada para baixar nessa página.", "Se o site monta o conteúdo com JavaScript, o Garimpo não enxerga, porque lê só o HTML."],
};

/** Sem texto próprio, vale o detalhe que veio do servidor. */
export function mostrarRecado(tipo, detalhe) {
  const [titulo, texto] = RECADOS[tipo] ?? ["Não deu certo.", null];
  $("#recado").replaceChildren(h("strong", {}, titulo), h("span", {}, texto ?? detalhe ?? ""));
}

export function recadoInicial({ garimpar }) {
  if (!api.exemplo) { $("#recado").replaceChildren(); return; }
  $("#recado").replaceChildren(
    h("button", { type: "button", class: "elo", onclick: () => garimpar(api.exemplo) }, "Experimentar com uma galeria de exemplo"),
  );
}
