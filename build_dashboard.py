"""
生成 Fed Balance Sheet Dashboard 静态 HTML
- 数据从 fred_historical.json 读，inline 进 HTML（避免 file:// fetch 问题）
- ECharts 渲染，响应式
- 暗色主题
"""

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

OUT_DIR = Path(__file__).resolve().parent
JSON_PATH = OUT_DIR / "fred_historical.json"
HTML_PATH = OUT_DIR / "dashboard.html"

# === CLI 量化参数（参考：美联储流动性综合指数）===
ROLLING_WINDOW = 52          # z-score 滚动窗口（周）
WEIGHTS = {
    "TREAST": 0.20,          # 国债持仓变化
    "MBST": 0.10,            # MBS 持仓变化
    "RRP": 0.30,             # RRP 变化（计算时已反向）
    "WRESBAL": 0.40,         # 准备金变化（最大权重）
}
WRESBAL_YELLOW_B = 3000      # 3 万亿（十亿）黄色预警
WRESBAL_RED_B = 2500         # 2.5 万亿（十亿）红色警戒

# 关键历史事件（用于在图上 markLine 标注）
EVENTS = [
    ("2008-11-25", "QE1 启动"),
    ("2010-11-03", "QE2"),
    ("2012-09-13", "QE3"),
    ("2014-10-29", "QE3 结束"),
    ("2017-10-01", "缩表#1"),
    ("2019-08-01", "缩表提前结束"),
    ("2020-03-15", "COVID 无限 QE"),
    ("2022-06-01", "本轮缩表"),
    ("2023-03-10", "SVB 危机"),
    ("2023-03-12", "BTFP"),
]


def load_series():
    """从 JSON 读序列，返回 dict[sid] = [(date, value), ...]"""
    with open(JSON_PATH) as f:
        data = json.load(f)
    out = {}
    for s in data["series"]:
        out[s["id"]] = [(p["date"], p["value"]) for p in s["data"]]
    return out, data["fetched_at"]


def build_kpis(series):
    """顶部 KPI 卡片数据。"""
    walcl = series["WALCL"]
    wresbal = series["WRESBAL"]
    wdtgal = series["WDTGAL"]
    rrp = series["RRPONTSYD"]

    last_date, last_walcl = walcl[-1]
    prev_date, prev_walcl = walcl[-2]
    change = last_walcl - prev_walcl
    pct = (change / prev_walcl) * 100

    # 净流动性：取最新共同日期
    rrp_by_date = dict(rrp)
    tga_by_date = dict(wdtgal)
    res_by_date = dict(wresbal)
    walcl_by_date = dict(walcl)

    # 从 WALCL 最后日期往前找共有的最新日期
    net_liq = None
    tga = None
    rrp_v = None
    res = None
    for d, w in reversed(walcl):
        if d in tga_by_date and d in rrp_by_date:
            tga = tga_by_date[d]
            rrp_v = rrp_by_date[d]
            net_liq = w - tga - rrp_v
            res = res_by_date.get(d)
            last_date = d
            break

    return {
        "walcl": last_walcl,
        "change": change,
        "pct": pct,
        "net_liq": net_liq,
        "tga": tga,
        "rrp": rrp_v,
        "reserves": res,
        "asof": last_date,
    }


def to_chart_data(series_points):
    """ECharts 期望 [date_str, value] 形式。"""
    return [[d, v] for d, v in series_points if v is not None]


def build_quant_panel(series):
    """计算 SOMA 净变动 + CLI 综合流动性指数 + WRESBAL 预警。

    单位：所有金额统一为百万美元（与 FRED 原生 WALCL 一致）。
    展示时除以 1000 显示为 B（十亿美元）。
    """
    # 构造 DataFrame（按日期对齐）
    df = pd.DataFrame()
    for sid in ("TREAST", "WSHOMCB", "RRPONTSYD", "WRESBAL"):
        rows = [(d, v) for d, v in series[sid] if v is not None]
        if not rows:
            continue
        s = pd.DataFrame(rows, columns=["date", sid])
        s["date"] = pd.to_datetime(s["date"])
        s = s.set_index("date").sort_index()
        df[sid] = s[sid]

    df = df.sort_index().ffill().dropna(how="all")

    # WoW delta
    delta = df.diff()
    delta.columns = ["d_TREAST", "d_MBST", "d_RRP", "d_WRESBAL"]
    out = pd.concat([df, delta], axis=1)
    out["d_SOMA"] = out["d_TREAST"] + out["d_MBST"]  # SOMA 净扩缩表

    # === CLI 综合流动性指数 ===
    # 52 周滚动 z-score 加权求和（RRP 反向）
    cli_series = pd.Series(index=out.index, dtype=float)
    z_components = {}
    for col, key in [("d_TREAST", "TREAST"), ("d_MBST", "MBST"),
                     ("d_RRP", "RRP"), ("d_WRESBAL", "WRESBAL")]:
        s = out[col]
        rm = s.rolling(ROLLING_WINDOW, min_periods=ROLLING_WINDOW // 2).mean()
        rs = s.rolling(ROLLING_WINDOW, min_periods=ROLLING_WINDOW // 2).std()
        z = (s - rm) / rs.replace(0, np.nan)
        if key == "RRP":
            z = -z  # RRP 上升 = 流动性收紧，反向
            z_components["RRP_adj"] = z
        else:
            z_components[key] = z

    cli = (
        WEIGHTS["TREAST"]   * z_components["TREAST"]
        + WEIGHTS["MBST"]   * z_components["MBST"]
        + WEIGHTS["RRP"]    * z_components["RRP_adj"]
        + WEIGHTS["WRESBAL"] * z_components["WRESBAL"]
    )
    out["CLI"] = cli

    # 转成 ECharts 格式
    def to_pairs(col):
        return [[d.strftime("%Y-%m-%d"), None if pd.isna(v) else float(v)]
                for d, v in out[col].items()]

    # WRESBAL 预警
    latest_reserves_b = out["WRESBAL"].iloc[-1] / 1000.0  # 百万 → 十亿
    if pd.isna(latest_reserves_b):
        alert_level = "unknown"
        alert_text = "数据不足"
        alert_color = "muted"
    elif latest_reserves_b < WRESBAL_RED_B:
        alert_level = "red"
        alert_text = f"🔴 红色警戒：跌破 {WRESBAL_RED_B/1000:.1f}T"
        alert_color = "down"
    elif latest_reserves_b < WRESBAL_YELLOW_B:
        alert_level = "yellow"
        alert_text = f"🟡 黄色预警：逼近 {WRESBAL_YELLOW_B/1000:.1f}T"
        alert_color = "warn"
    else:
        alert_level = "green"
        alert_text = "🟢 安全区间"
        alert_color = "up"

    # CLI 信号判读
    latest_cli = out["CLI"].iloc[-1]
    if pd.isna(latest_cli):
        cli_text = "数据不足（窗口未满）"
        cli_color = "muted"
    elif latest_cli >= 1.0:
        cli_text = "🟢 显著转松"
        cli_color = "up"
    elif latest_cli >= 0.3:
        cli_text = "🟢 温和转松"
        cli_color = "up"
    elif latest_cli > -0.3:
        cli_text = "⚪ 中性"
        cli_color = "neutral"
    elif latest_cli > -1.0:
        cli_text = "🟡 温和收紧"
        cli_color = "warn"
    else:
        cli_text = "🔴 显著收紧"
        cli_color = "down"

    return {
        "soma_change_b": out["d_SOMA"].iloc[-1] / 1000.0 if not pd.isna(out["d_SOMA"].iloc[-1]) else 0,
        "soma_direction": "扩表" if (out["d_SOMA"].iloc[-1] or 0) > 0 else "缩表",
        "cli_value": float(latest_cli) if not pd.isna(latest_cli) else 0,
        "cli_text": cli_text,
        "cli_color": cli_color,
        "wresbal_b": float(latest_reserves_b) if not pd.isna(latest_reserves_b) else 0,
        "alert_text": alert_text,
        "alert_color": alert_color,
        "cli_series": to_pairs("CLI"),
        "soma_series": to_pairs("d_SOMA"),
    }


def main():
    series, fetched_at = load_series()
    kpi = build_kpis(series)
    quant = build_quant_panel(series)

    # 准备各图数据
    walcl_data = to_chart_data(series["WALCL"])
    treas_data = to_chart_data(series["TREAST"])
    mbs_data = to_chart_data(series["WSHOMCB"])
    frb_credit = to_chart_data(series["WOFSRBRBC"])
    reserves_data = to_chart_data(series["WRESBAL"])
    tga_data = to_chart_data(series["WDTGAL"])
    rrp_data = to_chart_data(series["RRPONTSYD"])

    # 净流动性 = WALCL - TGA - RRP（按日期对齐）
    walcl_map = dict(walcl_data)
    tga_map = dict(tga_data)
    rrp_map = dict(rrp_data)
    common_dates = sorted(set(walcl_map) & set(tga_map) & set(rrp_map))
    net_liq_data = [[d, walcl_map[d] - tga_map[d] - rrp_map[d]] for d in common_dates]

    # WALCL 月变动（用每月最后一周的 WALCL 差分）
    monthly = {}
    for d, v in series["WALCL"]:
        if v is None:
            continue
        ym = d[:7]
        if ym not in monthly or d > monthly[ym][0]:
            monthly[ym] = (d, v)
    months = sorted(monthly.keys())
    monthly_change = []
    for i in range(1, len(months)):
        prev_d, prev_v = monthly[months[i - 1]]
        cur_d, cur_v = monthly[months[i]]
        monthly_change.append([cur_d, cur_v - prev_v])

    # 注入到 HTML 模板
    html = HTML_TEMPLATE
    html = html.replace("__FETCHED_AT__", fetched_at)
    html = html.replace("__ASOF__", kpi["asof"])
    html = html.replace("__WALCL__", f"{kpi['walcl']/1e6:.2f}T")
    html = html.replace("__CHANGE__", f"{kpi['change']/1000:+.1f}B")
    html = html.replace("__CHANGE_PCT__", f"{kpi['pct']:+.2f}%")
    html = html.replace("__NET_LIQ__", f"{kpi['net_liq']/1e6:.2f}T")
    html = html.replace("__TGA__", f"{kpi['tga']/1000:.0f}B")
    html = html.replace("__RRP__", f"{kpi['rrp']/1000:.1f}B")
    html = html.replace("__RESERVES__", f"{kpi['reserves']/1e6:.2f}T")
    # 量化指标
    html = html.replace("__SOMA__", f"{quant['soma_change_b']:+,.1f}B")
    html = html.replace("__SOMA_DIR__", quant["soma_direction"])
    html = html.replace("__CLI_VALUE__", f"{quant['cli_value']:+.2f}")
    html = html.replace("__CLI_TEXT__", quant["cli_text"])
    html = html.replace("__CLI_COLOR__", quant["cli_color"])
    html = html.replace("__ALERT_TEXT__", quant["alert_text"])
    html = html.replace("__ALERT_COLOR__", quant["alert_color"])

    # 注入图表数据（JSON 安全）
    payload = {
        "walcl": walcl_data,
        "treas": treas_data,
        "mbs": mbs_data,
        "frb_credit": frb_credit,
        "reserves": reserves_data,
        "tga": tga_data,
        "rrp": rrp_data,
        "net_liq": net_liq_data,
        "monthly_change": monthly_change,
        "events": [{"date": d, "name": n} for d, n in EVENTS],
        # === 量化面板数据 ===
        "soma_series": quant["soma_series"],  # 百万美元/周
        "cli_series": quant["cli_series"],
    }
    payload_json = json.dumps(payload, ensure_ascii=False)
    html = html.replace("__DATA_PAYLOAD__", payload_json)

    HTML_PATH.write_text(html, encoding="utf-8")
    print(f"✓ HTML: {HTML_PATH}  ({HTML_PATH.stat().st_size / 1024:.1f} KB)")

    # 同步生成 docs/index.html（给 GitHub Pages 部署用）
    docs_dir = OUT_DIR / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "index.html").write_text(html, encoding="utf-8")
    print(f"✓ docs/: {(docs_dir / 'index.html').stat().st_size / 1024:.1f} KB")


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
<meta name="theme-color" content="#0b0e14" />
<title>Fed Balance Sheet · 扩/缩表看板</title>
<style>
  :root {
    --bg: #0b0e14;
    --card: #14181f;
    --border: #1f2530;
    --text: #e6e9ef;
    --muted: #8b95a7;
    --up: #10b981;     /* 扩表/涨 = 绿（市场习惯：流动性增加=利好） */
    --down: #ef4444;   /* 缩表/跌 = 红（流动性收紧=利空） */
    --neutral: #3b82f6;
    --warn: #f59e0b;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 16px;
    background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Microsoft YaHei", sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  header {
    display: flex; justify-content: space-between; align-items: baseline;
    margin-bottom: 16px; flex-wrap: wrap; gap: 8px;
  }
  h1 { font-size: 20px; font-weight: 600; margin: 0; letter-spacing: 0.3px; }
  .meta { font-size: 12px; color: var(--muted); }
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
    gap: 12px; margin-bottom: 16px;
  }
  .kpi {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 14px 16px;
  }
  .kpi .label { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.5px; }
  .kpi .value { font-size: 26px; font-weight: 600; margin-top: 6px; letter-spacing: -0.5px; }
  .kpi .sub { font-size: 12px; margin-top: 4px; color: var(--muted); }
  .kpi .sub.up { color: var(--up); }
  .kpi .sub.down { color: var(--down); }
  .grid {
    display: grid; gap: 12px;
    grid-template-columns: repeat(2, 1fr);
  }
  @media (max-width: 900px) { .grid { grid-template-columns: 1fr; } }
  .chart {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 14px 16px 8px;
    min-height: 320px;
  }
  .chart h3 { font-size: 13px; font-weight: 600; margin: 0 0 4px 0; color: var(--text); }
  .chart .desc { font-size: 11px; color: var(--muted); margin-bottom: 8px; }
  .chart-main { height: 380px; }
  .chart-side { height: 280px; }
  footer { text-align: center; color: var(--muted); font-size: 11px; margin-top: 16px; padding: 12px 0; }
  footer a { color: var(--muted); }
</style>
</head>
<body>

<header>
  <div>
    <h1>Fed Balance Sheet · 扩/缩表看板</h1>
    <div class="meta">数据源: FRED (St. Louis Fed) · 抓取于 __FETCHED_AT__</div>
  </div>
  <div class="meta">数据日期 (as-of 周三): <strong>__ASOF__</strong></div>
</header>

<div class="kpi-grid">
  <div class="kpi">
    <div class="label">WALCL · 总资产</div>
    <div class="value">__WALCL__</div>
    <div class="sub">美联储资产负债表规模</div>
  </div>
  <div class="kpi">
    <div class="label">周变动</div>
    <div class="value" id="kpi-change">__CHANGE__</div>
    <div class="sub" id="kpi-change-pct">__CHANGE_PCT__</div>
  </div>
  <div class="kpi">
    <div class="label">Net Liquidity · 净流动性</div>
    <div class="value">__NET_LIQ__</div>
    <div class="sub">= WALCL − TGA − ON RRP</div>
  </div>
  <div class="kpi">
    <div class="label">准备金余额</div>
    <div class="value">__RESERVES__</div>
    <div class="sub">WRESBAL · 缩表硬刹车指标</div>
  </div>
  <div class="kpi">
    <div class="label">TGA · 财政部账户</div>
    <div class="value">__TGA__</div>
    <div class="sub">财政部抽水</div>
  </div>
  <div class="kpi">
    <div class="label">ON RRP · 隔夜逆回购</div>
    <div class="value">__RRP__</div>
    <div class="sub">RRPONTSYD · 流动性缓冲</div>
  </div>
  <div class="kpi">
    <div class="label">SOMA 净变动</div>
    <div class="value">__SOMA__</div>
    <div class="sub">= Δ国债 + ΔMBS · __SOMA_DIR__</div>
  </div>
  <div class="kpi">
    <div class="label">综合流动性 CLI</div>
    <div class="value">__CLI_VALUE__</div>
    <div class="sub" id="cli-text">__CLI_TEXT__</div>
  </div>
  <div class="kpi">
    <div class="label">准备金水位预警</div>
    <div class="value" id="alert-value" style="font-size:18px;line-height:1.4;padding-top:6px;">__ALERT_TEXT__</div>
    <div class="sub">黄线 3.0T · 红线 2.5T</div>
  </div>
</div>

<div class="grid">
  <div class="chart" style="grid-column: span 2;">
    <h3>① WALCL 长期趋势 · 23 年扩表史</h3>
    <div class="desc">含关键事件标注：QE、缩表、COVID、SVB、BTFP。鼠标悬停查看数值</div>
    <div id="chart-walcl" class="chart-main"></div>
  </div>

  <div class="chart">
    <h3>② WALCL 拆解 · 扩的是什么、缩的是什么</h3>
    <div class="desc">持有美债 + 持有 MBS = 资产负债表的"水分"</div>
    <div id="chart-stack" class="chart-main"></div>
  </div>

  <div class="chart">
    <h3>③ 净流动性 · 真正进入市场的美元</h3>
    <div class="desc">Net Liquidity = WALCL − TGA − ON RRP</div>
    <div id="chart-netliq" class="chart-main"></div>
  </div>

  <div class="chart" style="grid-column: span 2;">
    <h3>④ WALCL 月变动 · 扩/缩节奏</h3>
    <div class="desc">红柱 = 扩表，绿柱 = 缩表。可叠加缩表 cap（$95B/月自 2022-09 起）</div>
    <div id="chart-monthly" class="chart-main"></div>
  </div>

  <div class="chart" style="grid-column: span 2;">
    <h3>⑤ 流动性三件套 · 缓冲垫视角</h3>
    <div class="desc">WRESBAL（准备金）vs TGA（财政部）vs ON RRP（货币基金）—— 看缩表是否要撞墙</div>
    <div id="chart-trio" class="chart-main"></div>
  </div>

  <div class="chart" style="grid-column: span 2; border-color: #f59e0b33;">
    <h3>⑥ 综合流动性指数 CLI · 52 周滚动 z-score</h3>
    <div class="desc">加权：准备金 40% + RRP 30%（反向）+ 国债 20% + MBS 10%。&gt;1 显著转松，&lt;-1 显著收紧</div>
    <div id="chart-cli" class="chart-main"></div>
  </div>

  <div class="chart">
    <h3>⑦ SOMA 周变动 · 真正的扩/缩表</h3>
    <div class="desc">= Δ国债 + ΔMBS（剔除 TGA/RRP 噪声，看 Fed 真实动作）</div>
    <div id="chart-soma" class="chart-main"></div>
  </div>

  <div class="chart">
    <h3>⑧ 准备金绝对水位 · 缩表撞墙预警</h3>
    <div class="desc">3T 黄线 / 2.5T 红线。WRESBAL 进黄/红区 Fed 通常会放慢或停止缩表</div>
    <div id="chart-reserves" class="chart-main"></div>
  </div>
</div>

<footer>
  公式参考 · Net Liquidity = WALCL − TGA − ON RRP (after Scott Walsworth)<br/>
  数据单位: Millions of Dollars · 周度 as-of 周三，H.4.1 周四发布
</footer>

<script src="https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js"></script>
<script>
const DATA = __DATA_PAYLOAD__;

// 通用配置
const baseOpt = {
  backgroundColor: 'transparent',
  textStyle: { color: '#e6e9ef' },
  grid: { left: 60, right: 24, top: 30, bottom: 50 },
  tooltip: {
    trigger: 'axis',
    backgroundColor: '#1a1f2b',
    borderColor: '#2a3140',
    textStyle: { color: '#e6e9ef', fontSize: 12 },
    valueFormatter: v => v == null ? '—' : (v/1000).toFixed(2) + 'B',
  },
  legend: { textStyle: { color: '#8b95a7' }, top: 0 },
  xAxis: { type: 'time', axisLine: { lineStyle: { color: '#2a3140' } }, axisLabel: { color: '#8b95a7' } },
  yAxis: { type: 'value', axisLine: { lineStyle: { color: '#2a3140' } }, splitLine: { lineStyle: { color: '#1a1f2b' } }, axisLabel: { color: '#8b95a7', formatter: v => (v/1000).toFixed(0)+'B' } },
  dataZoom: [
    { type: 'inside' },
    { type: 'slider', height: 18, bottom: 8, backgroundColor: '#14181f', borderColor: '#1f2530', fillerColor: 'rgba(59,130,246,0.15)', textStyle: { color: '#8b95a7' } },
  ],
};

const eventsMarkLine = {
  symbol: 'none',
  silent: true,
  lineStyle: { color: '#f59e0b', type: 'dashed', width: 1 },
  label: { show: true, position: 'end', color: '#f59e0b', fontSize: 10, formatter: p => DATA.events.find(e => e.date === p.data.coord[0])?.name || '' },
  data: DATA.events.map(e => [{ coord: [e.date, 'min'], symbol: 'pin' }, { xAxis: e.date }]),
};

// ① WALCL 长期趋势
const c1 = echarts.init(document.getElementById('chart-walcl'));
c1.setOption({
  ...baseOpt,
  series: [{
    name: 'WALCL', type: 'line', data: DATA.walcl, smooth: true,
    lineStyle: { width: 2, color: '#3b82f6' },
    areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [ {offset: 0, color: 'rgba(59,130,246,0.3)'}, {offset: 1, color: 'rgba(59,130,246,0)'} ] } },
    markLine: eventsMarkLine,
  }],
});

// ② WALCL 拆解堆叠
const c2 = echarts.init(document.getElementById('chart-stack'));
c2.setOption({
  ...baseOpt,
  legend: { textStyle: { color: '#8b95a7' }, top: 0 },
  series: [
    { name: '美债 (TREAST)', type: 'line', stack: 'bs', data: DATA.treas, smooth: true, lineStyle: { width: 1 }, areaStyle: {}, itemStyle: { color: '#3b82f6' } },
    { name: 'MBS (WSHOMCB)', type: 'line', stack: 'bs', data: DATA.mbs, smooth: true, lineStyle: { width: 1 }, areaStyle: {}, itemStyle: { color: '#8b5cf6' } },
    { name: 'WALCL (总资产)', type: 'line', data: DATA.walcl, smooth: true, lineStyle: { width: 2, color: '#ef4444' } },
  ],
});

// ③ 净流动性
const c3 = echarts.init(document.getElementById('chart-netliq'));
c3.setOption({
  ...baseOpt,
  series: [
    { name: 'Net Liquidity', type: 'line', data: DATA.net_liq, smooth: true, lineStyle: { width: 2, color: '#10b981' }, areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{offset: 0, color: 'rgba(16,185,129,0.25)'}, {offset: 1, color: 'rgba(16,185,129,0)'}] } } },
  ],
});

// ④ 月变动柱状
const c4 = echarts.init(document.getElementById('chart-monthly'));
c4.setOption({
  ...baseOpt,
  grid: { left: 60, right: 24, top: 30, bottom: 50 },
  yAxis: { type: 'value', axisLine: { lineStyle: { color: '#2a3140' } }, splitLine: { lineStyle: { color: '#1a1f2b' } }, axisLabel: { color: '#8b95a7', formatter: v => (v/1000).toFixed(0)+'B' } },
  series: [{
    name: '月变动', type: 'bar', data: DATA.monthly_change,
    itemStyle: {
      // 绿色=扩表（value>=0），红色=缩表（value<0）— 国际市场习惯
      color: p => {
        const v = p.data && Array.isArray(p.data) ? p.data[1] : p.value;
        return v >= 0 ? '#10b981' : '#ef4444';
      },
    },
    markLine: {
      symbol: 'none',
      silent: true,
      lineStyle: { color: '#f59e0b', type: 'dashed', width: 1 },
      label: { color: '#f59e0b', fontSize: 10 },
      data: [
        { yAxis: 0, name: '平衡线' },
        { yAxis: 95000, name: 'cap 950亿/月' },
        { yAxis: -95000, name: 'cap -950亿/月' },
      ],
    },
  }],
});

// ⑤ 三件套
const c5 = echarts.init(document.getElementById('chart-trio'));
c5.setOption({
  ...baseOpt,
  series: [
    { name: '准备金 (WRESBAL)', type: 'line', data: DATA.reserves, smooth: true, lineStyle: { width: 2 } },
    { name: 'TGA (WDTGAL)', type: 'line', data: DATA.tga, smooth: true, lineStyle: { width: 2 } },
    { name: 'ON RRP (RRPONTSYD)', type: 'line', data: DATA.rrp, smooth: true, lineStyle: { width: 2 } },
  ],
});

// 颜色和上色
const colors = ['#3b82f6', '#f59e0b', '#a855f7'];
[c1, c2, c3, c4, c5].forEach((c, i) => {
  // 主系列统一蓝色
});
c5.setOption({ color: ['#3b82f6', '#f59e0b', '#a855f7'] });
c2.setOption({ color: ['#3b82f6', '#8b5cf6', '#ef4444'] });

// 周变动 KPI 颜色（市场习惯：涨绿跌红）
// CSS 里 .up = 绿（利好扩表），.down = 红（缩表紧缩）
const change = parseFloat(document.getElementById('kpi-change-pct').textContent);
const chEl = document.getElementById('kpi-change-pct');
chEl.className = 'sub ' + (change > 0 ? 'up' : 'down');

// CLI 文字颜色（class 注入）
const cliColorMap = { up: 'var(--up)', down: 'var(--down)', warn: 'var(--warn)', neutral: 'var(--muted)', muted: 'var(--muted)' };
const cliTextEl = document.getElementById('cli-text');
if (cliTextEl && '__CLI_COLOR__') {
  cliTextEl.style.color = cliColorMap['__CLI_COLOR__'] || 'var(--muted)';
  cliTextEl.style.fontWeight = '600';
}

// ⑥ CLI 综合流动性指数
const c6 = echarts.init(document.getElementById('chart-cli'));
c6.setOption({
  ...baseOpt,
  grid: { left: 60, right: 24, top: 30, bottom: 50 },
  yAxis: { type: 'value', axisLine: { lineStyle: { color: '#2a3140' } }, splitLine: { lineStyle: { color: '#1a1f2b' } }, axisLabel: { color: '#8b95a7' } },
  series: [{
    name: 'CLI', type: 'line', data: DATA.cli_series, smooth: true,
    lineStyle: { width: 2, color: '#a855f7' },
    areaStyle: { color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [{offset: 0, color: 'rgba(168,85,247,0.3)'}, {offset: 1, color: 'rgba(168,85,247,0)'}] } },
    markLine: {
      symbol: 'none', silent: true,
      lineStyle: { type: 'dashed', width: 1 },
      label: { fontSize: 10 },
      data: [
        { yAxis: 1, lineStyle: { color: '#10b981' }, label: { formatter: '显著转松 +1', color: '#10b981' } },
        { yAxis: 0, lineStyle: { color: '#8b95a7' }, label: { formatter: '中性 0', color: '#8b95a7' } },
        { yAxis: -1, lineStyle: { color: '#ef4444' }, label: { formatter: '显著收紧 -1', color: '#ef4444' } },
      ],
    },
  }],
});

// ⑦ SOMA 周变动柱状
const c7 = echarts.init(document.getElementById('chart-soma'));
c7.setOption({
  ...baseOpt,
  grid: { left: 60, right: 24, top: 30, bottom: 50 },
  yAxis: { type: 'value', axisLine: { lineStyle: { color: '#2a3140' } }, splitLine: { lineStyle: { color: '#1a1f2b' } }, axisLabel: { color: '#8b95a7', formatter: v => (v/1000).toFixed(0)+'B' } },
  series: [{
    name: 'SOMA 周变', type: 'bar', data: DATA.soma_series,
    itemStyle: {
      color: p => {
        const v = p.data && Array.isArray(p.data) ? p.data[1] : p.value;
        return v >= 0 ? '#10b981' : '#ef4444';
      },
    },
  }],
});

// ⑧ 准备金绝对水位（带预警线）
const c8 = echarts.init(document.getElementById('chart-reserves'));
c8.setOption({
  ...baseOpt,
  grid: { left: 60, right: 24, top: 30, bottom: 50 },
  yAxis: { type: 'value', axisLine: { lineStyle: { color: '#2a3140' } }, splitLine: { lineStyle: { color: '#1a1f2b' } }, axisLabel: { color: '#8b95a7', formatter: v => (v/1000).toFixed(1)+'T' } },
  series: [{
    name: '准备金', type: 'line', data: DATA.reserves, smooth: true,
    lineStyle: { width: 2, color: '#3b82f6' },
    areaStyle: { color: 'rgba(59,130,246,0.12)' },
    markLine: {
      symbol: 'none', silent: true,
      lineStyle: { width: 1.5, type: 'dashed' },
      label: { fontSize: 11, fontWeight: 'bold' },
      data: [
        { yAxis: 3000 * 1000, lineStyle: { color: '#f59e0b' }, label: { formatter: '🟡 黄线 3.0T', color: '#f59e0b' } },
        { yAxis: 2500 * 1000, lineStyle: { color: '#ef4444' }, label: { formatter: '🔴 红线 2.5T', color: '#ef4444' } },
      ],
    },
    markArea: {
      silent: true,
      itemStyle: { color: 'rgba(239,68,68,0.08)' },
      data: [[{ yAxis: 0 }, { yAxis: 2500 * 1000 }]],
    },
  }],
});

// 自适应
window.addEventListener('resize', () => [c1, c2, c3, c4, c5, c6, c7, c8].forEach(c => c.resize()));
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
