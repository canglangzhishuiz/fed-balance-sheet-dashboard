"""
FRED 历史数据批量下载与整理
- 从 FRED 公开 CSV 接口拉取多个美联储关键序列
- 按日期对齐合并
- 输出：JSON + 带格式的 Excel
"""

import io
import json
import time
from pathlib import Path

import pandas as pd
import requests
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# ---------- 配置 ----------
# (FRED_ID, key, 中文名, 频率, keep_thursdays)
#   频率: "weekly"  = FRED 原生周度
#         "daily"   = FRED 原生日度
#   keep_thursdays: True 时把日度数据按周四(weekday=3)对齐到周度节奏
SERIES = [
    ("WALCL",     "总资产_Fed_Balance_Sheet",   "美联储总资产（扩表/缩表）",     "weekly", False),
    ("WRESBAL",   "银行准备金_Reserve_Balances", "银行准备金余额",                "weekly", False),
    ("WOFSRBRBC", "储备银行信贷_FRB_Credit",     "储备银行信贷",                  "weekly", False),
    ("WDTGAL",    "TGA_财政部账户",              "财政部一般账户 TGA",            "weekly", False),
    ("RRPONTSYD", "逆回购_ON_RRP",               "逆回购 ON RRP",                 "daily",  True),
    ("WTREGEN",   "逆回购_General_Treasury",     "逆回购 Treasury General（备用）","weekly", False),
    ("TREAST",    "持有美国国债_UST_Holdings",   "持有美国国债",                  "weekly", False),
    ("WSHOMCB",   "持有MBS_MBS_Holdings",        "持有 MBS",                      "weekly", False),
]

# 输出到脚本所在目录（项目根）
OUT_DIR = Path(__file__).resolve().parent
OUT_DIR.mkdir(parents=True, exist_ok=True)

CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; FredFetcher/1.0)"}


def fetch_series(sid: str, keep_thursdays: bool = False, weekday: int = 2) -> pd.DataFrame:
    """下载单个 FRED 序列并返回 ['date', sid] 的 DataFrame。

    keep_thursdays=True 时：只保留指定 weekday 的点（默认 2=周三），
    使日度数据与 FRED H.4.1 周度数据（as-of 周三，release 周四）对齐。
    """
    url = CSV_URL.format(sid=sid)
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    df.columns = [c.strip() for c in df.columns]
    # 标准化列名
    if "DATE" in df.columns:
        df = df.rename(columns={"DATE": "date"})
    elif "observation_date" in df.columns:
        df = df.rename(columns={"observation_date": "date"})
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df[sid] = pd.to_numeric(df[sid], errors="coerce")
    df = df.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    if keep_thursdays:
        df = df[df["date"].dt.weekday == weekday].reset_index(drop=True)
    return df[["date", sid]]


def merge_all() -> pd.DataFrame:
    """下载所有序列并按日期 outer join。"""
    frames = []
    info = {}
    for sid, key, zh, freq, keep_thu in SERIES:
        try:
            d = fetch_series(sid, keep_thursdays=keep_thu)
            frames.append(d)
            info[sid] = {
                "key": key,
                "name_zh": zh,
                "rows": int(len(d)),
                "start": d["date"].min().strftime("%Y-%m-%d"),
                "end": d["date"].max().strftime("%Y-%m-%d"),
                "unit": "Millions of Dollars",
                "frequency": "Weekly" if freq == "weekly" or keep_thu else "Daily",
                "raw_frequency": freq,
            }
            tag = "周三对齐" if keep_thu else freq
            print(f"  ✓ {sid:12s}  {len(d):5d} rows  {tag:10s}  {info[sid]['start']} → {info[sid]['end']}")
        except Exception as e:
            print(f"  ✗ {sid:12s}  FAILED: {e}")
            info[sid] = {"key": key, "name_zh": zh, "error": str(e)}
        time.sleep(0.3)  # 礼貌

    if not frames:
        raise RuntimeError("No series fetched")

    merged = frames[0]
    for d in frames[1:]:
        merged = merged.merge(d, on="date", how="outer")
    merged = merged.sort_values("date").reset_index(drop=True)
    return merged, info


def to_json(df: pd.DataFrame, info: dict) -> dict:
    """嵌套 JSON：metadata + 时间序列数组。"""
    series_payload = []
    for sid, key, zh, _, _ in SERIES:
        if sid not in df.columns:
            continue
        points = (
            df[["date", sid]]
            .dropna(subset=[sid])
            .assign(date=lambda x: x["date"].dt.strftime("%Y-%m-%d"))
            .rename(columns={sid: "value"})
            .to_dict(orient="records")
        )
        series_payload.append({
            "id": sid,
            "key": key,
            "name_zh": zh,
            "unit": "Millions of Dollars",
            "frequency": info.get(sid, {}).get("frequency", "—"),
            "count": len(points),
            "data": points,
        })

    return {
        "source": "Federal Reserve Economic Data (FRED) — St. Louis Fed",
        "fetched_at": pd.Timestamp.now(tz="Asia/Shanghai").strftime("%Y-%m-%d %H:%M:%S %Z"),
        "merge": "outer join on date",
        "series_meta": {
            sid: {**{k: v for k, v in info.get(sid, {}).items() if k != "key"}, "name_zh": zh}
            for sid, _, zh, _, _ in SERIES
        },
        "series": series_payload,
    }


def to_excel(df: pd.DataFrame, info: dict, path: Path) -> None:
    """写 Excel：Sheet1=合并宽表，Sheet2=元信息。"""
    df_xl = df.copy()
    df_xl["date"] = df_xl["date"].dt.strftime("%Y-%m-%d")
    df_xl.to_excel(path, index=False, sheet_name="Merged")

    wb = load_workbook(path)
    ws = wb["Merged"]

    # 表头样式
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="305496")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # 冻结首行 + 筛选
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    # 列宽
    ws.column_dimensions["A"].width = 12
    for col_idx in range(2, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = 16

    # 数字格式（百万美元，带千分位）
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=2, max_col=ws.max_column):
        for cell in row:
            cell.number_format = "#,##0;(#,##0);-"

    # 元信息 sheet
    meta = wb.create_sheet("Meta", 0)
    meta_rows = [
        ["Series", "中文名", "Key", "频率", "Start", "End", "Rows", "Unit", "Note"],
    ]
    for sid, key, zh, _, _ in SERIES:
        m = info.get(sid, {})
        freq = m.get("frequency", "—")
        meta_rows.append([
            sid, zh, key, freq, m.get("start", "—"), m.get("end", "—"),
            m.get("rows", m.get("error", "—")), m.get("unit", "Millions of Dollars"),
            m.get("error", ""),
        ])
    for r in meta_rows:
        meta.append(r)
    for cell in meta[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")
    for col_idx, w in enumerate([12, 26, 28, 10, 12, 12, 8, 22, 30], start=1):
        meta.column_dimensions[get_column_letter(col_idx)].width = w

    # 提示条：空值 = 未发布
    note_row = meta.max_row + 2
    meta.cell(row=note_row, column=1, value="⚠ 说明").font = Font(bold=True, color="C00000")
    meta.cell(row=note_row + 1, column=1,
              value="所有序列已统一为周度，日期统一为周三（FRED H.4.1 周度 as-of 周三、release 周四）。"
                    "RRPONTSYD 原生日度数据已按 weekday=2（周三）过滤，与其他周度序列完美对齐。")
    meta.merge_cells(start_row=note_row + 1, start_column=1,
                     end_row=note_row + 1, end_column=meta.max_column)
    meta.cell(row=note_row + 1, column=1).alignment = Alignment(wrap_text=True, vertical="top")

    wb.save(path)


def main():
    print("→ 下载 FRED 序列:")
    df, info = merge_all()
    print(f"\n合并后总行数: {len(df)}  日期范围: {df['date'].min().date()} → {df['date'].max().date()}")

    # JSON
    jpath = OUT_DIR / "fred_historical.json"
    payload = to_json(df, info)
    jpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✓ JSON  → {jpath}  ({jpath.stat().st_size / 1024:.1f} KB)")

    # Excel
    xpath = OUT_DIR / "fred_historical.xlsx"
    to_excel(df, info, xpath)
    print(f"✓ Excel → {xpath}  ({xpath.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
