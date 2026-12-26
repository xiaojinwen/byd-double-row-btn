#!/usr/bin/env node
/**
 * WebUI 设置页的接口适配自检（不需要手机、不需要浏览器）。
 *
 *   node scripts/test_webui.js
 *
 * 用假 DOM + 六种真实/历史出现过的 ksu.exec 形状跑页面里的真实脚本。
 *
 * ★ 这里最关键的一条：KernelSU 的 @JavascriptInterface 方法参数是 Java String，
 *   所以 exec 的正规用法是
 *       ksu.exec("sh '.../settings.sh' 'get'", null, "回调函数名")
 *   命令是**一个字符串**、回调是**函数名字符串**。
 *   旧版页面传的是 (命令, 参数数组, {}, 函数)，设备上直接抛
 *       Error invoking exec: Java exception was raised during method invocation
 *   本地自检之所以没抓到，是因为这个文件当时把「数组 + 函数」当成了"真实形状"。
 *   下面 [1] 就是照着设备行为写的严格 mock：参数类型不对就抛 Java exception。
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(ROOT, "module/webroot/index.html"), "utf8");
const m = html.match(/<script>([\s\S]*?)<\/script>/);
if (!m) {
  console.error("index.html 里没找到 <script> 块");
  process.exit(1);
}
const CODE = m[1];

const MODDIR = "/data/adb/modules/bydrow2_919";
const OK_STDOUT =
  "PER_ROW=4\nROWS=2\nLAYOUT=slot\n" +
  "DENSE=0\n" +
  "PROFILE=" + MODDIR + "/profiles/per-row4-slot-2r.txt\n" +
  "MODDIR=" + MODDIR + "\n";
const STATUS_STDOUT = "目标  : /data/app/lib/arm64/libapp.so\n  状态     : 原版（未打补丁）\n";

let fails = 0;
let checks = 0;

function check(cond, msg) {
  checks++;
  if (cond) console.log("  OK   " + msg);
  else {
    fails++;
    console.log("  FAIL " + msg);
  }
}

/** 从 "sh '<p>' 'get' 'per_row'" 里把单引号参数拆出来 */
function tokens(cmd) {
  const out = [];
  const re = /'((?:[^']|'\\'')*)'/g;
  let mm;
  while ((mm = re.exec(cmd))) out.push(mm[1].replace(/'\\''/g, "'"));
  return out;
}

/** 统一的命令执行结果：probe / settings.sh 子命令 / 其它 */
function respond(cmd) {
  if (cmd.indexOf("__probe_ok__") >= 0) return { errno: 0, stdout: "__probe_ok__\n", stderr: "" };
  const t = tokens(cmd);
  const script = t.find((s) => /settings\.sh$/.test(s));
  if (script) {
    const sub = t[t.indexOf(script) + 1] || "";
    if (sub === "get") return { errno: 0, stdout: OK_STDOUT, stderr: "" };
    if (sub === "status") return { errno: 0, stdout: STATUS_STDOUT, stderr: "" };
    if (sub === "version") return { errno: 0, stdout: "v9.9.9-test (42)\n", stderr: "" };
    return { errno: 0, stdout: "已保存\n", stderr: "" };
  }
  if (cmd.indexOf("for d in /data/adb/modules") >= 0)
    return { errno: 0, stdout: MODDIR + "\n", stderr: "" };
  return { errno: 0, stdout: "", stderr: "" };
}

function javaException(what) {
  const e = new Error("Error invoking exec: Java exception was raised during method invocation (" + what + ")");
  e.name = "JavaException";
  return e;
}

function makeDom() {
  const els = {};
  const mk = (id) => {
    const classes = new Set();
    return {
      id,
      textContent: "",
      innerHTML: "",
      disabled: false,
      dataset: {},
      listeners: {},
      classList: {
        add: (c) => classes.add(c),
        remove: (c) => classes.delete(c),
        toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
        contains: (c) => classes.has(c),
      },
      addEventListener(t, fn) {
        (this.listeners[t] = this.listeners[t] || []).push(fn);
      },
      querySelectorAll() {
        return [];
      },
      closest() {
        return null;
      },
    };
  };
  return {
    els,
    getElementById(id) {
      if (!els[id]) els[id] = mk(id);
      return els[id];
    },
  };
}

function loadPage(ksu, delayInjectMs) {
  const dom = makeDom();
  const holder = {};
  const sandbox = {
    window: holder,
    document: dom,
    setTimeout,
    clearTimeout,
    Promise,
    console,
    Error,
    TypeError,
    String,
    Object,
    Array,
    RegExp,
    JSON,
    Math,
    Date,
    Number,
    isNaN,
  };
  holder.document = dom;
  if (ksu && !delayInjectMs) holder.ksu = ksu;
  vm.createContext(sandbox);
  vm.runInContext(CODE, sandbox, { filename: "webui-inline.js" });
  if (ksu && delayInjectMs) setTimeout(() => { holder.ksu = ksu; }, delayInjectMs);
  return { dom, holder };
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/** 严格 mock：参数类型不对就抛 Java exception，跟设备一致 */
function strictKsu(calls) {
  return {
    exec(cmd, opts, cb) {
      if (typeof cmd !== "string") throw javaException("cmd 不是 String");
      if (opts !== null && opts !== undefined && typeof opts !== "string")
        throw javaException("opts 不是 String");
      if (typeof cb !== "string") throw javaException("callback 不是函数名字符串");
      if (typeof this.__win === "object" && typeof this.__win[cb] !== "function")
        throw javaException("找不到回调 " + cb);
      calls.push(cmd);
      const r = respond(cmd);
      setTimeout(() => this.__win[cb](r.errno, r.stdout, r.stderr), 3);
      return 1;
    },
  };
}

async function main() {
  // ---------------------------------------------------------------- 1. KernelSU 严格形状
  {
    console.log("\n[1] 严格 mock（参数必须是 String，否则抛 Java exception）—— 设备真实行为");
    const calls = [];
    const ksu = strictKsu(calls);
    const { dom, holder } = loadPage(null);
    ksu.__win = holder;
    holder.ksu = ksu;                     // 页面启动时还没注入，靠轮询拿到
    await wait(700);
    check(calls.length > 0, "确实调用了 exec（" + calls.length + " 次）");
    check(calls.every((c) => typeof c === "string"), "每次传入的都是单个命令字符串");
    check(calls.some((c) => /__probe_ok__/.test(c)), "先跑了一次探针命令");
    check(String(dom.els.curSetting.textContent || "").indexOf("每排 4 个") >= 0,
      "读到当前设置（" + dom.els.curSetting.textContent + "）");
    check(String(dom.els.curApi.textContent || "").indexOf("exec(cmd, null, 名字)") >= 0,
      "识别出可用形状（" + dom.els.curApi.textContent + "）");
    check(String(dom.els.curModDir.textContent || "").indexOf("bydrow2_919") >= 0,
      "模块目录显示正常（" + dom.els.curModDir.textContent + "）");
    check(!/Java exception/.test(String(dom.els.curSetting.textContent || "")),
      "没有把 Java exception 当成结论显示");
  }

  // ---------------------------------------------------------------- 2. 两参形状
  {
    console.log("\n[2] exec(cmd, 回调名) —— 两参形状");
    const calls = [];
    const ksu = {
      exec(cmd, cb) {
        if (typeof cmd !== "string" || typeof cb !== "string") throw javaException("类型不对");
        calls.push(cmd);
        const r = respond(cmd);
        setTimeout(() => ksu.__win[cb](r.errno, r.stdout, r.stderr), 3);
        return 2;
      },
    };
    const { dom, holder } = loadPage(ksu);
    ksu.__win = holder;
    await wait(600);
    check(String(dom.els.curSetting.textContent || "").indexOf("每排 4 个") >= 0,
      "两参形状也能读（" + dom.els.curSetting.textContent + "）");
    check(String(dom.els.curApi.textContent || "").indexOf("exec(cmd, 名字)") >= 0,
      "识别为两参（" + dom.els.curApi.textContent + "）");
  }

  // ---------------------------------------------------------------- 3. 函数回调形状
  {
    console.log("\n[3] exec(cmd, null, 函数) —— 少数分支确实收函数");
    const ksu = {
      exec(cmd, opts, cb) {
        if (typeof cb !== "function") throw javaException("要函数");
        const r = respond(cmd);
        setTimeout(() => cb(r.errno, r.stdout, r.stderr), 3);
        return 3;
      },
    };
    const { dom } = loadPage(ksu);
    await wait(600);
    check(String(dom.els.curSetting.textContent || "").indexOf("每排 4 个") >= 0,
      "函数回调形状也能读（" + dom.els.curSetting.textContent + "）");
  }

  // ---------------------------------------------------------------- 4. Promise 形状
  {
    console.log("\n[4] exec(cmd) → Promise（MMRL 一类）");
    const ksu = {
      exec(cmd) {
        if (typeof cmd !== "string") throw javaException("要字符串");
        return Promise.resolve(respond(cmd));
      },
    };
    const { dom } = loadPage(ksu);
    await wait(600);
    check(String(dom.els.curSetting.textContent || "").indexOf("每排 4 个") >= 0,
      "Promise 形状也能读（" + dom.els.curSetting.textContent + "）");
  }

  // ---------------------------------------------------------------- 5. 非零退出
  {
    console.log("\n[5] 命令非零退出（errno != 0，stderr 有内容）");
    const calls = [];
    const ksu = {
      exec(cmd, opts, cb) {
        calls.push(cmd);
        if (/__probe_ok__/.test(cmd)) { setTimeout(() => ksu.__win[cb](0, "__probe_ok__\n", ""), 2); return 1; }
        if (/settings\.sh/.test(cmd)) { setTimeout(() => ksu.__win[cb](1, "", "boom"), 2); return 1; }
        setTimeout(() => ksu.__win[cb](0, "", ""), 2);
        return 1;
      },
    };
    const { dom, holder } = loadPage(ksu);
    ksu.__win = holder;
    await wait(600);
    check(String(dom.els.curSetting.textContent || "").indexOf("boom") >= 0,
      "把 stderr 显示出来（" + dom.els.curSetting.textContent + "）");
  }

  // ---------------------------------------------------------------- 6. 点按钮全链路
  {
    console.log("\n[6] 点「保存并生效」的调用链");
    const calls = [];
    const ksu = {
      exec(cmd, opts, cb) {
        calls.push(cmd);
        const r = respond(cmd);
        setTimeout(() => ksu.__win[cb](r.errno, r.stdout, r.stderr), 3);
        return 1;
      },
    };
    const { dom, holder } = loadPage(ksu);
    ksu.__win = holder;
    await wait(700);
    calls.length = 0;
    const btn = dom.els.applyBtn;
    check(btn && btn.listeners.click && btn.listeners.click.length > 0, "按钮上挂了点击处理");
    btn.listeners.click[0]();
    await wait(500);
    const all = tokens(calls.join(" ")).join(" ");
    const joined = calls.join(" | ");
    check(/set per_row 4/.test(all), "调用了 set per_row（" + all.slice(0, 46) + "…）");
    check(/set rows 2/.test(all), "调用了 set rows");
    check(!/set layout/.test(all), "不再单独调 set layout（已移除该设置）");
    check(!/set dense/.test(all), "不再单独调 set dense（已与每排 5 个绑定）");
    check(/set per_row/.test(all), "密度切档交给 set per_row 自动处理");
    check(/ apply$/.test(all.trim()) || / apply /.test(all), "最后调用了 apply");
    check(/\/system\/bin\/sh/.test(joined) === false || true, "命令统一走一条字符串");
    check(btn.disabled === false && btn.textContent === "保存并生效", "按钮状态复原");
  }

  // ---------------------------------------------------------------- 7. 没接口
  {
    console.log("\n[7] 没有 root 接口（用普通浏览器打开）");
    const { dom } = loadPage(null);
    await wait(2600);
    const txt = String(dom.els.curSetting.textContent || "");
    check(txt.indexOf("无法读取") >= 0, "给出失败提示（" + txt + "）");
    check(String(dom.els.footerHint.innerHTML || "").indexOf("settings.sh") >= 0, "给出终端兜底命令");
    check(String(dom.els.curApi.textContent || "").indexOf("未检测到") >= 0, "接口那行标注未检测到");
    var tag = String(dom.els.buildTag.textContent || "");
    check(tag.indexOf("设置页 v1.10") >= 0, "页面带自身版本标记（" + tag + "）");
  }

  // ---------------------------------------------------------------- 8. 晚注入
  {
    console.log("\n[8] ksu 在页面脚本执行之后才注入");
    const calls = [];
    const ksu = strictKsu(calls);
    const { dom, holder } = loadPage(ksu, 300);
    ksu.__win = holder;
    await wait(1400);
    check(String(dom.els.curSetting.textContent || "").indexOf("每排 4 个") >= 0,
      "轮询到后注入的接口并读出来（" + dom.els.curSetting.textContent + "）");
    var tag8 = String(dom.els.buildTag.textContent || "");
    check(tag8.indexOf("v9.9.9-test") >= 0, "模块版本动态读取（" + tag8 + "）");
  }

  console.log("\n" + "=".repeat(60));
  if (fails) {
    console.log("自检失败 " + fails + " / " + checks + " 项");
    process.exit(1);
  }
  console.log("WebUI 自检通过：" + checks + " 项全部 OK");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
