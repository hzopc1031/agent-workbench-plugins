// Fixed QR version 10-L, byte mode, mask 0. Large enough for the official binding URL.
const version = 10;
const size = 57;
const dataCapacity = 274;
const blockLengths = [68, 68, 69, 69];
const ecLength = 18;

function multiply(a, b) {
  let product = 0;
  for (; b; b >>= 1) {
    if (b & 1) product ^= a;
    a = (a << 1) ^ (a & 128 ? 0x11d : 0);
  }
  return product;
}

function parity(bytes) {
  let divisor = [1], root = 1;
  for (let i = 0; i < ecLength; i++, root = multiply(root, 2)) {
    const polynomial = Array(divisor.length + 1).fill(0);
    divisor.forEach((coefficient, j) => {
      polynomial[j] ^= coefficient;
      polynomial[j + 1] ^= multiply(coefficient, root);
    });
    divisor = polynomial;
  }
  const result = [...bytes, ...Array(ecLength).fill(0)];
  for (let i = 0; i < bytes.length; i++) {
    const lead = result[i];
    divisor.forEach((coefficient, j) => { result[i + j] ^= multiply(coefficient, lead); });
  }
  return result.slice(-ecLength);
}

function codewords(value) {
  const payload = Buffer.from(value, 'utf8');
  if (payload.length > 271) throw Error('微信绑定内容超出二维码容量');
  const bits = [];
  const append = (value, count) => {
    for (let i = count - 1; i >= 0; i--) bits.push((value >> i) & 1);
  };
  append(4, 4);
  append(payload.length, 16);
  for (const byte of payload) append(byte, 8);
  append(0, Math.min(4, dataCapacity * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(bits.slice(i,i+8).reduce((a, b) => a * 2 + b, 0));
  for (let pad = 0; data.length < dataCapacity; pad++) data.push(pad % 2 === 0 ? 236 : 17);
  let offset = 0;
  const blocks = blockLengths.map(length => {
    const block = data.slice(offset, offset + length);
    offset += length;
    return block;
  });
  const ecc = blocks.map(parity), interleaved = [];
  for (let i = 0; i < Math.max(...blockLengths); i++) for (const block of blocks)
    if (i < block.length) interleaved.push(block[i]);
  for (let i = 0; i < ecLength; i++) for (const block of ecc) interleaved.push(block[i]);
  return interleaved;
}

const bch = (value, degree, polynomial) => {
  let word = value << degree;
  for (let i = 31 - Math.clz32(word); i >= degree; i--)
    if ((word >>> i) & 1) word ^= polynomial << (i - degree);
  return (value << degree) | word;
};
const bit = (value, i) => Boolean((value >>> i) & 1);

export function qrMatrix(value) {
  const words = codewords(value);
  const cells = Array.from({ length: size }, () => Array(size).fill(null));
  const set = (x, y, v) => { if (x >= 0 && y >= 0 && x < size && y < size) cells[y][x] = v; };
  for (let i = 0; i < size; i++) {
    set(6, i, i % 2 === 0);
    set(i, 6, i % 2 === 0);
  }
  for (const [x,y] of [[3,3],[size-4,3],[3,size-4]]) {
    for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
      const ring = Math.max(Math.abs(dx), Math.abs(dy));
      set(x + dx, y + dy, ring !== 2 && ring !== 4);
    }
  }
  for (const y of [6,28,50]) for (const x of [6,28,50]) {
    if (x === 6 && y <= 6 || x === 50 && y === 6 || x === 6 && y === 50) continue;
    for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++)
      set(x+dx, y+dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
  }
  const format = bch(8, 10, 0x537) ^ 0x5412;
  for (let i = 0; i <= 5; i++) set(8,i,bit(format,i));
  set(8,7,bit(format,6));
  set(8,8,bit(format,7));
  set(7,8,bit(format,8));
  for (let i = 9; i < 15; i++) set(14-i,8,bit(format,i));
  for (let i = 0; i < 8; i++) set(size-1-i,8,bit(format,i));
  for (let i = 8; i < 15; i++) set(8,size-15+i,bit(format,i));
  set(8,size-8,true);
  const tag = bch(version, 12, 0x1f25);
  for (let i = 0; i < 18; i++) {
    const a = size - 11 + i % 3, b = Math.floor(i / 3);
    set(a,b,bit(tag,i));
    set(b,a,bit(tag,i));
  }
  let position = 0;
  for (let right = size-1; right > 0; right -= 2) {
    if (right === 6) right--;
    const upwards = ((right + 1) & 2) === 0;
    for (let i = 0; i < size; i++) {
      const y = upwards ? size - 1 - i : i;
      for (let x = right; x >= right-1; x--) {
        if (cells[y][x] !== null) continue;
        const value = bit(words[position >> 3], 7 - position % 8);
        set(x, y, value !== ((x+y)%2 === 0));
        position++;
      }
    }
  }
  if (position !== words.length * 8) throw Error('二维码数据长度校验失败');
  return cells;
}

export function qrSvg(value) {
  const cells = qrMatrix(value);
  const pixels = cells.flatMap((row,y) => row.flatMap((dark,x) => dark ? ['M'+(x+4)+' '+(y+4)+'h1v1h-1z'] : []));
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 65 65" width="390" height="390" shape-rendering="crispEdges"><path fill="white" d="M0 0h65v65H0z"/><path d="' + pixels.join('') + '"/></svg>\n';
}
