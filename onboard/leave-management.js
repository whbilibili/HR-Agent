const leaveDateFormat = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  hourCycle: 'h23',
});

function leaveTime(value) {
  return leaveDateFormat.format(new Date(value));
}

function signedLeaveDays(value) {
  return Number(value) > 0 ? '+' + value : value;
}

function mountLeaveManagement() {
  const content = document.getElementById('leave-content');
  const adjustButton = document.getElementById('adjust-leave');
  let state;

  async function load() {
    adjustButton.disabled = true;
    content.innerHTML = '<p class="staff-empty" role="status">正在载入年假余额…</p>';
    try {
      state = await request('/api/leave');
      adjustButton.disabled = !state.employees.length;
      content.innerHTML = `
        <div class="card staff-card">
          <div class="leave-table-title"><h2>年假余额</h2><span>${state.balances.length} 条年度余额</span></div>
          <div class="table-responsive staff-table-scroll" role="region" aria-label="年假余额表" tabindex="0">
            <table class="table table-hover mb-0 staff-table leave-table">
              <thead><tr><th scope="col">员工</th><th scope="col">年度</th><th scope="col">剩余年假（天）</th>
                <th scope="col">最后更新时间</th><th scope="col">变更记录</th></tr></thead>
              <tbody>${state.balances.length ? state.balances.map((row) => `
                <tr><th scope="row">${escapeHtml(row.name)}<span class="policy-meta">${escapeHtml(row.account)}</span></th>
                  <td>${row.year}</td><td class="leave-balance">${row.balance}</td>
                  <td>${row.updated_at ? `<time datetime="${row.updated_at}">${leaveTime(row.updated_at)}</time>` : '—'}</td>
                  <td><button class="btn btn-sm btn-outline-primary" type="button" data-leave-employee="${row.employee_id}"
                    data-leave-year="${row.year}">查看 ${row.entry_count} 条流水</button></td></tr>`).join('')
                : '<tr><td class="staff-empty" colspan="5">暂无年假流水，可通过「调整年假」或「导入余额」开始维护。</td></tr>'}
              </tbody>
            </table>
          </div>
        </div>
        <p class="policy-guidance leave-guidance">余额由 HR 维护；导入余额会生成对账调整流水，历史变动始终保留。</p>`;
    } catch (failure) {
      content.innerHTML = `<p class="alert alert-danger" role="alert">${escapeHtml(failure.message)}</p>
        <button type="button" class="btn btn-outline-secondary" data-leave-reload>重试</button>`;
    }
  }

  content.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (button?.dataset.leaveEmployee) showLeaveHistory(button.dataset.leaveEmployee, button.dataset.leaveYear);
    if (button?.hasAttribute('data-leave-reload')) load();
  });
  adjustButton.addEventListener('click', () => openLeaveAdjustment(state, load));
  document.getElementById('import-leave').addEventListener('click', () => openLeaveImport(load));
  load();
}

function openLeaveAdjustment(state, refresh) {
  const {dialog, show, close} = createModal('adjust-leave-title', '调整年假', `
    <form novalidate>
      <div class="staff-form-grid">
        <div class="form-field">
          <label class="form-label" for="leave-employee">员工</label>
          <select class="form-select" id="leave-employee" name="employee_id" required data-initial-focus>
            <option value="">请选择员工</option>
            ${state.employees.map((employee) => `<option value="${employee.id}">${escapeHtml(employee.name)}（${escapeHtml(employee.account)}）</option>`).join('')}
          </select>
        </div>
        <div class="form-field">
          <label class="form-label" for="leave-year">年度</label>
          <input class="form-control" id="leave-year" name="year" inputmode="numeric" maxlength="4" value="${state.year}" required>
        </div>
        <div class="form-field">
          <label class="form-label" for="leave-direction">调整方式</label>
          <select class="form-select" id="leave-direction" name="direction"><option value="add">增加</option><option value="subtract">减少</option></select>
        </div>
        <div class="form-field">
          <label class="form-label" for="leave-days">调整天数</label>
          <input class="form-control" id="leave-days" name="days" inputmode="decimal" required aria-describedby="leave-days-hint">
          <span id="leave-days-hint" class="form-hint">填写大于 0 的数字，最多两位小数。</span>
        </div>
        <div class="form-field leave-full-row">
          <label class="form-label" for="leave-reason">调整原因（必填）</label>
          <textarea class="form-control" id="leave-reason" name="reason" rows="3" maxlength="300" required></textarea>
        </div>
      </div>
      <p class="alert alert-danger form-error" role="alert"></p>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">取消</button>
        <button class="btn btn-primary" type="submit">确认调整</button>
      </div>
    </form>`, 'modal-lg');
  bindForm(dialog.querySelector('form'), async (fields) => {
    await request('/api/leave/adjust', fields);
    close();
    notice.textContent = '已保存调整流水。';
    refresh();
  });
  show();
}

async function showLeaveHistory(employee, year) {
  const {dialog, show} = createModal('leave-history-title', '年假变更记录', `
    <div data-leave-history><p role="status">正在载入流水…</p></div>
    <div class="modal-footer"><button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">关闭</button></div>`, 'modal-lg');
  const body = dialog.querySelector('[data-leave-history]');
  show();
  try {
    const data = await request(`/api/leave/history/${employee}/${year}`);
    body.innerHTML = `
      <p class="leave-history-heading">${escapeHtml(data.employee.name)}（${escapeHtml(data.employee.account)}） · ${data.year} 年</p>
      <div class="table-responsive">
        <table class="table align-middle mb-0 leave-history-table">
          <thead><tr><th scope="col">原因</th><th scope="col">增减天数</th><th scope="col">时间</th></tr></thead>
          <tbody>${data.entries.length ? data.entries.map((entry) => `<tr><td>${escapeHtml(entry.reason)}</td>
            <td class="leave-delta">${signedLeaveDays(entry.delta)}</td>
            <td><time datetime="${entry.created_at}">${leaveTime(entry.created_at)}</time></td></tr>`).join('') : '<tr><td colspan="3">该员工当年尚无变更流水。</td></tr>'}</tbody>
        </table>
      </div>`;
  } catch (failure) {
    body.innerHTML = `<p class="alert alert-danger" role="alert">${escapeHtml(failure.message)}</p>`;
  }
}

function openLeaveImport(refresh) {
  const {dialog, show, close} = createModal('leave-import-title', '导入余额', `
    <form novalidate>
      <div class="leave-upload">
        <div class="form-field">
          <label class="form-label" for="leave-file">余额表格（CSV）</label>
          <input class="form-control" type="file" id="leave-file" accept=".csv,text/csv" required aria-describedby="leave-file-hint" data-initial-focus>
          <span class="form-hint" id="leave-file-hint">填写员工账号、年度和目标余额，每个员工每年一行。</span>
        </div>
        <a class="btn btn-outline-secondary" href="/api/leave/import/template" download>下载模板</a>
      </div>
      <p class="alert alert-danger form-error" role="alert"></p>
      <div class="leave-import-preview" aria-live="polite"></div>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">取消</button>
        <button class="btn btn-outline-primary" type="submit">预览校验</button>
        <button class="btn btn-primary" type="button" data-confirm-leave disabled>确认导入</button>
      </div>
    </form>`, 'modal-xl');
  const form = dialog.querySelector('form');
  const file = form.querySelector('#leave-file');
  const confirm = form.querySelector('[data-confirm-leave]');
  const preview = form.querySelector('.leave-import-preview');
  const error = form.querySelector('[role="alert"]');
  const submit = form.querySelector('[type="submit"]');
  let token;

  function clearPreview() {
    token = undefined;
    confirm.disabled = true;
    preview.textContent = '';
  }

  file.addEventListener('change', () => {
    clearPreview();
    error.textContent = '';
  });

  bindForm(form, async () => {
    clearPreview();
    const selected = file.files[0];
    if (!selected || !selected.name.toLowerCase().endsWith('.csv')) throw new Error('请选择 CSV 文件。');
    file.disabled = true;
    try {
      const result = await request('/api/leave/import/preview', selected);
      token = result.previewToken;
      preview.innerHTML = `
        <p class="leave-preview-count">校验通过 ${result.passed} 行，有误 ${result.failed} 行。${result.failed ? '修正错误后重新预览。' : ''}</p>
        <div class="table-responsive staff-import-table" role="region" aria-label="导入预览表" tabindex="0">
          <table class="table align-middle mb-0 staff-table leave-preview-table">
            <thead><tr><th scope="col">行号</th><th scope="col">员工账号</th><th scope="col">年度</th>
              <th scope="col">当前余额</th><th scope="col">目标余额</th><th scope="col">差额</th><th scope="col">校验结果</th></tr></thead>
            <tbody>${result.rows.map((row) => `<tr><td>${row.line}</td><td>${escapeHtml(row.account || '—')}</td>
              <td>${escapeHtml(row.year || '—')}</td><td>${row.current ?? '—'}</td><td>${escapeHtml(row.target || '—')}</td>
              <td>${row.difference === undefined ? '—' : signedLeaveDays(row.difference)}</td>
              <td class="${row.errors.length ? 'text-danger-emphasis' : ''}">${row.errors.length ? escapeHtml(row.errors.join(' ')) : '通过'}</td></tr>`).join('')}</tbody>
          </table>
        </div>`;
      confirm.disabled = result.failed > 0;
    } finally {
      file.disabled = false;
    }
  });

  confirm.addEventListener('click', async () => {
    confirm.disabled = submit.disabled = file.disabled = true;
    error.textContent = '';
    try {
      const result = await request('/api/leave/import/confirm', file.files[0], {'X-Onboard-Leave-Preview': token});
      close();
      notice.textContent = `导入完成，新增 ${result.changed} 条对账调整，${result.unchanged} 行余额无变化。`;
      refresh();
    } catch (failure) {
      clearPreview();
      error.textContent = failure.message;
    } finally {
      submit.disabled = file.disabled = false;
    }
  });
  show();
}
