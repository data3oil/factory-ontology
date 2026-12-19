<script>
  let { kb = '' } = $props();
  import { onMount } from 'svelte';

    import { evolvePending, evolveConfirm, evolveConfirmApply, evolveReject, evolveRollback, evolveHistory, evolveTrigger, getToken } from '../lib/api.js';

  let version = $state(0);
  let pending = $state([]);
  let snapshots = $state([]);
  let rejected = $state(0);
  let err = $state('');
  let msg = $state('');
  let busy = $state('');
  let openName = $state('');
  let showHistory = $state(false);
  let classList = $state([]);
  let clsPick = $state({});
  // G4：已提交基座动作审批、待落地的演进确认：{ [候选名]: { action_id, kb, cls } }
  let submitted = $state({});

  const hasSnapshots = $derived(snapshots.length > 0);

  async function refresh() {
    err = '';
    try {
      const p = await evolvePending();
      if (p && p.ok === false) throw new Error(p.message || 'pending 失败');
      version = p.version ?? version;
      pending = Array.isArray(p.pending) ? p.pending : [];
      const h = await evolveHistory();
      if (h && h.ok === false) throw new Error(h.message || 'history 失败');
      version = h.version ?? version;
      snapshots = Array.isArray(h.snapshots) ? h.snapshots : [];
      rejected = h.rejected ?? 0;
      await loadClasses();
    } catch (e) {
      err = String(e && e.message ? e.message : e);
    }
  }

  async function act(kind, path, body) {
    if (busy) return;
    busy = kind;
    msg = '';
    err = '';
    try {
      const r = path.includes('/confirm') ? await evolveConfirm(body)
              : path.includes('/reject') ? await evolveReject(body)
              : path.includes('/rollback') ? await evolveRollback(body)
              : path.includes('/trigger') ? await evolveTrigger()
              : await evolvePending();
      if (r && r.ok === false) throw new Error(r.message || '操作失败');
      msg = r.message || '操作成功';
      if (typeof r.version === 'number') version = r.version;
      await refresh();
    } catch (e) {
      err = String(e && e.message ? e.message : e);
    } finally {
      busy = '';
    }
  }

  function confirm(name) {
    const cls = clsPick[name] || 'Evolved';
    if (busy) return;
    busy = 'confirm:' + name; msg = ''; err = '';
    evolveConfirm({ name, cls, kb }).then(async (r) => {
      if (r && r.ok === false) throw new Error(r.error || r.message || '提交失败');
      if (r && r.pending_approval) {
        submitted = { ...submitted, [name]: { action_id: r.action_id || '', kb: r.kb || kb, cls: r.cls || cls } };
        msg = r.message || '已提交基座动作审批';
      } else {
        msg = (r && (r.message || r.error)) || '操作成功';
        await refresh();
      }
    }).catch((e) => { err = String((e && e.message) ? e.message : e); })
      .finally(() => { busy = ''; });
  }
  // G4：批准执行后的落地 —— 调基座回执接口并把候选并入词典；未批准时基座会拒（保持待审批状态可重试）
  function applySubmitted(name) {
    const it = submitted[name];
    if (busy || !it || !it.action_id) return;
    busy = 'apply:' + name; msg = ''; err = '';
    evolveConfirmApply(it.action_id).then(async (r) => {
      if (r && r.ok === false) throw new Error(r.error || r.message || '落地失败');
      msg = (r && r.message) || '已落地生效';
      const next = { ...submitted }; delete next[name]; submitted = next;
      await refresh();
    }).catch((e) => { err = String((e && e.message) ? e.message : e); })
      .finally(() => { busy = ''; });
  }
  function reject(name) { act('reject:' + name, '/api/ontology/evolve/reject', { name }); }
  function trigger() { act('trigger', '/api/ontology/evolve/trigger', {}); }
  function rollback() {
    const target = snapshots.length >= 2 ? snapshots[snapshots.length - 2] : undefined;
    act('rollback', '/api/ontology/evolve/rollback', target != null ? { target_version: target } : {});
  }
  function toggle(name) { openName = openName === name ? '' : name; }

  async function loadClasses() {
    try {
      const _t = getToken();
      const _h = _t ? { Authorization: 'Bearer ' + _t } : {};
      const r = await fetch('/api/ontology/graph?kb=' + encodeURIComponent(kb), { cache: 'no-store', headers: _h });
      const d = await r.json();
      // 后端从 .nt 里取的真类（含中文 label），不再从实例名硬切
      classList = Array.isArray(d && d.classes) ? d.classes : [];
    } catch (e) {
      classList = [];
    }
  }

  onMount(() => { refresh(); });
</script>

<div class="panel">
  <div class="head">
    <span class="title">本体自演进</span>
    <span class="ver">v{version}</span>
    <span class="kb">{kb}</span>
    <button class="btn" disabled={!!busy} onclick={refresh}>刷新</button>
    <button class="btn primary" disabled={!!busy} onclick={trigger}>重新提取候选</button>
  </div>

  {#if err}<div class="err">{err}</div>{/if}
  {#if msg}<div class="msg">{msg}</div>{/if}

  <div class="list">
    {#if pending.length === 0}
      <div class="empty">暂无待确认候选</div>
    {:else}
      {#each pending as c (c.name)}
        <div class="row">
          <div class="line" role="button" tabindex="0" onclick={() => toggle(c.name)} onkeydown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(c.name); } }}>
            <span class="name">{c.name}</span>
            <span class="count">出现 {c.count} 次</span>
            <span class="caret">{openName === c.name ? '收起' : '展开'}</span>
            <select class="cls" value={clsPick[c.name] || 'Evolved'} disabled={!!busy}
              onclick={(e) => e.stopPropagation()}
              onchange={(e) => { clsPick = { ...clsPick, [c.name]: e.currentTarget.value }; }}>
              <option value="Evolved">其他/未定</option>
              {#each classList as g}<option value={g.cls} title={g.cls}>{g.label || g.cls}</option>{/each}
            </select>
            {#if submitted[c.name]}
              <span class="wait">待审批</span>
              <button class="btn ok" disabled={!!busy} onclick={(e) => { e.stopPropagation(); applySubmitted(c.name); }}>落地生效</button>
            {:else}
              <button class="btn ok" disabled={!!busy} onclick={(e) => { e.stopPropagation(); confirm(c.name); }}>确认</button>
            {/if}
            <button class="btn no" disabled={!!busy} onclick={(e) => { e.stopPropagation(); reject(c.name); }}>拒绝</button>
          </div>
          {#if openName === c.name}
            <div class="sample">
              {#if c.sample}<pre>{typeof c.sample === 'string' ? c.sample : JSON.stringify(c.sample, null, 2)}</pre>{:else}<span class="muted">无例句</span>{/if}
            </div>
          {/if}
        </div>
      {/each}
    {/if}
  </div>

  <div class="foot">
    <button class="btn link" onclick={() => (showHistory = !showHistory)}>
      历史与回退 {showHistory ? '收起' : '展开'}
    </button>
    {#if showHistory}
      <div class="hist">
        <div class="hrow"><span class="k">当前版本</span><span class="v">v{version}</span></div>
        <div class="hrow"><span class="k">快照</span><span class="v">{snapshots.length ? snapshots.join(', ') : '无'}</span></div>
        <div class="hrow"><span class="k">待确认</span><span class="v">{pending.length}</span></div>
        <div class="hrow"><span class="k">已拒绝</span><span class="v">{rejected}</span></div>
        {#if hasSnapshots}
          <button class="btn warn" disabled={!!busy} onclick={rollback}>回退到上一版</button>
        {/if}
      </div>
    {/if}
  </div>
</div>

<style>
  .panel {
    background: var(--bg-subtle);
    color: #1f2d2a;
    border: 1px solid var(--brand-line);
    border-radius: var(--radius-md);
    padding: 12px 14px;
    font-size: var(--fs-14);
    line-height: 1.5;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--brand-line);
  }
  .title { font-weight: 600; color: var(--brand); }
  .ver { color: #7c5cff; font-weight: 600; }
  .kb { color: var(--text-muted); font-size: var(--fs-12); }
  .btn {
    border: 1px solid var(--brand-line);
    background: var(--bg-card);
    color: #1f2d2a;
    border-radius: var(--radius-sm);
    padding: 3px 10px;
    font-size: var(--fs-13);
    cursor: pointer;
  }
  .btn:hover:not(:disabled) { border-color: var(--brand); }
  .btn:disabled { opacity: 0.5; cursor: not-allowed; }
  .btn.primary { background: var(--brand); color: var(--text-inverse); border-color: var(--brand); }
  .btn.ok { color: var(--brand); border-color: var(--brand-line); }
  .btn.no { color: var(--danger-fg); border-color: var(--danger-line); }
  .btn.warn { background: #7c5cff; color: var(--text-inverse); border-color: #7c5cff; margin-top: 6px; }
  .btn.link { border: none; background: none; color: var(--brand); padding: 4px 0; }
  .err { color: var(--danger-fg); background: var(--danger-bg); border: 1px solid var(--danger-line); border-radius: var(--radius-sm); padding: 6px 10px; margin-top: 8px; }
  .msg { color: var(--brand); background: var(--brand-soft); border: 1px solid var(--brand-line); border-radius: var(--radius-sm); padding: 6px 10px; margin-top: 8px; }
  .list { margin-top: 8px; }
  .empty { color: var(--text-muted); padding: 10px 2px; }
  .row { border-bottom: 1px solid var(--brand-soft); }
  .line { display: flex; align-items: center; gap: 10px; padding: 7px 2px; cursor: pointer; }
  .name { font-weight: 600; }
  .count { color: var(--text-muted); font-size: var(--fs-12); }
  .cls {
    font-size: var(--fs-12);
    border: 1px solid var(--brand-line);
    border-radius: var(--radius-xs);
    padding: 1px 4px;
    background: var(--bg-card);
    color: #1f2d2a;
    max-width: 150px;
  }
  .caret { color: #7c5cff; font-size: var(--fs-12); margin-left: auto; }
  .wait { color: var(--text-muted); font-size: var(--fs-12); border: 1px solid var(--brand-line); border-radius: var(--radius-xs); padding: 1px 6px; }
  .sample { padding: 4px 2px 10px; }
  .sample pre { background: var(--bg-card); border: 1px solid var(--brand-line); border-radius: var(--radius-sm); padding: 8px; margin: 0; font-size: var(--fs-12); overflow: auto; }
  .muted { color: var(--text-muted); font-size: var(--fs-12); }
  .foot { margin-top: 10px; }
  .hist { margin-top: 6px; padding: 8px 10px; background: var(--bg-card); border: 1px solid var(--brand-line); border-radius: var(--radius-sm); }
  .hrow { display: flex; gap: 10px; padding: 2px 0; }
  .hrow .k { color: var(--text-muted); min-width: 72px; }
  .hrow .v { color: #1f2d2a; }
</style>

<!--
《人工验收清单》
① 打开面板能看到版本号：顶部「v{version}」应显示后端返回的当前版本（初始 0 或实际值）。
② 点「重新提取候选」后列表有变化或无变化能解释：调用 trigger 后重调 pending，列表条数/名称应与后端候选一致；无变化说明后端未产生新候选。
③ 点确认后进入基座动作审批：msg 显示已提交（含动作号），该行出现「待审批」与「落地生效」；
   基座待办里按本体管理员角色批准并执行后点「落地生效」，版本号 +1、候选并入词典并移出待确认区。
   （未配置基座连接或未注入 BASE_APP_TOKEN 时确认会明确报错，不会退回本地直写）
-->