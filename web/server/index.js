// index.js — 工厂本体问答 Web 应用服务器
// 静态服务 public/ + API（/api/ontology/setup, /api/ontology/ask）+ health
import { createServer } from 'http';
import { readFileSync, existsSync, statSync, readdirSync } from 'fs';
import { join as pathJoin } from 'path';
import { extname, join, dirname, resolve, sep } from 'path';
import { fileURLToPath } from 'url';
import { setupOntology, askOntology, statsOntology, lineInfo, schemaOntology, graphOntology, analyzeOntology, getModel, setModel, getModels, saveModels, listExamples, readExample, setupOntologyMulti, dbSetup, browse, readDataFile, getCurrentKb, setCurrentKb, listKbs, listIndustries, buildIndustry, evalBenchmark, evalIsolate, knowledgeList, assetsList, assetsSnapshot, assetsRollback, suggestOntologySchema, confirmOntologySchema, knowledgeIngest, knowledgeDelete, knowledgeQuery, resetKb, standardCompliance, standardExport, standardDownload, standardRoundtrip, standardImportAlign, standardQuality, lexiconExportRaw, lexiconImport, industryList, industryCandidates, industryAbsorb, listDrives, listDirs, selfmodelCandidates, validateDataDir, selfOnboard, backendConfig, evolvePending, evolveConfirm, evolveReject, evolveRollback, evolveHistory, evolveTrigger, axiomsGet, axiomsSave, axiomsSeed, axiomsReason, KIT_DIR } from './ontology.js';
import { login as authLogin, logout as authLogout, me as authMe, createUser, updateUser, listUsers, seedUsersIfEmpty, restoreSessions, loginAs } from './auth.js';
// 角色判定与权限矩阵的单一真相源（不在这里另写一套）
import { isAdmin, canManageEnterprise, canResetEnterprise } from './roles.js';
import * as baseLink from './base_link.js';

/** 企业主体（docs/418 G8）：唯一源是基座 org_profile，BFF 只读不存。
 *  返回 {name, short, industry, source, error}；基座未接/不可达/未填就如实留空（不猜不硬编码）。 */
async function enterpriseFromBase() {
  const prof = await baseLink.orgProfile();
  if (!prof.ok) {
    return { name: '', short: '', industry: '', source: 'base_unavailable', error: prof.error || '' };
  }
  const id = baseLink.identityOf(prof);
  return { name: id.name, short: id.short, industry: id.industry, source: 'base', version: prof.version || 0 };
}

const __dirname = dirname(fileURLToPath(import.meta.url));
const PORT = process.env.PORT || 3001;
const DIST_DIR = join(__dirname, '..', 'public');

// ── 企业基座 SSO：一次性授权码 → 本系统身份 ──
// 账号表不是一套：基座用户名经 server/sso_map.json 映射到本系统用户名，未配置按同名试。
const SSO_MAP_FILE = join(__dirname, 'sso_map.json');
// 一次性授权码的重复请求复用：浏览器对同一个 ?code= URL 会发起多次请求
// （iframe 重载、刷新、预检），而基座那边的码是真一次性的，第二次必然 401
// "授权码已使用"，登录就失败了。按 code 做 5 分钟幂等：同一码的重复请求
// 复用第一次的结果，不降低安全性（码在基座侧仍然只用一次）。
const _ssoCache = new Map();

async function ssoFromBase(code) {
  if (!code) return { ok: false, error: 'no code' };
  const hit = _ssoCache.get(code);
  if (hit && Date.now() - hit.at < 300000) return hit.result;
  const result = await _ssoExchange(code);
  _ssoCache.set(code, { at: Date.now(), result });
  if (_ssoCache.size > 200) {
    const now = Date.now();
    for (const [k, v] of _ssoCache) if (now - v.at > 300000) _ssoCache.delete(k);
  }
  return result;
}

async function _ssoExchange(code) {
  const base = process.env.BASE_IDP || 'http://127.0.0.1:8790';
  const clientId = process.env.BASE_CLIENT_ID || 'ontology';
  try {
    let r = await fetch(base + '/idp/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code, client_id: clientId }),
    });
    const j1 = await r.json().catch(() => ({}));
    const tok = j1.access_token || (j1.data && j1.data.access_token) || '';
    if (!tok) {
      return { ok: false, error: 'token 交换失败 HTTP ' + r.status + ' ' + JSON.stringify(j1).slice(0, 150) };
    }
    r = await fetch(base + '/idp/userinfo', { headers: { Authorization: 'Bearer ' + tok } });
    const j2 = await r.json().catch(() => ({}));
    const u = j2.data || j2 || {};
    const baseUser = u.username || u.sub || '';
    if (!baseUser) return { ok: false, error: 'userinfo 里没有 username' };
    let map = {};
    try {
      if (existsSync(SSO_MAP_FILE)) map = (JSON.parse(readFileSync(SSO_MAP_FILE, 'utf-8')).map) || {};
    } catch (e) { /* 映射表坏了按同名走 */ }
    return loginAs(map[baseUser] || baseUser, 'base-sso');
  } catch (e) {
    return { ok: false, error: String((e && e.message) || e) };
  }
}

// 行业→kb 映射：事件驱动无死角，不再硬编码 9 个，而是从 kbs.json 注册表全量动态读取。
// listIndustries() 返回全部可建模行业 [{kb,name,icon,dir}]，行业下拉/改行业联动都以此为准。

const MIME = {
  '.html': 'text/html;charset=utf-8',
  '.js':   'application/javascript',
  '.css':  'text/css;charset=utf-8',
  '.svg':  'image/svg+xml',
  '.png':  'image/png',
  '.jpg':  'image/jpeg',
  '.ico':  'image/x-icon',
  '.json': 'application/json',
  '.woff2':'font/woff2',
  '.map':  'application/json',
};

function readBody(req, max = 2 * 1024 * 1024) {
  return new Promise((resolve, reject) => {
    let body = '';
    req.on('data', (c) => {
      body += c;
      if (body.length > max) { req.destroy(); reject(new Error('body too large')); }
    });
    req.on('end', () => resolve(body));
    req.on('error', reject);
  });
}

// 读取原始二进制请求体（multipart 上传透传用，保留 boundary 与文件字节）
function readRawBody(req, max = 60 * 1024 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (c) => {
      size += c.length;
      if (size > max) { req.destroy(); reject(new Error('body too large')); }
      chunks.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(chunks)));
    req.on('error', reject);
  });
}

const server = createServer(async (req, res) => {
  const url = req.url.split('?')[0];

  // ── 启动时种子企业用户（仅当 users.json 为空）+ 恢复持久化会话（node 重启不掉线）──
  seedUsersIfEmpty();
  restoreSessions();

  // ═══ 鉴权辅助 ═══
  // 从 Authorization: Bearer <token> 或 X-Auth-Token 头取会话 token
  function getToken() {
    const ah = req.headers['authorization'] || '';
    const m = ah.match(/^Bearer\s+(.+)$/i);
    if (m) return m[1].trim();
    return String(req.headers['x-auth-token'] || '').trim();
  }
  // 校验会话，返回公开用户；未登录/失效返回 null 并写 401
  // 企业上下文层：按实体 IRI 取这个实体在别的系统里的记录
  const BASE_CFG = join(__dirname, '..', '..', 'config', 'base.json');
  async function baseContext(iri) {
    if (!iri) return { reason: 'bad_request', why: '缺 iri 参数' };
    let cfg = {};
    try { cfg = JSON.parse(readFileSync(BASE_CFG, 'utf8')); }
    catch (e) { return { reason: 'disabled', why: 'config/base.json 不存在' }; }
    // 令牌优先级：环境变量 > config/base.json（环境变量是交付时的注入通道，不落明文文件）
    const appToken = process.env.BASE_APP_TOKEN || cfg.token || '';
    if (!cfg.enabled || !appToken) return { reason: 'disabled' };
    const base = (cfg.base_url || 'http://127.0.0.1:8790').replace(/\/+$/, '');
    const r = await fetch(base + '/cap/base.context_pack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + appToken },
      body: JSON.stringify({ subject_iri: iri, task: '查看这个实体的企业上下文',
                             budget_tokens: 1200, domain: 'ontology' }),
    });
    const j = await r.json();
    if (!j || !j.ok) {
      const err = String((j && j.error) || '');
      return err.includes('主体不存在')
        ? { reason: 'not_registered', subject_iri: iri, why: '这个实体还没登记到企业上下文层' }
        : { reason: 'unreachable', why: err.slice(0, 160) };
    }
    const d = j.data || {};
    return {
      reason: 'ok',
      subject_iri: d.subject || iri,
      certified: !!d.certified,
      certified_why: d.certified_why || '',
      tokens: d.tokens || 0,
      doc_hash: d.doc_hash || '',
      items: (d.items || []).slice(0, 10).map((it) => ({
        kind: it.kind, text: (it.text || '').slice(0, 160),
        source: it.source, as_of: it.as_of,
      })),
      merged_note: ((d.excluded || []).find((x) => x.kind === 'merged') || {}).why || '',
    };
  }

  function requireAuth() {
    const user = authMe(getToken());
    if (!user.ok) {
      res.writeHead(401, { 'Content-Type': 'application/json;charset=utf-8' });
      // C2(2026-09-25): 鉴权失败如实提示 —— 此前把 401 显示成"后端建模失败"是假文案。
      res.end(JSON.stringify({ ok: false, error: '未登录或会话已过期，请重新登录', unauthenticated: true }));
      return null;
    }
    return user.user;
  }
  // 管理员守卫：非管理员一律 403（角色口径见 roles.js）
  function requireAdmin() {
    const user = requireAuth();
    if (!user) return null;
    if (!isAdmin(user)) {
      writeErr(403, { ok: false, error: '需要管理员权限', forbidden: true });
      return null;
    }
    return user;
  }
  const writeErr = (code, obj) => {
    res.writeHead(code, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify(obj));
  };
  // 租户边界（G1）：非管理员只能访问绑定自己的 kb；请求显式带别家 kb 一律 403，不静默改写
  function kbAllowed(user, kb) {
    const k = String(kb == null ? '' : kb).trim();
    if (!k || !user) return true;
    return isAdmin(user) || k === (user.kb || '');
  }
  // 读 JSON body 并统一做 kb 归属校验：越界时直接回 403 并返回 null（调用方 `if (!body) return;`）
  async function bodyJson(req, max = 2 * 1024 * 1024) {
    const raw = await readBody(req, max);
    const b = JSON.parse(raw || '{}');
    if (b && typeof b === 'object' && b.kb !== undefined && !kbAllowed(req.user, b.kb)) {
      writeErr(403, { ok: false, error: '无权访问该知识库', forbidden: true });
      return null;
    }
    return b;
  }

  // ── 建模幂等：本体已生成且比数据新，就不重建 ──
// 现场动作是"建一次、确认、之后一直用"，刷新或重复保存不该再花十几秒重跑建模。
function ontologyFresh(dir, kb) {
  try {
    const meta = (listKbs() || {})[kb] || {};
    const ntRel = meta.nt || `output/${kb}.nt`;
    const ntAbs = pathJoin(KIT_DIR, ntRel);
    if (!existsSync(ntAbs)) return false;
    const ntTime = statSync(ntAbs).mtimeMs;
    if (!dir) return true;
    const dirAbs = pathJoin(KIT_DIR, dir);
    if (!existsSync(dirAbs)) return true;               // 数据目录不在本机: 以本体为准
    const newest = readdirSync(dirAbs)
      .filter((f) => /\.csv$/i.test(f))
      .map((f) => { try { return statSync(pathJoin(dirAbs, f)).mtimeMs; } catch (e) { return 0; } })
      .reduce((a, b) => Math.max(a, b), 0);
    return ntTime >= newest;
  } catch (e) { return false; }
}

// ── API: 用户登录 ──
  if (req.method === 'POST' && url === '/api/auth/login') {
    // 统一身份下沉基座（G1）：本地口令登录默认 fail-closed，只认基座授权码 /?code=
    if (process.env.FO_ALLOW_LOCAL_LOGIN !== '1') {
      writeErr(410, { ok: false, error: '本地口令登录已停用：请通过基座统一身份进入（/ui/app/ontology）' });
      return;
    }
    try {
      const body = await bodyJson(req); if (!body) return;
      const { username, password } = body;
      if (!username || !password) { writeErr(400, { ok: false, error: '用户名和密码必填' }); return; }
      const result = authLogin(username, password);
      if (!result.ok) { writeErr(401, { ok: false, error: result.error }); return; }
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }

  // ── API: 企业用户注册（新建企业 → 引导 onboarding）──
  if (req.method === 'POST' && url === '/api/auth/register') {
    // 自助注册开企业空间 = 跳过基座统一身份另建账号，G1 默认停用
    if (process.env.FO_ALLOW_REGISTER !== '1') {
      writeErr(410, { ok: false, error: '自助注册已停用：账号由基座统一身份提供（/ui/app/ontology）' });
      return;
    }
    try {
      const body = await bodyJson(req); if (!body) return;
      const { username, password, industry } = body;
      // 自助注册 = 新建一个企业空间，注册人即该空间的管理员。
      // 若沿用 roleForNewUser（机器上已有种子用户时会给 member），注册者会在引导最后一步
      // 被 /api/enterprise/onboard 的权限检查挡住 403，界面显示完成、服务端没保存，刷新又回引导。
      const result = createUser({ username, password, industry, role: 'admin' });
      if (!result.ok) { writeErr(400, { ok: false, error: result.error }); return; }
      // 注册成功后自动登录
      const loginResult = authLogin(username, password);
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(loginResult.ok ? { ok: true, token: loginResult.token, user: result.user } : { ok: true, user: result.user }));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }

  // ── API: 会话信息（me）/ 退出登录 ──
  if (req.method === 'GET' && url.startsWith('/api/context')) {
    const user = requireAuth(); if (!user) return;
    const u = new URL(req.url, 'http://localhost');
    const iri = u.searchParams.get('iri') || '';
    return baseContext(iri).then((d) => {
      const body = JSON.stringify(d);
      res.writeHead(200, {
        'Content-Type': 'application/json; charset=utf-8',
        'Content-Length': Buffer.byteLength(body),
        'Cache-Control': 'no-store',
      });
      res.end(body);
    }).catch((e) => {
      const body = JSON.stringify({ reason: 'unreachable', why: String(e && e.message || e) });
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
      res.end(body);
    });
  }

  if (req.method === 'GET' && url === '/api/auth/me') {
    let user = requireAuth(); if (!user) return;
    // 自愈：账号已有行业、对应本体也已存在，却还挂着 onboarded=false
    // （历史数据或上次保存失败留下的），这里直接补标记，避免每次刷新都被拉回引导页重建。
    if (user && !user.onboarded && user.industry && user.kb) {
      try {
        const all = listIndustries();
        const ind = all.find((i) => i.name === user.industry) || all.find((i) => i.kb === user.kb);
        if (ind && ontologyFresh(ind.dir, ind.kb)) {
          const upd = updateUser(user.username, { onboarded: true });
          if (upd.ok) user = upd.user;
        }
      } catch (e) { /* 自愈失败不影响登录 */ }
    }
    // 企业主体来自基座 org_profile（只读注入展示字段，用户表不存副本）
    const ent = await enterpriseFromBase();
    const outUser = { ...user, enterpriseName: ent.name, enterpriseShort: ent.short, enterpriseSource: ent.source };
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify({ ok: true, user: outUser }));
    return;
  }
  if (req.method === 'POST' && url === '/api/auth/logout') {
    authLogout(getToken());
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify({ ok: true }));
    return;
  }

  // ── API: 成员与角色（仅管理员）──
  if (req.method === 'GET' && url === '/api/auth/users') {
    const meAdm = requireAdmin(); if (!meAdm) return;
    const r = listUsers();
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify({
      ok: true, users: r.users,
      me: { username: meAdm.username, role: meAdm.role, roleLabel: meAdm.roleLabel },
    }));
    return;
  }
  if (req.method === 'POST' && url === '/api/auth/users/role') {
    const meAdm = requireAdmin(); if (!meAdm) return;
    try {
      const body = await bodyJson(req); if (!body) return;
      const target = String(body.username || '').trim();
      if (!target) { writeErr(400, { ok: false, error: '用户名必填' }); return; }
      // 不许改自己：否则唯一管理员把自己降级就把企业锁死了
      if (target === meAdm.username) { writeErr(400, { ok: false, error: '不能修改自己的角色' }); return; }
      const upd = updateUser(target, { role: body.role });
      if (!upd.ok) { writeErr(400, upd); return; }
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: true, user: upd.user }));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }
  // 加成员（仅管理员）：新账号继承本企业信息、角色固定为普通成员、onboarded=true 登录即进应用
  if (req.method === 'POST' && url === '/api/auth/users/create') {
    const meAdm = requireAdmin(); if (!meAdm) return;
    try {
      const body = await bodyJson(req); if (!body) return;
      const username = String(body.username || '').trim();
      const password = String(body.password || '');
      if (!username || !password) { writeErr(400, { ok: false, error: '用户名和密码都要填' }); return; }
      if (username === meAdm.username) { writeErr(400, { ok: false, error: '不能用当前账号用户名' }); return; }
      const r = createUser({
        username,
        password,
        industry: meAdm.industry || '',
        kb: meAdm.kb || '',
        onboarded: true,
        role: 'member',
      });
      if (!r.ok) { writeErr(400, r); return; }
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: true, user: r.user }));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }

  // ═══ 自助建模 · 目录浏览（只读；仅本机可访问）═══════════════════════════
  // 安全硬门：只接受来自 127.0.0.1 / ::1 的连接，其余一律 403（BFF 监听 0.0.0.0，
  // 局域网可达，故必须在连接层收口）；只返回目录名与基本元信息（是否存在/是否含
  // csv/csv 个数/被哪个 kb 注册），绝不返回任何文件内容。
  function isLocalRequest() {
    const ra = String((req.socket && req.socket.remoteAddress) || '');
    return ra === '127.0.0.1' || ra === '::1' || ra === '::ffff:127.0.0.1';
  }
  if (req.method === 'GET' && (url === '/api/fs/drives' || url === '/api/fs/dirs')) {
    if (!isLocalRequest()) { writeErr(403, { ok: false, error: '仅允许本机（127.0.0.1）访问目录浏览接口' }); return; }
    if (url === '/api/fs/drives') {
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(listDrives()));
      return;
    }
    const p = new URL(req.url, 'http://x').searchParams.get('path') || '';
    const result = listDirs(p);
    res.writeHead(result.ok ? 200 : 400, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
    res.end(JSON.stringify(result));
    return;
  }

  // ── API: admin.html 运维后台旧路径代理（断链修复）──
  // admin.html 是内网运维后台（无 BFF 登录态），路径是旧后端时代的：
  // /api/stats、/api/app-config、/api/ontology/structure、/api/admin/audit、/api/admin/upload。
  // 此前这些路径在 BFF 无路由 → 落到 SPA fallback 返回首页 HTML（HTTP 200 假活，页面全部"加载失败"）。
  // 这里统一代理到 api_server：读操作用 read key；audit/upload 是管理操作，用 admin key（后端强制要求）。
  // 置于鉴权门禁之前：该页走后端 key 鉴权，不依赖 BFF 会话。
  const ADMIN_PROXY_MAP = {
    '/api/stats': '/api/stats',
    '/api/app-config': '/api/app-config',
    '/api/ontology/structure': '/api/ontology/structure',
    '/api/admin/audit': '/api/admin/audit',
    // admin 页的图谱走这里：后端归 /api/ontology/graph，换名避开 BFF 登录门禁
    '/api/admin/graph': '/api/ontology/graph',
  };
  const adminTarget = ADMIN_PROXY_MAP[url];
  if (req.method === 'GET' && adminTarget) {
    try {
      const cfg = backendConfig();
      const qs = req.url.includes('?') ? req.url.slice(req.url.indexOf('?')) : '';
      const key = url === '/api/admin/audit' ? (cfg.adminKey || cfg.key) : cfg.key;
      const headers = {};
      if (key) headers['X-API-Key'] = key;
      const resp = await fetch(cfg.url + adminTarget + qs, { method: 'GET', headers });
      const text = await resp.text();
      res.writeHead(resp.status, {
        'Content-Type': resp.headers.get('content-type') || 'application/json;charset=utf-8',
        'Cache-Control': 'no-cache, no-store, must-revalidate',
      });
      res.end(text);
    } catch (err) {
      writeErr(502, { ok: false, error: `代理 ${url} 失败：${String(err.message || err)}` });
    }
    return;
  }
  if (req.method === 'POST' && url === '/api/admin/upload') {
    try {
      const cfg = backendConfig();
      const qs = req.url.includes('?') ? req.url.slice(req.url.indexOf('?')) : '';
      const raw = await readRawBody(req, 60 * 1024 * 1024);
      const headers = { 'Content-Type': req.headers['content-type'] || 'application/octet-stream' };
      const key = cfg.adminKey || cfg.key;
      if (key) headers['X-API-Key'] = key;
      const resp = await fetch(cfg.url + url + qs, { method: 'POST', headers, body: raw });
      const text = await resp.text();
      res.writeHead(resp.status, {
        'Content-Type': resp.headers.get('content-type') || 'application/json;charset=utf-8',
        'Cache-Control': 'no-cache, no-store, must-revalidate',
      });
      res.end(text);
    } catch (err) {
      writeErr(502, { ok: false, error: '代理 /api/admin/upload 失败：' + String(err.message || err) });
    }
    return;
  }

  // ═══ 鉴权门禁：以下全部业务端点需登录 ═══
  const isAuthPath = url.startsWith('/api/auth/');
  if (!isAuthPath && (url.startsWith('/api/ontology/') || url.startsWith('/api/enterprise/') || url === '/api/enterprise' || url.startsWith('/api/eval/') || url.startsWith('/api/standard/') || url.startsWith('/api/evidence/'))) {
    const user = requireAuth(); if (!user) return;
    // 查询参数显式带 kb 时校验归属：非管理员只能问自己的 kb
    const _qkb = new URL(req.url, 'http://x').searchParams.get('kb');
    if (_qkb && !kbAllowed(user, _qkb)) {
      writeErr(403, { ok: false, error: '无权访问该知识库', forbidden: true });
      return;
    }
    // 单企业收敛：把当前登录用户的 kb 设为会话默认激活（各功能跟随该企业本体）
    if (user.kb) { try { setCurrentKb(user.kb); } catch (e) { /* 忽略 */ } }
    req.user = user;
  }

  // ── API: 标准合规/导出前缀代理（C1）—— /api/standard/* 原样转发到后端同路径 ──
  // 复用现有代理写法（同 ontology.js 的 API_URL/X-API-Key 口径）；此前该前缀未被代理，
  // 客户端拿到的是首页 HTML（表现为合规面板空）。
  // 证据层（2026-11-11）：/api/evidence/* 与 /api/standard/* 同一套代理写法
  if (url.startsWith('/api/standard/') || url.startsWith('/api/evidence/')) {
    try {
      const cfg = backendConfig();
      const qs = req.url.includes('?') ? req.url.slice(req.url.indexOf('?')) : '';
      const headers = { 'Content-Type': req.headers['content-type'] || 'application/json' };
      if (cfg.key) headers['X-API-Key'] = cfg.key;
      const opts = { method: req.method, headers };
      if (req.method !== 'GET' && req.method !== 'HEAD') {
        const body = await readBody(req);
        try {
          const jb = body ? JSON.parse(body) : null;
          if (jb && jb.kb !== undefined && !kbAllowed(req.user, jb.kb)) {
            writeErr(403, { ok: false, error: '无权访问该知识库', forbidden: true });
            return;
          }
        } catch (e) { /* 非 JSON body 不做 kb 校验 */ }
        if (body) opts.body = body;
      }
      const resp = await fetch(cfg.url + url + qs, opts);
      const text = await resp.text();
      res.writeHead(resp.status, {
        'Content-Type': resp.headers.get('content-type') || 'application/json;charset=utf-8',
        'Cache-Control': 'no-cache, no-store, must-revalidate',
      });
      res.end(text);
    } catch (err) {
      writeErr(502, { ok: false, error: `代理 ${url.split('?')[0]} 失败：${String(err.message || err)}` });
    }
    return;
  }

  // ── API: 企业设置（读/存）—— 改为按当前登录企业用户返回（单企业唯一性）──
  if (req.method === 'POST' && url === '/api/ontology/setup') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { csvName, csvContent, kb } = body;
      if (!csvName || typeof csvContent !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'csvName 和 csvContent 必填' }));
        return;
      }
      // kb 可选: 缺省用当前激活 kb(多租户), 显式传入则切到该 kb 建本体
      const result = await setupOntology(csvName, csvContent, kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 多文件统一建模 ──
  if (req.method === 'POST' && url === '/api/ontology/setup-multi') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { files, kb } = body;
      if (!Array.isArray(files) || files.length === 0) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'files 必填（[{name, content}] 数组）' }));
        return;
      }
      const result = await setupOntologyMulti(files, kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 数据库接入建模（本地局域网场景）──
  if (req.method === 'POST' && url === '/api/ontology/db-setup') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { db_type, host, port, user, password, database, tables } = body;
      const cfg = { db_type, host, port, user, password, database, tables };
      const result = await dbSetup(cfg);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 问答 ──
  if (req.method === 'POST' && url === '/api/ontology/ask') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { question, kb } = body;
      if (!question || typeof question !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'question 必填' }));
        return;
      }
      // kb 可选: 缺省用当前激活 kb(多租户问答), 显式传入则问该 kb
      // deep_recall: 前端「深度召回」开关, 透传到后端 /api/ask
      const result = await askOntology(question, kb, body.deep_recall);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 本体公理集（转发后端 axiom 路由族）──
  // 前端公理面板用相对路径 /api/axioms*。BFF 没有这条路由时，请求会掉进静态
  // SPA fallback 拿到 index.html（HTTP 200），面板只能报"解析失败"——功能等于不存在。
  if (url === '/api/axioms' || url === '/api/axioms/seed' || url === '/api/axioms/reason') {
    const user = requireAuth(); if (!user) return;
    req.user = user;
    try {
      let result = { ok: false, error: '不支持的请求方法' };
      if (url === '/api/axioms' && req.method === 'GET') {
        const kb = new URL(req.url, 'http://x').searchParams.get('kb') || '';
        if (!kbAllowed(user, kb)) { writeErr(403, { ok: false, error: '无权访问该知识库', forbidden: true }); return; }
        result = await axiomsGet(kb);
      } else if (url === '/api/axioms' && req.method === 'PUT') {
        const body = await bodyJson(req); if (!body) return;
        result = await axiomsSave(body.kb || '', body.axioms || {});
      } else if (url === '/api/axioms/seed' && req.method === 'POST') {
        const body = await bodyJson(req); if (!body) return;
        result = await axiomsSeed(body.kb || '');
      } else if (url === '/api/axioms/reason' && req.method === 'POST') {
        const body = await bodyJson(req); if (!body) return;
        result = await axiomsReason(body.kb || '');
      } else {
        writeErr(405, { ok: false, error: '方法不允许' });
        return;
      }
      // 后端以 400 表达"结构不合规、拒绝保存"，这里透传 4xx，不把拒绝包装成成功
      const code = result && result.ok ? 200 : (result && result.status === 400 ? 400 : 500);
      res.writeHead(code, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-store' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── health ──
  if (url === '/health') {
    // C4 自检: 暴露"后端 API Key 是否已配置"，便于排障（不暴露 key 本身）。
    const _cfg = backendConfig();
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ status: 'ok', uptime: process.uptime(),
                             apiKeyConfigured: _cfg.hasKey, backend: _cfg.url }));
    return;
  }

  // ── API: 本体标准合规度（GB/T 48000.3 描述项 + 命名空间 + SHACL + 类层次 + 导出物）──
  if (req.method === 'GET' && url === '/api/ontology/standard') {
    try {
      const result = await standardCompliance();
      res.writeHead(result.ok ? 200 : 500,
        { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 生成标准导出物（OWL/SHACL/JSON-LD）──
  if (req.method === 'POST' && url === '/api/ontology/standard-export') {
    try {
      const result = await standardExport();
      res.writeHead(result.ok ? 200 : 500,
        { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 建模质量门（标签/定义/外键关系/结构 体检）──
  if (req.method === 'GET' && url.startsWith('/api/ontology/standard-quality')) {
    try {
      const qs = new URL(url, 'http://localhost').searchParams;
      const result = await standardQuality(qs.get('kb') || '');
      res.writeHead(result.ok ? 200 : 500,
        { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 导入层自检（导出物往返是否无损）──
  if (req.method === 'GET' && url === '/api/ontology/standard-roundtrip') {
    try {
      const result = await standardRoundtrip();
      res.writeHead(result.ok ? 200 : 500,
        { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 外部本体对齐（Turtle/JSON-LD 文本 → 与 schema 的同名类匹配报告）──
  if (req.method === 'POST' && url === '/api/ontology/standard-import-align') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const content = (body && body.content) || '';
      const result = await standardImportAlign(content);
      res.writeHead(result.ok ? 200 : 500,
        { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 下载标准导出物（文本直返 + Content-Disposition）──
  if (req.method === 'GET' && url === '/api/ontology/standard-download') {
    try {
      const file = new URL(req.url, 'http://x').searchParams.get('file') || '';
      const r = await standardDownload(file);
      if (!r.ok) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify(r));
        return;
      }
      res.writeHead(200, {
        'Content-Type': file.endsWith('.ttl') ? 'text/turtle;charset=utf-8' : 'application/ld+json;charset=utf-8',
        'Content-Disposition': `attachment; filename="${file}"`,
      });
      res.end(r.text);
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 工厂词典导出（下载；二进制透传后端 /api/kb/:kb/lexicon/export）──
  if (req.method === 'GET' && url === '/api/ontology/lexicon-export') {
    try {
      const sp = new URL(req.url, 'http://x').searchParams;
      const kb = sp.get('kb') || getCurrentKb();
      const bundle = sp.get('bundle') === '1';
      if (!kb) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 必填' }));
        return;
      }
      const r = await lexiconExportRaw(kb, bundle);
      if (!r.ok) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify(r));
        return;
      }
      // HTTP 头只能放 ASCII：kb 名可能含中文，故做 ASCII 兜底 + RFC 5987 的双写法
      const asciiName = r.filename.replace(/[^\x20-\x7e]/g, '_').replace(/["\\]/g, '');
      res.writeHead(200, {
        'Content-Type': r.contentType,
        'Content-Disposition': `attachment; filename="${asciiName}"; filename*=UTF-8''${encodeURIComponent(r.filename)}`,
        'Content-Length': r.buffer.length,
      });
      res.end(r.buffer);
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 工厂词典导入（转发后端 POST /api/kb/:kb/lexicon/import）──
  if (req.method === 'POST' && url === '/api/ontology/lexicon-import') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { kb, content, mode, dry_run: dryRun } = body;
      if (!kb || typeof kb !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 必填' }));
        return;
      }
      const result = await lexiconImport(kb.trim(), content, { mode: mode || 'merge', dryRun: !!dryRun });
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 公共/行业词典清单（转发后端 /api/industry/list）──
  if (req.method === 'GET' && url === '/api/ontology/industry-list') {
    try {
      const result = await industryList();
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 候选池（转发后端 /api/industry/candidates）──
  if (req.method === 'GET' && url.startsWith('/api/ontology/industry-candidates')) {
    try {
      const limit = new URL(req.url, 'http://x').searchParams.get('limit') || 50;
      const result = await industryCandidates(limit);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 吸收企业词典 → 候选池/行业层（转发后端 /api/industry/absorb）──
  if (req.method === 'POST' && url === '/api/ontology/industry-absorb') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { lexicon, industry, threshold } = body;
      if (!lexicon || typeof lexicon !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'lexicon 必填' }));
        return;
      }
      const result = await industryAbsorb(lexicon, industry || '基础', threshold);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── 本体自演进（增量：数据变更后提候选 → 人拍板 → 并入词典）──
  if (url === '/api/ontology/evolve/pending') {
    if (!requireAuth()) return;
    const r = await evolvePending();
    res.writeHead(r.ok ? 200 : 502, { 'Content-Type': 'application/json;charset=utf-8' });
    return res.end(JSON.stringify(r));
  }
  if (url === '/api/ontology/evolve/history') {
    if (!requireAuth()) return;
    const r = await evolveHistory();
    res.writeHead(r.ok ? 200 : 502, { 'Content-Type': 'application/json;charset=utf-8' });
    return res.end(JSON.stringify(r));
  }
  if (req.method === 'POST' && url === '/api/ontology/evolve/confirm') {
    // G4：演进确认是写动作，不再本地直写 —— 先走基座动作契约（ontology.evolve_confirm），
    // 审批通过后由 /api/ontology/evolve/confirm_apply 按回执落地词典。
    const user = requireAuth(); if (!user) return;
    const b = await bodyJson(req); if (!b) return;
    const name = String(b.name || '').trim();
    if (!name) { writeErr(400, { ok: false, error: '候选名必填' }); return; }
    const kb = String(b.kb || user.kb || getCurrentKb() || '').trim();
    if (!kb) { writeErr(400, { ok: false, error: '缺少知识库 kb' }); return; }
    if (baseLink.localWriteAllowed()) {
      // 离线独立部署迁移开关（FO_ALLOW_LOCAL_WRITE=1）：保留旧直写路径
      const r = await evolveConfirm({ name, node: b.node, aliases: b.aliases, cls: b.cls, kb, actor: user.username });
      res.writeHead(r.ok ? 200 : 502, { 'Content-Type': 'application/json;charset=utf-8' });
      return res.end(JSON.stringify(r));
    }
    try {
      const meta = baseLink.kbMeta(kb);
      if (!meta) { writeErr(400, { ok: false, error: '知识库不存在: ' + kb }); return; }
      const { doc: lex } = baseLink.kbLexicon(kb, meta);
      const proj = await baseLink.projectLexiconAsset(kb, meta, lex, 1);
      const reason = String(b.reason || '').trim() || ('演进面板人工确认：' + name);
      const cls = String(b.cls || '').trim() || 'Evolved';
      const act = await baseLink.call('base.action_propose', {
        type_id: baseLink.ACTION_EVOLVE_CONFIRM,
        subject_iri: proj.iri,
        params: { kb, name, cls, reason },
        basis: { source: 'ontology.evolve_panel', kb },
      });
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      return res.end(JSON.stringify({
        ok: true, pending_approval: true, action_id: act.id || '', status: act.status || '',
        kb, name, subject_iri: proj.iri,
        message: '已提交基座动作审批（' + (act.id || '') + '）：待基座待办按本体管理员角色批准并执行后，点「落地生效」并入词典',
      }));
    } catch (err) {
      const code = err && err.code === 503 ? 503 : 400;
      writeErr(code, { ok: false, error: String((err && err.message) || err) });
      return;
    }
  }
  if (req.method === 'POST' && url === '/api/ontology/evolve/confirm_apply') {
    // 落地：按基座动作回执把已批准/已执行的演进确认并入词典（未批准不落地，不退回直写）
    const user = requireAuth(); if (!user) return;
    const b = await bodyJson(req); if (!b) return;
    const aid = String(b.action_id || '').trim();
    if (!aid) { writeErr(400, { ok: false, error: '缺 action_id' }); return; }
    try {
      const act = await baseLink.call('base.action_get', { id: aid });
      if (!act || act.type_id !== baseLink.ACTION_EVOLVE_CONFIRM) {
        writeErr(400, { ok: false, error: '不是本体演进确认动作: ' + aid }); return;
      }
      const params = act.params || {};
      const kb = String(params.kb || '').trim();
      if (!kb || !kbAllowed(user, kb)) {
        writeErr(403, { ok: false, error: '无权访问该知识库', forbidden: true }); return;
      }
      let status = act.status || '';
      let exec = null;
      if (status === 'approved') {
        exec = await baseLink.call('base.action_execute', { action_id: aid });
        status = (exec && exec.status) || '';
        if (status !== 'done') {
          writeErr(409, { ok: false, error: '动作执行未完成：' + String((exec && exec.error) || status), status });
          return;
        }
      } else if (status === 'done') {
        exec = { status: 'done', effect_refs: act.effect_refs || [] };
      } else {
        writeErr(409, { ok: false, error: '动作尚未批准，不能落地（当前 ' + status + '）', status });
        return;
      }
      const r = await evolveConfirm({ name: params.name, cls: params.cls, kb, node: params.node,
                                      actor: user.username });
      if (!r.ok) {
        writeErr(409, { ok: false, error: r.message || '落地失败', action_id: aid, status });
        return;
      }
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      return res.end(JSON.stringify({
        ok: true, applied: true, action_id: aid, status, kb, name: params.name,
        message: r.message || '已落地', version: r.version, node: r.node,
        effect_refs: (exec && exec.effect_refs) || [],
      }));
    } catch (err) {
      const code = err && err.code === 503 ? 503 : 400;
      writeErr(code, { ok: false, error: String((err && err.message) || err) });
      return;
    }
  }
  if (req.method === 'POST' && url === '/api/ontology/evolve/reject') {
    if (!requireAuth()) return;
    const b = JSON.parse((await readBody(req)) || '{}');
    const r = await evolveReject({ name: b.name });
    res.writeHead(r.ok ? 200 : 502, { 'Content-Type': 'application/json;charset=utf-8' });
    return res.end(JSON.stringify(r));
  }
  if (req.method === 'POST' && url === '/api/ontology/evolve/rollback') {
    if (!requireAuth()) return;
    const b = JSON.parse((await readBody(req)) || '{}');
    const r = await evolveRollback(b.target_version == null ? {} : { target_version: b.target_version });
    res.writeHead(r.ok ? 200 : 502, { 'Content-Type': 'application/json;charset=utf-8' });
    return res.end(JSON.stringify(r));
  }
  if (req.method === 'POST' && url === '/api/ontology/evolve/trigger') {
    if (!requireAuth()) return;
    const r = await evolveTrigger();
    res.writeHead(r.ok ? 200 : 502, { 'Content-Type': 'application/json;charset=utf-8' });
    return res.end(JSON.stringify(r));
  }

  // ── API: 企业设置（读）—— 企业主体读基座 org_profile（唯一源，docs/418 G8）──
  if (req.method === 'GET' && url === '/api/ontology/enterprise') {
    const user = req.user;
    const ent = await enterpriseFromBase();
    const data = {
      name: ent.name,
      short: ent.short,
      logo: '',
      industry: ent.industry,
      kb: (user && user.kb) || '',
      onboarded: !!(user && user.onboarded),
      hasConfig: !!ent.name,
      source: ent.source,
      error: ent.error || '',
    };
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
    res.end(JSON.stringify({ ok: true, data }));
    return;
  }
  // ── API: 企业设置（存）—— 只改本应用的「知识库所属行业」选择（行业→kb 联动）；
  //    企业名称/logo/行业主体信息已下沉基座控制台「企业主体」页，不在这里写（docs/418 G8）──
  if (req.method === 'POST' && url === '/api/ontology/enterprise') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const user = req.user;
      if (body.name || body.logo) {
        writeErr(400, { ok: false, error: '企业主体（名称/logo）已下沉基座：请在基座控制台「企业主体」页维护；本页只切换知识库行业' });
        return;
      }
      const patch = { industry: body.industry };
      let ind = null;
      if (body.industry) {
        const all = listIndustries();
        ind = all.find(i => i.name === body.industry) || all.find(i => i.kb === body.industry) || null;
        if (ind && ind.kb) patch.kb = ind.kb; // 行业→kb 联动（kbs.json 已注册）
      }
      // 改行业 → 自动建模（事件驱动）：用新行业数据目录重建该行业 kb 的本体/词典，
      // 使界面显示的"已就绪"是新行业的真实模型，而非旧行业残留。
      if (ind && ind.dir && body.industry !== (user && user.industry)) {
        if (ontologyFresh(ind.dir, ind.kb)) {
          // 该行业本体已建好且比数据新：沿用，不重建
        } else {
        const built = await buildIndustry(ind.dir, ind.kb);
        if (!built.ok) {
          // 建模失败不放行保存（否则界面"已就绪"但模型是旧的，属死角）
          writeErr(500, { ok: false, error: `行业「${ind.name}」自动建模失败：${built.error || ''}` });
          return;
        }
        }
      }
      const result = updateUser(user.username, patch);
      if (!result.ok) { writeErr(500, result); return; }
      const d = result.user;
      // 改行业后把前端激活 kb 一并切到新行业 kb，问答/看板/资产随行
      if (ind && ind.kb) { try { setCurrentKb(ind.kb); } catch (e) { /* 忽略 */ } }
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: true, data: d, industry: ind ? { kb: ind.kb, name: ind.name, icon: ind.icon, dir: ind.dir } : null }));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }

  // ── API: 行业清单（数据驱动，前端行业下拉动态加载）──
  // 返回全部可建模行业 {kb,name,icon,dir}，不再由前端硬编码 7/9 个。
  if (req.method === 'GET' && url === '/api/ontology/industries') {
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
    res.end(JSON.stringify({ ok: true, industries: listIndustries(), current: (req.user && req.user.kb) || '' }));
    return;
  }

// ── API: 行业切换（显式触发自动建模，供 onboarding/欢迎页/一键建模用）──
  // body: {industry} 行业名（kbs.json 全量解析）→ 自动用该行业数据建模并联动 kb。
  if (req.method === 'POST' && url === '/api/ontology/industry-switch') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const user = req.user;
      const industry = String(body.industry || '').trim();
      if (!industry) { writeErr(400, { ok: false, error: 'industry 必填' }); return; }
      const all = listIndustries();
      const ind = all.find(i => i.name === industry) || all.find(i => i.kb === industry);
      if (!ind) { writeErr(400, { ok: false, error: `未知行业：${industry}` }); return; }
      let built = { ok: true, skipped: true };
      if (!ontologyFresh(ind.dir, ind.kb)) {
        built = await buildIndustry(ind.dir, ind.kb);
        if (!built.ok) { writeErr(500, { ok: false, error: `行业「${ind.name}」自动建模失败：${built.error || ''}` }); return; }
      }
      // 联动：企业唯一 kb + 行业 + 前端激活 kb 全部更新到新行业
      const upd = updateUser(user.username, { industry: ind.name, kb: ind.kb });
      if (!upd.ok) { writeErr(500, upd); return; }
      try { setCurrentKb(ind.kb); } catch (e) { /* 忽略 */ }
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: true, data: { ...upd.user, industry: ind.name, kb: ind.kb },
        rebuilt: !built.skipped,   // 让运维一眼看出这次是"已建好沿用"还是"真重建"
        industry: { kb: ind.kb, name: ind.name, icon: ind.icon, dir: ind.dir },
        table: built.table, attrs: built.attrs || [] }));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }


  // ── API: 企业重置（清空当前企业数据 → 重新 onboarding）──
  if (req.method === 'POST' && url === '/api/enterprise/reset') {
    try {
      const user = req.user;
      if (!user || !user.kb) { writeErr(400, { ok: false, error: '无企业数据可重置' }); return; }
      // 重置企业 = 管理员专属（普通成员看不到这个入口，接口层也拦住）
      if (!canResetEnterprise(user)) { writeErr(403, { ok: false, error: '需要管理员权限', forbidden: true }); return; }
      const r = resetKb(user.kb);
      if (!r.ok) { writeErr(500, r); return; }
      // 重置企业字段为未配置 + onboarded=false + kb 清空 → 前端进入引导 onboarding，
      // 下次 onboarding 会用新建/重建的 kb，避免旧中文用户名遗留的 ent_______ 残留。
      const upd = updateUser(user.username, { industry: '', onboarded: false, kb: '' });
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: true, data: upd.ok ? upd.user : null, reset: r }));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }

  // ── API: 引导 onboarding 完成（确认企业 + 选行业 + 建本体后标记已配置解锁功能）──
  if (req.method === 'POST' && url === '/api/enterprise/onboard') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const user = req.user;
      if (!canManageEnterprise(user)) { writeErr(403, { ok: false, error: '需要管理员权限', forbidden: true }); return; }
      const upd = updateUser(user.username, {
        industry: body.industry,
        kb: body.kb || user.kb, onboarded: true,
      });
      if (!upd.ok) { writeErr(500, upd); return; }
      if (upd.user.kb) { try { setCurrentKb(upd.user.kb); } catch (e) { /* 忽略 */ } }
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: true, data: upd.user }));
    } catch (err) { writeErr(500, { ok: false, error: String(err.message || err) }); }
    return;
  }

  // ── API: 上传建模 ──

  // ── API: 多租户知识库列表 + 当前激活 kb ──
  // 单企业收敛：仅返回当前登录用户绑定的唯一 kb（不再暴露其它企业数据）
  if (req.method === 'GET' && url === '/api/ontology/kbs') {
    const user = req.user;
    const all = listKbs();
    const userKb = (user && user.kb) || '';
    // 只保留当前用户的企业 kb —— 管理员例外（要能看全量并切换，否则界面上只有一个库，
    // 2026-11-19 审计实测：admin 绑 seismic 时 kbs 列表只剩 1 条，无法切库）。
    const kbs = (Array.isArray(all.kbs) ? all.kbs : [])
      .filter(k => isAdmin(user) || !userKb || k.key === userKb);
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify({ ok: true, kbs, current: userKb || all.current }));
    return;
  }
  // ── API: 切换当前激活 kb(多租户) ──
  if (req.method === 'POST' && url === '/api/ontology/kb') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const kb = String(body.kb || '').trim();
      if (!kb) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 必填' }));
        return;
      }
      // 2026-11-19 审计修：原来只判非空就写持久态，切到不存在的库也返回成功。
      // 后端 /api/kb/active 是校验存在性的，BFF 这条路径没有 —— 补上，口径对齐。
      const known = (listKbs().kbs || []).some(k => k.key === kb);
      if (!known) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: '未知知识库: ' + kb }));
        return;
      }
      setCurrentKb(kb);
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: true, current: kb }));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 代码版本（读 codes/run.py 的 __version__，单一事实源）──
  if (url === '/api/ontology/version') {
    let version = '0.6.1';
    try {
      const runSrc = readFileSync(join(__dirname, '..', '..', 'codes', 'run.py'), 'utf-8');
      const m = runSrc.match(/__version__\s*=\s*["']([^"']+)["']/);
      if (m) version = m[1];
    } catch (e) { /* 忽略，用默认 */ }
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify({ ok: true, version }));
    return;
  }

  // ── API: 模型配置（读/切）──
  if (url === '/api/ontology/model' && req.method === 'GET') {
    try {
      const result = await getModel();
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }
  if (url === '/api/ontology/model' && req.method === 'POST') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const result = await setModel(body.key);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 模型配置（完整读/写，api_key 脱敏）──
  if (url === '/api/ontology/models' && req.method === 'GET') {
    try {
      const result = await getModels();
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }
  if (url === '/api/ontology/models' && req.method === 'POST') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const result = await saveModels(body);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 智能分析（统计+洞察，前端画图+报告）──
  if (req.method === 'POST' && url === '/api/ontology/analyze') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { question, kb } = body;
      if (!question || typeof question !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'question 必填' }));
        return;
      }
      const result = await analyzeOntology(question, kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 模型结构（可视化）──
  if (req.method === 'GET' && url === '/api/ontology/schema') {
    try {
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || (req.user && req.user.kb) || '';
      const result = await schemaOntology(kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 模型结构图（图结构 nodes/edges，供 ECharts 力导向图渲染）──
  if (req.method === 'GET' && url === '/api/ontology/graph') {
    try {
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || '';
      const result = await graphOntology(kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result.ok ? { ok: true, nodes: result.graph.nodes, edges: result.graph.edges, classes: result.classes || [] } : result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

// ── API: 数据列表/读取（免手选文件直接体验）──
  if (req.method === 'GET' && url === '/api/ontology/examples') {
    res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify({ ok: true, examples: listExamples() }));
    return;
  }
  if (req.method === 'GET' && url === '/api/ontology/example') {
    const path = new URL(req.url, 'http://x').searchParams.get('path');
    const result = readExample(path);
    res.writeHead(result.ok ? 200 : 400, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify(result));
    return;
  }

  // ── API: 文件浏览框（默认到 data_valve 示例目录，目录导航；学习 solo-agent-kit /api/browse）──
  if (req.method === 'GET' && url === '/api/ontology/browse') {
    const dir = new URL(req.url, 'http://x').searchParams.get('dir') || '';
    const result = browse(dir);
    res.writeHead(result.ok ? 200 : 400, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify(result));
    return;
  }
  // ── API: 读取浏览框选中的数据文件内容（仅 codes/ 内 .csv/.json，防穿越）──
  if (req.method === 'GET' && url === '/api/ontology/read-data') {
    const path = new URL(req.url, 'http://x').searchParams.get('path');
    const result = readDataFile(path);
    res.writeHead(result.ok ? 200 : 400, { 'Content-Type': 'application/json;charset=utf-8' });
    res.end(JSON.stringify(result));
    return;
  }

  // ── API: 聚合统计（可视化）──
  if (req.method === 'GET' && url === '/api/ontology/stats') {
    try {
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || (req.user && req.user.kb) || '';
      const result = await statsOntology(kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 评测（转发后端 /api/eval/benchmark，SPA 展示层）──
  if (req.method === 'GET' && url === '/api/ontology/eval-benchmark') {
    try {
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || '';
      const result = await evalBenchmark(kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 隔离评测（转发后端 POST /api/eval/isolate，自定义问题集逐题作答）──
  if (req.method === 'POST' && url === '/api/ontology/eval-isolate') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { kb, questions } = body;
      const result = await evalIsolate(kb, questions);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 知识库列表（转发后端 /api/knowledge/list）──
  if (req.method === 'GET' && url === '/api/ontology/knowledge-list') {
    try {
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || '';
      const result = await knowledgeList(kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 知识库上传文档（multipart 透传后端 /api/knowledge/ingest）──
  if (req.method === 'POST' && url === '/api/ontology/knowledge-ingest') {
    try {
      const contentType = String(req.headers['content-type'] || '');
      if (!contentType.toLowerCase().includes('multipart/form-data')) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'Content-Type 必须为 multipart/form-data' }));
        return;
      }
      const raw = await readRawBody(req, 60 * 1024 * 1024);
      const result = await knowledgeIngest(contentType, raw);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 知识库删除文档（转发后端 /api/knowledge/delete）──
  if (req.method === 'POST' && url === '/api/ontology/knowledge-delete') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { kb, doc_id } = body;
      if (!kb || !doc_id) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 和 doc_id 必填' }));
        return;
      }
      const result = await knowledgeDelete(kb, doc_id);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 知识库检索（转发后端 /api/knowledge/query，供查看文档切块）──
  if (req.method === 'POST' && url === '/api/ontology/knowledge-query') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { kb, q, top_k } = body;
      if (!q) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'q 必填' }));
        return;
      }
      const result = await knowledgeQuery(kb, q, top_k);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 资产列表（转发后端 /api/assets/list）──
  if (req.method === 'GET' && url === '/api/ontology/assets-list') {
    try {
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || '';
      const result = await assetsList(kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 资产快照（转发后端 /api/assets/snapshot）──
  if (req.method === 'POST' && url === '/api/ontology/assets-snapshot') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { kb, changelog } = body;
      if (!kb || typeof kb !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 必填' }));
        return;
      }
      const result = await assetsSnapshot(kb, changelog);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 资产回滚（转发后端 /api/assets/rollback）──
  if (req.method === 'POST' && url === '/api/ontology/assets-rollback') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { kb, version } = body;
      if (!kb || typeof kb !== 'string' || !version || typeof version !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 和 version 必填' }));
        return;
      }
      const result = await assetsRollback(kb, version);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 自助建模 · AI 建议（转发后端 /api/ontology/suggest，只读预览不落盘）──
  if (req.method === 'POST' && url === '/api/ontology/suggest') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const { kb, data_dir } = body;
      if (!kb || typeof kb !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 必填' }));
        return;
      }
      const result = await suggestOntologySchema(kb.trim(), data_dir);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 自助建模 · 人拍板确认生效（转发后端 /api/ontology/confirm）──
  // body 上限放宽：人工编辑后的完整 schema（含全部实体属性）可能较大
  if (req.method === 'POST' && url === '/api/ontology/confirm') {
    try {
      const body = await bodyJson(req, 8 * 1024 * 1024); if (!body) return;
      const { kb, schema, data_dir, hierarchy_confirmed, extensions_confirmed } = body;
      if (!kb || typeof kb !== 'string') {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'kb 必填' }));
        return;
      }
      const result = await confirmOntologySchema(kb.trim(), schema, data_dir, hierarchy_confirmed === true, extensions_confirmed === true);
      // A1(2026-09-25): 人拍板确认生效 = 该企业切到新库。把登录用户的绑定 kb 一并更新到新库，
      // 并把激活态落到持久态（setCurrentKb 写 active_ontology.json），否则门禁每请求
      // 会按旧的 user.kb 把激活态回退，"建哪个激活哪个"被抵消。
      if (result && result.ok && req.user && req.user.username) {
        try { updateUser(req.user.username, { kb: kb.trim(), onboarded: true }); } catch (e) { /* 忽略 */ }
        try { setCurrentKb(kb.trim()); } catch (e) { /* 忽略 */ }
      }
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 自助建模 · 候选数据目录（从真实数据枚举，不写死）──
  // 来源 = ① kbs.json 里所有已注册 kb 的 data_dir ② 套件 codes/ 下真实存在的 data* 目录。
  // 每项附证据：是否存在 / csv 个数 / 被哪些 kb 注册 / 建议 kb / 是否外部目录。
  if (req.method === 'GET' && url === '/api/ontology/selfmodel/candidates') {
    try {
      const result = selfmodelCandidates();
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 自助建模 · 选中目录校验（存在/可读/含csv/占用冲突/危险路径/外部目录）──
  if (req.method === 'POST' && url === '/api/ontology/selfmodel/validate') {
    try {
      const body = await bodyJson(req); if (!body) return;
      const result = validateDataDir(body.kb, body.dir);
      res.writeHead(result.ok ? 200 : 400, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 自助建模 · 甲方自助接入（multipart 原样透传后端 /api/ontology/self-onboard）──
  // 上传数据文件 → 后端落盘 codes/data_<kb>/ → 自动建模+词典 → 返回可用 kb。
  if (req.method === 'POST' && url === '/api/ontology/self-onboard') {
    try {
      const contentType = String(req.headers['content-type'] || '');
      if (!contentType.toLowerCase().includes('multipart/form-data')) {
        res.writeHead(400, { 'Content-Type': 'application/json;charset=utf-8' });
        res.end(JSON.stringify({ ok: false, error: 'Content-Type 必须为 multipart/form-data' }));
        return;
      }
      const raw = await readRawBody(req, 60 * 1024 * 1024);
      const result = await selfOnboard(contentType, raw);
      // A1(2026-09-25): 自助接入成功 = 该企业切到新库（同上，避免门禁回退激活态）。
      const _newKb = (result && result.data && result.data.kb) || '';
      if (result && result.ok && _newKb && req.user && req.user.username) {
        try { updateUser(req.user.username, { kb: _newKb, onboarded: true }); } catch (e) { /* 忽略 */ }
        try { setCurrentKb(_newKb); } catch (e) { /* 忽略 */ }
      }
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 评测聚合（一次返回 benchmark + knowledge + assets，供 SPA 单 tab）──
  if (req.method === 'GET' && url === '/api/ontology/eval') {
    try {
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || '';
      // 并发拉取三组数据，任一失败不阻断整体（各子块带独立 ok 标志）
      const [benchmark, knowledge, assets] = await Promise.all([
        evalBenchmark(kb), knowledgeList(kb), assetsList(kb),
      ]);
      const result = { ok: true, kb, eval: benchmark, knowledge, assets };
      res.writeHead(200, { 'Content-Type': 'application/json;charset=utf-8', 'Cache-Control': 'no-cache, no-store, must-revalidate' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── API: 产线属性（多表 join）──
  if (req.method === 'GET' && url.startsWith('/api/ontology/line/')) {
    try {
      const lineId = decodeURIComponent(url.split('/').pop());
      const kb = new URL(req.url, 'http://x').searchParams.get('kb') || (req.user && req.user.kb) || '';
      const result = await lineInfo(lineId, kb);
      res.writeHead(result.ok ? 200 : 500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify(result));
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json;charset=utf-8' });
      res.end(JSON.stringify({ ok: false, error: String(err.message || err) }));
    }
    return;
  }

  // ── 统一登录：企业基座（壳）带 ?code= 打开时，用一次性授权码换本系统会话 ──
  // 前端零改动：换到会话后把 token 注入首页 localStorage（前端本来就读这个 key）。
  if (url === '/' && req.method === 'GET' && /[?&]code=/.test(req.url)) {
    const code = new URL(req.url, 'http://127.0.0.1').searchParams.get('code') || '';
    const out = await ssoFromBase(code);
    if (out.ok) {
      const idx = join(DIST_DIR, 'index.html');
      if (existsSync(idx)) {
        const html = readFileSync(idx, 'utf-8').replace('</head>',
          `<script>try{localStorage.setItem('factory_enterprise_token',${JSON.stringify(out.token)});` +
          `history.replaceState(null,'','/')}catch(e){}</script></head>`);
        res.writeHead(200, { 'Content-Type': 'text/html;charset=utf-8' });
        res.end(html);
        return;
      }
    }
    // 换不到就照常给首页（前端显示登录页），但把真因打到服务端日志，不假装成功
    console.warn('[sso] 换身份失败：' + (out.error || 'unknown'));
  }

  // ── 静态服务 public/ ──
  // 安全：先规范化，再断言目标仍在 DIST_DIR 内。BFF 监听 0.0.0.0（局域网可达），
  // 之前 join(DIST_DIR, url) 会把 ../ 折叠出去——实测 GET /../package.json 能读到 web/package.json，
  // GET /../../config/base.json 能读到应用对基座的明文 token。
  let path = url === '/' ? '/index.html' : url;
  if (!extname(path)) path = '/index.html';
  let filePath;
  try {
    const rel = decodeURIComponent(path).replace(/^\/+/, '').replace(/\\/g, '/');
    filePath = resolve(DIST_DIR, rel);
  } catch (e) {
    writeErr(400, { ok: false, error: 'bad_path' });
    return;
  }
  if (filePath !== DIST_DIR && !filePath.startsWith(DIST_DIR + sep)) {
    writeErr(403, { ok: false, error: 'forbidden_path' });
    return;
  }
  if (existsSync(filePath) && !existsSync(filePath + '.map')) {
    const ext = extname(filePath);
    res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
    res.end(readFileSync(filePath));
  } else {
    // SPA fallback
    const idx = join(DIST_DIR, 'index.html');
    if (existsSync(idx)) {
      res.writeHead(200, { 'Content-Type': 'text/html;charset=utf-8' });
      res.end(readFileSync(idx));
    } else {
      res.writeHead(404, { 'Content-Type': 'text/plain;charset=utf-8' });
      res.end('前端未构建。请先运行 npm run build');
    }
  }
});

server.listen(PORT, process.env.HOST || '127.0.0.1', async () => {
  console.log(`工厂本体问答服务已启动: http://localhost:${PORT}`);
  // 启动自检：后端 key 不通时，建模/问答会全部 401，而用户看到的是"登录过期"——
  // 这类误导排查成本极高，启动时就把真因打到控制台。
  try {
    const cfg = backendConfig();
    const resp = await fetch(cfg.url + '/api/kbs', {
      headers: cfg.key ? { 'X-API-Key': cfg.key } : {},
    });
    if (resp.status === 401 || resp.status === 403) {
      console.warn(`[自检] 后端鉴权失败（HTTP ${resp.status}）：BFF 的 API Key ` +
        (cfg.key ? `与后端不一致` : `未配置`) +
        `。改 web/server/apiserver.config.json 的 apiKey 或环境变量 API_KEY，使其等于后端 FOOD_READ_KEY。`);
    } else {
      console.log(`[自检] 后端鉴权通过（HTTP ${resp.status}）`);
    }
  } catch (e) {
    console.warn(`[自检] 连不上后端 ${process.env.API_URL || 'http://127.0.0.1:8000'}：${e && e.message}`);
  }
  console.log(`   建模: POST /api/ontology/setup  |  问答: POST /api/ontology/ask`);
});
