const examplePolicyNotice = '仅用于演示，正式使用前由管理员替换';

function policyAudience(record) {
  return record.department ? record.department + '专属' : '全员可见';
}

function mountPolicyCenter(user) {
  const center = document.getElementById('policy-center');
  center.innerHTML = `
    <section class="policy-center-hero" aria-labelledby="policy-center-slogan">
      <h2 id="policy-center-slogan">每一项制度，都有清晰的依据</h2>
      <p><strong>当前部门</strong> ${escapeHtml(user.department)}</p>
      <p>可查看全员及本部门的有效制度</p>
    </section>
    <div class="policy-center-filters">
      <div class="form-field">
        <label class="form-label" for="center-name-search">制度名称</label>
        <input class="form-control" id="center-name-search" type="search" placeholder="搜索制度名称">
      </div>
      <div class="form-field">
        <label class="form-label" for="center-category-filter">分类</label>
        <select class="form-select" id="center-category-filter"><option value="">全部分类</option></select>
      </div>
    </div>
    <div class="policy-center-results" aria-label="可查看制度" aria-busy="true">
      <p class="staff-empty" role="status">正在加载制度…</p>
    </div>
    <footer class="policy-center-notice" hidden>${examplePolicyNotice}</footer>`;
  const results = center.querySelector('.policy-center-results');
  const footer = center.querySelector('.policy-center-notice');
  const query = center.querySelector('#center-name-search');
  const category = center.querySelector('#center-category-filter');
  let documents;

  function renderPolicies() {
    if (!documents) return;
    const nameFilter = query.value.trim().toLocaleLowerCase();
    const visible = documents.filter((record) => (!category.value || record.category === category.value) &&
      (!nameFilter || record.name.toLocaleLowerCase().includes(nameFilter)));
    footer.hidden = !visible.some((record) => record.name.includes('示例'));
    if (!visible.length) {
      results.innerHTML = `
        <div class="card policy-center-empty" role="status">
          <span class="policy-file-icon" aria-hidden="true"></span>
          <p>${documents.length ? '没有找到符合条件的制度' : '目前还没有可查看的制度'}</p>
          <span>${documents.length ? '试试其他关键词或切换分类。' : '管理员发布适用于你的制度后，就会显示在这里。'}</span>
        </div>`;
      return;
    }
    results.innerHTML = `
      <div class="policy-center-grid">
        ${visible.map((record) => `
          <article class="card policy-center-card">
            <div class="policy-center-card-top">
              <span class="policy-file-icon" aria-hidden="true"></span>
              <span class="badge rounded-pill ${record.department ? 'bg-primary-subtle text-primary-emphasis' : 'bg-secondary-subtle text-secondary-emphasis'}">
                ${escapeHtml(policyAudience(record))}
              </span>
            </div>
            <div class="policy-center-card-main">
              <p class="policy-meta">${escapeHtml(record.category)}</p>
              <h3>${escapeHtml(record.name)}</h3>
            </div>
            <dl class="policy-center-metadata">
              <div><dt>版本</dt><dd>${escapeHtml(record.version)}</dd></div>
              <div><dt>生效日期</dt><dd><time datetime="${record.effective_on}">${record.effective_on}</time></dd></div>
            </dl>
            <button class="btn btn-outline-primary policy-read-button" type="button" data-policy-center-id="${record.id}">查看制度正文</button>
          </article>`).join('')}
      </div>`;
  }

  async function loadPolicies() {
    results.setAttribute('aria-busy', 'true');
    try {
      const data = await request('/api/policy-center');
      documents = data.documents;
      const current = category.value;
      category.innerHTML = '<option value="">全部分类</option>' +
        data.categories.map((name) => `<option>${escapeHtml(name)}</option>`).join('');
      category.value = data.categories.includes(current) ? current : '';
      renderPolicies();
    } catch (failure) {
      documents = undefined;
      footer.hidden = true;
      results.innerHTML = `
        <div class="card policy-center-empty">
          <p role="alert">${escapeHtml(failure.message)}</p>
          <button class="btn btn-outline-secondary" type="button" data-reload-policies>重试</button>
        </div>`;
    } finally {
      results.setAttribute('aria-busy', 'false');
    }
  }

  query.addEventListener('input', renderPolicies);
  category.addEventListener('change', renderPolicies);
  results.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (button?.dataset.policyCenterId) openPolicyCenterDetail(button.dataset.policyCenterId);
    if (button?.hasAttribute('data-reload-policies')) loadPolicies();
  });
  loadPolicies();
}

async function openPolicyCenterDetail(id) {
  const {dialog, show} = createModal('policy-center-detail-title', '制度正文', `
    <div class="policy-center-detail"><p role="status">正在加载正文…</p></div>
    <div class="modal-footer">
      <a class="btn btn-outline-primary" href="/api/policy-center/${id}/original" hidden>下载原件</a>
      <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">关闭</button>
    </div>`, 'modal-xl');
  const detail = dialog.querySelector('.policy-center-detail');
  show();
  try {
    const record = await request(`/api/policy-center/${id}`);
    detail.innerHTML = `
      <div class="policy-detail-heading"><h3>${escapeHtml(record.name)}</h3>
        <span class="badge rounded-pill bg-primary-subtle text-primary-emphasis">${escapeHtml(policyAudience(record))}</span>
      </div>
      <p class="policy-meta">${escapeHtml(record.category)} · 版本 ${escapeHtml(record.version)} · ${record.effective_on} 生效</p>
      <div class="policy-preview">${policyPreviewBlocks(record.blocks) || '<p>暂无可显示的正文，可下载原件查看。</p>'}</div>
      ${record.name.includes('示例') ? `<p class="policy-center-notice">${examplePolicyNotice}</p>` : ''}`;
    dialog.querySelector('a').hidden = false;
  } catch (failure) {
    detail.innerHTML = `<p class="alert alert-danger" role="alert">${escapeHtml(failure.message)}</p>`;
  }
}
