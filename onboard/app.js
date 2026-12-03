const app = document.getElementById('app');
const notice = document.getElementById('notice');
const employeesPage = '/admin/employees';
const organizationPage = '/organization';
const policyPage = '/admin/policies';
const policyCenterPage = '/employee/policies';
const leavePage = '/admin/leave';

const brand = `
  <div class="brand-lockup">
    <span class="brand-mark" aria-hidden="true"></span>
    <span class="brand-name">初见 ONBOARD</span>
  </div>`;

function escapeHtml(value) {
  const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return value.replace(/[&<>"']/g, (character) => entities[character]);
}

async function request(path, form, extraHeaders = {}) {
  const upload = form instanceof File;
  const multipart = form instanceof FormData;
  const response = await fetch(path, form === undefined ? {} : {
    method: 'POST',
    headers: multipart ? extraHeaders : { 'Content-Type': upload ? 'text/csv' : 'application/json', ...extraHeaders },
    body: upload || multipart ? form : JSON.stringify(form),
  }).catch(() => {
    throw new Error('无法连接到初见 Onboard，请确认网站已启动后再试。');
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

function render(markup) {
  app.innerHTML = markup;
  app.setAttribute('aria-busy', 'false');
  notice.textContent = '';
}

function bindForm(form, submit) {
  const button = form.querySelector('[type="submit"]');
  const error = form.querySelector('[role="alert"]');
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    error.textContent = '';
    button.disabled = true;
    try {
      await submit(Object.fromEntries(new FormData(form)));
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      button.disabled = false;
    }
  });
}

function createModal(titleId, title, content, size = '') {
  const opener = document.activeElement;
  const dialog = document.createElement('div');
  dialog.className = 'modal fade';
  dialog.tabIndex = -1;
  dialog.setAttribute('aria-labelledby', titleId);
  dialog.innerHTML = `
    <div class="modal-dialog modal-dialog-centered modal-dialog-scrollable ${size}">
      <div class="modal-content">
        <div class="modal-header"><h2 class="modal-title" id="${titleId}">${title}</h2></div>
        <div class="modal-body">${content}</div>
      </div>
    </div>`;
  document.body.append(dialog);
  const modal = new bootstrap.Modal(dialog, { backdrop: 'static' });
  let closingAfterSave = false;
  let shown = false;
  dialog.addEventListener('shown.bs.modal', () => {
    shown = true;
    if (closingAfterSave) modal.hide();
    else dialog.querySelector('[data-initial-focus]')?.focus();
  });
  dialog.addEventListener('hide.bs.modal', (event) => {
    if (!closingAfterSave && dialog.querySelector('[type="submit"]:disabled, .staff-import-close:disabled')) {
      event.preventDefault();
    }
  });
  dialog.addEventListener('hidden.bs.modal', () => {
    modal.dispose();
    dialog.remove();
    if (opener?.isConnected) opener.focus();
  });
  return {
    dialog,
    show: () => modal.show(),
    close: () => {
      closingAfterSave = true;
      if (shown) modal.hide();
    },
  };
}

function renderSetup() {
  render(`
    <main class="setup-shell">
      <section class="setup-card" aria-labelledby="auth-title">
        ${brand}
        <h1 id="auth-title">创建你的工作空间</h1>
        <form class="card setup-panel" id="auth-form">
          <div class="form-field">
            <label class="form-label" for="name">管理员姓名</label>
            <input class="form-control" id="name" name="name" autocomplete="name" maxlength="60" required>
          </div>
          <div class="form-field">
            <label class="form-label" for="account">登录账号</label>
            <input class="form-control" id="account" name="account" autocomplete="username" maxlength="80" required>
          </div>
          <div class="form-field">
            <label class="form-label" for="password">设置密码</label>
            <input class="form-control" id="password" name="password" type="password" minlength="10" maxlength="256" autocomplete="new-password" aria-describedby="password-hint" required>
            <span id="password-hint" class="form-hint">密码至少 10 位。</span>
          </div>
          <p class="alert alert-danger form-error" role="alert"></p>
          <button class="btn btn-primary" type="submit">创建并进入工作空间</button>
        </form>
      </section>
    </main>`);
  bindForm(document.getElementById('auth-form'), async (form) => {
    const result = await request('/api/setup', form);
    openWorkspace(result.user);
  });
}

function renderLogin() {
  render(`
    <main class="login-shell">
      <section class="login-brand" aria-labelledby="login-slogan">
        ${brand}
        <div class="login-message">
          <h1 id="login-slogan">从第一天起，<br>让每个问题都有据可依。</h1>
          <p>公司的制度，你的假期，工作中的小疑问。一个属于员工的、值得信赖的服务入口。</p>
        </div>
        <div class="login-art" aria-hidden="true"></div>
      </section>
      <section class="login-area" aria-labelledby="login-title">
        <div class="card login-card">
          <h2 id="login-title">登录工作空间</h2>
          <div class="nav nav-pills login-tabs" role="tablist" aria-label="登录方式">
            <button id="employee-tab" class="nav-link active" type="button" role="tab" aria-selected="true" aria-controls="login-panel" data-mode="employee">员工登录</button>
            <button id="admin-tab" class="nav-link" type="button" role="tab" aria-selected="false" aria-controls="login-panel" data-mode="admin" tabindex="-1">管理后台</button>
          </div>
          <div id="login-panel" role="tabpanel" aria-labelledby="employee-tab">
            <form id="login-form">
              <div class="form-field">
                <label class="form-label" for="account" id="account-label">员工编号 / 员工账号</label>
                <input class="form-control" id="account" name="account" autocomplete="username" maxlength="80" required>
              </div>
              <div class="form-field">
                <div class="login-password-header">
                  <label class="form-label" for="password">密码</label>
                  <label class="login-password-toggle"><input class="form-check-input" type="checkbox" id="show-password">显示密码</label>
                </div>
                <input class="form-control" id="password" name="password" type="password" autocomplete="current-password" maxlength="256" required>
              </div>
              <p class="alert alert-danger form-error" role="alert"></p>
              <button class="btn btn-primary" type="submit">登录</button>
            </form>
            <a class="login-reset" href="#reset-help">忘记密码？</a>
            <p class="login-reset-help" id="reset-help" role="status"></p>
          </div>
        </div>
        <footer class="login-footer">账号由公司管理员分配，无公开注册</footer>
      </section>
    </main>`);

  const form = document.getElementById('login-form');
  const tabs = Array.from(app.querySelectorAll('[role="tab"]'));
  const panel = document.getElementById('login-panel');
  const accountLabel = document.getElementById('account-label');
  const password = document.getElementById('password');
  const showPassword = document.getElementById('show-password');
  const resetHelp = document.getElementById('reset-help');
  const submit = form.querySelector('[type="submit"]');
  let activeTab = tabs[0];

  function selectTab(tab) {
    if (tab === activeTab || submit.disabled) return;
    activeTab.setAttribute('aria-selected', 'false');
    activeTab.classList.remove('active');
    activeTab.tabIndex = -1;
    tab.setAttribute('aria-selected', 'true');
    tab.classList.add('active');
    tab.tabIndex = 0;
    panel.setAttribute('aria-labelledby', tab.id);
    accountLabel.textContent = tab.dataset.mode === 'admin' ? '管理账号' : '员工编号 / 员工账号';
    form.reset();
    password.type = 'password';
    form.querySelector('[role="alert"]').textContent = '';
    resetHelp.textContent = '';
    activeTab = tab;
    tab.focus();
  }

  for (const tab of tabs) {
    tab.addEventListener('click', () => selectTab(tab));
    tab.addEventListener('keydown', (event) => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      if (event.key === 'Home') selectTab(tabs[0]);
      else if (event.key === 'End') selectTab(tabs[1]);
      else selectTab(tabs.find((candidate) => candidate !== tab));
    });
  }
  showPassword.addEventListener('change', () => {
    password.type = showPassword.checked ? 'text' : 'password';
  });
  app.querySelector('.login-reset').addEventListener('click', (event) => {
    event.preventDefault();
    resetHelp.textContent = '请联系公司 HR 或系统管理员重置密码';
  });
  bindForm(form, async (credentials) => {
    const result = await request('/api/login', { ...credentials, mode: activeTab.dataset.mode });
    openWorkspace(result.user);
  });
}

function openWorkspace(user) {
  const path = window.location.pathname;
  if (path === user.home || path === organizationPage ||
      (path === policyPage && user.canManagePolicies) ||
      (path === policyCenterPage && user.home === '/employee') ||
      (path === leavePage && user.canManageLeave) ||
      (path === employeesPage && user.canManageEmployees)) renderWorkspace(user);
  else window.location.replace(user.home);
}

function renderWorkspace(user) {
  const name = escapeHtml(user.name);
  const showingEmployees = window.location.pathname === employeesPage;
  const showingOrganization = window.location.pathname === organizationPage;
  const showingPolicies = window.location.pathname === policyPage;
  const showingPolicyCenter = window.location.pathname === policyCenterPage;
  const showingLeave = window.location.pathname === leavePage;
  const title = showingLeave ? '年假管理' : showingPolicyCenter ? '制度中心' : showingPolicies ? '制度知识库' : showingEmployees ? '员工管理' : showingOrganization ? '组织架构' : '工作概览';
  render(`
    <div class="workspace">
      <aside class="sidebar">
        ${brand}
        <nav class="nav nav-pills" aria-label="主导航">
          <a class="nav-link"${window.location.pathname === user.home ? ' aria-current="page"' : ''} href="${escapeHtml(user.home)}">
            <span class="nav-icon" aria-hidden="true"></span>工作概览
          </a>
          ${user.home === '/employee' ? `
            <a class="nav-link"${showingPolicyCenter ? ' aria-current="page"' : ''} href="${policyCenterPage}">
              <span class="org-nav-icon" aria-hidden="true"></span>制度中心
            </a>` : ''}
          <a class="nav-link"${showingOrganization ? ' aria-current="page"' : ''} href="${organizationPage}">
            <span class="org-nav-icon" aria-hidden="true"></span>组织架构
          </a>
          ${user.canManageEmployees ? `
            <a class="nav-link"${showingEmployees ? ' aria-current="page"' : ''} href="${employeesPage}">
              <span class="staff-nav-icon" aria-hidden="true"></span>员工管理
            </a>` : ''}
          ${user.canManagePolicies ? `
            <a class="nav-link"${showingPolicies ? ' aria-current="page"' : ''} href="${policyPage}">
              <span class="org-nav-icon" aria-hidden="true"></span>制度知识库
            </a>` : ''}
          ${user.canManageLeave ? `
            <a class="nav-link"${showingLeave ? ' aria-current="page"' : ''} href="${leavePage}">
              <span class="org-nav-icon" aria-hidden="true"></span>年假管理
            </a>` : ''}
        </nav>
        <div class="user-card">
          <div class="user-row">
            <span class="avatar" aria-hidden="true">${escapeHtml(Array.from(user.name)[0])}</span>
            <div class="user-info">
              <div class="user-name">${name}</div>
              <div class="user-meta">
                <span>${escapeHtml(user.department)}</span>
                <span class="user-role">${escapeHtml(user.role)}</span>
              </div>
            </div>
          </div>
          <div class="user-actions">
            <button class="btn btn-sm btn-outline-light sidebar-action" id="change-password" type="button">修改密码</button>
            <button class="btn btn-sm btn-outline-light sidebar-action" id="logout" type="button">退出登录</button>
          </div>
        </div>
      </aside>
      <main class="main-content">
        <header class="topbar${showingEmployees || showingOrganization || showingPolicies || showingLeave ? ' staff-topbar' : ''}"
          ${showingLeave ? 'data-leave-page="true"' : ''}>
          <h1>${title}</h1>
          ${showingPolicies ? '<button class="btn btn-primary" id="upload-policy" type="button" disabled><span aria-hidden="true">＋</span> 上传制度</button>' : ''}
          ${showingLeave ? `<div class="staff-actions">
            <button class="btn btn-outline-secondary" id="import-leave" type="button">导入余额</button>
            <button class="btn btn-primary" id="adjust-leave" type="button" disabled><span aria-hidden="true">＋</span> 调整年假</button>
          </div>` : ''}
          ${showingEmployees ? `
            <div class="staff-actions">
              <button class="btn btn-outline-secondary" id="import-employees" type="button" disabled>批量导入</button>
              <button class="btn btn-primary" id="add-employee" type="button" disabled><span aria-hidden="true">＋</span> 新增员工</button>
            </div>` : ''}
          ${showingOrganization && user.canManageEmployees ? `
            <div class="staff-actions org-actions">
              <a class="btn btn-outline-secondary" href="${employeesPage}">员工管理</a>
              <button class="btn btn-primary" id="add-department" type="button"><span aria-hidden="true">＋</span> 新增部门</button>
            </div>` : ''}
        </header>
        ${showingPolicyCenter
          ? '<section class="content-area" id="policy-center" aria-label="员工制度"></section>'
          : showingLeave
          ? '<section class="content-area leave-content" id="leave-content" aria-label="年假余额"></section>'
          : showingPolicies
          ? '<section class="content-area policy-content" id="policy-content" aria-label="制度列表"></section>'
          : showingEmployees
          ? '<section class="content-area staff-content" id="staff-content" aria-label="员工列表" aria-busy="true"><p role="status">正在加载员工列表…</p></section>'
          : showingOrganization
          ? '<section class="content-area org-content" id="org-content" aria-label="公司部门与成员" aria-busy="true"><p role="status">正在加载组织架构…</p></section>'
          : `<section class="content-area"><div class="welcome-card"><p>你好，${name}，欢迎来到初见 ONBOARD！</p></div></section>`}
      </main>
    </div>`);
  document.getElementById('change-password').addEventListener('click', openPasswordDialog);
  const logout = document.getElementById('logout');
  logout.addEventListener('click', async () => {
    logout.disabled = true;
    try {
      await request('/api/logout', {});
      window.location.replace('/');
    } catch (failure) {
      notice.textContent = failure.message;
      logout.disabled = false;
    }
  });
  if (showingEmployees) loadEmployees();
  if (showingPolicies) mountPolicyLibrary();
  if (showingPolicyCenter) mountPolicyCenter(user);
  if (showingLeave) mountLeaveManagement();
  if (showingOrganization) {
    loadOrganization();
    document.getElementById('add-department')?.addEventListener('click', openDepartmentDialog);
  }
}

async function loadOrganization() {
  const section = document.getElementById('org-content');
  section.setAttribute('aria-busy', 'true');
  try {
    const { departments } = await request('/api/organization');
    const memberCount = departments.reduce((total, department) => total + department.members.length, 0);
    section.innerHTML = `
      <header class="org-company">
        <span class="org-company-icon" aria-hidden="true"></span>
        <div>
          <h2>公司</h2>
          <p>${memberCount} 位启用成员</p>
        </div>
      </header>
      <div class="org-departments">
        ${departments.map((department) => `
          <section class="org-department" aria-label="${escapeHtml(department.name)}">
            <header>
              <h3>${escapeHtml(department.name)}${department.example ? ' <span class="badge text-bg-light staff-example">示例</span>' : ''}</h3>
              <span class="org-member-count">${department.members.length} 人</span>
            </header>
            ${department.members.length ? `
              <ul class="org-members">
                ${department.members.map((name) => `
                  <li>
                    <span class="avatar" aria-hidden="true">${escapeHtml(Array.from(name)[0])}</span>
                    <span>${escapeHtml(name)}</span>
                  </li>`).join('')}
              </ul>` : '<p class="org-empty">暂无启用成员</p>'}
          </section>`).join('')}
      </div>`;
  } catch (failure) {
    section.innerHTML = `
      <div class="card staff-card staff-empty">
        <p role="alert">${escapeHtml(failure.message)}</p>
        <button class="btn btn-outline-secondary" type="button">重试</button>
      </div>`;
    section.querySelector('button').addEventListener('click', loadOrganization);
  } finally {
    section.setAttribute('aria-busy', 'false');
  }
}

function openDepartmentDialog() {
  const { dialog, show, close } = createModal('department-dialog-title', '新增部门', `
    <form>
      <div class="form-field">
        <label class="form-label" for="new-department">部门名称</label>
        <input class="form-control" id="new-department" name="name" maxlength="80" required data-initial-focus>
      </div>
      <p class="alert alert-danger form-error" role="alert"></p>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">取消</button>
        <button class="btn btn-primary" type="submit">新增部门</button>
      </div>
    </form>`);
  const form = dialog.querySelector('form');
  bindForm(form, async (fields) => {
    await request('/api/organization/departments', fields);
    close();
    loadOrganization();
    notice.textContent = '部门已新增。';
  });
  show();
}

async function loadEmployees() {
  const section = document.getElementById('staff-content');
  const addButton = document.getElementById('add-employee');
  const importButton = document.getElementById('import-employees');
  section.setAttribute('aria-busy', 'true');
  addButton.disabled = true;
  importButton.disabled = true;
  try {
    const data = await request('/api/employees');
    const exampleDepartments = new Set(data.departments.filter((item) => item.example).map((item) => item.name));
    section.innerHTML = `
      <div class="card staff-card">
        <div class="staff-count">共 <strong>${data.employees.length}</strong> 个账号</div>
        <div class="table-responsive staff-table-scroll staff-roster" role="region" aria-label="员工表格" tabindex="0">
          <table class="table table-hover align-middle mb-0 staff-table" role="table">
            <thead role="rowgroup"><tr role="row">
              <th scope="col" role="columnheader">员工</th><th scope="col" role="columnheader">员工编号</th><th scope="col" role="columnheader">部门</th>
              <th scope="col" role="columnheader">角色</th><th scope="col" role="columnheader">状态</th><th scope="col" role="columnheader">操作</th>
            </tr></thead>
            <tbody role="rowgroup">${data.employees.map((employee) => `
              <tr role="row">
                <th scope="row" role="rowheader">
                  <div class="staff-person">
                    <span class="avatar" aria-hidden="true">${escapeHtml(Array.from(employee.name)[0])}</span>
                    <span>${escapeHtml(employee.name)}</span>
                  </div>
                </th>
                <td class="staff-account" role="cell">
                  <span class="staff-mobile-label" aria-hidden="true">员工编号</span>${escapeHtml(employee.account)}
                </td>
                <td role="cell">
                  <span class="staff-mobile-label" aria-hidden="true">部门</span>${escapeHtml(employee.department)}${exampleDepartments.has(employee.department) ? ' <span class="badge text-bg-light staff-example">示例</span>' : ''}
                </td>
                <td role="cell"><span class="staff-mobile-label" aria-hidden="true">角色</span>${escapeHtml(employee.role)}</td>
                <td class="staff-account-status" role="cell"><span class="badge rounded-pill staff-status ${employee.enabled ? 'bg-success-subtle text-success-emphasis' : 'bg-secondary-subtle text-secondary-emphasis'}">${employee.enabled ? '已启用' : '已停用'}</span></td>
                <td class="staff-account-actions" role="cell"><button class="btn btn-sm btn-outline-primary staff-edit" type="button" data-employee-id="${escapeHtml(employee.id)}">编辑</button></td>
              </tr>`).join('') || '<tr role="row"><td class="staff-empty" role="cell" colspan="6">暂无员工。点击「新增员工」创建账号。</td></tr>'}</tbody>
          </table>
        </div>
      </div>`;
    addButton.onclick = () => openEmployeeDialog(data);
    importButton.onclick = () => openImportDialog(Object.values(data.roles));
    addButton.disabled = false;
    importButton.disabled = false;
    const employeesById = new Map(data.employees.map((employee) => [employee.id, employee]));
    for (const button of section.querySelectorAll('.staff-edit')) {
      button.addEventListener('click', () => openEmployeeDialog(data, employeesById.get(button.dataset.employeeId)));
    }
  } catch (failure) {
    section.innerHTML = `
      <div class="card staff-card staff-empty">
        <p role="alert">${escapeHtml(failure.message)}</p>
        <button class="btn btn-outline-secondary" type="button">重试</button>
      </div>`;
    section.querySelector('button').addEventListener('click', loadEmployees);
  } finally {
    section.setAttribute('aria-busy', 'false');
  }
}

function openImportDialog(roles) {
  const { dialog, show } = createModal('staff-import-title', '批量导入', `
    <form class="staff-import-upload">
      <div class="form-field">
        <label class="form-label" for="staff-import-file" id="staff-import-file-label">上传员工表格（CSV）</label>
        <div class="staff-file">
          <span class="staff-file-picker">
            <span aria-hidden="true">选择文件</span>
            <input id="staff-import-file" type="file" accept=".csv,text/csv" required aria-labelledby="staff-import-file-label" aria-describedby="staff-file-name staff-import-help">
          </span>
          <span class="staff-file-name" id="staff-file-name" aria-live="polite">未选择文件</span>
        </div>
        <p id="staff-import-help" class="form-hint">
          角色可填写${roles.map(escapeHtml).join('、')}。导入的账号默认停用，设置密码后可启用。
        </p>
      </div>
      <div class="staff-import-actions">
        <a href="/api/employees/import/template" class="btn btn-outline-secondary" download>下载模板</a>
        <button type="submit" class="btn btn-outline-secondary">预览与校验</button>
      </div>
    </form>
    <p class="alert alert-danger form-error" role="alert"></p>
    <section class="staff-import-preview" aria-label="导入预览"></section>
    <div class="modal-footer">
      <button type="button" class="btn btn-outline-secondary staff-import-close" data-bs-dismiss="modal">关闭</button>
      <button type="button" class="btn btn-primary staff-import-confirm" hidden>确认导入</button>
    </div>`, 'modal-xl');
  const form = dialog.querySelector('form');
  const file = dialog.querySelector('input');
  const fileName = dialog.querySelector('.staff-file-name');
  const error = dialog.querySelector('[role="alert"]');
  const preview = dialog.querySelector('.staff-import-preview');
  const previewButton = form.querySelector('button');
  const closeButton = dialog.querySelector('.staff-import-close');
  const confirmButton = dialog.querySelector('.staff-import-confirm');
  let previewToken = '';

  function showResult(result, imported) {
    const title = imported ? '导入结果' : '预览与校验';
    const summary = imported
      ? `导入 ${result.imported} 行，跳过 ${result.skipped} 行。`
      : `通过 ${result.passed} 行，待跳过 ${result.failed} 行。`;
    preview.innerHTML = `
      <h3>${title}</h3>
      <p class="staff-import-summary" role="status">${summary}</p>
      <div class="table-responsive staff-table-scroll staff-import-table" role="region" aria-label="${title}表格" tabindex="0">
        <table class="table table-hover align-middle mb-0 staff-table">
          <thead><tr>
            <th scope="col">行号</th><th scope="col">姓名</th><th scope="col">员工编号</th>
            <th scope="col">部门</th><th scope="col">角色</th><th scope="col">状态</th><th scope="col">原因</th>
          </tr></thead>
          <tbody>${result.rows.map((row) => {
            const passed = row.errors.length === 0;
            const status = imported ? (passed ? '已导入' : '已跳过') : (passed ? '通过' : '有错误');
            return `<tr>
              <td>${row.line}</td><td>${escapeHtml(row.name)}</td><td>${escapeHtml(row.account)}</td>
              <td>${escapeHtml(row.department)}</td><td>${escapeHtml(row.role)}</td>
              <td><span class="badge rounded-pill staff-status ${passed ? 'bg-success-subtle text-success-emphasis' : 'bg-danger-subtle text-danger-emphasis'}">${status}</span></td>
              <td>${escapeHtml(row.errors.join(' ')) || '—'}</td>
            </tr>`;
          }).join('')}</tbody>
        </table>
      </div>`;
  }

  async function runImport(confirming) {
    error.textContent = '';
    if (!confirming) {
      previewToken = '';
      preview.textContent = '';
      confirmButton.hidden = true;
    }
    file.disabled = previewButton.disabled = closeButton.disabled = confirmButton.disabled = true;
    confirmButton.textContent = confirming ? '正在导入…' : '确认导入';
    try {
      const action = confirming ? 'confirm' : 'preview';
      const result = await request(`/api/employees/import/${action}`, file.files[0],
        confirming ? { 'X-Onboard-Import-Preview': previewToken } : {});
      previewToken = result.previewToken || '';
      confirmButton.hidden = confirming || result.passed === 0;
      showResult(result, confirming);
      if (confirming) loadEmployees();
    } catch (failure) {
      error.textContent = failure.message;
    } finally {
      file.disabled = previewButton.disabled = closeButton.disabled = confirmButton.disabled = false;
      confirmButton.textContent = '确认导入';
    }
  }

  file.addEventListener('change', () => {
    fileName.textContent = file.files[0]?.name || '未选择文件';
    previewToken = '';
    error.textContent = '';
    preview.textContent = '';
    confirmButton.hidden = true;
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    if (file.files.length && !previewButton.disabled) runImport(false);
  });
  confirmButton.addEventListener('click', () => {
    if (previewToken && !confirmButton.disabled) runImport(true);
  });
  show();
}

function openEmployeeDialog(data, employee) {
  const editing = Boolean(employee);
  const action = editing ? '保存修改' : '新增员工';
  const { dialog, show, close } = createModal('employee-dialog-title', editing ? '编辑员工' : action, `
    <form>
      <div class="staff-form-grid">
        <div class="form-field">
          <label class="form-label" for="employee-name">姓名</label>
          <input class="form-control" id="employee-name" name="name" value="${escapeHtml(employee?.name ?? '')}" maxlength="60" required data-initial-focus>
        </div>
        <div class="form-field">
          <label class="form-label" for="employee-account">员工编号</label>
          <input class="form-control" id="employee-account" ${editing ? 'readonly' : 'name="account" required'} value="${escapeHtml(employee?.account ?? '')}" maxlength="80" autocomplete="off" aria-describedby="employee-account-hint">
          <span id="employee-account-hint" class="form-hint">${editing ? '员工编号创建后不可修改。' : '此编号用于登录。'}</span>
        </div>
        <div class="form-field">
          <label class="form-label" for="employee-department">部门</label>
          <input class="form-control" id="employee-department" name="department" list="employee-departments" value="${escapeHtml(employee?.department ?? '')}" maxlength="80" autocomplete="off" required aria-describedby="employee-department-hint">
          <datalist id="employee-departments">
            ${data.departments.map((department) => `
              <option value="${escapeHtml(department.name)}"${department.example ? ' label="示例"' : ''}></option>`).join('')}
          </datalist>
          <span id="employee-department-hint" class="form-hint">可选择已有部门，也可输入新部门。</span>
        </div>
        <div class="form-field">
          <label class="form-label" for="employee-role">角色</label>
          ${editing
            ? `<input class="form-control" id="employee-role" value="${escapeHtml(employee.role)}" readonly>`
            : `<select class="form-select" id="employee-role" name="role" required>${Object.entries(data.roles).map(([role, label]) =>
                `<option value="${escapeHtml(role)}">${escapeHtml(label)}</option>`).join('')}</select>`}
        </div>
        ${editing ? `
          <div class="form-field">
            <label class="form-label" for="employee-status">状态</label>
            <select class="form-select" id="employee-status" name="enabled">
              <option value="true"${employee.enabled ? ' selected' : ''}>启用</option>
              <option value="false"${employee.enabled ? '' : ' selected'}>停用</option>
            </select>
          </div>` : ''}
        <div class="form-field">
          <label class="form-label" for="employee-password">${editing ? '重置密码' : '初始密码'}</label>
          <input class="form-control" id="employee-password" name="password" type="password" minlength="10" maxlength="256" autocomplete="new-password" aria-describedby="employee-password-hint"${editing ? '' : ' required'}>
          <span id="employee-password-hint" class="form-hint">${editing ? '留空表示不改，新密码至少 10 位。' : '密码至少 10 位。'}</span>
        </div>
      </div>
      <p class="alert alert-danger form-error" role="alert"></p>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">取消</button>
        <button class="btn btn-primary" type="submit">${action}</button>
      </div>
    </form>`, 'modal-lg');
  const form = dialog.querySelector('form');
  bindForm(form, async (fields) => {
    const result = editing
      ? await request('/api/employees/edit', { ...fields, id: employee.id })
      : await request('/api/employees', fields);
    close();
    if (result.sessionEnded) {
      window.location.reload();
      return;
    }
    if (result.user) renderWorkspace(result.user);
    else loadEmployees();
    notice.textContent = editing ? '员工信息已保存。' : '员工已新增。';
  });
  show();
}

function openPasswordDialog() {
  const { dialog, show, close } = createModal('password-title', '修改密码', `
    <form>
      <div class="form-field">
        <label class="form-label" for="current-password">当前密码</label>
        <input class="form-control" id="current-password" name="currentPassword" type="password" autocomplete="current-password" maxlength="256" required data-initial-focus>
      </div>
      <div class="form-field">
        <label class="form-label" for="new-password">新密码</label>
        <input class="form-control" id="new-password" name="password" type="password" minlength="10" maxlength="256" autocomplete="new-password" aria-describedby="new-password-hint" required>
        <span id="new-password-hint" class="form-hint">密码至少 10 位。</span>
      </div>
      <p class="alert alert-danger form-error" role="alert"></p>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">取消</button>
        <button class="btn btn-primary" type="submit">保存密码</button>
      </div>
    </form>`);
  bindForm(dialog.querySelector('form'), async (form) => {
    await request('/api/password', form);
    close();
    notice.textContent = '密码已更新。';
  });
  show();
}

async function boot() {
  try {
    const state = await request('/api/state');
    if (state.user) openWorkspace(state.user);
    else if (window.location.pathname !== '/') window.location.replace('/');
    else if (state.initialized) renderLogin();
    else renderSetup();
  } catch (failure) {
    render(`
      <main class="setup-shell">
        <section class="setup-card">
          ${brand}
          <h1>暂时无法打开</h1>
          <p>${escapeHtml(failure.message)}</p>
          <button class="btn btn-primary" type="button">重试</button>
        </section>
      </main>`);
    app.querySelector('button').addEventListener('click', boot);
  }
}

boot();
