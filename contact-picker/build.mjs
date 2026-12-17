// 从三份 GBK CSV 生成一个自包含的通讯录速查页面
// 用法: node build.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { pinyin } from 'pinyin-pro';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const SRC_DIR = 'D:\\My File\\Cursor Project\\Job\\LD_RG4F1\\Mail Archive\\contact';
const SOURCES = [
  { file: 'RG4F1_import_gbk_clean.csv', name: '邮件归档', nameCol: 'First Name', mailCol: 'E-mail Address', deptCol: 'Categories' },
  { file: 'CAE.csv', name: 'CAE', nameCol: '姓名', mailCol: '邮箱', deptCol: '部门' },
  { file: '常熟.csv', name: '常熟', nameCol: '姓名', mailCol: '邮箱', deptCol: '部门' },
];

const OUT_HTML = path.join(__dirname, '通讯录速查.html');

// ---------- CSV ----------
function parseCsvLine(line) {
  const out = [];
  let cur = '';
  let inQ = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (inQ) {
      if (ch === '"') {
        if (line[i + 1] === '"') { cur += '"'; i++; }
        else inQ = false;
      } else cur += ch;
    } else if (ch === '"') inQ = true;
    else if (ch === ',') { out.push(cur); cur = ''; }
    else cur += ch;
  }
  out.push(cur);
  return out.map((s) => s.trim());
}

function readSource(src) {
  const p = path.join(SRC_DIR, src.file);
  const text = new TextDecoder('gbk').decode(fs.readFileSync(p)).replace(/^\uFEFF/, '');
  const lines = text.split(/\r?\n/).filter((l) => l.trim() !== '');
  const header = parseCsvLine(lines[0]);
  const iName = header.indexOf(src.nameCol);
  const iMail = header.indexOf(src.mailCol);
  const iDept = header.indexOf(src.deptCol);
  if (iName < 0 || iMail < 0) throw new Error(`${src.file} 表头不匹配: ${header.join('|')}`);

  const rows = [];
  for (const line of lines.slice(1)) {
    const c = parseCsvLine(line);
    const name = (c[iName] || '').replace(/\[[^\]]*\]/g, '').replace(/\s+/g, ' ').trim();
    const email = (c[iMail] || '').toLowerCase();
    const dept = iDept >= 0 ? (c[iDept] || '').trim() : '';
    if (!email || !email.includes('@')) continue;
    rows.push({ name: name || email.split('@')[0], email, dept, src: src.name });
  }
  return rows;
}

// ---------- 拼音 ----------
const isCJK = (ch) => /[\u3400-\u9fff]/.test(ch);
const isLatin = (ch) => /[A-Za-z]/.test(ch);

// 作姓氏时读音与常用读音不同的字，避免首字母搜不到
const SURNAME_OVERRIDE = {
  曾: 'zeng', 单: 'shan', 解: 'xie', 仇: 'qiu', 查: 'zha', 乐: 'yue',
  缪: 'miao', 区: 'ou', 朴: 'piao', 折: 'she', 盖: 'ge', 秘: 'bi',
  员: 'yun', 种: 'chong', 覃: 'qin', 繁: 'po', 黑: 'he', 祭: 'zhai',
  尉: 'yu', 长: 'zhang', 召: 'shao', 句: 'gou', 那: 'na', 幺: 'yao',
  薄: 'bo', 蕃: 'fan', 阚: 'kan', 隗: 'wei', 郇: 'xun',
};

function splitSyllables(name) {
  const out = []; // { kind:'cjk'|'latin', text, chars }
  let buf = '';
  for (const ch of name) {
    if (isCJK(ch)) {
      if (buf) { out.push({ kind: 'latin', text: buf }); buf = ''; }
      out.push({ kind: 'cjk', text: ch, py: pinyin(ch, { toneType: 'none' }).toLowerCase() });
    } else if (isLatin(ch)) {
      buf += ch;
    } else if (buf) {
      out.push({ kind: 'latin', text: buf });
      buf = '';
    }
  }
  if (buf) out.push({ kind: 'latin', text: buf });
  return out;
}

function toPinyinAndInitials(parts) {
  const words = [];
  for (const s of parts) {
    if (s.kind === 'cjk') words.push(s.py);
    else words.push(s.text.toLowerCase());
  }
  return {
    py: words.join(''),
    ini: words.map((w) => w[0] || '').join(''),
  };
}

function buildIndex(name) {
  const syls = splitSyllables(name);
  if (!syls.length) return { py: '', ini: '', altPy: '', altIni: '' };

  const first = toPinyinAndInitials(syls);

  // 首字是姓氏且有多音字覆盖时，额外生成一份"作姓读音"索引
  const head = syls[0];
  let altPy = '';
  let altIni = '';
  if (head.kind === 'cjk' && SURNAME_OVERRIDE[head.text] && SURNAME_OVERRIDE[head.text] !== head.py) {
    const patched = [{ kind: 'cjk', text: head.text, py: SURNAME_OVERRIDE[head.text] }, ...syls.slice(1)];
    const alt = toPinyinAndInitials(patched);
    altPy = alt.py;
    altIni = alt.ini;
  }

  return { py: first.py, ini: first.ini, altPy, altIni };
}

// ---------- 合并去重 ----------
const hasCJK = (s) => /[\u3400-\u9fff]/.test(s);

const merged = new Map();
for (const src of SOURCES) {
  for (const r of readSource(src)) {
    const key = r.email;
    if (!merged.has(key)) { merged.set(key, { ...r, alias: [] }); continue; }

    const prev = merged.get(key);
    // 部门取并集：CSV 之间有 9 人重复，往往一边有部门一边没有
    if (r.dept && !prev.dept) prev.dept = r.dept;
    else if (r.dept && prev.dept && !prev.dept.includes(r.dept) && !r.dept.includes(prev.dept)) {
      prev.dept += ' / ' + r.dept;
    }
    // 姓名优先保留中文写法，另一种写法留作搜索别名
    const prevCJK = hasCJK(prev.name);
    const nowCJK = hasCJK(r.name);
    if (!prevCJK && nowCJK) {
      if (prev.name !== r.name && !prev.alias.includes(prev.name)) prev.alias.push(prev.name);
      prev.name = r.name;
    } else if (prev.name !== r.name && !nowCJK && !prevCJK && prev.name.length < r.name.length) {
      if (!prev.alias.includes(prev.name)) prev.alias.push(prev.name);
      prev.name = r.name;
    } else if (prev.name !== r.name && !prev.alias.includes(r.name)) {
      prev.alias.push(r.name);
    }
  }
}

const domainCount = new Map();
for (const r of merged.values()) {
  const d = r.email.split('@')[1] || '';
  domainCount.set(d, (domainCount.get(d) || 0) + 1);
}

const ORG = {
  'launchdesign.com.cn': '龙创',
  'renault.com': '雷诺',
  'rntbci.com': '雷诺',
  'dacia.com': 'Dacia',
  'geely.com': '吉利',
  'valeo.com': '法雷奥',
  'hascovision.com': 'HASCO',
  'wh.hascovision.com': 'HASCO',
  'minthgroup.com': '敏实',
};

const records = [];
for (const r of merged.values()) {
  const domain = r.email.split('@')[1] || '';
  const idxMain = buildIndex(r.name);
  records.push({
    n: r.name,
    e: r.email,
    d: r.dept || '',
    o: ORG[domain] || domain,
    p: idxMain.py,
    i: idxMain.ini,
    a: idxMain.altPy,
    j: idxMain.altIni,
    x: r.alias.join(' '),
    s: r.src,
  });
}

records.sort((x, y) => x.n.localeCompare(y.n, 'zh-Hans-CN'));

// ---------- 输出 ----------
const template = fs.readFileSync(path.join(__dirname, 'template.html'), 'utf8');
const html = template
  .replace('/*__DATA__*/[]', JSON.stringify(records))
  .replace('__TOTAL__', String(records.length))
  .replace('__BUILT__', new Date().toISOString().slice(0, 10));

fs.writeFileSync(OUT_HTML, html, 'utf8');

// ---------- 统计 ----------
console.log('输出:', OUT_HTML);
console.log('记录数:', records.length, '| 大小:', (Buffer.byteLength(html, 'utf8') / 1024).toFixed(1) + ' KB');
console.log('来源:', [...SOURCES.map((s) => s.name + '=' + readSource(s).length)].join(', '));
console.log('无部门:', records.filter((r) => !r.d).length);
console.log('无拼音:', records.filter((r) => !r.p).length);
console.log('\nTop 域名:');
[...domainCount.entries()].sort((a, b) => b[1] - a[1]).slice(0, 20)
  .forEach(([d, c]) => console.log('  ', String(c).padStart(4), d));

// 抽样自检
console.log('\n抽样:');
for (const probe of ['曾', '张丰婷', '江凌', 'MA Lin', 'Jongkyo']) {
  const hit = records.filter((r) => r.n.includes(probe)).slice(0, 2);
  hit.forEach((r) => console.log('  ', r.n, '|', r.p, '|', r.i, '|', r.e));
}
