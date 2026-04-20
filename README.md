# openGauss / PostgreSQL 逻辑备份小工具（dbtool）

用 Python 3.7+ 对 **openGauss**（或兼容 PostgreSQL 协议）库做 **导出 / 还原**，支持：

- 无客户端时走 **`psycopg2-binary`**（`export` / `restore` 的 Python 格式 SQL）
- 有 **`gs_dump`/`gsql`** 或 **`pg_dump`/`psql`** 时走官方工具
- 从 **MySQL mysqldump（.dmp/.sql）** 解析表名，只导出对应表
- **JSON 配置** + **`pack`**：按两份配置各导一份 SQL，再打 **`fc_日期.tar`**

---

## 一、环境要求

| 项目 | 说明 |
|------|------|
| Python | **3.7.2 及以上** |
| 依赖 | `pip install -r requirements.txt`（无 CLI 客户端时必需） |
| 可选 | 服务器安装 openGauss/PostgreSQL **客户端**（`gs_dump`、`gsql` 或 `pg_dump`、`psql`）并加入 `PATH` |

密码建议用环境变量 **`PGPASSWORD`**，不要写进配置文件提交到仓库。

---

## 二、部署步骤

### 1. 解压 zip

将压缩包解压到任意目录，例如 `/opt/dbtool` 或 `D:\DB_BACK_RESTORE`。

### 2. 一键安装依赖（推荐）

在解压后的目录执行：

**Linux / macOS**

```bash
chmod +x install.sh run-dbtool.sh
./install.sh
```

**Windows（PowerShell）**

```powershell
cd D:\DB_BACK_RESTORE
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\install.ps1
```

脚本会调用当前环境的 **`python` / `python3`** 执行 `pip install -r requirements.txt`。完成后用 **`run-dbtool`** 启动（无需再敲长路径）：

```bash
./run-dbtool.sh pack -h
```

```cmd
run-dbtool.cmd pack -h
```

### 3. 手动安装依赖（可选）

```bash
cd /path/to/解压目录
pip install -r requirements.txt
```

若使用内网机，请提前准备好 **`psycopg2-binary` 对应平台的 wheel** 离线安装。

### 4. 配置文件（已随包提供）

| 文件 | 含义 |
|------|------|
| **`dbtool.json`** | 原 **envision / ts_cfg** 侧表清单（由 `ts_cfg.dmp` 生成） |
| **`fc_dbtool.json`** | 原 **fc-site** 侧表清单（由 `fc20250721.dmp` 生成） |

按需修改其中的 **`host`、`port`、`user`、`database`、`schema`**。  
`_` 开头的键（如 `_comment`、`_source_mysqldump`）仅说明用途，程序会忽略。

### 5. 可选：从新的 MySQL dump 重新生成表清单

```bash
python dbtool.py gen-config --from-mysqldump ts_cfg.dmp -o dbtool.json
python dbtool.py gen-config --from-mysqldump fc20250721.dmp -o fc_dbtool.json
```

---

## 三、使用说明

### 3.1 全局参数

**`--config`** 必须写在子命令**前面**：

```bash
python dbtool.py --config dbtool.json export -o backup.sql
```

命令行里**已经写过的参数**会覆盖配置文件里的同名字段。

### 3.2 导出 `export`

```bash
export PGPASSWORD='你的密码'

# 使用配置文件中的表清单等默认值，只指定输出文件
python dbtool.py --config dbtool.json export -o envision_tables.sql

# 强制纯 Python（无 gs_dump 时也会自动走 Python）
python dbtool.py export --backend python -o out.sql --schema prjdb

# 从 MySQL dump 解析表名再导出（与 json 里 tables 二选一逻辑见程序内说明）
python dbtool.py export --tables-from-mysqldump ts_cfg.dmp -o subset.sql
```

**`--backend`**：`auto`（默认）| `tools` | `python`。

### 3.3 还原 `restore`

```bash
export PGPASSWORD='你的密码'

# Python 导出的带标记的 SQL（无 gsql/psql 时会自动用 psycopg2）
python dbtool.py restore --backend python -f envision_tables.sql

# 有 gsql/psql 时可还原普通文本 SQL
python dbtool.py restore -f dump.sql
```

### 3.4 一次打两个备份包 `pack`

按 **`dbtool.json`** 与 **`fc_dbtool.json`** 各导出一份 SQL，并打入 **一个 tar**：

```bash
export PGPASSWORD='你的密码'
cd /path/to/解压目录

# 默认：今天日期，生成 ./fc_YYYYMMDD.tar，内含 ts_cfg_YYYYMMDD.sql 与 fc_site_YYYYMMDD.sql
python dbtool.py pack

# 指定日期与 tar 路径
python dbtool.py pack --date 20250420 --tar fc_20250420.tar

# 自定义两份 JSON 路径
python dbtool.py pack --config-ts my_ts.json --config-fc my_fc.json --tar out.tar
```

**说明**：`pack` **不使用**顶层的 `--config`，只认 **`--config-ts`** / **`--config-fc`**。

### 3.5 子命令一览

| 子命令 | 作用 |
|--------|------|
| `export` | 逻辑导出为 SQL |
| `restore` | 执行 SQL 还原 |
| `gen-config` | 从 mysqldump 文件生成 JSON 配置 |
| `pack` | 双配置导出 + 打 `fc_日期.tar` |

查看帮助：

```bash
python dbtool.py -h
python dbtool.py export -h
python dbtool.py pack -h
```

安装完成后也可使用 **`./run-dbtool.sh`**（Linux/macOS）或 **`run-dbtool.cmd`**（Windows）代替上面的 `python dbtool.py`。

---

## 四、发布包说明（dbtool-opengauss-deploy.zip）

发布 zip 一般命名为 **`dbtool-opengauss-deploy.zip`**，解压后即为下表所列文件（不含 Go 源码等开发用文件）。在 Windows 上可在解压目录执行 **`.\package.ps1`** 重新生成该 zip。

## 五、文件说明（zip 包内）

| 文件 | 说明 |
|------|------|
| `dbtool.py` | 主程序 |
| `requirements.txt` | Python 依赖 |
| `README.md` | 本文档 |
| `install.sh` | Linux/macOS 一键 `pip install` |
| `install.ps1` | Windows 一键 `pip install` |
| `run-dbtool.sh` | Linux/macOS 启动入口（调用本目录 `dbtool.py`） |
| `run-dbtool.cmd` | Windows 启动入口 |
| `package.ps1` | 在本机重新打 `dbtool-opengauss-deploy.zip`（可选） |
| `.gitignore` | Git 忽略规则（含 `*.zip`、`.venv` 等） |
| `git-sync.ps1` | Windows 下一键 `init` / `commit` / 可选 `push` |
| `dbtool.json` | ts_cfg / envision 表配置 |
| `fc_dbtool.json` | fc-site 表配置 |
| `ts_cfg.dmp` | 原始 MySQL 参考 dump（可用来 `gen-config`） |
| `fc20250721.dmp` | 原始 MySQL 参考 dump（可用来 `gen-config`） |

---

## 六、限制与注意

1. **MySQL 的 .dmp 不能直接导入 openGauss**；包里的 dmp 仅用于 **表名列表** 或重新 **`gen-config`**。
2. **Python 导出格式**为脚本内约定的 **INSERT 文本**；带 **`COPY ... FROM stdin`** 的 `gs_dump` 产物仍需 **`gsql`/`psql`** 还原。
3. **`pack`** 会连接数据库执行 **两次** 导出，请确认网络、账号权限与磁盘空间。
4. 生产环境请通过 **`PGPASSWORD`** 或临时 **`--password`** 传密，避免把密码写进 JSON。

---

## 七、常见问题

**Q：提示找不到 gs_dump？**  
A：安装 openGauss 客户端并配置 `PATH`，或 `pip install psycopg2-binary` 后使用 `--backend python` / `auto`。

**Q：表名在库里有大小写差异？**  
A：导出时会做 **不区分大小写** 的匹配；dump 里有、库里没有的表会 **警告并跳过**。

**Q：能否在 Windows 上跑？**  
A：可以；注意路径与 `PGPASSWORD` 在 PowerShell 中的引号写法。

---

## 八、Git 同步

本机需已安装 [Git](https://git-scm.com/download/win) 并可在终端执行 `git`。

**首次提交（在项目根目录）**

```powershell
cd c:\Users\shengkai.zhang\Desktop\DB_BACK_RESTORE
git init -b main
git add -A
git status
git commit -m "Add openGauss dbtool backup/restore pack"
```

也可在已安装 Git 的 PowerShell 中执行 **`.\git-sync.ps1`** 完成 `init` + `add` + `commit`（可选参数 **`-RemoteUrl`** 在配置好 `origin` 后直接 `push`）。

**推送到远程（示例）**

```powershell
git remote add origin https://github.com/<你的用户>/<仓库名>.git
git push -u origin main
```

**说明**：`.gitignore` 已忽略 **`*.zip`**、虚拟环境等；`dbtool-opengauss-deploy.zip` 需时用 **`.\package.ps1`** 重新生成即可，不必提交到 Git。
