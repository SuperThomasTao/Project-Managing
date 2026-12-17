import fs from 'node:fs';

const h = fs.readFileSync('d:\\My File\\Cursor Project\\Project Managing\\contact-picker\\通讯录速查.html', 'utf8');
const m = h.match(/const DATA = (\[[\s\S]*?\]);/);
console.log('文件大小:', (Buffer.byteLength(h, 'utf8') / 1024).toFixed(1) + ' KB');
console.log('has DATA:', !!m);
console.log('记录数:', m ? JSON.parse(m[1]).length : 0);
console.log('占位符残留:', h.includes('__DATA__') || h.includes('__TOTAL__') || h.includes('__BUILT__'));
console.log('has alias field:', h.includes('_x:'));
console.log('Tab handler:', h.includes('key === \'Tab\''));
console.log('copyTray:', h.includes('copyTray'));
