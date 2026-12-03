const app = document.getElementById('app');
const notice = document.getElementById('notice');

const brand = `
  <div class="brand-lockup">
    <span class="brand-mark" aria-hidden="true"></span>
    <span class="brand-name">初见 ONBOARD</span>
  </div>`;

function escapeHtml(value) {
  const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return value.replace(/[&<>"']/g, (character) => entities[character]);
}

async function request(path, form) {
  const response = await fetch(path, form === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(form),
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

function renderSetup() {
  render(`
    <main class="setup-shell">
      <section class="setup-card" aria-labelledby="auth-title">
        ${brand}
        <h1 id="auth-title">创建你的工作空间</h1>
        <form class="setup-panel" id="auth-form">
          <div class="form-field">
            <label for="name">管理员姓名</label>
            <input id="name" name="name" autocomplete="name" maxlength="60" required>
          </div>
          <div class="form-field">
            <label for="account">登录账号</label>
            <input id="account" name="account" autocomplete="username" maxlength="80" required>
          </div>
          <div class="form-field">
            <label for="password">设置密码</label>
            <input id="password" name="password" type="password" minlength="10" maxlength="256" autocomplete="new-password" aria-describedby="password-hint" required>
            <span id="password-hint" class="form-hint">密码至少 10 位。</span>
          </div>
          <p class="form-error" role="alert"></p>
          <button class="primary-button" type="submit">创建并进入工作空间</button>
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
        <div class="login-card">
          <h2 id="login-title">登录工作空间</h2>
          <div class="login-tabs" role="tablist" aria-label="登录方式">
            <button id="employee-tab" type="button" role="tab" aria-selected="true" aria-controls="login-panel" data-mode="employee">员工登录</button>
            <button id="admin-tab" type="button" role="tab" aria-selected="false" aria-controls="login-panel" data-mode="admin" tabindex="-1">管理后台</button>
          </div>
          <div id="login-panel" role="tabpanel" aria-labelledby="employee-tab">
            <form id="login-form">
              <div class="form-field">
                <label for="account" id="account-label">员工编号 / 员工账号</label>
                <input id="account" name="account" autocomplete="username" maxlength="80" required>
              </div>
              <div class="form-field">
                <div class="login-password-header">
                  <label for="password">密码</label>
                  <label class="login-password-toggle"><input type="checkbox" id="show-password">显示密码</label>
                </div>
                <input id="password" name="password" type="password" autocomplete="current-password" maxlength="256" required>
              </div>
              <p class="form-error" role="alert"></p>
              <button class="primary-button" type="submit">登录</button>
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
    activeTab.tabIndex = -1;
    tab.setAttribute('aria-selected', 'true');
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
  if (window.location.pathname === user.home) renderWorkspace(user);
  else window.location.replace(user.home);
}

function renderWorkspace(user) {
  const name = escapeHtml(user.name);
  render(`
    <div class="workspace">
      <aside class="sidebar">
        ${brand}
        <nav aria-label="主导航">
          <a class="nav-link" aria-current="page" href="${escapeHtml(user.home)}">
            <span class="nav-icon" aria-hidden="true"></span>工作概览
          </a>
        </nav>
        <div class="user-card">
          <div class="user-row">
            <span class="avatar" aria-hidden="true">${escapeHtml(Array.from(user.name)[0])}</span>
            <div class="user-info">
              <div class="user-name">${name}</div>
              <div class="user-meta">${escapeHtml(user.department)} · ${escapeHtml(user.role)}</div>
            </div>
          </div>
          <div class="user-actions">
            <button class="sidebar-action" id="change-password" type="button">修改密码</button>
            <button class="sidebar-action" id="logout" type="button">退出登录</button>
          </div>
        </div>
      </aside>
      <main class="main-content">
        <header class="topbar"><h1>工作概览</h1></header>
        <section class="content-area">
          <div class="welcome-card"><p>你好，${name}，欢迎来到初见 ONBOARD！</p></div>
        </section>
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
}

function openPasswordDialog() {
  const dialog = document.createElement('dialog');
  dialog.setAttribute('aria-labelledby', 'password-title');
  dialog.innerHTML = `
    <h2 id="password-title">修改密码</h2>
    <form>
      <div class="form-field">
        <label for="current-password">当前密码</label>
        <input id="current-password" name="currentPassword" type="password" autocomplete="current-password" maxlength="256" required autofocus>
      </div>
      <div class="form-field">
        <label for="new-password">新密码</label>
        <input id="new-password" name="password" type="password" minlength="10" maxlength="256" autocomplete="new-password" aria-describedby="new-password-hint" required>
        <span id="new-password-hint" class="form-hint">密码至少 10 位。</span>
      </div>
      <p class="form-error" role="alert"></p>
      <div class="modal-actions">
        <button class="secondary-button" type="button">取消</button>
        <button class="primary-button" type="submit">保存密码</button>
      </div>
    </form>`;
  document.body.append(dialog);
  dialog.addEventListener('close', () => dialog.remove());
  dialog.querySelector('.secondary-button').addEventListener('click', () => dialog.close());
  bindForm(dialog.querySelector('form'), async (form) => {
    await request('/api/password', form);
    dialog.close();
    notice.textContent = '密码已更新。';
  });
  dialog.showModal();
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
          <button class="primary-button" type="button">重试</button>
        </section>
      </main>`);
    app.querySelector('button').addEventListener('click', boot);
  }
}

boot();
