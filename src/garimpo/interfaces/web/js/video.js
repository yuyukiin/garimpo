/* O player e o oEmbed funcionam mesmo se a plataforma limitar o servidor de downloads. */
import { $, formatarBytes, h } from "./util.js";

const API = document.querySelector('meta[name="garimpo-api"]')?.content ?? "";
let sessao;
let ultimoArquivo;
const youtube = /^(?:(?:www|m|music)\.)?youtube\.com$|^(?:www\.)?youtube-nocookie\.com$/;

export function identificarVideo(texto) {
  let p;
  try { p = new URL(/^https?:\/\//i.test(texto) ? texto : "https://" + texto); }
  catch { return null; }
  if (p.username || p.password || p.port) return null;
  const caminho = p.pathname.replace(/\/+$/, "");
  let id;
  if (/^(?:www\.)?youtu\.be$/.test(p.hostname)) id = caminho.slice(1);
  else if (youtube.test(p.hostname)) {
    id = caminho === "/watch" ? p.searchParams.get("v") : caminho.match(/^\/(?:shorts|embed|live|v)\/([\w-]+)$/)?.[1];
  } else if (/^(?:(?:www|player)\.)?vimeo\.com$/.test(p.hostname)) {
    id = caminho.match(/^\/(?:video\/)?(\d{1,15})$/)?.[1];
    if (id) return { nome: "Vimeo", url: "https://vimeo.com/" + id,
      player: "https://player.vimeo.com/video/" + id, meta: "https://vimeo.com/api/oembed.json?url=" };
  }
  if (!/^[a-zA-Z0-9_-]{11}$/.test(id ?? "")) return null;
  return { nome: "YouTube", url: "https://www.youtube.com/watch?v=" + id,
    player: "https://www.youtube-nocookie.com/embed/" + id, meta: "https://www.youtube.com/oembed?url=" };
}

export function fecharVideo() {
  sessao?.abort();
  if (ultimoArquivo) URL.revokeObjectURL(ultimoArquivo);
  ultimoArquivo = null;
  $("#video-player").replaceChildren();
}

function titulo(nome, autor, duracao) {
  $("#video-titulo").textContent = nome;
  document.title = nome + " · Garimpo";
  const tempo = duracao ? Math.floor(duracao / 60) + ":" + String(duracao % 60).padStart(2, "0") : "";
  $("#video-autor").textContent = [autor, tempo].filter(Boolean).join(" · ");
}

async function requisitar(rota, dados, signal, prazo) {
  const resposta = await fetch(API + "api/videos" + rota, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dados), signal: AbortSignal.any([signal, AbortSignal.timeout(prazo)]),
  });
  if (!resposta.ok) {
    const erro = await resposta.json().catch(() => ({}));
    if (resposta.status === 404) throw new Error("O servidor de vídeos está em atualização.");
    if (resposta.status === 429) throw new Error(erro.detail || "Consultas limitadas. Tente mais tarde.");
    throw new Error(typeof erro.detail === "string" ? erro.detail : "A plataforma não liberou o arquivo.");
  }
  return resposta;
}

function aviso(erro) {
  $("#video-status").textContent = erro instanceof TypeError || erro.name === "TimeoutError"
    ? "O servidor de vídeo não respondeu. Tente novamente em instantes." : erro.message;
  $("#video-repetir").hidden = false;
  $("#video-local").hidden = !API;
}

export function mostrarVideo(video) {
  fecharVideo();
  sessao = new AbortController();
  const { signal } = sessao;
  const opcoes = $("#video-versoes");
  const baixar = $("#video-baixar");
  const status = $("#video-status");
  const repetir = $("#video-repetir");
  const local = $("#video-local");
  const ajuda = $(".video-ajuda");
  ajuda.textContent = "MP4 com áudio";
  const transferir = $("#video-transferir");
  const preferencia = $("#video-preferencia");
  preferencia.value = "";
  const atualizarLink = () => {
    const url = new URL("http://127.0.0.1:8764/");
    url.searchParams.set("url", video.url);
    if (preferencia.value) url.searchParams.set("qualidade", preferencia.value);
    transferir.href = url.href;
  };
  atualizarLink();
  preferencia.onchange = atualizarLink;
  const copiar = $("#video-compartilhar");
  const compartilhar = typeof navigator.share === "function" && matchMedia("(pointer: coarse)").matches;
  copiar.textContent = compartilhar ? "Compartilhar link do vídeo" : "Copiar link do vídeo";
  copiar.onclick = async () => {
    try {
      if (compartilhar) await navigator.share({ url: video.url });
      else {
        await navigator.clipboard.writeText(video.url);
        if (!signal.aborted) copiar.textContent = "Link copiado";
      }
    } catch (erro) {
      if (erro.name !== "AbortError" && !signal.aborted) status.textContent = "Copie o link no campo de busca.";
    }
  };
  opcoes.replaceChildren();
  opcoes.disabled = false;
  baixar.hidden = repetir.hidden = local.hidden = true;
  baixar.disabled = false;
  baixar.onclick = null;
  opcoes.onchange = null;
  repetir.onclick = () => mostrarVideo(video);
  titulo("Vídeo do " + video.nome, "");
  $("#video-titulo").focus({ preventScroll: true });
  $("#video-player").replaceChildren(h("iframe", {
    src: video.player, title: "Reproduzir no " + video.nome,
    referrerpolicy: "strict-origin-when-cross-origin", allowfullscreen: true,
    allow: "fullscreen; picture-in-picture; encrypted-media",
  }));
  Object.assign($("#video-original"), { href: video.url, textContent: "Abrir no " + video.nome + " ↗" });
  status.textContent = "Consultando resoluções e faixas de áudio…";
  let completo = false;
  fetch(video.meta + encodeURIComponent(video.url) + "&format=json", { signal })
    .then((r) => r.json()).then((info) => {
      if (!signal.aborted && !completo && info.title) titulo(info.title, info.author_name);
    }).catch(() => { /* o player continua independente dos metadados */ });

  async function consultar() {
    const resposta = await requisitar("", { url: video.url }, signal, 100000);
    const dados = await resposta.json();
    if (signal.aborted) return;
    completo = true;
    titulo(dados.titulo, dados.autor, dados.duracao);
    const disponiveis = dados.versoes.filter((v) => v.disponivel);
    ajuda.textContent = disponiveis.length ? "MP4 com áudio · Escolha uma resolução" : "Nenhum MP4 dentro do limite";
    const preferida = disponiveis.find((v) => v.resolucao === video.preferencia);
    for (const v of dados.versoes) {
      const detalhes = [v.codec, v.fps && v.fps + " fps", v.idioma].filter(Boolean).join(" · ");
      const tamanho = v.bytes ? formatarBytes(v.bytes) : "Tamanho variável";
      opcoes.append(h("label", { class: "video-versao" },
        h("input", { type: "radio", name: "resolucao", value: v.resolucao,
          disabled: !v.disponivel, checked: v === (preferida ?? disponiveis[0]) }),
        h("strong", {}, v.resolucao + "p"), h("small", {}, detalhes),
        h("span", {}, tamanho, !v.disponivel && h("small", {}, "Acima do limite")),
      ));
    }
    const excede = disponiveis.length !== dados.versoes.length;
    local.hidden = !excede || !API;
    status.textContent = excede ? "Limite por vídeo neste servidor · " + formatarBytes(dados.limite) : "";
    if (!disponiveis.length) return;
    if (video.preferencia && !preferida) {
      status.textContent = video.preferencia + "p indisponível. Confira a opção selecionada antes de baixar.";
    }
    const escolha = () => Number($("input:checked", opcoes).value);
    const atualizar = () => { $("span", baixar).textContent = "Baixar MP4 · " + escolha() + "p"; };
    atualizar();
    opcoes.onchange = atualizar;
    baixar.hidden = false;
    baixar.onclick = async () => {
      const resolucao = escolha();
      baixar.disabled = opcoes.disabled = true;
      repetir.hidden = true;
      status.textContent = "Preparando vídeo com áudio…";
      try {
        const r = await requisitar("/baixar", { url: video.url, resolucao }, signal, 200000);
        if (!r.headers.get("Content-Type")?.startsWith("video/mp4")) throw new Error("O servidor não enviou um MP4.");
        status.textContent = "Recebendo o arquivo…";
        const arquivo = await r.blob();
        if (signal.aborted) return;
        if (!arquivo.size) throw new Error("O arquivo veio vazio.");
        if (ultimoArquivo) URL.revokeObjectURL(ultimoArquivo);
        const url = URL.createObjectURL(arquivo);
        ultimoArquivo = url;
        const nome = dados.titulo.replace(/[^\p{L}\p{N} _-]+/gu, "").slice(0, 100) || "Garimpo";
        const link = h("a", { href: url, download: nome + "-" + resolucao + "p.mp4" }, "Salvar MP4 novamente");
        status.replaceChildren("MP4 pronto · " + formatarBytes(arquivo.size) + " · ", link);
        link.click();
        const liberar = () => URL.revokeObjectURL(url);

        opcoes.addEventListener("change", () => { liberar(); status.textContent = ""; }, { once: true, signal });
      } catch (erro) {
        if (!signal.aborted) aviso(erro);
      } finally {
        if (!signal.aborted) baixar.disabled = opcoes.disabled = false;
      }
    };
  }
  consultar().catch((erro) => {
    if (!signal.aborted) {
      ajuda.textContent = "Apenas prévia · Sem resoluções confirmadas";
      aviso(erro);
    }
  });
}
