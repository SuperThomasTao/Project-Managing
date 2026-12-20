---
name: frontend-artifact-guide
description: >-
  当需要在无 npm/pnpm/Vite/Tailwind CLI、无构建步骤的环境中交付可双击打开的单文件 HTML 前端 artifact 时使用；适合原型、演示、离线小工具与提炼自 shadcn 设计语言的静态页面。不用于需要组件库工程化、路由/状态/测试体系、多文件长期维护或正式设计系统的项目；这类需求应走常规前端工程并直接使用 shadcn 官方源码与 CLI。
---

# 零依赖前端 artifact 指南

## 1. 定位
- 不依赖 npm/pnpm/Vite/Tailwind CLI，不跑构建；交付物以单个 `.html` 为主，双击即可在浏览器打开。
- CSS 全部内联在 `<style>`，少量交互内联在 `<script>`；可用 CDN 引入 React，但离线、文件协议和长期可保存场景优先纯原生 HTML/CSS/JS。
- 可复用 shadcn 的设计约定，不携带其 pnpm、tarball、CLI 或 40+ 组件运行时；视觉目标是克制、清晰、可访问。
- 外部字体、图片、脚本会受网络影响；要保证离线时，将资源内联或改用系统字体与原生元素。

## 2. 设计体系：HSL 变量
颜色一律写成 `hsl(var(--token))`；浅色为默认值，暗色只覆盖语义变量，不在组件里另写一套颜色。

```css
:root {
  --background: 0 0% 100%;
  --foreground: 222.2 84% 4.9%;
  --card: 0 0% 100%;
  --card-foreground: 222.2 84% 4.9%;
  --primary: 222.2 47.4% 11.2%;
  --primary-foreground: 210 40% 98%;
  --secondary: 210 40% 96.1%;
  --secondary-foreground: 222.2 47.4% 11.2%;
  --muted: 210 40% 96.1%;
  --muted-foreground: 215.4 16.3% 46.9%;
  --accent: 210 40% 96.1%;
  --accent-foreground: 222.2 47.4% 11.2%;
  --destructive: 0 84.2% 60.2%;
  --destructive-foreground: 210 40% 98%;
  --border: 214.3 31.8% 91.4%;
  --input: 214.3 31.8% 91.4%;
  --ring: 222.2 84% 4.9%;
  --radius: 0.5rem;
}
.dark {
  --background: 222.2 84% 4.9%;
  --foreground: 210 40% 98%;
  --card: 222.2 84% 4.9%;
  --card-foreground: 210 40% 98%;
  --primary: 210 40% 98%;
  --primary-foreground: 222.2 47.4% 11.2%;
  --secondary: 217.2 32.6% 17.5%;
  --secondary-foreground: 210 40% 98%;
  --muted: 217.2 32.6% 17.5%;
  --muted-foreground: 215 20.2% 65.1%;
  --accent: 217.2 32.6% 17.5%;
  --accent-foreground: 210 40% 98%;
  --destructive: 0 62.8% 30.6%;
  --destructive-foreground: 210 40% 98%;
  --border: 217.2 32.6% 17.5%;
  --input: 217.2 32.6% 17.5%;
  --ring: 212.7 26.8% 83.9%;
}
```

## 3. 六个最小组件
以下是复刻 shadcn 语义与密度的原生骨架，可直接复制到单个 HTML。

### 3.1 基础样式与 button / card / input / badge / tabs / dialog
```css
* { box-sizing: border-box; }
body { margin: 0; background: hsl(var(--background)); color: hsl(var(--foreground)); font: 14px/1.6 system-ui, -apple-system, "Segoe UI", sans-serif; }
h1,h2,h3 { line-height:1.25; margin:0 0 8px; font-weight:600; }
p { margin:0 0 12px; color:hsl(var(--muted-foreground)); }
.card { background:hsl(var(--card)); color:hsl(var(--card-foreground)); border:1px solid hsl(var(--border)); border-radius:var(--radius); padding:24px; }
.field { display:grid; gap:8px; }
.label { font-size:14px; font-weight:500; }
.input { width:100%; height:36px; padding:0 12px; color:inherit; background:transparent; border:1px solid hsl(var(--input)); border-radius:calc(var(--radius) - 2px); font-size:14px; }
.input:focus-visible, .btn:focus-visible, .tab:focus-visible { outline:2px solid hsl(var(--ring)); outline-offset:2px; }
.btn { display:inline-flex; align-items:center; justify-content:center; gap:8px; height:36px; padding:0 16px; border:1px solid transparent; border-radius:calc(var(--radius) - 2px); background:transparent; color:inherit; font-size:14px; font-weight:500; cursor:pointer; }
.btn:disabled { opacity:.5; pointer-events:none; }
.btn-primary { background:hsl(var(--primary)); color:hsl(var(--primary-foreground)); }
.btn-secondary { background:hsl(var(--secondary)); color:hsl(var(--secondary-foreground)); }
.btn-outline { border-color:hsl(var(--border)); background:hsl(var(--background)); }
.btn-ghost:hover { background:hsl(var(--accent)); color:hsl(var(--accent-foreground)); }
.btn-destructive { background:hsl(var(--destructive)); color:hsl(var(--destructive-foreground)); }
.btn-sm { height:32px; padding:0 12px; font-size:13px; }
.btn-lg { height:40px; padding:0 20px; }
.btn-icon { width:36px; padding:0; }
.badge { display:inline-flex; align-items:center; padding:2px 10px; border:1px solid transparent; border-radius:999px; background:hsl(var(--secondary)); color:hsl(var(--secondary-foreground)); font-size:12px; font-weight:500; }
.badge-outline { background:transparent; border-color:hsl(var(--border)); }
.badge-destructive { background:hsl(var(--destructive)); color:hsl(var(--destructive-foreground)); }
.tabs-list { display:flex; gap:4px; border-bottom:1px solid hsl(var(--border)); }
.tab { padding:8px 12px; border:0; border-bottom:2px solid transparent; background:none; color:hsl(var(--muted-foreground)); font-size:14px; cursor:pointer; }
.tab[aria-selected="true"] { color:hsl(var(--foreground)); border-bottom-color:hsl(var(--primary)); }
.tab-panel { padding-top:16px; }
dialog { width:calc(100% - 32px); max-width:420px; padding:24px; border:1px solid hsl(var(--border)); border-radius:var(--radius); background:hsl(var(--card)); color:hsl(var(--card-foreground)); }
dialog::backdrop { background:rgb(0 0 0 / .5); }
```

### 3.2 HTML 骨架
```html
<!-- button：variant 决定语义配色，size 决定密度 -->
<button class="btn btn-primary">保存</button>
<button class="btn btn-outline btn-sm">取消</button>
<button class="btn btn-ghost btn-icon" aria-label="设置">⚙</button>
<button class="btn btn-destructive btn-lg">删除</button>
<!-- card -->
<section class="card">
  <h3>项目概览</h3>
  <p>用真实数据说明当前状态。</p>
  <button class="btn btn-secondary btn-sm">查看详情</button>
</section>
<!-- input + label -->
<div class="field">
  <label class="label" for="email">邮箱</label>
  <input class="input" id="email" type="email" placeholder="you@example.com">
</div>
<!-- badge -->
<span class="badge">默认</span>
<span class="badge badge-outline">草稿</span>
<span class="badge badge-destructive">失败</span>
<!-- tabs -->
<div class="tabs" data-tabs>
  <div class="tabs-list" role="tablist" aria-label="项目视图">
    <button class="tab" role="tab" id="tab-overview" aria-controls="panel-overview" aria-selected="true">概览</button>
    <button class="tab" role="tab" id="tab-detail" aria-controls="panel-detail" aria-selected="false">详情</button>
  </div>
  <div class="tab-panel" role="tabpanel" id="panel-overview" aria-labelledby="tab-overview">概览内容</div>
  <div class="tab-panel" role="tabpanel" id="panel-detail" aria-labelledby="tab-detail" hidden>详情内容</div>
</div>
<!-- dialog：优先使用原生 <dialog> 与 showModal() -->
<button class="btn btn-primary" data-open="confirm-dialog">打开弹窗</button>
<dialog id="confirm-dialog" aria-labelledby="confirm-title">
  <h3 id="confirm-title">确认删除？</h3>
  <p>删除后可在回收站短暂恢复。</p>
  <button class="btn btn-outline" data-close>取消</button>
  <button class="btn btn-destructive" data-close>确认删除</button>
</dialog>
```

Tabs/dialog 行为控制在 20 行 JS 内：
```html
<script>
document.querySelectorAll('[data-tabs]').forEach(root => {
  const tabs = [...root.querySelectorAll('[role="tab"]')];
  const panels = [...root.querySelectorAll('[role="tabpanel"]')];
  tabs.forEach((tab, i) => tab.addEventListener('click', () => {
    tabs.forEach((t, j) => t.setAttribute('aria-selected', String(i === j)));
    panels.forEach((p, j) => { p.hidden = i !== j; });
  }));
});
document.querySelectorAll('[data-open]').forEach(btn => btn.addEventListener('click', () => document.getElementById(btn.dataset.open).showModal()));
document.querySelectorAll('[data-close]').forEach(btn => btn.addEventListener('click', () => btn.closest('dialog').close()));
</script>
```

## 4. 布局、排版与暗色模式
- 间距遵循 4px 栅格：`4 / 8 / 12 / 16 / 24 / 32 / 48 / 64`；同组元素用 8/12，卡片内边距常用 24，区块间距常用 32/48。
- 字号层级：12（辅助/Badge）、13（小按钮）、14（正文/表单/按钮）、16（强调正文）、18（小标题）、20/24（卡片/页面标题）、30/36（大型结果数字）；行高正文 1.6、标题 1.25。
- 圆角与边框：卡片用 `var(--radius)`，输入和按钮用 `calc(var(--radius) - 2px)`，Badge 或标签才用 999px；边框固定 1px `hsl(var(--border))`。
- 阴影只用于对话框、浮层等层级：`0 8px 24px rgb(0 0 0 / 12%)`；普通卡片优先用边框，不堆多层阴影。
- 布局优先 Flex/Grid + `gap`，内容最大宽度按场景取 960–1200px；表单和弹窗避免贴边，移动端留 16px。
- 暗色模式通过 `<html class="dark">` 触发；初始值读取 `localStorage.theme`，否则跟随 `prefers-color-scheme`，切换时更新 class 并持久化。

```html
<script>
(() => {
  const saved = localStorage.getItem('theme');
  const dark = saved ? saved === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.classList.toggle('dark', dark);
  window.toggleTheme = () => {
    const next = document.documentElement.classList.toggle('dark');
    localStorage.setItem('theme', next ? 'dark' : 'light');
  };
})();
</script>
```

## 5. 反 AI 味清单
- 不要默认“居中大标题 + 三个胶囊按钮 + 渐变光斑”的首页模板；先根据任务设计信息架构和真实操作。
- 禁止无意义蓝紫渐变、动态极光、网格光效；只有品牌场景且有明确层次时才使用低饱和、可降级的色彩。
- 禁止阴影堆砌、玻璃拟态滥用、所有元素悬浮上浮；静态界面以边框、间距和字重建立层级。
- 不要把所有按钮做成胶囊；圆角遵循 token，主操作每屏通常只有一个。
- 不要填充重复的 lorem ipsum、空泛口号和无数据卡片；使用真实字段、空状态、错误状态、加载态和可点击反馈。
- 不要忽略 `:focus-visible`、label 关联、键盘操作、`dialog` 的 Esc 关闭和颜色对比度。

## 6. 从 web-artifacts-builder 迁移
原 `web-artifacts-builder` 依赖 bash、pnpm、未锁版本的 shadcn tarball 与 40+ 组件，Windows 原生不可用，也存在未校验和未锁版本安装的供应链风险。本技能只提炼其设计约定：HSL 语义变量、variant/size 思路、紧凑密度、无障碍骨架和克制配色；不继承其安装脚本、tarball 来源或组件全集。
需要多文件工程、React/Radix 运行时、路由、数据请求、表单校验、表格、测试、版本锁定或持续维护时，另建标准前端工程，使用官方 shadcn 方式接入并审计依赖；不要把 pnpm 脚本临时移植成不可复现的 Windows 黑箱。一次性演示、离线报告和单文件小工具，才使用本技能。
