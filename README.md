# 纽约市出租车（NYC TLC）海量行程数据清洗与时空分析

《大数据应用综合实习 II》课程实践项目。使用 **Python + DuckDB** 对纽约市黄色出租车（Yellow Taxi）2024 年第一季度（Q1）**955.5 万条**真实行程记录进行原始数据探查、定量清洗治理、多维 SQL 分析、可视化以及 DuckDB vs Pandas 性能对比。

## 核心发现摘要

- **数据规模与清洗漏斗**：原始数据共 **9,554,778** 行，经 9 步有序规则清洗后保留 **8,370,103** 行（留存率 **87.60%**）。其中最大剔除项为 `payment_type = 0`（Flex Fare 灵活计价）的 **751,962** 行（7.87%）——该渠道 5 个关键字段 **100% 缺失**，且 `trip_distance <= 0` 占比高达 **13.48%**（远高于刷卡单的 0.85%）。
- **时空需求规律**：工作日呈现明显的早通勤爬升与 **18:00 晚高峰**，**11:00–17:00 最拥堵**（11:00 最低平均车速 **9.2 mph**）；周末则呈**凌晨夜生活长尾（00:00–02:00 显著高于工作日）**。热门上车点集中在曼哈顿中城、上东区及两大机场（JFK 占 4.6%、LaGuardia 占 3.2%），高频 OD 路线集中在上东区短途接驳（均距 0.7–1.1 mi）。
- **距离段收益结构**：1–3 英里占 **49.26%**，为绝对主力；单位时间总收入呈 **U 型曲线**——`0–1 mi` 因起步价红利最高（**$2.74/min**），`3–5 mi` 处于拥堵低谷（**$1.59/min**），`10–20 mi` 机场/高速长途回升至 **$2.18/min**。
- **小费数据陷阱与辛普森悖论**：
  - 现金单几乎不录入小费（`tip_amount > 0` 仅占 0.03%），若误将现金单混入均值，小费率（按基础车费计）会被从 **25.37%** 拉低至 **21.33%**。
  - 以**小费前含税总账单**（`total_amount - tip_amount`）为分母时，刷卡单呈现极其整齐的预设档尖峰：**20% 档占 53.4%**、**25% 档占 8.3%**、**30% 档占 3.3%**（中位数恰好为 **20.0%**）。
  - 布鲁克林全量刷卡单看似“零小费率高达 69.5%”，核查后发现 33,977 条来自 `VendorID = 1` 且 `RatecodeID = 99`（未知费率）的异常子渠道（100% 零小费）；仅看标准计价（`RatecodeID = 1`）时，零小费率回落至 **6.7%**，中位数小费率 **23.3%**，与曼哈顿相近。
- **引擎性能对比（837 万行 Parquet 读取 + 分组聚合）**：
  - **DuckDB（全量 SQL）**：**0.202 秒**，峰值内存 **149.1 MB**
  - **Pandas（仅读 4 列）**：**2.193 秒**，峰值内存 **854.2 MB**（内存为 DuckDB 的 **5.7 倍**）
  - **Pandas（全表 34 列读入）**：**1.716 秒**（OS 文件缓存热读），峰值内存 **3,260.1 MB**（内存为 DuckDB 的 **21.9 倍**）

## 目录结构

```text
nyc-taxi-analysis/
├── README.md
├── requirements.txt
├── data/
│   ├── raw/                 # 原始 Parquet 数据与区域字典表（git 忽略，脚本自动下载）
│   └── processed/           # 清洗后 ZSTD 压缩 Parquet（git 忽略，脚本生成）
├── src/
│   ├── 00_download_data.py  # 断点续传下载官方 NYC TLC 数据
│   ├── 01_profile_raw.py    # 原始数据只读探查（体检报告）
│   ├── 02_clean_data.py     # 9 步有序清洗、Join 字典表与特征衍生
│   ├── 03_analysis_and_viz.py # 多维 SQL 分析与 6 张高清图表生成
│   └── 04_benchmark.py      # DuckDB vs Pandas 耗时与峰值内存基准测试
└── outputs/
    ├── tables/              # 所有汇总 CSV 统计表（已随仓库保留，方便核对）
    └── figures/             # 6 张分析图表 PNG（已随仓库保留）
```

## 部署与复现步骤

### 1. 环境安装（Python >= 3.9）

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 下载数据

默认下载 2024 年 1–6 月；本项目实验使用 **2024 年 Q1（1–3 月，共 153 MB，9,554,778 行）**：

```bash
python3 src/00_download_data.py --months 2024-01 2024-02 2024-03
```

### 3. 按顺序运行完整流程

```bash
python3 src/01_profile_raw.py        # 原始数据只读探查（约 5 秒）
python3 src/02_clean_data.py         # 数据清洗与特征衍生（约 2 秒）
python3 src/03_analysis_and_viz.py   # SQL 多维分析与绘图（约 2 秒）
python3 src/04_benchmark.py          # DuckDB vs Pandas 性能对比（约 5 秒）
```

所有输出表会写入 `outputs/tables/`，图表会写入 `outputs/figures/`。

## 数据来源

- NYC Taxi & Limousine Commission (TLC) Trip Record Data（官方公开数据集）：
  - 行程数据模板：`https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_YYYY-MM.parquet`
  - 区域字典表：`https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv`
- 本项目使用时间范围：`2024-01` 至 `2024-03`（Yellow Taxi）。

## 依赖环境说明

- 核心依赖见 `requirements.txt`：`duckdb>=1.0.0`, `pandas>=2.0.0`, `pyarrow>=14.0.0`, `matplotlib>=3.7.0`, `seaborn>=0.13.0`。
- 可视化脚本会自动优先选择系统已安装的中文字体（`Hiragino Sans GB` / `STHeiti` / `PingFang SC` / `Microsoft YaHei` / `SimHei` / `Noto Sans CJK SC`）。
