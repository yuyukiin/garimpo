/* Mensagens embaixo do campo: o que deu errado e o que fazer a respeito. */

import { api } from "./api.js";
import { $, h } from "./util.js";

const REPOSITORIO = "https://github.com/yuyukiin/garimpo";

const RECADOS = {
  UrlInvalida: ["Esse link não parece válido.", "Confira se o endereço está completo."],
  UrlBloqueada: ["Esse endereço não pode ser aberto.", "Ele aponta para uma rede interna, e o Garimpo só acessa sites públicos."],
  BloqueadoPorRobots: ["O site não permite robôs nessa página.", "A regra está no robots.txt dele, e o Garimpo respeita."],
  DominioNaoPermitido: ["Este site não está liberado neste servidor.", "Rodando no seu computador, o Garimpo abre qualquer site público."],
  LimiteExcedido: ["Muitos pedidos ao mesmo tempo.", "Espere um minuto e tente de novo."],
  TamanhoExcedido: ["A página é grande demais.", ""],
  ErroDeRede: ["O site não respondeu.", "Confira o endereço ou tente de novo daqui a pouco."],
  RedirecionamentosDemais: ["O site ficou redirecionando sem parar.", ""],
  ServidorFora: ["O Garimpo não respondeu.", "Confira se o programa ainda está aberto no terminal."],
  Demonstracao: ["Aqui só dá para garimpar a galeria de exemplo.", "Para usar em qualquer site, rode o Garimpo no seu computador."],
  Vazio: ["Nada para baixar nessa página.", "Se o site monta o conteúdo com JavaScript, o Garimpo não enxerga, porque lê só o HTML."],
};

export function mostrarRecado(tipo, detalhe) {
  const [titulo, texto] = RECADOS[tipo] ?? ["Não deu certo.", detalhe ?? ""];
  const mostraDetalhe = tipo === "RespostaInvalida";
  $("#recado").replaceChildren(
    h("strong", {}, mostraDetalhe ? "O site não entregou a página." : titulo),
    h("span", {}, mostraDetalhe ? `Resposta: ${detalhe}.` : texto),
    ["Demonstracao", "DominioNaoPermitido"].includes(tipo) ? linkRepositorio("Ver como instalar") : "",
  );
}

export function recadoInicial() {
  $("#recado").replaceChildren(
    ...(api.demo ? [h("span", {}, "Esta é uma demonstração com uma galeria de exemplo. "), linkRepositorio("Rodar no meu computador")] : []),
  );
}

const linkRepositorio = (texto) => h("a", { href: REPOSITORIO, target: "_blank", rel: "noopener" }, texto);
