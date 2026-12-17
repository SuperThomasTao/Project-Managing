import fs from 'node:fs';
import path from 'node:path';

const D = 'D:\\My File\\Cursor Project\\Job\\LD_RG4F1\\Mail Archive\\contact';
function parse(line) {
  const out = [];
  let cur = '';
  let inQ = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (inQ) {
      if (ch === '"') {
        if (line[i + 1] === '"') { cur += '"'; i++; } else inQ = false;
      } else cur += ch;
    } else if (ch === '"') inQ = true;
    else if (ch === ',') { out.push(cur); cur = ''; }
    else cur += ch;
  }
  out.push(cur);
  return out.map((s) => s.trim());
}

const files = ['RG4F1_import_gbk_clean.csv', 'CAE.csv', '常熟.csv'];
const sets = {};
for (const f of files) {
  const t = new TextDecoder('gbk').decode(fs.readFileSync(path.join(D, f))).replace(/^\uFEFF/, '');
  const lines = t.split(/\r?\n/).filter((x) => x.trim());
  const mails = lines.slice(1).map((l) => parse(l)[1].toLowerCase()).filter((x) => x.includes('@'));
  sets[f] = new Set(mails);
  console.log(f, 'rows', mails.length, 'unique', sets[f].size);
}

const [a, b, c] = files.map((f) => [...sets[f]]);
const inter = (x, y) => x.filter((e) => sets[y].has(e));
console.log('RG4F1 ∩ CAE   :', inter(a, 'CAE.csv').length, inter(a, 'CAE.csv').slice(0, 10));
console.log('RG4F1 ∩ 常熟  :', inter(a, '常熟.csv').length, inter(a, '常熟.csv').slice(0, 10));
console.log('CAE ∩ 常熟    :', inter(b, '常熟.csv').length, inter(b, '常熟.csv').slice(0, 10));
console.log('union         :', new Set([...a, ...b, ...c]).size);
