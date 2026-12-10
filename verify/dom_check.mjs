// 页面级渲染核对：加载 vite 真实打包产物，mock fetch，模拟用户点选工况。
// 运行：node verify/dom_check.mjs （需先在 frontend 执行 npm run build）
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { fileURLToPath } from "node:url";
import path from "node:path";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const { JSDOM } = await import(
  pathToFileURL(path.join(repoRoot, "frontend", "node_modules", "jsdom", "lib", "api.js")).href
);
const distDir = path.join(repoRoot, "frontend", "dist");
const html = readFileSync(path.join(distDir, "index.html"), "utf8");
const jsRel = html.match(/assets\/([^"]+\.js)/)[1];
const jsCode = readFileSync(path.join(distDir, "assets", jsRel), "utf8");

const hotSolve = {
  工况编号: "cfl_hot", 工况标题: "稳定比烫手", 总通过: false,
  稳定比: 1.64, 稳定比通过: false, 轮廓炸态: true, 旁路请求: false,
  能量漂移: 2e44, 能量通过: false, 最大对照误差: 3e19, 对照通过: false,
  耗时毫秒: 22.0, 耗时通过: true, 记录时间: "2026-12-10T16:07:32",
  摘要: "工况「稳定比烫手」未齐；稳定比红；轮廓已炸",
  位移抽样: [{ 序号: 0, 位移: 0 }, { 序号: 1, 位移: -7.3e18 }, { 序号: 2, 位移: 3.4e19 }],
};
const safeSolve = {
  工况编号: "sine_safe", 工况标题: "正弦安全弦", 总通过: true,
  稳定比: 0.324, 稳定比通过: true, 轮廓炸态: false, 旁路请求: false,
  能量漂移: 0.0036, 能量通过: true, 最大对照误差: 0.00047, 对照通过: true,
  耗时毫秒: 1.2, 耗时通过: true, 记录时间: "2026-12-10T16:07:34",
  摘要: "工况「正弦安全弦」四门同过",
  位移抽样: [{ 序号: 0, 位移: 0 }, { 序号: 1, 位移: 0.024 }],
};
const gates = (s) => ({
  进程异常: { 通过: true },
  稳定比: { 通过: s.稳定比通过, 轮廓炸态: s.轮廓炸态, 旁路请求: false },
  能量漂移: { 通过: s.能量通过 },
  对照误差: { 通过: s.对照通过 },
  求解耗时: { 通过: true, 实际毫秒: s.耗时毫秒, 上限毫秒: 15000 },
  内存安检: { 通过: false, 实际: "未跑" },
  安检耗时: { 通过: false },
});
const pkg = (s) => s.稳定比通过 && s.能量通过 && s.对照通过;
const view = (s) => ({ 工况编号: s.工况编号, 最近求解: s, 最近安检: null, 门闩: gates(s), 整包通过: pkg(s) });

const dom = new JSDOM(html, { runScripts: "outside-only", pretendToBeVisual: true, url: "http://localhost/" });
const { window } = dom;
global.window = window; global.document = window.document;
window.HTMLElement.prototype.scrollIntoView = () => {};

window.fetch = async (url, opts) => {
  const u = String(url);
  let body;
  if (u.endsWith("/api/status")) {
    body = { 求解次数: 3, 安检次数: 1, 演练次数: 2, 进程异常: 0, 普通二进制就绪: true, 净化二进制就绪: true };
  } else if (u.endsWith("/api/catalog")) {
    body = { 工况: [{ 编号: "sine_safe", 标题: "正弦安全弦", 边界: "两端固定", 说明: "安全" }, { 编号: "cfl_hot", 标题: "稳定比烫手", 边界: "两端固定", 说明: "烫手" }], 演练: [] };
  } else if (u.endsWith("/api/cases/state")) {
    body = { 工况: { sine_safe: view(safeSolve), cfl_hot: view(hotSolve) }, 班次: {} };
  } else if (u.includes("/api/last")) {
    body = view(u.includes("cfl_hot") ? hotSolve : safeSolve);
  } else if (u.includes("/records")) {
    body = { 记录: [u.includes("cfl_hot") ? hotSolve : safeSolve], 条数: 1 };
  } else if (u.endsWith("/api/export")) {
    body = { 文本: u.includes("cfl_hot") ? "轮廓已炸稳定比诚实红" : "烫手稳定比诚实红、安全弦稳定比绿", 整包通过: !u.includes("cfl_hot") };
  } else if (u.endsWith("/api/solve")) {
    const id = JSON.parse(opts.body).编号;
    body = { 结果: id === "cfl_hot" ? hotSolve : safeSolve, 门闩: gates(id === "cfl_hot" ? hotSolve : safeSolve), 整包通过: id !== "cfl_hot" };
  } else {
    body = {};
  }
  return { ok: true, json: async () => body };
};

const errors = [];
window.addEventListener("error", (e) => errors.push("error: " + e.message));
window.addEventListener("unhandledrejection", (e) => errors.push("rej: " + (e.reason?.message || e.reason)));
window.eval(jsCode);

await new Promise((r) => setTimeout(r, 100));
const q = (sel) => window.document.querySelector(sel);
const qa = (sel) => [...window.document.querySelectorAll(sel)];
const text = () => window.document.body.textContent;
let pass = 0, fail = 0;
const check = (name, cond) => { cond ? pass++ : fail++; console.log(`[${cond ? "PASS" : "FAIL"}] ${name}`); };

// 默认安全弦
check("默认渲染安全弦标题", text().includes("正弦安全弦"));
check("安全弦整包徽标为通过", !!q(".pkg-ok") && text().includes("整包通过"));
const caseButtons = qa(".case-list button");
check("弦册有两个工况按钮", caseButtons.length === 2);
check("弦册灯点标注红/绿", text().includes("●红") && text().includes("●绿"));

// 点选烫手
caseButtons.find((b) => b.textContent.includes("稳定比烫手")).click();
await new Promise((r) => setTimeout(r, 100));
check("点选后标题切到烫手", text().includes("稳定比烫手"));
check("炸态弦床样式出现", !!q(".stage-blown"));
check("炸态提示含诚实红", text().includes("轮廓已炸") && text().includes("诚实红"));
check("烫手整包徽标为不通过", !!q(".pkg-bad") && text().includes("不通过"));
const meters = qa(".meter");
const cflMeter = meters[0];
check("稳定比表头灯为红(class bad)", cflMeter.className.includes("bad"));
check("稳定比显示 1.6400", cflMeter.textContent.includes("1.6400"));
check("可核记录列表渲染", qa(".record-list li").length >= 1);
check("记录条目红边(r-bad)", !!q(".record-list li.r-bad"));
check("无运行时报错", errors.length === 0);

console.log(`\nDOM 核对合计 ${pass + fail} 项，失败 ${fail} 项`);
process.exit(fail ? 1 : 0);
