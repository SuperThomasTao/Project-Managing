#!/usr/bin/env node
// 火山方舟突发保护(RequestBurstTooFast)预热脚本。
// Codex 每次开场就是两万多 token 的 prompt，直接发送会被判为流量突增而返回 429。
// 本脚本用几何递增的小请求把窗口"喂热"，之后大请求即可通过。
// 用法: node ark-warmup.js [目标字符数，默认 60000]

const fs = require('node:fs');
const path = require('node:path');

const authPath = path.join(process.env.USERPROFILE, '.codex', 'auth.json');
const key = JSON.parse(fs.readFileSync(authPath, 'utf8')).OPENAI_API_KEY;
const model = process.argv[3] || 'doubao-seed-2-2-turbo-261215';
const targetChars = Number(process.argv[2] || 60000);
const ENDPOINT = 'https://ark.cn-beijing.volces.com/api/v3/responses';
const FILLER = '重复的预热填充文本用于让请求体积平稳增长。';

async function send(chars) {
  const input = FILLER.repeat(Math.ceil(chars / FILLER.length) + 1).slice(0, chars);
  const t0 = Date.now();
  const res = await fetch(ENDPOINT, {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, input, max_output_tokens: 8 }),
  });
  const text = await res.text();
  let detail;
  if (res.status === 200) {
    detail = 'in=' + JSON.parse(text).usage.input_tokens;
  } else {
    try { detail = JSON.parse(text).error.code; } catch { detail = text.slice(0, 100); }
  }
  return { status: res.status, detail, ms: Date.now() - t0 };
}

(async () => {
  let chars = 200;
  let blocked = false;
  while (chars <= targetChars) {
    const r = await send(chars);
    console.log(`warmup chars=${String(chars).padStart(6)} status=${r.status} ${r.detail} (${r.ms}ms)`);
    if (r.status !== 200) {
      blocked = true;
      break;
    }
    chars = Math.ceil(chars * 2.2);
    await new Promise(res => setTimeout(res, 1200));
  }
  if (blocked) {
    console.error('预热在某个体积被拒：方舟当前限流比预期更紧，稍等再试或到控制台申请提额。');
    process.exit(1);
  }
  console.log('预热完成，可以跑 codex 了。');
})();
