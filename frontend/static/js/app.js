'use strict';

const STATE = {
  activeSection:     'dashboard',
  selectedAccountId: '',
  tagPolicy:         [],
  auditData:         [],
};

const REGIONS = [
  {value:'all',            label:'All Regions'},
  {value:'us-east-1',      label:'us-east-1'},
  {value:'us-east-2',      label:'us-east-2'},
  {value:'us-west-1',      label:'us-west-1'},
  {value:'us-west-2',      label:'us-west-2'},
  {value:'ca-central-1',   label:'ca-central-1'},
  {value:'eu-west-1',      label:'eu-west-1'},
  {value:'eu-west-2',      label:'eu-west-2'},
  {value:'eu-west-3',      label:'eu-west-3'},
  {value:'eu-central-1',   label:'eu-central-1'},
  {value:'eu-north-1',     label:'eu-north-1'},
  {value:'ap-south-1',     label:'ap-south-1'},
  {value:'ap-southeast-1', label:'ap-southeast-1'},
  {value:'ap-southeast-2', label:'ap-southeast-2'},
  {value:'ap-northeast-1', label:'ap-northeast-1'},
  {value:'ap-northeast-2', label:'ap-northeast-2'},
  {value:'sa-east-1',      label:'sa-east-1'},
];

const API_BASE = window.API_BASE || '';

document.addEventListener('DOMContentLoaded', () => {
  setupNav();
  loadTagPolicyForPreviews();
});

/* ── Navigation ────────────────────────────────────────────── */
function setupNav() {
  document.querySelectorAll('.sb-link').forEach(link => {
    link.addEventListener('click', e => {
      e.preventDefault();
      navigateTo(link.dataset.section);
    });
  });
}

function navigateTo(section) {
  STATE.activeSection = section;
  document.querySelectorAll('.sb-link').forEach(l =>
    l.classList.toggle('active', l.dataset.section === section));
  document.querySelectorAll('.page-section').forEach(s =>
    s.classList.toggle('active', s.id === `section-${section}`));
  const titles = {
    dashboard:'Dashboard', policies:'Run Policies',
    audit:'Audit Trail',   accounts:'Accounts',
    tags:'Tag Policy',     notifications:'Notifications',
  };
  document.getElementById('page-title').textContent = titles[section] || section;
  if (section === 'policies') refreshPoliciesSection();
  if (section === 'accounts') loadAccountsTable();
}

function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
}

/* ── Account selector ──────────────────────────────────────── */
function onAccountChange() {
  const sel = document.getElementById('global-account-select');
  STATE.selectedAccountId = sel.value;
  if (STATE.activeSection === 'policies') refreshPoliciesSection();
  if (STATE.selectedAccountId) loadStats(STATE.selectedAccountId);
}

/* ── Stats ─────────────────────────────────────────────────── */
async function loadStats(accountId = null) {
  try {
    const url  = accountId
      ? `/api/audit/stats?account_id=${accountId}`
      : '/api/audit/stats';
    const data = await apiGet(url);
    const s    = data.data || {};
    setText('stat-total',     s.total_events   || 0);
    setText('stat-detected',  s.detected       || 0);
    setText('stat-autotagged',s.auto_tagged     || 0);
    setText('stat-runs',      s.total_runs      || 0);
    const sub = document.getElementById('stat-runs-sub');
    if (sub) sub.textContent =
      `${s.successful_runs||0} successful · ${s.error_runs||0} errors`;
  } catch(e) { /* no-op */ }
}

/* ── Recent runs ───────────────────────────────────────────── */
async function loadRecentRuns() {
  const aid = STATE.selectedAccountId;
  const url = aid ? `/api/runs?account_id=${aid}&limit=50` : '/api/runs?limit=50';
  try {
    const data = await apiGet(url);
    renderRunsTable(data.data || []);
  } catch(e) { toast('Failed to load runs.','error'); }
}

function renderRunsTable(runs) {
  const tbody = document.getElementById('runs-tbody');
  if (!runs.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="empty-state">No policy runs yet.</td></tr>';
    return;
  }
  tbody.innerHTML = runs.map(r => `
    <tr>
      <td class="mono">#${r.id}</td>
      <td><strong>${esc(r.account_name)}</strong>
          <div class="sub-text">${esc(r.account_id)}</div></td>
      <td><span class="policy-badge policy-${r.policy_type}">${r.policy_type}</span></td>
      <td class="mono ${r.resources_found>0?'text-red':'text-green'}">${r.resources_found}</td>
      <td><span class="status-badge status-${r.status}">${r.status}</span></td>
      <td class="mono small-text">${toIST(r.started_at)}</td>
      <td><button class="btn btn-xs btn-ghost"
            onclick="viewRunAudit(${r.id})">View Audit</button></td>
    </tr>`).join('');
}

/* ── Policies section ──────────────────────────────────────── */
function refreshPoliciesSection() {
  const has = !!STATE.selectedAccountId;
  document.getElementById('policies-acct-notice').style.display = has ? 'none' : '';
  document.getElementById('policies-grid').style.display = has ? 'block' : 'none';
  if (has) renderTagPreviews();
}

async function loadTagPolicyForPreviews() {
  try {
    const data = await apiGet('/api/tag-policy');
    STATE.tagPolicy = data.data || [];
    renderTagPreviews();
  } catch(e) { /* no-op */ }
}

function renderTagPreviews() {
  const tags = STATE.tagPolicy;
  ['detect','mark','autotag','clear'].forEach(type => {
    const el = document.getElementById(`${type}-tag-preview`);
    if (el) el.innerHTML =
      tags.map(t => `<span class="tag-code">${esc(t.tag_key)}</span>`).join('');
  });
  const defEl = document.getElementById('autotag-defaults');
  if (defEl) {
    defEl.innerHTML = tags.map(t =>
      `<span class="pc-default-item">${esc(t.tag_key)} → ${esc(t.default_value||'(empty)')}</span>`
    ).join('');
  }
}

/* ── Run policy ────────────────────────────────────────────── */
async function runPolicy(policyType) {
  if (!STATE.selectedAccountId) {
    toast('Select an account first.','warning'); return;
  }
  const btn       = document.getElementById(`btn-${policyType}`);
  const sendEmail = policyType === 'detect'
    ? (document.getElementById('detect-send-email')?.checked || false)
    : false;

  setBtnState(btn, 'running', '⏳ Running…');

  try {
    const data = await apiPost('/api/run', {
      account_id:  STATE.selectedAccountId,
      policy_type: policyType,
      send_email:  sendEmail,
    });

    if (data.status !== 'ok') {
      setBtnState(btn,'error','✕ Failed');
      toast(`Error: ${data.message}`,'error');
      setTimeout(() => resetBtn(btn,policyType), 5000);
      return;
    }

    const r = data.data;
    setBtnState(btn, 'done', `✓ Done — ${r.count} resource(s)`);
    showInlineResults(policyType, r);

    let msg = `${policyType.toUpperCase()}: ${r.count} resource(s) found.`;
    if (r.email_sent) msg += ' Alert email sent ✉️';
    toast(msg, r.count > 0 ? 'info' : 'success');

    loadStats(STATE.selectedAccountId);
    loadRecentRuns();
    setTimeout(() => resetBtn(btn,policyType), 8000);

  } catch(e) {
    setBtnState(btn,'error','✕ Network Error');
    toast('Network error — is the Flask server running?','error');
    setTimeout(() => resetBtn(btn,policyType), 5000);
  }
}

function showInlineResults(policyType, result) {
  const card  = document.getElementById('inline-result-card');
  const title = document.getElementById('inline-result-title');
  const meta  = document.getElementById('inline-result-meta');
  const tbody = document.getElementById('inline-result-tbody');

  const labels = {
    detect:'Detect Results', mark:'Mark Results',
    autotag:'Auto-Tag Results', clear:'Clear Results',
  };
  title.textContent = labels[policyType] || 'Results';
  meta.innerHTML = `
    <span class="policy-badge policy-${policyType}">${policyType}</span>
    <span style="margin-left:8px;font-size:12px;color:var(--c-muted)">
      ${result.count} resource(s)
    </span>
    ${result.email_sent
      ? '<span style="margin-left:8px;font-size:12px;color:var(--c-amb)">📧 Alert sent</span>'
      : ''}`;

  if (!result.resources || !result.resources.length) {
    tbody.innerHTML =
      '<tr><td colspan="6" class="empty-state">No resources matched — all compliant ✓</td></tr>';
  } else {
    tbody.innerHTML = result.resources.map(r => {
      const missing = (r.missing_tags || [])
        .map(t => `<span class="missing-tag">${esc(t)}</span>`).join('');
      return `
        <tr>
          <td class="mono small-text">${esc(r.resource_type)}</td>
          <td><strong>${esc(r.resource_name)}</strong></td>
          <td class="mono small-text">${esc(r.resource_id)}</td>
          <td class="mono small-text">${esc(r.region)}</td>
          <td class="mono small-text">${esc(r.owner||'—')}</td>
          <td>${missing || '—'}</td>
        </tr>`;
    }).join('');
  }

  card.style.display = 'block';
  card.scrollIntoView({behavior:'smooth', block:'nearest'});
}

function setBtnState(btn, state, text) {
  btn.textContent = text;
  btn.disabled    = state === 'running';
  btn.classList.remove('is-running','is-done','is-error');
  if (state === 'running') btn.classList.add('is-running');
  if (state === 'done')    btn.classList.add('is-done');
  if (state === 'error')   btn.classList.add('is-error');
}

function resetBtn(btn, policyType) {
  const labels = {
    detect:'▶ Run Detect', mark:'▶ Run Mark',
    autotag:'▶ Run Auto-Tag', clear:'▶ Run Clear',
  };
  btn.textContent = labels[policyType] || '▶ Run';
  btn.disabled = false;
  btn.classList.remove('is-running','is-done','is-error');
}

/* ── Audit trail ───────────────────────────────────────────── */
async function loadAudit() {
  const aid = document.getElementById('audit-account-filter').value;
  const url = `/api/audit?limit=300${aid ? `&account_id=${aid}` : ''}`;
  try {
    const data = await apiGet(url);
    STATE.auditData = data.data || [];
    filterAuditTable();
  } catch(e) { toast('Failed to load audit.','error'); }
}

function filterAuditTable() {
  const f = document.getElementById('audit-action-filter').value;
  const events = f
    ? STATE.auditData.filter(e => e.action_taken === f)
    : STATE.auditData;
  renderAuditTable(events);
}

function renderAuditTable(events) {
  const tbody = document.getElementById('audit-tbody');
  if (!events.length) {
    tbody.innerHTML =
      '<tr><td colspan="8" class="empty-state">No audit events found.</td></tr>';
    return;
  }
  tbody.innerHTML = events.map(e => {
    const missing = Array.isArray(e.missing_tags)
      ? e.missing_tags.map(t => `<span class="missing-tag">${esc(t)}</span>`).join('')
      : '—';
    const applied = e.tags_applied && typeof e.tags_applied === 'object'
      ? Object.entries(e.tags_applied)
          .map(([k,v]) => `<span class="applied-tag">${esc(k)}=${esc(v)}</span>`).join('')
      : '—';
    return `
      <tr>
        <td class="mono small-text">${toIST(e.event_time)}</td>
        <td><strong>${esc(e.account_name)}</strong>
            <div class="sub-text">${esc(e.account_id)}</div></td>
        <td><span class="action-badge action-${e.action_taken}">${esc(e.action_taken)}</span></td>
        <td class="mono small-text">${esc(e.resource_type)}</td>
        <td><strong>${esc(e.resource_name||e.resource_id)}</strong>
            <div class="sub-text">${esc(e.resource_id)}</div></td>
        <td class="mono small-text">${esc(e.region||'—')}</td>
        <td>${missing}</td>
        <td>${applied}</td>
      </tr>`;
  }).join('');
}

function viewRunAudit(runId) {
  navigateTo('audit');
  setTimeout(async () => {
    try {
      const data = await apiGet(`/api/audit?run_id=${runId}&limit=500`);
      STATE.auditData = data.data || [];
      filterAuditTable();
    } catch(e) { /* no-op */ }
  }, 150);
}

function exportCSV() {
  if (!STATE.auditData.length) { toast('No data to export.','warning'); return; }
  const headers = ['Time (IST)','Account','Account ID','Action','Type',
                   'Resource Name','Resource ID','Region','Missing Tags','Tags Applied'];
  const rows = STATE.auditData.map(e => [
    toIST(e.event_time), e.account_name, e.account_id, e.action_taken,
    e.resource_type, e.resource_name||'', e.resource_id, e.region||'',
    Array.isArray(e.missing_tags) ? e.missing_tags.join('; ') : '',
    e.tags_applied ? JSON.stringify(e.tags_applied) : '',
  ]);
  const csv = [headers,...rows]
    .map(r => r.map(v => `"${String(v).replace(/"/g,'""')}"`).join(',')).join('\n');
  const link = document.createElement('a');
  link.href  = URL.createObjectURL(new Blob([csv],{type:'text/csv'}));
  link.download = `tagsense-audit-${new Date().toISOString().slice(0,10)}.csv`;
  link.click();
}

/* ── Accounts ──────────────────────────────────────────────── */
async function saveAccount() {
  const accountType = val('f-acc-type') || 'same';
  const payload = {
    name:         val('f-acc-name'),
    account_id:   val('f-acc-id'),
    account_type: accountType,
    role_arn:     accountType === 'different' ? val('f-acc-role') : '',
    region:       val('f-acc-region') || 'all',
    alert_email:  val('f-acc-email'),
  };
  if (!payload.name) {
    showMsg('account-form-msg','Account name is required.','error'); return;
  }
  if (!payload.account_id || !/^\d{12}$/.test(payload.account_id)) {
    showMsg('account-form-msg','Account ID must be exactly 12 digits.','error'); return;
  }
  if (accountType === 'different' && !payload.role_arn) {
    showMsg('account-form-msg','Cross-Account Role ARN is required for a different account.','error'); return;
  }
  try {
    const data = await apiPost('/api/accounts', payload);
    if (data.status === 'ok') {
      showMsg('account-form-msg','Account saved successfully.','success');
      clearAccountForm();
      loadAccountsTable();
      refreshAllAccountDropdowns();
    } else {
      showMsg('account-form-msg', data.message || 'Failed to save account.','error');
    }
  } catch(e) { showMsg('account-form-msg','Network error — server unreachable.','error'); }
}

function clearAccountForm() {
  ['f-acc-name','f-acc-id','f-acc-role','f-acc-email'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  const regionSel = document.getElementById('f-acc-region');
  if (regionSel) regionSel.value = 'all';
  const typeSel = document.getElementById('f-acc-type');
  if (typeSel) { typeSel.value = 'same'; onAccountTypeChange(); }
}

function onAccountTypeChange() {
  const type     = val('f-acc-type');
  const arnGroup = document.getElementById('arn-field-group');
  const arnInput = document.getElementById('f-acc-role');
  if (!arnGroup || !arnInput) return;
  if (type === 'different') {
    arnGroup.style.display = '';
  } else {
    arnGroup.style.display = 'none';
    arnInput.value = '';
  }
}

async function validateAccount(accountId) {
  toast('Validating credentials…','info');
  try {
    const data = await apiPost(`/api/accounts/${accountId}/validate`,{});
    if (data.data?.valid) {
      toast(`✓ Valid! ARN: ${data.data.caller_identity?.Arn||'—'}`,'success');
    } else {
      toast(`✕ Invalid: ${data.data?.error||'Unknown'}`,'error');
    }
  } catch(e) { toast('Validation failed.','error'); }
}

async function deleteAccount(accountId) {
  if (!confirm(`Remove account ${accountId}?`)) return;
  try {
    const data = await apiDelete(`/api/accounts/${accountId}`);
    if (data.status === 'ok') {
      toast('Account removed.','success');
      loadAccountsTable();
      refreshAllAccountDropdowns();
    } else { toast(data.message||'Failed.','error'); }
  } catch(e) { toast('Network error.','error'); }
}

async function updateAccountRegion(accountId) {
  const sel = document.getElementById(`region-${accountId}`);
  if (!sel) return;
  const region = sel.value;
  try {
    const data = await apiPatch(`/api/accounts/${accountId}`, {region});
    if (data.status === 'ok') {
      toast(`Region updated to ${region}.`, 'success');
    } else {
      toast(data.message || 'Failed to update region.', 'error');
    }
  } catch(e) { toast('Network error.', 'error'); }
}

async function loadAccountsTable() {
  try {
    const data     = await apiGet('/api/accounts');
    const accounts = data.data || [];
    const tbody    = document.getElementById('accounts-tbody');
    if (!accounts.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="empty-state">No accounts registered.</td></tr>';
      return;
    }
    tbody.innerHTML = accounts.map(a => `
      <tr>
        <td><strong>${esc(a.name)}</strong></td>
        <td class="mono">${esc(a.account_id)}</td>
        <td>
          <div class="region-inline">
            <select id="region-${esc(a.account_id)}" class="region-select">
              ${REGIONS.map(r => `<option value="${r.value}"${a.region===r.value?' selected':''}>${r.label}</option>`).join('')}
            </select>
            <button class="btn-region-save" onclick="updateAccountRegion('${esc(a.account_id)}')">Save</button>
          </div>
        </td>
        <td class="mono small-text">${esc(a.role_arn||'(default creds)')}</td>
        <td class="mono small-text">${esc(a.alert_email||'—')}</td>
        <td class="row-actions">
          <button class="btn btn-xs btn-ghost"
            onclick="validateAccount('${esc(a.account_id)}')">Validate</button>
          <button class="btn btn-xs btn-danger"
            onclick="deleteAccount('${esc(a.account_id)}')">Remove</button>
        </td>
      </tr>`).join('');
  } catch(e) { /* no-op */ }
}

async function refreshAllAccountDropdowns() {
  try {
    const data     = await apiGet('/api/accounts');
    const accounts = data.data || [];
    const dropdowns = [
      {id:'global-account-select', placeholder:'— Select Account —'},
      {id:'audit-account-filter',  placeholder:'All Accounts'},
      {id:'notif-account-sel',     placeholder:'— Select —'},
    ];
    dropdowns.forEach(({id, placeholder}) => {
      const sel = document.getElementById(id);
      if (!sel) return;
      const cur = sel.value;
      sel.innerHTML = `<option value="">${placeholder}</option>`;
      accounts.forEach(a => {
        const opt = document.createElement('option');
        opt.value = a.account_id;
        opt.textContent = `${a.name} (${a.account_id})`;
        if (a.account_id === cur) opt.selected = true;
        sel.appendChild(opt);
      });
    });
  } catch(e) { /* no-op */ }
}

/* ── Tag policy ────────────────────────────────────────────── */
async function saveTag() {
  const key = val('f-tag-key');
  const def = val('f-tag-val');
  if (!key) { showMsg('tag-form-msg','Tag key is required.','error'); return; }
  try {
    const data = await apiPost('/api/tag-policy',{tag_key:key, default_value:def});
    if (data.status === 'ok') {
      showMsg('tag-form-msg',`Tag "${key}" saved.`,'success');
      document.getElementById('f-tag-key').value = '';
      document.getElementById('f-tag-val').value = '';
      loadTagsTable();
      loadTagPolicyForPreviews();
    } else { showMsg('tag-form-msg',data.message||'Failed.','error'); }
  } catch(e) { showMsg('tag-form-msg','Network error.','error'); }
}

async function deleteTag(tagKey) {
  if (!confirm(`Remove required tag "${tagKey}"?`)) return;
  try {
    const data = await apiDelete(`/api/tag-policy/${encodeURIComponent(tagKey)}`);
    if (data.status === 'ok') {
      toast(`Tag "${tagKey}" removed.`,'success');
      loadTagsTable();
      loadTagPolicyForPreviews();
    }
  } catch(e) { toast('Failed to remove tag.','error'); }
}

async function loadTagsTable() {
  try {
    const data = await apiGet('/api/tag-policy');
    const tags  = data.data || [];
    STATE.tagPolicy = tags;
    const tbody = document.getElementById('tags-tbody');
    if (!tags.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="empty-state">No required tags yet.</td></tr>';
      return;
    }
    tbody.innerHTML = tags.map(t => `
      <tr>
        <td><code class="tag-code">${esc(t.tag_key)}</code></td>
        <td class="mono">${esc(t.default_value||'(empty)')}</td>
        <td>
          <span class="policy-badge policy-detect">detect</span>
          <span class="policy-badge policy-mark">mark</span>
          <span class="policy-badge policy-autotag">autotag</span>
          <span class="policy-badge policy-clear">clear</span>
        </td>
        <td>
          <button class="btn btn-xs btn-danger"
            onclick="deleteTag('${esc(t.tag_key)}')">Remove</button>
        </td>
      </tr>`).join('');
  } catch(e) { /* no-op */ }
}

/* ── Notifications ─────────────────────────────────────────── */
async function sendManualAlert() {
  const aid = document.getElementById('notif-account-sel').value;
  const rec = document.getElementById('notif-recipient').value.trim();
  if (!aid) { showMsg('notif-msg','Select an account.','error'); return; }
  showMsg('notif-msg','Sending…','info');
  try {
    const data = await apiPost('/api/send-alert',{account_id:aid, recipient:rec||null});
    if (data.status === 'ok') {
      showMsg('notif-msg',
        data.data?.sent
          ? `✓ Alert sent — ${data.data.count} resource(s) in report.`
          : data.data?.message || 'Nothing to report.',
        data.data?.sent ? 'success' : 'info');
    } else { showMsg('notif-msg',data.message||'Failed.','error'); }
  } catch(e) { showMsg('notif-msg','Network error.','error'); }
}

/* ── API helpers ───────────────────────────────────────────── */
async function apiGet(url) {
  const r = await fetch(API_BASE + url);
  return r.json();
}
async function apiPost(url, body) {
  const r = await fetch(API_BASE + url, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body),
  });
  return r.json();
}
async function apiDelete(url) {
  const r = await fetch(API_BASE + url, {method:'DELETE'});
  return r.json();
}
async function apiPatch(url, body) {
  const r = await fetch(API_BASE + url, {
    method:'PATCH', headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body),
  });
  return r.json();
}

/* ── UI helpers ────────────────────────────────────────────── */
function toast(message, type='info') {
  const c  = document.getElementById('toast-container');
  const el = document.createElement('div');
  el.className   = `toast toast-${type}`;
  el.textContent = message;
  c.appendChild(el);
  setTimeout(() => el.remove(), 6000);
}
function esc(s) {
  return String(s??'')
    .replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function val(id)  { return (document.getElementById(id)?.value||'').trim(); }
function setText(id,text) { const el=document.getElementById(id); if(el) el.textContent=text; }
function showMsg(id, message, type) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent   = message;
  el.className     = `form-msg ${type}`;
  el.style.display = 'block';
  setTimeout(() => { el.style.display='none'; }, 7000);
}
function toIST(utcStr) {
  if (!utcStr) return '—';
  try {
    const dt = new Date(utcStr.replace(' ', 'T') + 'Z');
    return dt.toLocaleString('en-IN', {
      timeZone:'Asia/Kolkata', day:'2-digit', month:'short',
      year:'numeric', hour:'2-digit', minute:'2-digit', hour12:true,
    }) + ' IST';
  } catch(e) { return utcStr; }
}
function copyPolicy(id) {
  const ta = document.getElementById(id);
  if (!ta) return;
  navigator.clipboard.writeText(ta.value).then(() => {
    const el = document.getElementById(`${id}-copied`);
    if (el) { el.style.display='inline'; setTimeout(() => el.style.display='none', 2500); }
  });
}