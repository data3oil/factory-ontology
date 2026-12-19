// base_link.js — 工厂本体 ↔ 企业基座：动作契约通道（G4）
// 写动作（本体演进确认）不再本地直写：先 base.action_propose 进基座审批，
// 批过后 base.action_execute 出回执，再按回执落本地词典。
// 连接配置复用 config/base.json（base_url / token / enabled），令牌优先取环境变量 BASE_APP_TOKEN。
import { readFileSync, existsSync } from 'fs';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const KIT = join(__dirname, '..', '..', 'codes');
const BASE_CFG = join(__dirname, '..', '..', 'config', 'base.json');
export const ACTION_EVOLVE_CONFIRM = 'ontology.evolve_confirm';

export class BaseLinkError extends Error {
  constructor(message, code) {
    super(message);
    this.name = 'BaseLinkError';
    this.code = code || 0;
  }
}

export function cfg() {
  let c = {};
  try {
    if (existsSync(BASE_CFG)) c = JSON.parse(readFileSync(BASE_CFG, 'utf8')) || {};
  } catch (e) { c = {}; }
  const token = String(process.env.BASE_APP_TOKEN || c.token || '').trim();
  const url = String(process.env.BASE_URL || c.base_url || 'http://127.0.0.1:8790').replace(/\/+$/, '');
  let enabled = !!c.enabled;
  if (process.env.BASE_ENABLED != null) {
    enabled = !['0', 'false', ''].includes(String(process.env.BASE_ENABLED).toLowerCase());
  }
  return { url, token, enabled };
}

/** 基座连接是否可用（开关开且令牌在）。 */
export function baseReady() {
  const c = cfg();
  return !!(c.enabled && c.token);
}

/** 离线独立部署的迁移开关：显式 FO_ALLOW_LOCAL_WRITE=1 才退回本地直写，默认 fail-closed。 */
export function localWriteAllowed() {
  return process.env.FO_ALLOW_LOCAL_WRITE === '1';
}

/** 调基座能力（/cap/<能力名>），失败抛 BaseLinkError（带 HTTP 状态码）。 */
export async function call(cap, payload, timeout = 20000) {
  const c = cfg();
  if (!c.enabled) {
    throw new BaseLinkError('基座连接未启用（config/base.json enabled=false），写动作必须经基座动作契约', 503);
  }
  if (!c.token) {
    throw new BaseLinkError('基座应用令牌未注入（环境变量 BASE_APP_TOKEN），写动作必须经基座动作契约', 503);
  }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  let resp;
  try {
    resp = await fetch(c.url + '/cap/' + cap, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + c.token },
      body: JSON.stringify(payload || {}),
      signal: ctrl.signal,
    });
  } catch (e) {
    throw new BaseLinkError('基座不可达（' + c.url + '）：' + String((e && e.message) || e).slice(0, 120), 503);
  } finally {
    clearTimeout(timer);
  }
  const raw = await resp.text();
  let j = null;
  try { j = JSON.parse(raw || '{}'); } catch (e) { j = null; }
  if (!j || j.ok === false) {
    const err = String((j && j.error) || ('基座返回 HTTP ' + resp.status + ' ' + raw.slice(0, 160)));
    throw new BaseLinkError(err, resp.status || 400);
  }
  return j.data || {};
}

/** 与基座 subjects._slug 同口径：非字母数字转 '-'，小写，首字符非字母数字补 x，截 64。 */
export function slugLocal(localId) {
  let s = Array.from(String(localId)).map((ch) => (/[\p{L}\p{N}]/u.test(ch) ? ch.toLowerCase() : '-')).join('');
  s = s.replace(/^-+|-+$/g, '');
  if (!s || !/^[\p{L}\p{N}]/u.test(s[0])) s = 'x' + s;
  return s.slice(0, 64);
}

/** kb 的词典资产主体 IRI（与基座 extensions/ontology 适配器同一命名：ontology-kb-lexicon-<kb>）。 */
export function assetIri(kb) {
  return 'ent:Asset/' + slugLocal('ontology-kb-lexicon_' + String(kb || ''));
}

/** 读 kbs.json 里某 kb 的登记（不存在返回 null）。 */
export function kbMeta(kb) {
  try {
    const doc = JSON.parse(readFileSync(join(KIT, 'config', 'kbs.json'), 'utf-8')) || {};
    const meta = (doc.kbs || {})[kb];
    return meta && typeof meta === 'object' ? meta : null;
  } catch (e) { return null; }
}

/** 读该 kb 的词典文件（相对 codes/config），返回 {file, doc}；读不到抛错（不猜）。 */
export function kbLexicon(kb, meta) {
  const file = String((meta && meta.lexicon) || ('lexicon_' + kb + '.json'));
  const p = join(KIT, 'config', file);
  if (!existsSync(p)) throw new BaseLinkError('词典文件不存在：' + file, 400);
  let doc;
  try { doc = JSON.parse(readFileSync(p, 'utf-8')); } catch (e) {
    throw new BaseLinkError('词典文件不可读：' + file, 400);
  }
  if (!doc || typeof doc !== 'object') throw new BaseLinkError('词典文件格式不对：' + file, 400);
  return { file, doc };
}

/**
 * 读基座企业主体（docs/418：企业主体唯一源=基座 org_profile，按令牌租户隔离）。
 * GET {base}/v1/org_profile 只读；返回 {sections:{identity:{...},business:{...}}, version, filled}。
 * 基座未启用/不可达/未填 → 返回 {ok:false, error}，调用方如实留空，不猜不硬编码。
 */
export async function orgProfile(timeout = 8000) {
  const c = cfg();
  if (!c.enabled || !c.token) {
    return { ok: false, error: '基座企业主体未接入（config/base.json enabled/token 缺失）' };
  }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const resp = await fetch(c.url + '/v1/org_profile', {
      method: 'GET',
      headers: { Authorization: 'Bearer ' + c.token },
      signal: ctrl.signal,
    });
    const raw = await resp.text();
    let j = null;
    try { j = JSON.parse(raw || '{}'); } catch (e) { j = null; }
    if (!j || j.ok !== true || !j.data) {
      return { ok: false, error: '基座主体读取失败：HTTP ' + resp.status + ' ' + String((j && j.error) || raw).slice(0, 120) };
    }
    const d = j.data || {};
    return { ok: true, sections: d.sections || {}, version: d.version || 0, filled: d.filled || [] };
  } catch (e) {
    return { ok: false, error: '基座不可达（' + c.url + '）：' + String((e && e.message) || e).slice(0, 120) };
  } finally {
    clearTimeout(timer);
  }
}

/** 从基座主体 sections 取展示用企业身份（身份名称/简称/行业来自唯一源，不读本地）。 */
export function identityOf(prof) {
  const secs = (prof && prof.sections) || {};
  const ident = (secs.identity && typeof secs.identity === 'object') ? secs.identity : {};
  const biz = (secs.business && typeof secs.business === 'object') ? secs.business : {};
  const lines = Array.isArray(biz.business_lines) ? biz.business_lines : [];
  let industry = String(biz.industry || '').trim();
  if (!industry && lines.length) {
    const first = lines[0];
    industry = String((first && (first.name || first.label)) || first || '').trim();
  }
  return {
    name: String(ident.name || '').trim(),
    short: String(ident.short || '').trim(),
    industry,
  };
}

/**
 * 把该 kb 的词典资产投影到基座（写只走 ontology.project 唯一写口）。
 * 资产主体 + 词表事实（asset.name / kb.attr_count / kb.type_count / kb.status_count /
 * kb.source_file / kb.description），与基座适配器同一口径，幂等。
 */
export async function projectLexiconAsset(kb, meta, lex, version) {
  const attrs = (lex && lex.attr_cn2en) || {};
  const types = (lex && lex.type_cn2en) || {};
  const statuses = (lex && lex.status_cn2en) || {};
  const label = 'lexicon_' + kb + '（' + Object.keys(attrs).length + ' 个属性）';
  const iri = assetIri(kb);
  const facts = [
    { iri, attr: 'asset.name', value: label },
    { iri, attr: 'kb.attr_count', value: Object.keys(attrs).length },
    { iri, attr: 'kb.type_count', value: Object.keys(types).length },
    { iri, attr: 'kb.status_count', value: Object.keys(statuses).length },
    { iri, attr: 'kb.source_file', value: (meta && meta.lexicon) || ('lexicon_' + kb + '.json') },
  ];
  const desc = String((lex && lex.description) || '').slice(0, 120);
  if (desc) facts.push({ iri, attr: 'kb.description', value: desc });
  const out = await call('ontology.project', {
    app_id: 'ontology',
    source: 'ontology.evolve_confirm',
    version: String(version || 1),
    subjects: [{ kind: 'asset', local_id: 'ontology-kb-lexicon_' + kb, zh: label, owner: 'ontology' }],
    facts,
  });
  const rejected = Array.isArray(out.rejected) ? out.rejected : [];
  if (rejected.length) {
    throw new BaseLinkError('词典资产投影被基座拒：' + String(rejected[0].reason || '').slice(0, 160), 400);
  }
  return { iri, label, counts: { attrs: Object.keys(attrs).length, types: Object.keys(types).length, statuses: Object.keys(statuses).length } };
}
