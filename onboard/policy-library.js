const policyStatuses = {
  queued: ['排队中', 'secondary'],
  parsing: ['解析中', 'primary'],
  pending: ['待发布', 'warning'],
  failed: ['失败', 'danger'],
  published: ['已发布', 'success'],
  archived: ['已下架', 'secondary'],
};

const policyActions = {
  pending: ['publish', '发布'],
  failed: ['retry', '重试'],
  published: ['archive', '下架'],
  archived: ['publish', '发布'],
};

function policyBadge(status) {
  const [label, theme] = policyStatuses[status];
  return `<span class="badge rounded-pill bg-${theme}-subtle text-${theme}-emphasis">${label}</span>`;
}

function policyDepartmentOptions(departments) {
  return departments.map(({name, example}) => `
    <option value="${escapeHtml(name)}">${escapeHtml(name)}${example ? '（示例）' : ''}</option>`).join('');
}

function policyActionButton(document) {
  const entry = policyActions[document.status];
  if (!entry) return '';
  const [action, label] = entry;
  const variant = action === 'publish' ? 'primary' : 'outline-secondary';
  return `<button class="btn btn-sm btn-${variant}" type="button" data-policy-action="${action}"
    data-policy-id="${document.id}">${label}</button>`;
}

function mountPolicyLibrary() {
  const section = document.getElementById('policy-content');
  const upload = document.getElementById('upload-policy');
  const filters = ['', 'published', 'pending', 'failed', 'archived'];
  section.innerHTML = `
    <div class="card policy-card">
      <div class="policy-toolbar">
        <div class="nav nav-pills policy-status-filter" role="group" aria-label="按状态筛选">
          ${filters.map((key) => `<button class="nav-link" type="button" data-policy-status="${key}"
            aria-pressed="${key === ''}">${key ? policyStatuses[key][0] : '全部'}</button>`).join('')}
        </div>
        <div class="policy-search">
          <div class="form-field">
            <label class="form-label" for="policy-name-search">制度名称</label>
            <input class="form-control" id="policy-name-search" type="search" placeholder="搜索制度名称">
          </div>
          <div class="form-field">
            <label class="form-label" for="policy-category-filter">分类</label>
            <select class="form-select" id="policy-category-filter"><option value="">全部分类</option></select>
          </div>
          <div class="form-field">
            <label class="form-label" for="policy-department-filter">适用范围</label>
            <select class="form-select" id="policy-department-filter"><option value="">全部范围</option></select>
          </div>
        </div>
      </div>
      <p class="alert alert-danger form-error policy-list-error" role="alert"></p>
      <div class="policy-results" aria-label="制度搜索结果"><p class="staff-empty" role="status">正在加载制度…</p></div>
    </div>
    <footer class="policy-guidance">
      <p>只有已发布、在有效期内、适用员工部门的制度才会用于回答。</p>
      <p>扫描件 PDF 需要先做文字识别。</p>
    </footer>`;
  const results = section.querySelector('.policy-results');
  const error = section.querySelector('[role="alert"]');
  const search = section.querySelector('#policy-name-search');
  const category = section.querySelector('#policy-category-filter');
  const department = section.querySelector('#policy-department-filter');
  let state;
  let status = '';
  let refreshInProgress = false;
  let detail;

  function showRows() {
    if (!state) return;
    const query = search.value.trim().toLocaleLowerCase();
    const rows = state.documents.filter((record) =>
      (!status || record.status === status) &&
      (!category.value || record.category === category.value) &&
      (!department.value || (record.department === null ? department.value === 'all' : department.value === 'dept:' + record.department)) &&
      (!query || record.name.toLocaleLowerCase().includes(query)));
    if (!rows.length) {
      const message = state.documents.length ? '没有符合条件的制度。' : '还没有制度。点击「上传制度」添加第一份原件。';
      results.innerHTML = `<p class="staff-empty" role="status">${message}</p>`;
      return;
    }
    results.innerHTML = `
      <div class="table-responsive policy-table-scroll" role="region" aria-label="制度表格" tabindex="0">
        <table class="table table-hover align-middle mb-0 staff-table policy-table">
          <thead><tr><th scope="col">制度名称</th><th scope="col">适用范围</th><th scope="col">有效期</th>
            <th scope="col">状态</th><th scope="col">操作</th></tr></thead>
          <tbody>${rows.map((record) => `
            <tr>
              <th scope="row">
                ${escapeHtml(record.name)}
                <span class="policy-meta">${escapeHtml(record.category)} · ${escapeHtml(record.version)}</span>
              </th>
              <td>${escapeHtml(record.department || '全员')}</td>
              <td><time datetime="${record.effective_on}">${record.effective_on}</time>
                <span class="policy-meta">至 ${record.expires_on || '长期'}</span></td>
              <td>${policyBadge(record.status)}
                ${record.error ? `<span class="policy-meta text-danger-emphasis">${escapeHtml(record.error)}</span>` : ''}</td>
              <td><div class="policy-row-actions">
                <button class="btn btn-sm btn-outline-primary" type="button" data-policy-detail="${record.id}">查看详情</button>
                ${policyActionButton(record)}
              </div></td>
            </tr>`).join('')}</tbody>
        </table>
      </div>`;
  }

  async function refresh() {
    if (refreshInProgress) return;
    refreshInProgress = true;
    try {
      const incoming = await request('/api/policies');
      error.textContent = '';
      const metadataChanged = !state || JSON.stringify(state.departments) !== JSON.stringify(incoming.departments);
      if (metadataChanged) {
        const selected = department.value;
        department.innerHTML = '<option value="">全部范围</option><option value="all">全员</option>' +
          incoming.departments.map(({name, example}) => `
            <option value="dept:${escapeHtml(name)}">${escapeHtml(name)}${example ? '（示例）' : ''}</option>`).join('');
        if (Array.from(department.options).some((option) => option.value === selected)) department.value = selected;
      }
      if (!state) category.insertAdjacentHTML('beforeend', incoming.categories.map((name) =>
        `<option>${escapeHtml(name)}</option>`).join(''));
      const changed = !state || JSON.stringify(state.documents) !== JSON.stringify(incoming.documents);
      state = incoming;
      upload.disabled = false;
      if (changed || metadataChanged) showRows();
      if (detail?.dialog.isConnected) {
        const current = state.documents.find((record) => record.id === detail.id);
        if (current && current.status !== detail.status) await detail.refresh();
      }
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      refreshInProgress = false;
    }
  }

  async function changePolicy(button, errorElement) {
    button.disabled = true;
    errorElement.textContent = '';
    try {
      const path = `/api/policies/${button.dataset.policyId}/${button.dataset.policyAction}`;
      await request(path, {});
      await refresh();
    } catch (failure) {
      errorElement.textContent = failure.message;
    } finally {
      button.disabled = false;
    }
  }

  section.querySelectorAll('[data-policy-status]').forEach((button) => {
    button.addEventListener('click', () => {
      section.querySelector('[aria-pressed="true"]').setAttribute('aria-pressed', 'false');
      button.setAttribute('aria-pressed', 'true');
      status = button.dataset.policyStatus;
      showRows();
    });
  });
  search.addEventListener('input', showRows);
  category.addEventListener('change', showRows);
  department.addEventListener('change', showRows);
  upload.addEventListener('click', () => openPolicyUpload(state, refresh));
  results.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    if (button.dataset.policyDetail) {
      detail = openPolicyDetail(Number(button.dataset.policyDetail), changePolicy);
    } else if (button.dataset.policyAction) {
      changePolicy(button, error);
    }
  });
  const timer = setInterval(() => {
    if (section.isConnected) refresh();
    else clearInterval(timer);
  }, 3000);
  refresh();
}

function openPolicyUpload(state, refresh) {
  const {dialog, show, close} = createModal('policy-upload-title', '上传制度', `
    <form>
      <div class="staff-form-grid policy-upload">
        <div class="form-field">
          <label class="form-label" for="policy-upload-name">制度名称</label>
          <input class="form-control" id="policy-upload-name" name="name" maxlength="100" required data-initial-focus>
        </div>
        <div class="form-field">
          <label class="form-label" for="policy-upload-category">分类</label>
          <select class="form-select" id="policy-upload-category" name="category" required>
            <option value="">请选择</option>
            ${state.categories.map((name) => `<option>${escapeHtml(name)}</option>`).join('')}
          </select>
        </div>
        <div class="form-field">
          <label class="form-label" for="policy-upload-department">适用范围</label>
          <select class="form-select" id="policy-upload-department" name="department">
            <option value="">全员</option>${policyDepartmentOptions(state.departments)}
          </select>
        </div>
        <div class="form-field">
          <label class="form-label" for="policy-upload-version">版本号</label>
          <input class="form-control" id="policy-upload-version" name="version" maxlength="32" required>
        </div>
        <div class="form-field">
          <label class="form-label" for="policy-upload-effective">生效日期</label>
          <input class="form-control" type="date" id="policy-upload-effective" name="effective_on" required>
        </div>
        <div class="form-field">
          <label class="form-label" for="policy-upload-expiry">失效日期（选填）</label>
          <input class="form-control" type="date" id="policy-upload-expiry" name="expires_on">
        </div>
        <div class="form-field policy-file">
          <label class="form-label" for="policy-upload-file">制度原件</label>
          <input class="form-control" type="file" id="policy-upload-file" name="file" accept=".pdf,.docx,.doc,.txt,.md" required aria-describedby="policy-file-help">
          <span class="form-hint" id="policy-file-help">支持 PDF、Word、TXT 和 Markdown，每份最多 20 MB。</span>
        </div>
      </div>
      <p class="alert alert-danger form-error" role="alert"></p>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">取消</button>
        <button class="btn btn-primary" type="submit">上传并解析</button>
      </div>
    </form>`, 'modal-lg');
  const form = dialog.querySelector('form');
  const effective = form.querySelector('[name="effective_on"]');
  const expiry = form.querySelector('[name="expires_on"]');
  effective.addEventListener('change', () => { expiry.min = effective.value; });
  bindForm(form, async () => {
    await request('/api/policies/upload', new FormData(form));
    close();
    notice.textContent = '已上传，原件正在排队解析。';
    refresh();
  });
  show();
}

function policyPreviewBlocks(blocks) {
  let page;
  return blocks.map((block) => {
    const heading = block.page && block.page !== page ? `<h4>第 ${block.page} 页</h4>` : '';
    page = block.page;
    if (block.type === 'table') {
      return heading + `<div class="table-responsive"><table class="table table-bordered policy-preview-table" aria-label="解析表格">
        <tbody>${block.rows.map((row) => `<tr>${row.map((cell) => `<td>${escapeHtml(cell)}</td>`).join('')}</tr>`).join('')}</tbody>
      </table></div>`;
    }
    if (block.type === 'note') return heading + `<p class="text-warning-emphasis">${escapeHtml(block.text)}</p>`;
    return heading + `<pre class="policy-preview-text${block.page ? ' policy-preview-pdf' : ''}">${escapeHtml(block.text)}</pre>`;
  }).join('');
}

function openPolicyDetail(id, changePolicy) {
  const {dialog, show} = createModal('policy-detail-title', '制度详情', `
    <div class="policy-detail-body"><p role="status">正在加载详情…</p></div>
    <p class="alert alert-danger form-error" role="alert"></p>
    <div class="modal-footer">
      <a class="btn btn-outline-primary" href="/api/policies/${id}/original">下载原件</a>
      <span class="policy-detail-actions"></span>
      <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">关闭</button>
    </div>`, 'modal-xl');
  const body = dialog.querySelector('.policy-detail-body');
  const actions = dialog.querySelector('.policy-detail-actions');
  const error = dialog.querySelector('[role="alert"]');
  const detail = {id, dialog, status: '', refresh: refreshDetail};
  async function refreshDetail() {
    try {
      const record = await request(`/api/policies/${id}`);
      detail.status = record.status;
      error.textContent = '';
      body.innerHTML = `
        <div class="policy-detail-heading"><h3>${escapeHtml(record.name)}</h3>${policyBadge(record.status)}</div>
        <p class="policy-meta">${escapeHtml(record.category)} · ${escapeHtml(record.department || '全员')} · ${escapeHtml(record.version)}</p>
        <p class="policy-meta">有效期 ${record.effective_on} 至 ${record.expires_on || '长期'}</p>
        <h4 class="policy-preview-title">解析预览</h4>
        ${record.error ? `<p class="alert alert-danger">${escapeHtml(record.error)}</p>`
          : record.blocks.length ? `<div class="policy-preview">${policyPreviewBlocks(record.blocks)}</div>`
          : '<p class="policy-meta">解析完成后在这里显示文字和表格。</p>'}`;
      actions.innerHTML = policyActionButton(record);
    } catch (failure) {
      body.textContent = '';
      error.textContent = failure.message;
    }
  }
  actions.addEventListener('click', (event) => {
    const button = event.target.closest('[data-policy-action]');
    if (button) changePolicy(button, error);
  });
  show();
  refreshDetail();
  return detail;
}
