#!/usr/bin/env node
/**
 * MusicFree 插件桥接进程。
 *
 * 通过 stdin/stdout 逐行 JSON 通信，长驻运行。
 *
 * 请求： {"id":1, "cmd":"search", "plugin":"...", "keyword":"晴天", "page":1}
 * 响应： {"id":1, "ok":true, "data":{...}}
 */
"use strict";

const fs = require("fs");
const path = require("path");
const readline = require("readline");
const Module = require("module");

// 插件目录里没有依赖时，回退到桥接进程自己的 node_modules 解析
const BRIDGE_DIR = __dirname;
const originalResolve = Module._resolveFilename;
Module._resolveFilename = function (request, parent, isMain, options) {
  try {
    return originalResolve.call(this, request, parent, isMain, options);
  } catch (err) {
    if (request.startsWith(".") || path.isAbsolute(request)) throw err;
    return originalResolve.call(
      this,
      request,
      { ...(parent || {}), paths: Module._nodeModulePaths(BRIDGE_DIR) },
      isMain,
      options
    );
  }
};

const pluginCache = new Map();

// 真正的协议输出通道：插件加载时可能往 stdout 打日志，先存原始写入函数
const rawWrite = process.stdout.write.bind(process.stdout);

function log(...args) {
  try {
    process.stderr.write("[bridge] " + args.join(" ") + "\n");
  } catch (_) {
    /* 忽略 */
  }
}

// 把插件可能用到的 console 输出全部导向 stderr，避免污染 JSON 协议
for (const key of ["log", "info", "warn", "debug", "trace"]) {
  console[key] = (...args) => log(key + ":", ...args);
}

/** 加载插件模块（带缓存）。 */
function loadPlugin(file) {
  if (pluginCache.has(file)) return pluginCache.get(file);
  const resolved = path.resolve(file);
  if (!fs.existsSync(resolved)) {
    throw new Error("插件文件不存在: " + resolved);
  }
  const mod = require(resolved);
  if (!mod || typeof mod !== "object" || typeof mod.name !== "string") {
    throw new Error("不是有效的 MusicFree 插件: " + path.basename(resolved));
  }
  pluginCache.set(file, mod);
  return mod;
}

/** 插件元信息。 */
function pluginInfo(file) {
  const mod = loadPlugin(file);
  return {
    file: file,
    name: mod.name || path.basename(file),
    platform: mod.platform || "",
    version: mod.version || "",
    author: mod.author || "",
    description: mod.description || "",
    supportedSearchType: Array.isArray(mod.supportedSearchType)
      ? mod.supportedSearchType
      : [],
    supportedQualities: Array.isArray(mod.supportedQualities)
      ? mod.supportedQualities
      : [],
  };
}

/** 把插件返回的音乐项规整成稳定结构。 */
function normalizeMusicItem(item, platform) {
  if (!item) return null;
  let artist = item.artist || "";
  if (Array.isArray(artist)) artist = artist.join(" / ");
  return {
    id: String(item.id || ""),
    title: item.title || "",
    artist: String(artist),
    album: item.album || "",
    artwork: item.artwork || "",
    duration: Number(item.duration) || 0,
    platform: platform,
    // 保留原始对象，供后续取歌词
    _raw: item,
  };
}

const handlers = {
  async ping() {
    return { pong: true, node: process.version };
  },

  async info(req) {
    return pluginInfo(req.plugin);
  },

  /** 扫描目录下的插件。 */
  async scan(req) {
    const dir = path.resolve(req.dir);
    const out = [];
    if (!fs.existsSync(dir)) return { plugins: out };
    const walk = (d, depth) => {
      if (depth > 3) return;
      let entries = [];
      try {
        entries = fs.readdirSync(d, { withFileTypes: true });
      } catch (_) {
        return;
      }
      for (const entry of entries) {
        const full = path.join(d, entry.name);
        if (entry.isDirectory()) {
          if (entry.name === "node_modules" || entry.name.startsWith(".")) continue;
          walk(full, depth + 1);
        } else if (/\.plugin\.js$/i.test(entry.name)) {
          try {
            out.push(pluginInfo(full));
          } catch (e) {
            out.push({
              file: full,
              name: entry.name,
              error: String((e && e.message) || e),
            });
          }
        }
      }
    };
    walk(dir, 0);
    return { plugins: out };
  },

  /** 搜索歌曲。 */
  async search(req) {
    const mod = loadPlugin(req.plugin);
    if (typeof mod.search !== "function") {
      throw new Error("该插件不支持搜索");
    }
    const page = req.page || 1;
    const type = req.type || "music";
    const res = await mod.search(req.keyword, page, type);
    const data = (res && res.data) || [];
    return {
      isEnd: !!(res && res.isEnd),
      total: data.length,
      items: data
        .map((it) => normalizeMusicItem(it, mod.platform))
        .filter(Boolean),
    };
  },

  /** 取歌词。 */
  async lyric(req) {
    const mod = loadPlugin(req.plugin);
    if (typeof mod.getLyric !== "function") {
      throw new Error("该插件不支持歌词");
    }
    const res = await mod.getLyric(req.item);
    if (!res) return { rawLrc: "", translation: "", verbatim: "" };
    return {
      rawLrc: res.rawLrc || "",
      translation: res.translation || "",
      verbatim: res.verbatim || "",
    };
  },

  /** 取逐字歌词。 */
  async wordLyric(req) {
    const mod = loadPlugin(req.plugin);
    if (typeof mod.getWordByWordLyric !== "function") {
      throw new Error("该插件不支持逐字歌词");
    }
    const res = await mod.getWordByWordLyric(req.item);
    return { rawLrc: (res && res.rawLrc) || "" };
  },

  /** 取歌曲详情。 */
  async detail(req) {
    const mod = loadPlugin(req.plugin);
    if (typeof mod.getMusicInfo !== "function") {
      throw new Error("该插件不支持获取详情");
    }
    const res = await mod.getMusicInfo(req.item);
    return { item: normalizeMusicItem(res, mod.platform) };
  },
};

async function handle(req) {
  const fn = handlers[req.cmd];
  if (!fn) throw new Error("未知命令: " + req.cmd);
  return await fn(req);
}

// 并发闸门：请求不再排成一条链（那样多个音源只能一个一个搜），
// 但也不能无限并发，否则几十个请求同时打到各家接口容易被限流。
// 8 路并行足够让 7 个插件同时跑，又留一点余量。
const MAX_IN_FLIGHT = 8;
let inFlight = 0;
const waiting = [];

function acquire() {
  if (inFlight < MAX_IN_FLIGHT) {
    inFlight += 1;
    return Promise.resolve();
  }
  return new Promise((resolve) => waiting.push(resolve));
}

function release() {
  const next = waiting.shift();
  if (next) {
    next();  // 名额直接转手，inFlight 不变
  } else {
    inFlight -= 1;
  }
}

function reply(payload) {
  rawWrite(JSON.stringify(payload) + "\n");
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

rl.on("line", (line) => {
  const text = line.trim();
  if (!text) return;
  let req;
  try {
    req = JSON.parse(text);
  } catch (_) {
    reply({ id: null, ok: false, error: "请求不是合法 JSON" });
    return;
  }
  // 不排队，立刻并发处理；回包靠 id 对应，顺序不影响
  (async () => {
    await acquire();
    try {
      const data = await handle(req);
      reply({ id: req.id, ok: true, data });
    } catch (e) {
      reply({
        id: req.id,
        ok: false,
        error: String((e && e.message) || e),
        kind: (e && e.constructor && e.constructor.name) || "Error",
      });
    } finally {
      release();
    }
  })();
});

rl.on("close", () => process.exit(0));

log("ready", process.version);
