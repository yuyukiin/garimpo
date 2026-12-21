/** Erro com o tipo do domínio (UrlInvalida, BloqueadoPorRobots...), que escolhe o recado na tela. */
export class ErroApi extends Error {
  constructor(tipo, mensagem) {
    super(mensagem);
    this.tipo = tipo;
  }
}
