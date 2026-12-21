/* Estado da tela e regras de filtro e qualidade.
 *
 * As regras espelham garimpo/nucleo/qualidade.py:
 *   1. o filtro descarta só as versões que *sabidamente* não passam;
 *   2. item sem nenhuma versão válida some da grade;
 *   3. a qualidade escolhe entre as válidas, ordenadas da menor para a maior. */

const ouvintes = new Set();
const FILTROS = { categoria: "", formato: "", minLargura: 0, ordem: "pagina" };

export const estado = {
  resultado: null,
  itens: [],                   // item da API + { indice, proporcao, semPrevia, escolha }
  porId: new Map(),
  selecao: new Set(),
  filtros: { ...FILTROS },
  qualidade: "max",
  ancora: null,                // último item clicado (Shift+clique seleciona o intervalo)
};

/** Avisa quem está ouvindo. `motivo`: "filtros", "qualidade", "medidas" ou "selecao". */
export const emitir = (motivo) => ouvintes.forEach((ouvinte) => ouvinte(motivo));
export const ouvir = (ouvinte) => ouvintes.add(ouvinte);

export function carregarResultado(resultado) {
  estado.resultado = resultado;
  estado.itens = resultado.itens.map((item, indice) => ({
    ...item, indice, proporcao: proporcaoDeclarada(item), semPrevia: false, escolha: null,
  }));
  estado.porId = new Map(estado.itens.map((item) => [item.id, item]));
  estado.selecao.clear();
  estado.filtros = { ...FILTROS };
  estado.ancora = null;
}

function proporcaoDeclarada(item) {
  const v = item.variantes.findLast((x) => x.largura && x.altura);
  return v ? v.largura / v.altura : null;
}

/* ---------------------------------------------------------------- regras */

function versaoPassa(item, v) {
  const { categoria, formato, minLargura } = estado.filtros;
  if (categoria && item.categoria !== categoria) return false;
  if (formato && v.formato && v.formato !== formato) return false;
  return item.categoria !== "imagem" || v.largura == null || v.largura >= minLargura;
}

export const versoesValidas = (item) =>
  item.variantes.map((_, i) => i).filter((i) => versaoPassa(item, item.variantes[i]));

/** Índice da versão que vai para o download: a escolhida no visor ou a da qualidade geral. */
export function indiceEscolhido(item) {
  const validas = versoesValidas(item);
  if (validas.includes(item.escolha)) return item.escolha;
  if (!validas.length) return item.variantes.length - 1;
  if (estado.qualidade === "min") return validas[0];
  if (estado.qualidade === "media") return validas[(validas.length - 1) >> 1];
  return validas.at(-1);
}
export const versaoEscolhida = (item) => item.variantes[indiceEscolhido(item)];

/** Endereço de uma imagem que represente o item na grade, ou null. */
export function previaDe(item) {
  if (item.categoria !== "imagem") return item.previa;
  // a menor versão que ainda fica nítida na coluna
  const v = item.variantes.find((x) => x.largura >= 480) ?? item.variantes.at(-1);
  return v.previa ?? v.url;
}

function peso(item) {
  const v = item.variantes.at(-1);
  if (v.largura) return v.largura * (v.altura ?? v.largura * 0.66);
  return v.bytes ?? -1;
}

/** Itens que passam no filtro, na ordem pedida. Sem medida conhecida vai para o fim. */
export function visiveis() {
  const lista = estado.itens.filter((item) => versoesValidas(item).length);
  const { ordem } = estado.filtros;
  if (ordem === "pagina") return lista;
  const sentido = ordem === "maior" ? -1 : 1;
  return lista.sort((a, b) => {
    const [x, y] = [peso(a), peso(b)];
    if (x < 0 || y < 0) return (x < 0) - (y < 0) || a.indice - b.indice;
    return (x - y) * sentido || a.indice - b.indice;
  });
}

export const selecionados = () => visiveis().filter((item) => estado.selecao.has(item.id));

export function limparFiltros() {
  estado.filtros = { ...FILTROS };
  emitir("filtros");
}

/* ---------------------------------------------------------------- tamanho */

// bytes por pixel típicos da web: só para dar ordem de grandeza
const BYTES_POR_PIXEL = { jpg: 0.2, webp: 0.13, avif: 0.09, png: 0.8, gif: 0.5, bmp: 3, tiff: 2 };

/** Tamanho em bytes: exato, estimado (imagem com medida) ou null. */
export function tamanhoDe(v) {
  if (v.bytes) return { bytes: v.bytes, exato: true };
  const porPixel = BYTES_POR_PIXEL[v.formato];
  if (!v.largura || !porPixel) return null;
  return { bytes: Math.max(800, v.largura * (v.altura ?? v.largura * 0.66) * porPixel), exato: false };
}
