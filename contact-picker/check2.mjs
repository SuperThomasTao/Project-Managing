import fs from 'node:fs';
import path from 'node:path';

const D = 'D:\\My File\\Cursor Project\\Job\\LD_RG4F1\\Mail Archive\\contact';
function parse(line) {
  const out = []; let cur = ''; let inQ = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (inQ) { if (ch === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else inQ = false; } else cur += ch; }
    else if (ch === '"') inQ = true;
    else if (ch === ',') { out.push(cur); cur = ''; }
    else cur += ch;
  }
  out.push(cur);
  return out.map((s) => s.trim());
}

function rows(f, nameCol = 0, mailCol = 1, deptCol = 2) {
  const t = new TextDecoder('gbk').decode(fs.readFileSync(path.join(D, f))).replace(/^\uFEFF/, '');
  return t.split(/\r?\n/).filter((x) => x.trim()).slice(1).map((l) => {
    const c = parse(l);
    return { name: c[nameCol], email: (c[mailCol] || '').toLowerCase(), dept: c[deptCol] || '' };
  }).filter((r) => r.email.includes('@'));
}

const rg = rows('RG4F1_import_gbk_clean.csv');
const cae = rows('CAE.csv');
const cs = rows('常熟.csv');
const byMail = new Map();
for (const r of [...rg, ...cae, ...cs]) {
  if (!byMail.has(r.email)) byMail.set(r.email, []);
  byMail.get(r.email).push(r);
}

const target = ['meng_chen@launchdesign.com.cn', 'lu_yangjie@launchdesign.com.cn', 'zhu_xiaonan@launchdesign.com.cn', 'lu_tengfei@launchdesign.com.cn', 'zhou_fusheng@launchdesign.com.cn', 'zhang_fengting@launchdesign.com.cn', 'li_jia@launchdesign.com.cn', 'he_jianzhuo@launchdesign.com.cn', 'gui_jianghao@launchdesign.com.cn'];

for (const m of target) {
  console.log(m);
  for (const r of byMail.get(m)) console.log('   ', JSON.stringify(r));
}

const noDept = rg.filter((r) => !r.dept).length;
console.log('\nRG4F1 无 Categories:', noDept, '/', rg.length);
