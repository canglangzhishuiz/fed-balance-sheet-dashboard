"""
生成 Fed Balance Sheet Dashboard 静态 HTML
- 数据从 fred_historical.json 读，inline 进 HTML（避免 file:// fetch 问题）
- ECharts 渲染，响应式
- 暗色主题
"""

import json
from datetime import datetime
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent
JSON_PATH = OUT_DIR / "fred_historical.json"
HTML_PATH = OUT_DIR / "dashboard.html"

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


def main():
    series, fetched_at = load_series()
    kpi = build_kpis(series)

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
    }
    payload_json = json.dumps(payload, ensure_ascii=False)
    html = html.replace("__DATA_PAYLOAD__", payload_json)

    HTML_PATH.write_text(html, encoding="utf-8")
    print(f"✓ HTML: {HTML_PATH}  ({HTML_PATH.stat().st_size / 1024:.1f} KB)")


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

// 自适应
window.addEventListener('resize', () => [c1, c2, c3, c4, c5].forEach(c => c.resize()));
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
