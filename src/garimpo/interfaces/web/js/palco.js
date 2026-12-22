/* Liga o geodo à página: laço de animação, ponteiro e as passagens entre as fases.
 * Sem WebGL a página fica com a foto do geodo (classe `sem-cena`) e tudo segue funcionando. */

import { menosMovimento } from "./util.js";

const QUADRO_LENTO_MS = 26;

const suavizar = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);

export class Palco {
  #geodo = null;
  #tela;
  #nome;
  #quadro = 0;
  #antes = 0;
  #animacoes = new Map();
  #parado = false;
  #lentos = 0;
  #reduzir = menosMovimento();
  #tempo = 3;
  #dpr = Math.min(Math.max(window.devicePixelRatio || 1, 1.25), 2);

  constructor(tela, nome) {
    this.#tela = tela;
    this.#nome = nome;
  }

  async abrir() {
    try {
      const { Geodo } = await import("./cena/geodo.js");
      const pequena = Math.min(innerWidth, innerHeight) < 600;
      this.#geodo = new Geodo(this.#tela, { cristais: pequena ? 1300 : 2200 });
      this.#medir();
    } catch (erro) {
      console.warn("Sem WebGL, usando a imagem do geodo.", erro);
      this.#geodo = null;
      document.documentElement.classList.add("sem-cena");
      return;
    }
    document.documentElement.classList.add("com-cena");
    this.#tela.addEventListener("webglcontextlost", () => {
      this.#pausar();
      for (const a of this.#animacoes.values()) a.resolver(false);
      this.#animacoes.clear();
      this.#geodo = null;
      document.documentElement.classList.replace("com-cena", "sem-cena");
    });
    // O CSS pode concluir a mudança de tamanho depois do evento de rotação.
    let ajuste = 0;
    const redimensionar = () => {
      if (ajuste) return;
      ajuste = requestAnimationFrame(() => {
        ajuste = 0;
        this.#medir();
        this.#umQuadro();
        this.#tocar();
      });
    };
    addEventListener("resize", redimensionar);
    const medidas = new ResizeObserver(redimensionar);
    medidas.observe(this.#nome);
    document.fonts.ready.then(redimensionar);
    const controle = document.querySelector("#movimento");
    const mudarMovimento = (reduzir) => {
      this.#reduzir = reduzir;
      if (reduzir) for (const a of this.#animacoes.values()) a.ms = 1;
      controle.dataset.pausado = String(reduzir);
      controle.title = reduzir ? "Animar cristais" : "Pausar animação";
      controle.setAttribute("aria-label", controle.title);
      this.#tocar();
    };
    controle.hidden = false;
    mudarMovimento(this.#reduzir);
    controle.addEventListener("click", () => mudarMovimento(!this.#reduzir));
    matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change", (e) => mudarMovimento(e.matches));
    document.addEventListener("visibilitychange", () => (document.hidden ? this.#pausar() : this.#tocar()));
    addEventListener("pointermove", (e) => {
      if (this.#reduzir) return;
      this.#geodo?.ponteiro.set((e.clientX / innerWidth) * 2 - 1, 1 - (e.clientY / innerHeight) * 2);
    }, { passive: true });
    this.#tocar();
    this.#animar("uAcender", 1, 2200);
  }

  varrendo(sim) {
    this.#acordar();
    this.#animar("uPulso", sim ? 1 : 0, 450);
  }

  /** A câmera entra na pedra. Resolve quando a página já pode aparecer por cima. */
  async mergulhar() {
    if (!this.#geodo) return;
    this.#acordar();
    this.varrendo(false);
    this.#animar("uClarao", 1, 260).then(() => this.#animar("uClarao", 0, 1100));
    const chegada = this.#animar("mergulho", 1, 1700);
    chegada.then((completa) => { if (completa) this.#adormecer(); });
    if (!this.#reduzir) await new Promise((pronto) => setTimeout(pronto, 1050));
  }

  emergir() {
    this.#acordar();
    this.#medir();
    return this.#animar("mergulho", 0, 1200);
  }

  /* -------------------------------------------------------------- laço */

  #medir() {
    if (!this.#geodo) return;
    this.#geodo.redimensionar(innerWidth, innerHeight, this.#dpr);
    const r = this.#nome.getBoundingClientRect();
    if (r.width) this.#geodo.escrever({ x: r.x, y: r.y + scrollY, width: r.width, height: r.height });
  }

  /** Atrás dos resultados a cena fica imóvel: não gasta bateria à toa. */
  #adormecer() { this.#parado = true; this.#umQuadro(); this.#pausar(); }
  #acordar() { this.#parado = false; this.#tocar(); }
  #pausar() { cancelAnimationFrame(this.#quadro); this.#quadro = 0; }
  #umQuadro() { if (this.#parado) this.#geodo?.desenhar(this.#tempo, 0); }

  #tocar() {
    if (this.#quadro || this.#parado || !this.#geodo) return;
    this.#antes = performance.now();
    const passo = (agora) => {
      this.#quadro = requestAnimationFrame(passo);
      const dt = agora - this.#antes;
      this.#antes = agora;
      this.#avancar(agora);
      // Com movimento reduzido, um quadro basta depois de cada mudança.
      const delta = this.#reduzir ? 0 : Math.min(dt, 100) / 1000;
      this.#tempo += delta;
      this.#geodo.desenhar(this.#tempo, delta);
      if (this.#reduzir && !this.#animacoes.size) this.#pausar();
      else this.#aliviar(dt);
    };
    this.#quadro = requestAnimationFrame(passo);
  }

  /** Placa de vídeo fraca: diminui a resolução até a animação ficar lisa. */
  #aliviar(dt) {
    this.#lentos = dt > QUADRO_LENTO_MS ? this.#lentos + 1 : Math.max(0, this.#lentos - 1);
    if (this.#lentos < 24 || this.#dpr <= 0.85) return;
    this.#lentos = 0;
    this.#dpr = Math.max(0.85, this.#dpr * 0.75);
    this.#medir();
  }

  /* -------------------------------------------------------------- animações */

  #ler(nome) { return nome === "mergulho" ? this.#geodo.mergulho : this.#geodo.luz[nome].value; }
  #gravar(nome, valor) {
    if (nome === "mergulho") this.#geodo.mergulho = valor;
    else this.#geodo.luz[nome].value = valor;
  }

  /** Resolve com `false` se outra animação do mesmo valor tomar o lugar desta. */
  #animar(nome, ate, ms) {
    if (!this.#geodo) return Promise.resolve(true);
    this.#tocar();
    this.#animacoes.get(nome)?.resolver(false);
    return new Promise((resolver) => {
      this.#animacoes.set(nome, {
        de: this.#ler(nome), ate, inicio: performance.now(), ms: this.#reduzir ? 1 : ms, resolver,
      });
    });
  }

  #avancar(agora) {
    for (const [nome, a] of this.#animacoes) {
      const t = Math.min(1, Math.max(0, (agora - a.inicio) / a.ms));
      this.#gravar(nome, a.de + (a.ate - a.de) * suavizar(t));
      if (t === 1) { this.#animacoes.delete(nome); a.resolver(true); }
    }
  }
}
