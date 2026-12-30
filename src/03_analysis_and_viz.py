"""SQL 统计分析与可视化脚本。

基于清洗后的 2024 Q1 数据（data/processed/yellow_tripdata_2024q1_cleaned.parquet）
以及清洗漏斗表（outputs/tables/cleaning_funnel.csv），生成报告使用的 4 张图表及对应 CSV 表：
  1. fig1_cleaning_funnel.png     数据清洗漏斗图
  2. fig2_hourly_demand_speed.png 工作日与周末分时段订单量及平均车速
  3. fig3_distance_economics.png  不同行驶距离段的订单占比与收入对比
  4. fig4_tip_analysis.png        刷卡订单小费率分布及不同维度对比
"""

from pathlib import Path
import time
import duckdb
import matplotlib
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import numpy as np
import pandas as pd
import seaborn as sns

matplotlib.use("Agg")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLEANED_PARQUET = PROJECT_ROOT / "data" / "processed" / "yellow_tripdata_2024q1_cleaned.parquet"
TABLE_DIR = PROJECT_ROOT / "outputs" / "tables"
FIG_DIR = PROJECT_ROOT / "outputs" / "figures"

# 统一配色（色盲友好、报告印刷清晰）
COLOR_PRIMARY = "#2563EB"    # 蓝色
COLOR_SECONDARY = "#EA580C"  # 橙色
COLOR_ACCENT = "#0D9488"     # 青绿
COLOR_MUTED = "#64748B"      # 灰蓝
COLOR_ALERT = "#DC2626"      # 红色


def configure_style() -> None:
    """配置图表风格与中文字体（优先 macOS 苹方/冬青黑，兼容 Windows/Linux）。"""
    sns.set_theme(style="whitegrid", context="notebook")
    available = {f.name for f in fm.fontManager.ttflist}
    candidates = [
        "Hiragino Sans GB",
        "STHeiti",
        "PingFang SC",
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "Arial Unicode MS",
    ]
    chosen = next((name for name in candidates if name in available), "DejaVu Sans")
    plt.rcParams["font.sans-serif"] = [chosen, "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 180
    plt.rcParams["savefig.dpi"] = 200
    print(f"[字体] 使用中文字体: {chosen}")


def plot_fig1_cleaning_funnel(funnel_df: pd.DataFrame) -> None:
    """图 1：数据清洗漏斗（左：逐步留存行数；右：每步剔除行数，全中文简洁标签）。"""
    short_labels = [
        "0. 原始数据",
        "1. 完全去重",
        "2. 剔除灵活计价订单",
        "3. 筛选 2024 年一季度",
        "4. 乘客数合理（1～6 人）",
        "5. 时长合理（1～180 分钟）",
        "6. 距离合理（0～100 英里）",
        "7. 车速合理（≤80 mph）",
        "8. 费用金额合理",
        "9. 上下车区域有效",
    ]
    df = funnel_df.copy()
    df["short_label"] = short_labels[: len(df)]
    df = df.iloc[::-1]  # 让步骤 0 在最上方

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.6, 6.0), gridspec_kw={"width_ratios": [1.32, 1.0]}, sharey=True
    )

    # 左图：累计留存量
    colors_left = [COLOR_PRIMARY if s == 9 else ("#94A3B8" if s == 0 else "#60A5FA") for s in df["step"]]
    bars1 = ax1.barh(df["short_label"], df["rows_after"] / 1e6, color=colors_left, height=0.66)
    for bar, (_, row) in zip(bars1, df.iterrows()):
        val_m = row["rows_after"] / 1e6
        ax1.text(
            val_m + 0.1,
            bar.get_y() + bar.get_height() / 2,
            f"{val_m:.2f}M ({row['cum_retain_pct']:.2f}%)",
            va="center",
            fontsize=8.6,
            color="#1E293B",
        )
    ax1.set_xlim(0, 12.2)
    ax1.set_xlabel("累计留存记录数（百万行）")
    ax1.set_title("累计留存漏斗", fontweight="bold", pad=10)
    ax1.grid(axis="y", visible=False)

    # 右图：各步剔除量（步骤 0 无剔除）
    drop_vals = df["rows_dropped"] / 1e3
    colors_right = [COLOR_ALERT if v >= 500 else (COLOR_SECONDARY if v >= 50 else "#94A3B8") for v in drop_vals]
    bars2 = ax2.barh(df["short_label"], drop_vals, color=colors_right, height=0.66)
    for bar, (_, row) in zip(bars2, df.iterrows()):
        v_k = row["rows_dropped"] / 1e3
        label_txt = "—" if row["step"] == 0 else f"{int(row['rows_dropped']):,} ({row['step_drop_pct']:.2f}%)"
        ax2.text(
            v_k + 12,
            bar.get_y() + bar.get_height() / 2,
            label_txt,
            va="center",
            fontsize=8.4,
            color="#1E293B",
        )
    ax2.set_xlim(0, 1020)
    ax2.set_xlabel("本步剔除记录数（千行）")
    ax2.set_title("各步骤剔除量", fontweight="bold", pad=10)
    ax2.grid(axis="y", visible=False)

    fig.suptitle(
        "图 1  纽约市黄色出租车 2024 Q1 数据清洗漏斗（955.5 万 → 837.0 万，留存率 87.60%）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(FIG_DIR / "fig1_cleaning_funnel.png")
    plt.close(fig)


def plot_fig2_hourly_demand_speed(df: pd.DataFrame) -> None:
    """图 2：工作日 vs 周末 24 小时平均单日订单量与平均车速。"""
    wkday = df[~df["is_weekend"]].sort_values("pickup_hour")
    wkend = df[df["is_weekend"]].sort_values("pickup_hour")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11.5, 7.6), sharex=True)

    # 上图：日均每小时订单量
    ax1.plot(wkday["pickup_hour"], wkday["avg_trips_per_day"] / 1e3, marker="o", linewidth=2.3,
             color=COLOR_PRIMARY, label="工作日（周一至周五）")
    ax1.plot(wkend["pickup_hour"], wkend["avg_trips_per_day"] / 1e3, marker="s", linewidth=2.3,
             color=COLOR_SECONDARY, label="周末（周六至周日）")
    ax1.fill_between(wkday["pickup_hour"], wkday["avg_trips_per_day"] / 1e3, alpha=0.08, color=COLOR_PRIMARY)
    ax1.set_ylabel("日均每小时订单数（千单）")
    ax1.set_title("日均每小时订单需求", fontweight="bold", pad=8)
    ax1.legend(frameon=True, loc="upper left")

    # 下图：平均车速
    ax2.plot(wkday["pickup_hour"], wkday["avg_speed_mph"], marker="o", linewidth=2.3,
             color=COLOR_PRIMARY, label="工作日")
    ax2.plot(wkend["pickup_hour"], wkend["avg_speed_mph"], marker="s", linewidth=2.3,
             color=COLOR_SECONDARY, label="周末")
    ax2.set_xlabel("上车小时（0–23 时）")
    ax2.set_ylabel("平均车速（英里/小时 mph）")
    ax2.set_title("分时段平均行驶速度（反映道路拥堵程度）", fontweight="bold", pad=8)
    ax2.set_xticks(range(24))
    ax2.set_xticklabels([f"{h:02d}" for h in range(24)])
    ax2.legend(frameon=True, loc="upper right")

    # 标注工作日最拥堵时段
    slowest_row = wkday.loc[wkday["avg_speed_mph"].idxmin()]
    ax2.annotate(
        f"工作日最低 {slowest_row['avg_speed_mph']:.1f} mph ({int(slowest_row['pickup_hour']):02d} 时)",
        xy=(slowest_row["pickup_hour"], slowest_row["avg_speed_mph"]),
        xytext=(slowest_row["pickup_hour"] - 0.6, slowest_row["avg_speed_mph"] + 3.0),
        arrowprops={"arrowstyle": "->", "color": COLOR_MUTED, "lw": 1.1},
        fontsize=9,
        color="#1E293B",
        bbox={"boxstyle": "round,pad=0.25", "facecolor": "white", "edgecolor": "#CBD5E1", "alpha": 0.92},
    )
    ax2.set_ylim(8.2, 22.8)

    fig.suptitle(
        "图 2  工作日与周末分时段订单量及平均车速（2024 Q1 清洗后数据）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(FIG_DIR / "fig2_hourly_demand_speed.png")
    plt.close(fig)


def plot_fig3_distance_economics(df: pd.DataFrame) -> None:
    """图 3：不同距离段的订单占比与收入对比（右侧拆为两张独立折线图，放大 U 型趋势）。"""
    x = np.arange(len(df))
    labels = df["dist_bin"].tolist()

    fig = plt.figure(figsize=(13.6, 6.2))
    gs = fig.add_gridspec(2, 2, width_ratios=[1.12, 1.0], hspace=0.40, wspace=0.30)
    ax_left = fig.add_subplot(gs[:, 0])
    ax_top = fig.add_subplot(gs[0, 1])
    ax_bot = fig.add_subplot(gs[1, 1], sharex=ax_top)

    # 左图：订单占比柱状图 + 平均总金额折线（双轴）
    bars = ax_left.bar(
        x, df["pct"], width=0.58, color="#93C5FD", edgecolor=COLOR_PRIMARY, linewidth=0.9, label="订单占比 (%)"
    )
    for bar, pct in zip(bars, df["pct"]):
        ax_left.text(
            bar.get_x() + bar.get_width() / 2,
            pct + 0.9,
            f"{pct:.1f}%",
            ha="center",
            fontsize=8.8,
            color="#1E293B",
        )
    ax_left.set_xticks(x)
    ax_left.set_xticklabels(labels)
    ax_left.set_ylabel("订单占比 (%)", color=COLOR_PRIMARY)
    ax_left.set_ylim(0, df["pct"].max() * 1.24)
    ax_left.grid(axis="x", visible=False)

    ax_left_r = ax_left.twinx()
    ax_left_r.plot(x, df["avg_total"], color=COLOR_SECONDARY, marker="o", linewidth=2.3, label="平均总金额 ($)")
    for xi, val in zip(x, df["avg_total"]):
        ax_left_r.text(
            xi,
            val + 4.8,
            f"${val:.1f}",
            ha="center",
            fontsize=8.3,
            color=COLOR_SECONDARY,
            fontweight="bold",
            bbox={"boxstyle": "round,pad=0.14", "facecolor": "white", "edgecolor": "none", "alpha": 0.85},
        )
    ax_left_r.set_ylabel("平均总金额（美元）", color=COLOR_SECONDARY)
    ax_left_r.set_ylim(0, df["avg_total"].max() * 1.24)
    ax_left_r.grid(False)
    ax_left.set_title("(a) 各距离段订单占比与平均总金额", fontweight="bold", pad=10, fontsize=10.6)
    lines1, labels1 = ax_left.get_legend_handles_labels()
    lines2, labels2 = ax_left_r.get_legend_handles_labels()
    ax_left.legend(lines1 + lines2, labels1 + labels2, loc="upper left", frameon=True, fontsize=8.8)

    # 右上：平均每英里基础车费（独立纵轴折线图）
    ax_top.plot(x, df["avg_fare_per_mile"], color=COLOR_PRIMARY, marker="o", markersize=7, linewidth=2.4)
    ax_top.fill_between(x, df["avg_fare_per_mile"], color=COLOR_PRIMARY, alpha=0.08)
    for xi, val in zip(x, df["avg_fare_per_mile"]):
        ax_top.text(
            xi,
            val + 0.65,
            f"${val:.2f}",
            ha="center",
            fontsize=8.6,
            color="#1E293B",
            fontweight="bold",
            bbox={"boxstyle": "round,pad=0.14", "facecolor": "white", "edgecolor": "none", "alpha": 0.85},
        )
    ax_top.set_ylim(1.5, 14.8)
    ax_top.set_ylabel("美元/英里 ($/mi)")
    ax_top.set_title("(b) 平均每英里基础车费（持续下降）", fontweight="bold", pad=8, fontsize=10.4)
    ax_top.tick_params(labelbottom=False)
    ax_top.grid(axis="x", visible=False)

    # 右下：平均每分钟总收入（细粒度独立纵轴折线图，清晰呈现先降后升 U 型）
    ax_bot.plot(x, df["avg_rev_per_min"], color=COLOR_ACCENT, marker="s", markersize=7, linewidth=2.5)
    ax_bot.fill_between(x, 1.30, df["avg_rev_per_min"], color=COLOR_ACCENT, alpha=0.10)
    for xi, val in zip(x, df["avg_rev_per_min"]):
        offset = -0.17 if xi == 2 else 0.09
        ax_bot.text(
            xi,
            val + offset,
            f"${val:.2f}",
            ha="center",
            fontsize=8.6,
            color="#0F766E" if xi != 2 else COLOR_ALERT,
            fontweight="bold",
            bbox={"boxstyle": "round,pad=0.14", "facecolor": "white", "edgecolor": "none", "alpha": 0.85},
        )
    ax_bot.set_xticks(x)
    ax_bot.set_xticklabels(labels)
    ax_bot.set_ylim(1.30, 3.05)
    ax_bot.set_yticks([1.4, 1.6, 1.8, 2.0, 2.2, 2.4, 2.6, 2.8, 3.0])
    ax_bot.set_ylabel("美元/分钟 ($/min)")
    ax_bot.set_title("(c) 平均每分钟总收入（3–5 mi 最低，先降后升）", fontweight="bold", pad=8, fontsize=10.4)
    ax_bot.grid(axis="x", visible=False)

    fig.suptitle(
        "图 3  不同行驶距离段的订单占比与收入对比（2024 Q1）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.subplots_adjust(left=0.065, right=0.97, top=0.88, bottom=0.09)
    fig.savefig(FIG_DIR / "fig3_distance_economics.png")
    plt.close(fig)


def plot_fig4_tip_analysis(hist_df: pd.DataFrame, dim_df: pd.DataFrame) -> None:
    """图 4：刷卡单小费率分布及分维度独立子图（2×2 布局，每个维度单独一图）。"""
    fig, axes = plt.subplots(2, 2, figsize=(13.6, 8.2))
    ax_hist, ax_rate, ax_borough, ax_period = axes.ravel()

    # (a) 刷卡单小费率分布直方图（按小费前总金额计算）
    ax_hist.bar(hist_df["tip_pct_bin"], hist_df["pct_of_card"], width=0.86, color="#3B82F6", alpha=0.92)
    for target in [0, 15, 20, 25, 30]:
        sub = hist_df[hist_df["tip_pct_bin"] == target]
        if not sub.empty:
            y = float(sub["pct_of_card"].iloc[0])
            ax_hist.text(target, y + 0.9, f"{target}%\n({y:.1f}%)", ha="center", fontsize=8.0, color="#1E293B")
    ax_hist.set_xlim(-1, 40)
    ax_hist.set_ylim(0, hist_df["pct_of_card"].max() * 1.22)
    ax_hist.set_xlabel("小费占小费前总金额比例 (%)")
    ax_hist.set_ylabel("占刷卡订单比例 (%)")
    ax_hist.set_title("(a) 刷卡单小费率分布（按小费前总金额计算）", fontweight="bold", pad=10, fontsize=10.5)
    ax_hist.grid(axis="x", visible=False)

    # 通用子图绘制函数：每个维度单独画水平柱状图
    def draw_dim_subplot(ax, group_name: str, title: str, color: str, xlim: float = 39):
        sub = dim_df[dim_df["group_type"] == group_name].iloc[::-1].copy()
        bar_colors = [COLOR_ALERT if "全量" in lbl else color for lbl in sub["label"]]
        bars = ax.barh(sub["label"], sub["median_tip_rate"] * 100, color=bar_colors, height=0.56)
        for bar, (_, row) in zip(bars, sub.iterrows()):
            med = row["median_tip_rate"] * 100
            ax.text(
                med + 0.6,
                bar.get_y() + bar.get_height() / 2,
                f"中位 {med:.1f}% | 零小费 {row['zero_tip_pct']:.1f}%",
                va="center",
                fontsize=8.3,
                color="#1E293B",
            )
        ax.set_xlim(0, xlim)
        ax.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
        ax.set_xlabel("小费率中位数（tip / fare）")
        ax.set_title(title, fontweight="bold", pad=10, fontsize=10.5)
        ax.grid(axis="y", visible=False)

    draw_dim_subplot(ax_rate, "费率", "(b) 按费率类型对比（刷卡单）", COLOR_PRIMARY, xlim=44)
    draw_dim_subplot(ax_borough, "行政区", "(c) 按上车行政区对比（刷卡单）", COLOR_ACCENT, xlim=44)
    draw_dim_subplot(ax_period, "时段", "(d) 按上车时段对比（刷卡单）", COLOR_SECONDARY, xlim=46)

    fig.suptitle(
        "图 4  刷卡订单小费率分布及不同维度对比（n = 7,036,772）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94], h_pad=2.2, w_pad=2.0)
    fig.savefig(FIG_DIR / "fig4_tip_analysis.png")
    plt.close(fig)


def main() -> None:
    t0 = time.perf_counter()
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    configure_style()

    con = duckdb.connect()
    con.execute(f"CREATE VIEW trips AS SELECT * FROM '{CLEANED_PARQUET}';")

    # ------------------------------------------------------------
    # 1. 图 1：清洗漏斗（直接读取 02_clean_data.py 产出的表）
    # ------------------------------------------------------------
    funnel_df = pd.read_csv(TABLE_DIR / "cleaning_funnel.csv")
    plot_fig1_cleaning_funnel(funnel_df)
    print("[已生成] fig1_cleaning_funnel.png")

    # ------------------------------------------------------------
    # 2. 图 2：工作日 vs 周末分时段订单量与平均车速
    # ------------------------------------------------------------
    hourly_df = con.execute("""
        WITH day_counts AS (
            SELECT is_weekend, COUNT(DISTINCT pickup_date) AS n_days
            FROM trips
            GROUP BY is_weekend
        )
        SELECT
            t.is_weekend,
            t.pickup_hour,
            COUNT(*) AS total_trips,
            ROUND(COUNT(*) * 1.0 / d.n_days, 1) AS avg_trips_per_day,
            ROUND(AVG(t.avg_speed_mph), 2) AS avg_speed_mph,
            ROUND(AVG(t.total_amount), 2) AS avg_total,
            ROUND(AVG(t.trip_distance), 2) AS avg_dist
        FROM trips t
        JOIN day_counts d ON t.is_weekend = d.is_weekend
        GROUP BY t.is_weekend, t.pickup_hour, d.n_days
        ORDER BY t.is_weekend, t.pickup_hour;
    """).fetchdf()
    hourly_df.to_csv(TABLE_DIR / "analysis_hourly_demand_speed.csv", index=False)
    plot_fig2_hourly_demand_speed(hourly_df)
    print("[已生成] fig2_hourly_demand_speed.png")

    # ------------------------------------------------------------
    # 3. 图 3：不同距离段的订单占比与收入对比
    # ------------------------------------------------------------
    dist_df = con.execute("""
        WITH binned AS (
            SELECT
                CASE
                    WHEN trip_distance <= 1 THEN '0–1 mi'
                    WHEN trip_distance <= 3 THEN '1–3 mi'
                    WHEN trip_distance <= 5 THEN '3–5 mi'
                    WHEN trip_distance <= 10 THEN '5–10 mi'
                    WHEN trip_distance <= 20 THEN '10–20 mi'
                    ELSE '20+ mi'
                END AS dist_bin,
                CASE
                    WHEN trip_distance <= 1 THEN 1
                    WHEN trip_distance <= 3 THEN 2
                    WHEN trip_distance <= 5 THEN 3
                    WHEN trip_distance <= 10 THEN 4
                    WHEN trip_distance <= 20 THEN 5
                    ELSE 6
                END AS sort_order,
                fare_amount,
                total_amount,
                fare_per_mile,
                revenue_per_min,
                duration_min
            FROM trips
        )
        SELECT
            dist_bin,
            sort_order,
            COUNT(*) AS trips,
            ROUND(COUNT(*) * 100.0 / (SELECT COUNT(*) FROM trips), 2) AS pct,
            ROUND(AVG(duration_min), 2) AS avg_dur_min,
            ROUND(AVG(fare_amount), 2) AS avg_fare,
            ROUND(AVG(total_amount), 2) AS avg_total,
            ROUND(AVG(fare_per_mile), 2) AS avg_fare_per_mile,
            ROUND(AVG(revenue_per_min), 2) AS avg_rev_per_min
        FROM binned
        GROUP BY dist_bin, sort_order
        ORDER BY sort_order;
    """).fetchdf()
    dist_df.to_csv(TABLE_DIR / "analysis_distance_bins.csv", index=False)
    plot_fig3_distance_economics(dist_df)
    print("[已生成] fig3_distance_economics.png")

    # ------------------------------------------------------------
    # 4. 图 4：刷卡单小费率分布及不同维度对比
    # ------------------------------------------------------------
    tip_hist = con.execute("""
        WITH card AS (
            SELECT tip_amount / (total_amount - tip_amount) AS pretip_ratio
            FROM trips
            WHERE payment_type = 1 AND (total_amount - tip_amount) > 0
        ),
        total_card AS (SELECT COUNT(*) AS n FROM card)
        SELECT
            CAST(ROUND(pretip_ratio * 100) AS INTEGER) AS tip_pct_bin,
            COUNT(*) AS trips,
            ROUND(COUNT(*) * 100.0 / (SELECT n FROM total_card), 3) AS pct_of_card
        FROM card
        WHERE pretip_ratio >= 0 AND pretip_ratio <= 0.40
        GROUP BY tip_pct_bin
        ORDER BY tip_pct_bin;
    """).fetchdf()
    tip_hist.to_csv(TABLE_DIR / "analysis_tip_histogram.csv", index=False)

    tip_dim = con.execute("""
        SELECT '费率' AS group_type, '标准计价 (Rate=1)' AS label, COUNT(*) AS trips,
               ROUND(AVG(tip_rate), 4) AS avg_tip_rate,
               ROUND(MEDIAN(tip_rate), 4) AS median_tip_rate,
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2) AS zero_tip_pct
        FROM trips WHERE payment_type = 1 AND RatecodeID = 1
        UNION ALL
        SELECT '费率', 'JFK 机场固定价 (Rate=2)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND RatecodeID = 2
        UNION ALL
        SELECT '费率', '议价订单 (Rate=5)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND RatecodeID = 5
        UNION ALL
        SELECT '行政区', '曼哈顿上车 (Manhattan)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND pu_borough = 'Manhattan'
        UNION ALL
        SELECT '行政区', '皇后区/机场上车 (Queens)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND pu_borough = 'Queens'
        UNION ALL
        SELECT '行政区', '布鲁克林全量 (含 Rate=99)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND pu_borough = 'Brooklyn'
        UNION ALL
        SELECT '行政区', '布鲁克林 (仅标准 Rate=1)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND pu_borough = 'Brooklyn' AND RatecodeID = 1
        UNION ALL
        SELECT '时段', '早高峰 (7–9时)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND pickup_hour BETWEEN 7 AND 9
        UNION ALL
        SELECT '时段', '晚高峰 (17–19时)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND pickup_hour BETWEEN 17 AND 19
        UNION ALL
        SELECT '时段', '深夜 (22–3时)', COUNT(*),
               ROUND(AVG(tip_rate), 4), ROUND(MEDIAN(tip_rate), 4),
               ROUND(AVG(CASE WHEN tip_amount = 0 THEN 100.0 ELSE 0.0 END), 2)
        FROM trips WHERE payment_type = 1 AND (pickup_hour >= 22 OR pickup_hour <= 3);
    """).fetchdf()
    tip_dim.to_csv(TABLE_DIR / "analysis_tip_by_dimension.csv", index=False)
    plot_fig4_tip_analysis(tip_hist, tip_dim)
    print("[已生成] fig4_tip_analysis.png")

    # 额外输出全局核心指标摘要（方便报告准确引用）
    kpi_df = con.execute("""
        SELECT
            COUNT(*) AS total_trips,
            COUNT(DISTINCT pickup_date) AS active_days,
            ROUND(SUM(total_amount), 2) AS total_revenue_usd,
            ROUND(AVG(trip_distance), 2) AS avg_distance_mi,
            ROUND(MEDIAN(trip_distance), 2) AS median_distance_mi,
            ROUND(AVG(duration_min), 2) AS avg_duration_min,
            ROUND(MEDIAN(duration_min), 2) AS median_duration_min,
            ROUND(AVG(avg_speed_mph), 2) AS avg_speed_mph,
            ROUND(AVG(total_amount), 2) AS avg_total_usd,
            ROUND(MEDIAN(total_amount), 2) AS median_total_usd,
            ROUND(AVG(CASE WHEN payment_type = 1 THEN tip_rate END) * 100, 2) AS card_avg_tip_pct,
            ROUND(MEDIAN(CASE WHEN payment_type = 1 THEN tip_rate END) * 100, 2) AS card_median_tip_pct,
            ROUND(AVG(CASE WHEN payment_type = 1 AND tip_amount = 0 THEN 100.0
                           WHEN payment_type = 1 THEN 0.0 END), 2) AS card_zero_tip_pct,
            -- 若错误地把现金单混入全局均值，会被拉低多少？
            ROUND(AVG(tip_amount / fare_amount) * 100, 2) AS naive_all_avg_tip_pct,
            ROUND(SUM(CASE WHEN pu_zone IN ('JFK Airport', 'LaGuardia Airport') THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 2) AS airport_pu_pct
        FROM trips;
    """).fetchdf()
    kpi_df.to_csv(TABLE_DIR / "analysis_overall_kpi.csv", index=False)

    print("\n" + "=" * 75)
    print("全局核心 KPI 摘要")
    print("=" * 75)
    print(kpi_df.T.to_string(header=False))

    print("\n" + "=" * 75)
    print("距离段经济效率表")
    print("=" * 75)
    print(dist_df.to_string(index=False))

    print("\n" + "=" * 75)
    print("刷卡单多维小费率对比表")
    print("=" * 75)
    print(tip_dim.to_string(index=False))

    elapsed = time.perf_counter() - t0
    print(f"\n[全部完成] 4 张图与 5 张分析 CSV 表已输出，总耗时: {elapsed:.2f} 秒")


if __name__ == "__main__":
    main()
