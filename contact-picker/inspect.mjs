import fs from 'node:fs';
import path from 'node:path';

const SRC = 'D:\\My File\\Cursor Project\\Job\\LD_RG4F1\\Mail Archive\\contact';
const files = ['RG4F1_import_gbk_clean.csv', 'CAE.csv', '常熟.csv'];

for (const f of files) {
  const buf = fs.readFileSync(path.join(SRC, f));
  const text = new TextDecoder('gbk').decode(buf);
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/).filter((l) => l.trim() !== '');
  console.log('='.repeat(60));
  console.log(f, '| bytes:', buf.length, '| lines:', lines.length);
  console.log('--- first 6 lines ---');
  console.log(lines.slice(0, 6).join('\n'));
  console.log('--- last 2 lines ---');
  console.log(lines.slice(-2).join('\n'));
  const q = lines.filter((l) => (l.match(/"/g) || []).length % 2 !== 0).length;
  console.log('--- unbalanced-quote lines:', q);
}
