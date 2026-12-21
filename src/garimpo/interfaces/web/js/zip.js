/* Zip mínimo, sem compressão: foto, vídeo e PDF já vêm comprimidos. */

const TABELA = Uint32Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c;
});

function crc32(bytes) {
  let c = 0xffffffff;
  for (const b of bytes) c = TABELA[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** Escreve pares [tamanho, valor] em little-endian. */
function campos(...pares) {
  const total = pares.reduce((soma, [n]) => soma + n, 0);
  const vista = new DataView(new ArrayBuffer(total));
  let i = 0;
  for (const [n, valor] of pares) {
    if (n === 2) vista.setUint16(i, valor, true); else vista.setUint32(i, valor, true);
    i += n;
  }
  return new Uint8Array(vista.buffer);
}

export function criarZip(arquivos) {
  const agora = new Date();
  const hora = (agora.getHours() << 11) | (agora.getMinutes() << 5) | (agora.getSeconds() >> 1);
  const data = ((agora.getFullYear() - 1980) << 9) | ((agora.getMonth() + 1) << 5) | agora.getDate();
  const partes = [];
  const indice = [];
  let posicao = 0;
  for (const { nome, bytes } of arquivos) {
    const nomeUtf8 = new TextEncoder().encode(nome);
    // versão, nomes em UTF-8, sem compressão, data, soma, tamanhos
    const comum = [[2, 20], [2, 0x0800], [2, 0], [2, hora], [2, data], [4, crc32(bytes)], [4, bytes.length], [4, bytes.length], [2, nomeUtf8.length], [2, 0]];
    const cabecalho = campos([4, 0x04034b50], ...comum);
    partes.push(cabecalho, nomeUtf8, bytes);
    indice.push(campos([4, 0x02014b50], [2, 20], ...comum, [2, 0], [2, 0], [2, 0], [4, 0], [4, posicao]), nomeUtf8);
    posicao += cabecalho.length + nomeUtf8.length + bytes.length;
  }
  const tamanhoIndice = indice.reduce((soma, p) => soma + p.length, 0);
  const fim = campos([4, 0x06054b50], [2, 0], [2, 0], [2, arquivos.length], [2, arquivos.length], [4, tamanhoIndice], [4, posicao], [2, 0]);
  return new Blob([...partes, ...indice, fim], { type: "application/zip" });
}
