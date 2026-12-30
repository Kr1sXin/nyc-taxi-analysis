# 纽约市出租车（NYC TLC）2024 年第一季度行程数据清洗与分析

《大数据应用综合实习 II》课程实践项目。使用 **Python + DuckDB** 对纽约市黄色出租车（Yellow Taxi）2024 年第一季度（1—3 月，共 **9,554,778 条**记录）进行原始数据检查、9 步规则清洗和基础统计分析。

## 主要分析结论（对应报告 4 张图）

1. **数据清洗结果与灵活计价缺失情况（图 1）**：原始数据共 9,554,778 行，经 9 步清洗后保留 **8,370,103 行（87.60%）**。剔除最多的是 `payment_type = 0`（灵活计价）的 751,962 行（7.87%），该类订单的乘客数、费率类型等 5 个字段全为空，且 13.48% 的记录距离为 0。
2. **工作日和周末的出行时间与车速差异（图 2）**：工作日 18:00 订单量最高（日均 7,027.3 单/时），11:00—17:00 平均车速低于 10 mph（11:00 最低 9.21 mph）；周末 00:00—02:00 订单量明显高于工作日（00:00 日均 4,530.9 单，约为工作日 2.9 倍）。
3. **不同距离段的订单占比与每分钟收入（图 3）**：3 英里以内的短途单占 **73.79%**；每英里基础车费随距离单调下降（$12.57 → $3.45/mi），每分钟总收入呈先降后升（0–1 mi 最高 **$2.74/min**，3–5 mi 最低 **$1.59/min**，10–20 mi 回升至 **$2.18/min**）。
4. **刷卡单小费率分布及统计时的两个问题（图 4）**：
   - 现金单几乎不记小费（仅 0.03% 大于 0），直接混算会把按基础车费计的平均小费率从 25.37% 拉低到 21.33%；
   - 只看刷卡单、按小费前总金额算时，中位数为 20.00%，**20% 档占 53.4%**；
   - 布鲁克林全量刷卡单零小费率高达 69.55%，核查后发现 33,977 行（67.21%）来自 `VendorID = 1, RatecodeID = 99` 且零小费率为 100.0%；只看标准计价（`RatecodeID = 1`）时，零小费率为 6.70%（中位数 23.30%）。

## 目录结构

```text
nyc-taxi-analysis/
├── README.md
├── requirements.txt
├── data/
│   ├── raw/                      # 原始 Parquet 数据与区域字典表（脚本下载，未打包）
│   └── processed/                # 清洗后 Parquet 数据（脚本生成，未打包）
├── src/
│   ├── 00_download_data.py       # 下载 NYC TLC 官方数据（支持断点续传）
│   ├── 01_profile_raw.py         # 原始数据检查
│   ├── 02_clean_data.py          # 9 步清洗、关联字典表与字段计算
│   └── 03_analysis_and_viz.py    # SQL 统计与生成 4 张图表
└── outputs/
    ├── tables/                   # 汇总 CSV 表（已随包保留）
    └── figures/                  # 4 张分析图表 PNG（已随包保留）
```

## 部署与运行步骤

### 1. 安装依赖（Python >= 3.9）

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 下载数据

本项目使用 2024 年 1—3 月 Yellow Taxi 数据及区域字典表（共约 153 MB）：

```bash
python3 src/00_download_data.py --months 2024-01 2024-02 2024-03
```

### 3. 按顺序运行

```bash
python3 src/01_profile_raw.py        # 约 5 秒
python3 src/02_clean_data.py         # 约 2 秒
python3 src/03_analysis_and_viz.py   # 约 2 秒
```

生成的汇总表位于 `outputs/tables/`，图表位于 `outputs/figures/`。

## 数据来源

- NYC Taxi & Limousine Commission (TLC) Trip Record Data：
  - 行程数据模板：`https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_YYYY-MM.parquet`
  - 区域字典表：`https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv`

## 依赖环境说明

- 依赖清单见 `requirements.txt`：`duckdb>=1.0.0`, `pandas>=2.0.0`, `pyarrow>=14.0.0`, `matplotlib>=3.7.0`, `seaborn>=0.13.0`。
- 绘图脚本会自动优先选择系统已安装的中文字体（`Hiragino Sans GB` / `STHeiti` / `PingFang SC` / `Microsoft YaHei` / `SimHei` / `Noto Sans CJK SC`）。
