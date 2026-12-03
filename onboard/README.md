# 初见 Onboard

打开 `onboard` 文件夹，在 macOS 双击 `start.command`，在 Windows 双击 `start.bat`。它会使用电脑上的 Python 3 启动网站，并打开默认浏览器。也可以直接在浏览器中访问 `http://127.0.0.1:4173/`。关闭启动用的终端窗口即可停止网站。

首次打开时，填写管理员姓名、登录账号和至少 10 位的密码，创建后会直接进入工作概览。已有管理员会在重启时迁移为「系统管理员」，保留原账号和密码，部门显示为“未分配部门”。系统管理员继续从「管理后台」登录。

账号与密码校验信息保存在项目下的 `.data/workspace.sqlite3`。网站仅监听本机地址，无需安装额外依赖。

## 角色与本机账号维护

员工从「员工登录」进入 `/employee`。HR 管理员、产品运营和系统管理员从「管理后台」进入 `/admin`。服务端会核验当前账号的角色和启用状态，拒绝未经授权的页面请求。每个账号只能修改自己的密码。

在 `onboard` 目录的终端运行下列命令即可添加、停用或启用账号。Windows 可将 `python3.12` 换成 `py -3.12`。创建时，终端会提示输入密码。

```shell
python3.12 manage_accounts.py add demo-employee --name "林晓雯（示例）" --department "设计部（示例）" --role employee
python3.12 manage_accounts.py disable demo-employee
python3.12 manage_accounts.py enable demo-employee
```

角色参数可用 `employee`（员工）、`hr_admin`（HR 管理员）、`product_ops`（产品运营）、`system_admin`（系统管理员）。停用会结束该账号现有的登录会话。

## 界面规范

界面使用项目内的 Bootstrap 5.3.8。新增页面复用同一套按钮、表单、卡片、表格、状态标签和弹窗。深蓝主色、浅色背景、边框及键盘焦点颜色由 `styles.css` 的主题变量统一设置。每个页面优先标出一个主要操作，状态同时使用颜色和文字。

Bootstrap 发布文件和 MIT 许可位于 `vendor/bootstrap/`。双击启动后即可在本机加载组件。

## 制度知识库

HR 管理员和系统管理员可上传制度、检查文字和表格、发布、下架，以及重试失败的解析。可选失效日期当天仍有效。员工下载原件时，系统会重新校验登录、发布状态、有效期和所属部门。

文本和 `.docx` 由本机直接解析。PDF 需要先在 `onboard` 目录运行下列命令安装解析组件，再重试失败的记录。Windows 可用 `py -3.12` 替换 `python3.12`。

```shell
python3.12 -m pip install --target .data/policy-deps -r requirements.txt
```

扫描件需要先做文字识别。旧版 `.doc` 需要 LibreOffice 命令行工具或 macOS 自带的文档转换工具，也可先在 Word 中另存为 `.docx`。

员工从侧栏「制度中心」查看适用于本人部门的有效制度。列表、正文、原件下载统一调用 `policies.visible_policies()`，后续问答检索可调用同一函数并传入 `preview=True` 读取有权限的正文。
