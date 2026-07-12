# Fed Balance Sheet Dashboard

美联储资产负债表扩/缩表实时监控仪表盘。数据来源 [FRED (St. Louis Fed)](https://fred.stlouisfed.org/)，通过 GitHub Actions 每周自动更新，部署到 GitHub Pages。

**线上访问**：https://&lt;USERNAME&gt;.github.io/fed-balance-sheet-dashboard/

---

## 📊 看什么

### 顶部 KPI（9 张卡片）
| 卡片 | 含义 | 看点 |
|---|---|---|
| **WALCL** | 美联储总资产 | 扩/缩表的直接信号，疫情期间从 4T 涨到 9T |
| **周变动** | WALCL 上周变化 | ⚠ 单看容易误判，结合 CLI 看 |
| **Net Liquidity** | 净流动性 = WALCL − TGA − RRP | 真正进入市场的美元（Scott Walsworth 公式）|
| **WRESBAL** | 银行准备金 | 缩表"硬刹车"信号，降到舒适线下 Fed 就停 |
| **TGA** | 财政部账户 | 抽水器，发债/财政支出时此消彼长 |
| **ON RRP** | 隔夜逆回购 | 流动性缓冲，归零 = Fed 没缓冲了 |
| **SOMA 净变动** | Δ国债 + ΔMBS | 剔除 TGA/RRP 噪声后的真实扩/缩表 |
| **综合流动性 CLI** | 52 周滚动 z-score 加权 | ⭐ 最重要信号：是否真的在扩/缩表 |
| **准备金水位预警** | WRESBAL 绝对位置 | 黄线 3T / 红线 2.5T |

### 8 张图
1. **WALCL 长期趋势**（23 年扩表史 + 关键事件标注）
2. **WALCL 拆解堆叠**（美债 + MBS）
3. **净流动性**
4. **月变动柱状**（含 950亿/月 缩表 cap 参考线）
5. **流动性三件套**（准备金 vs TGA vs RRP）
6. **CLI 综合流动性指数**（紫色，含 ±1 警戒线）
7. **SOMA 周变动**（剔除噪声的真实扩/缩表）
8. **准备金绝对水位**（含 3T/2.5T 预警线 + 红区 markArea）

---

## 🧮 量化公式参考

### 综合流动性指数 (CLI)
52 周滚动 z-score 加权：
```
CLI = 0.20 × z(ΔTREAST) + 0.10 × z(ΔMBS) + 0.30 × (-z(ΔRRP)) + 0.40 × z(ΔWRESBAL)
```
- 权重：准备金 40% 最大（缩表最直接刹车信号）
- RRP 反向（上升 = 流动性收紧）
- 52 周窗口（约 1 年）

**判读**：
| CLI 值 | 信号 |
|---|---|
| ≥ +1.0 | 🟢 显著转松 — 利好风险资产/黄金，压制美债 |
| +0.3 ~ +1.0 | 🟢 温和转松 |
| -0.3 ~ +0.3 | ⚪ 中性 |
| -1.0 ~ -0.3 | 🟡 温和收紧 |
| ≤ -1.0 | 🔴 显著收紧 — 警惕风险资产回调 |

### 准备金预警线
- 🟡 **3.0T 黄线**：Fed 通常放慢缩表节奏
- 🔴 **2.5T 红线**：历史上此区间曾引发回购市场异常（参考 2019-09 钱荒）

---

## 🗂 项目结构

```
.
├── fetch_fred.py              # 拉取 FRED 原始 CSV，按周三对齐合并
├── build_dashboard.py         # 生成 dashboard.html（暗色 ECharts）+ CLI 量化
├── requirements.txt           # Python 依赖
├── .github/workflows/
│   └── deploy.yml             # CI：每周五拉数据 + 重新部署
├── docs/                      # GitHub Pages 部署目录
│   └── index.html             # （build 时自动同步生成）
├── dashboard.html             # 本地预览用（build 时自动生成）
├── fred_historical.json       # 嵌套 JSON 数据
├── fred_historical.xlsx       # Excel（含 Meta + Merged 两张 sheet）
└── README.md
```

---

## 🔄 自动更新机制

| 触发 | 时间 | 行为 |
|---|---|---|
| 定时 | 每周五 UTC 05:00（北京时间 13:00）| 自动拉新 FRED 数据 → 重建 HTML → 重新部署 |
| 手动 | Actions 页面点 Run workflow | 立即触发一次 |
| 代码变更 | push 到 main 触发脚本相关文件 | 自动重跑 |

**为什么是北京时间周五 13:00**？FRED H.4.1 周报是北京时间周五 4:30 ET 发布，留 8.5 小时 buffer 确保数据稳定可用。

---

## 🚀 部署指南

### 一次性初始化

#### 1. 在 GitHub 创建空仓库

- 进入 https://github.com/new
- Repository name: `fed-balance-sheet-dashboard`
- **不要勾选** Add README / Add .gitignore / Choose license（我们要手动 push）
- 点 Create repository

#### 2. 推送代码

```bash
cd ~/Documents/fred-analysis

# 初始化本地 git
git init
git add .
git commit -m "init: fed balance sheet dashboard"

# 关联远程仓库（替换 <USERNAME>）
git remote add origin https://github.com/<USERNAME>/fed-balance-sheet-dashboard.git
git branch -M main
git push -u origin main
```

#### 3. 开启 GitHub Pages

- 进仓库 → Settings → Pages
- **Source** 选 **GitHub Actions**（不是 Deploy from a branch）
- 保存

#### 4. 触发首次部署

- 进仓库 → Actions 标签
- 选 "Fetch Data & Deploy Dashboard" workflow
- 点 Run workflow → Run
- 等待 1-2 分钟
- 完成后页面会显示部署成功，公网 URL：
  ```
  https://<USERNAME>.github.io/fed-balance-sheet-dashboard/
  ```

---

## 🛠 本地开发

```bash
# 安装依赖
pip install -r requirements.txt

# 拉取最新 FRED 数据
python fetch_fred.py

# 生成 dashboard.html
python build_dashboard.py

# 本地预览
open dashboard.html
# 或
python -m http.server 8000
# 然后访问 http://localhost:8000/dashboard.html
```

### 自定义

#### 添加新的 FRED 序列

编辑 `fetch_fred.py` 的 `SERIES` 列表：

```python
SERIES = [
    # (FRED_ID, key, 中文名, freq, keep_thursdays)
    ("WALCL",     "总资产_Fed_Balance_Sheet",   "美联储总资产（扩表/缩表）",     "weekly", False),
    ("YOUR_SERIES_ID", "...", "...", "weekly", False),  # ← 加这里
    ...
]
```

`freq` 字段：
- `"weekly"` — FRED 原生周度
- `"daily"` — FRED 原生日度，配合 `keep_thursdays=True` 会按周三对齐

`keep_thursdays=True` 时：日度序列只保留周三（与 H.4.1 周报 as-of 周三节奏一致）。

#### 修改仪表盘布局/配色

编辑 `build_dashboard.py` 里的 `HTML_TEMPLATE` 字符串。配色变量在 `:root` CSS 块：
- `--up`（默认绿色）= 扩表/涨
- `--down`（默认红色）= 缩表/跌

不喜欢国际市场配色？把两个颜色对调就是 A 股习惯（红=涨/扩、绿=跌/缩）。

#### 调整 CLI 权重

编辑 `build_dashboard.py` 顶部：

```python
WEIGHTS = {
    "TREAST": 0.20,    # 国债持仓变化
    "MBST": 0.10,      # MBS 持仓变化
    "RRP": 0.30,       # RRP 变化（计算时已反向）
    "WRESBAL": 0.40,   # 准备金变化（最大权重）
}
ROLLING_WINDOW = 52   # z-score 滚动窗口（周）
```

权重可自行回测调整，参考 [Walsworth 流动性框架](https://www.lynalden.com/fed-liquidity-framework/)。

---

## 📈 数据来源

- **FRED**: https://fred.stlouisfed.org/
- **H.4.1 周报**（美联储）：https://www.federalreserve.gov/releases/h41/
- 周度 as-of 周三，release 周四 16:30 ET = 北京时间周五 4:30

### 序列列表

| FRED ID | 中文名 | 频率 |
|---|---|---|
| WALCL | 美联储总资产 | 周 |
| WRESBAL | 银行准备金余额 | 周 |
| WOFSRBRBC | 储备银行信贷 | 周 |
| WDTGAL | 财政部一般账户 TGA | 周 |
| RRPONTSYD | 隔夜逆回购 ON RRP | 日（已对齐周三）|
| WTREGEN | 逆回购 Treasury General | 周 |
| TREAST | 持有美国国债 | 周 |
| WSHOMCB | 持有 MBS | 周 |

单位：Millions of Dollars（百万美元）

---

## 📝 License

MIT

---

## 🙏 致谢

- 数据：[FRED, Federal Reserve Bank of St. Louis](https://fred.stlouisfed.org/)
- 公式参考：Net Liquidity = WALCL − TGA − RRP（Scott Walsworth）
- 图表库：[Apache ECharts](https://echarts.apache.org/)
