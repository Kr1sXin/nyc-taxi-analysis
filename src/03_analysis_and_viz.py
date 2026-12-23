"""多维 SQL 分析与可视化脚本。

基于清洗后的 2024 Q1 数据（data/processed/yellow_tripdata_2024q1_cleaned.parquet）
以及清洗漏斗表（outputs/tables/cleaning_funnel.csv），生成 6 组汇总 CSV 表与 6 张高清图表：
  1. fig1_cleaning_funnel.png       数据清洗漏斗图
  2. fig2_hourly_demand_speed.png   工作日 vs 周末 24 小时订单量与平均车速
  3. fig3_dow_hour_heatmap.png      一周 7×24 小时出行热度热力图
  4. fig4_top_zones_od.png          Top 15 热门上车区域与 Top 12 热门 OD 路线
  5. fig5_distance_economics.png    不同距离段订单占比、车费与单位效率
  6. fig6_tip_analysis.png          刷卡单小费率分布与多维对比（含不同费率/行政区/时段）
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
    """图 1：数据清洗漏斗（左：逐步留存行数；右：每步剔除行数）。"""
    short_labels = [
        "0. 原始数据",
        "1. 完全去重",
        "2. 剔除 Flex Fare\n(payment_type=0)",
        "3. 时间窗过滤\n(2024 Q1)",
        "4. 乘客数合法\n(1~6 人)",
        "5. 行程时长合法\n(1~180 分钟)",
        "6. 行驶距离合法\n(0~100 英里)",
        "7. 平均时速合理\n(≤80 mph)",
        "8. 金额合法\n(fare/total/tip)",
        "9. 区域 ID 有效\n(排除 264/265)",
    ]
    df = funnel_df.copy()
    df["short_label"] = short_labels[: len(df)]
    df = df.iloc[::-1]  # 让步骤 0 在最上方

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(13.5, 6.2), gridspec_kw={"width_ratios": [1.35, 1.0]}, sharey=True
    )

    # 左图：累计留存量
    colors_left = [COLOR_PRIMARY if s == 9 else ("#94A3B8" if s == 0 else "#60A5FA") for s in df["step"]]
    bars1 = ax1.barh(df["short_label"], df["rows_after"] / 1e6, color=colors_left, height=0.68)
    for bar, (_, row) in zip(bars1, df.iterrows()):
        val_m = row["rows_after"] / 1e6
        ax1.text(
            val_m + 0.08,
            bar.get_y() + bar.get_height() / 2,
            f"{val_m:.2f}M ({row['cum_retain_pct']:.2f}%)",
            va="center",
            fontsize=8.5,
            color="#1E293B",
        )
    ax1.set_xlim(0, 12.1)
    ax1.set_xlabel("累计留存记录数（百万行）")
    ax1.set_title("累计留存漏斗", fontweight="bold", pad=10)
    ax1.grid(axis="y", visible=False)

    # 右图：各步剔除量（步骤 0 无剔除）
    drop_vals = df["rows_dropped"] / 1e3
    colors_right = [COLOR_ALERT if v >= 500 else (COLOR_SECONDARY if v >= 50 else "#94A3B8") for v in drop_vals]
    bars2 = ax2.barh(df["short_label"], drop_vals, color=colors_right, height=0.68)
    for bar, (_, row) in zip(bars2, df.iterrows()):
        v_k = row["rows_dropped"] / 1e3
        label_txt = "—" if row["step"] == 0 else f"{int(row['rows_dropped']):,} ({row['step_drop_pct']:.2f}%)"
        ax2.text(
            v_k + 12,
            bar.get_y() + bar.get_height() / 2,
            label_txt,
            va="center",
            fontsize=8.3,
            color="#1E293B",
        )
    ax2.set_xlim(0, 1020)
    ax2.set_xlabel("本步剔除记录数（千行）")
    ax2.set_title("各步骤边际剔除量", fontweight="bold", pad=10)
    ax2.grid(axis="y", visible=False)

    fig.suptitle(
        "图 1  NYC TLC 2024 Q1 出租车数据清洗漏斗（955.5 万 → 837.0 万，留存率 87.60%）",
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
        "图 2  工作日 vs 周末分时段需求与拥堵特征（2024 Q1 清洗后数据）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(FIG_DIR / "fig2_hourly_demand_speed.png")
    plt.close(fig)


def plot_fig3_dow_hour_heatmap(df: pd.DataFrame) -> None:
    """图 3：一周 7×24 小时出行热度热力图（总订单数，千单）。"""
    dow_labels = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}
    pivot = df.pivot(index="pickup_dow", columns="pickup_hour", values="trips") / 1e3
    pivot.index = [dow_labels[i] for i in pivot.index]

    fig, ax = plt.subplots(figsize=(13.2, 5.2))
    sns.heatmap(
        pivot,
        cmap="YlOrRd",
        linewidths=0.35,
        linecolor="#FFFFFF",
        cbar_kws={"label": "累计订单数（千单）"},
        ax=ax,
    )
    ax.set_xlabel("上车小时（0–23 时）")
    ax.set_ylabel("")
    ax.set_xticklabels([f"{h:02d}" for h in range(24)], rotation=0)
    ax.set_yticklabels(ax.get_yticklabels(), rotation=0)
    ax.set_title(
        "图 3  纽约黄色出租车一周 7×24 小时出行热度分布（2024 Q1，单位：千单）",
        fontsize=13,
        fontweight="bold",
        pad=14,
    )
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig3_dow_hour_heatmap.png")
    plt.close(fig)


def plot_fig4_top_zones_od(top_pu: pd.DataFrame, top_od: pd.DataFrame) -> None:
    """图 4：Top 15 热门上车区域与 Top 12 热门 OD 路线。"""
    pu = top_pu.iloc[::-1].copy()
    od = top_od.iloc[::-1].copy()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.5, 6.8), gridspec_kw={"width_ratios": [1.0, 1.25]})

    # 左图：Top 15 上车区域
    borough_colors = {
        "Manhattan": COLOR_PRIMARY,
        "Queens": COLOR_SECONDARY,
        "Brooklyn": COLOR_ACCENT,
    }
    colors1 = [borough_colors.get(b, COLOR_MUTED) for b in pu["pu_borough"]]
    bars1 = ax1.barh(pu["zone_label"], pu["trips"] / 1e3, color=colors1, height=0.72)
    for bar, (_, row) in zip(bars1, pu.iterrows()):
        ax1.text(
            row["trips"] / 1e3 + 6,
            bar.get_y() + bar.get_height() / 2,
            f"{row['trips'] / 1e3:.0f}k ({row['pct']:.1f}%)",
            va="center",
            fontsize=8.1,
            color="#1E293B",
        )
    ax1.set_xlim(0, pu["trips"].max() / 1e3 * 1.26)
    ax1.set_xlabel("订单数（千单）")
    ax1.set_title("Top 15 热门上车区域（蓝=曼哈顿，橙=皇后区/机场）", fontweight="bold", pad=10, fontsize=10.8)
    ax1.grid(axis="y", visible=False)

    # 右图：Top 12 热门 OD 对
    bars2 = ax2.barh(od["od_label"], od["trips"] / 1e3, color=COLOR_ACCENT, height=0.68)
    for bar, (_, row) in zip(bars2, od.iterrows()):
        ax2.text(
            row["trips"] / 1e3 + 1.1,
            bar.get_y() + bar.get_height() / 2,
            f"{row['trips'] / 1e3:.1f}k | ${row['avg_total']:.1f} | {row['avg_dist']:.1f}mi",
            va="center",
            fontsize=8.0,
            color="#1E293B",
        )
    ax2.set_xlim(0, od["trips"].max() / 1e3 * 1.58)
    ax2.set_xlabel("订单数（千单）")
    ax2.set_title("Top 12 热门上车→下车 OD 路线（含均价与均距）", fontweight="bold", pad=10, fontsize=10.8)
    ax2.grid(axis="y", visible=False)

    fig.suptitle(
        "图 4  纽约黄色出租车空间热点与高频通勤流向（2024 Q1）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(FIG_DIR / "fig4_top_zones_od.png")
    plt.close(fig)


def plot_fig5_distance_economics(df: pd.DataFrame) -> None:
    """图 5：不同距离段的订单占比、平均车费与单位效率。"""
    x = np.arange(len(df))
    labels = df["dist_bin"].tolist()

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.2, 5.4))

    # 左图：订单占比 + 平均总车费（双轴）
    bars = ax1.bar(x, df["pct"], width=0.58, color="#93C5FD", edgecolor=COLOR_PRIMARY, linewidth=0.9, label="订单占比 (%)")
    for bar, pct in zip(bars, df["pct"]):
        ax1.text(bar.get_x() + bar.get_width() / 2, pct + 0.8, f"{pct:.1f}%", ha="center", fontsize=8.8, color="#1E293B")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels)
    ax1.set_ylabel("订单占比 (%)", color=COLOR_PRIMARY)
    ax1.set_ylim(0, df["pct"].max() * 1.25)
    ax1.grid(axis="x", visible=False)

    ax1_r = ax1.twinx()
    ax1_r.plot(x, df["avg_total"], color=COLOR_SECONDARY, marker="o", linewidth=2.3, label="平均总金额 ($)")
    for xi, val in zip(x, df["avg_total"]):
        ax1_r.text(
            xi,
            val + 4.8,
            f"${val:.1f}",
            ha="center",
            fontsize=8.3,
            color=COLOR_SECONDARY,
            fontweight="bold",
            bbox={"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none", "alpha": 0.8},
        )
    ax1_r.set_ylabel("平均总金额（美元）", color=COLOR_SECONDARY)
    ax1_r.set_ylim(0, df["avg_total"].max() * 1.24)
    ax1_r.grid(False)
    ax1.set_title("各距离段订单分布与平均客单价", fontweight="bold", pad=10)

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax1_r.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper left", frameon=True, fontsize=8.8)

    # 右图：每英里基础车费 vs 每分钟总收入
    w = 0.36
    b1 = ax2.bar(x - w / 2, df["avg_fare_per_mile"], width=w, color=COLOR_PRIMARY, label="平均每英里车费 ($/mi)")
    b2 = ax2.bar(x + w / 2, df["avg_rev_per_min"], width=w, color=COLOR_ACCENT, label="平均每分钟总收入 ($/min)")
    for bar in b1:
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 0.25, f"{h:.1f}", ha="center", fontsize=7.8, color="#1E293B")
    for bar in b2:
        h = bar.get_height()
        ax2.text(bar.get_x() + bar.get_width() / 2, h + 0.25, f"{h:.2f}", ha="center", fontsize=7.8, color="#1E293B")
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels)
    ax2.set_ylabel("美元（USD）")
    ax2.set_ylim(0, max(df["avg_fare_per_mile"].max(), df["avg_rev_per_min"].max()) * 1.22)
    ax2.set_title("单位里程车费 vs 单位时间收入", fontweight="bold", pad=10)
    ax2.legend(frameon=True, fontsize=8.8)
    ax2.grid(axis="x", visible=False)

    fig.suptitle(
        "图 5  不同行驶距离段的订单结构与收益效率对比（2024 Q1）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(FIG_DIR / "fig5_distance_economics.png")
    plt.close(fig)


def plot_fig6_tip_analysis(hist_df: pd.DataFrame, dim_df: pd.DataFrame) -> None:
    """图 6：刷卡单小费率分布与多维度对比（严格剔除现金未入账小费干扰）。"""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.8, 5.5), gridspec_kw={"width_ratios": [1.15, 1.0]})

    # 左图：0% ~ 40% 小费率分布直方图（以含税/附加费的小费前总账单为分母，1% 桶宽）
    ax1.bar(hist_df["tip_pct_bin"], hist_df["pct_of_card"], width=0.88, color="#3B82F6", alpha=0.9)
    for target in [0, 15, 20, 25, 30]:
        sub = hist_df[hist_df["tip_pct_bin"] == target]
        if not sub.empty:
            y = float(sub["pct_of_card"].iloc[0])
            ax1.text(target, y + 0.7, f"{target}%\n({y:.1f}%)", ha="center", fontsize=7.9, color="#1E293B")
    ax1.set_xlim(-1, 40)
    ax1.set_ylim(0, hist_df["pct_of_card"].max() * 1.18)
    ax1.set_xlabel("小费占小费前总账单比例：tip / (total - tip)（每 1% 一档）")
    ax1.set_ylabel("占刷卡订单比例 (%)")
    ax1.set_title("刷卡单小费率分布（对齐车载屏幕 20%/25%/30% 预设档）", fontweight="bold", pad=10, fontsize=10.5)
    ax1.grid(axis="x", visible=False)

    # 右图：不同业务维度的中位数小费率与零小费率
    d = dim_df.iloc[::-1].copy()
    colors = [COLOR_PRIMARY if "费率" in g else (COLOR_SECONDARY if "时段" in g else COLOR_ACCENT) for g in d["group_type"]]
    bars = ax2.barh(d["label"], d["median_tip_rate"] * 100, color=colors, height=0.65)
    for bar, (_, row) in zip(bars, d.iterrows()):
        ax2.text(
            row["median_tip_rate"] * 100 + 0.4,
            bar.get_y() + bar.get_height() / 2,
            f"中位 {row['median_tip_rate'] * 100:.1f}% | 零小费 {row['zero_tip_pct']:.1f}%",
            va="center",
            fontsize=8.1,
            color="#1E293B",
        )
    ax2.set_xlim(0, 38)
    ax2.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
    ax2.set_xlabel("小费率中位数（%）")
    ax2.set_title("不同费率 / 区域 / 时段的小费率对比（刷卡单）", fontweight="bold", pad=10)
    ax2.grid(axis="y", visible=False)

    fig.suptitle(
        "图 6  刷卡订单小费行为分析（n = 7,036,772，已剔除未记录小费的现金单）",
        fontsize=13,
        fontweight="bold",
        y=0.98,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(FIG_DIR / "fig6_tip_analysis.png")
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
    # 3. 图 3：一周 7×24 小时热力图
    # ------------------------------------------------------------
    dow_hour_df = con.execute("""
        SELECT
            pickup_dow,
            pickup_hour,
            COUNT(*) AS trips,
            ROUND(AVG(avg_speed_mph), 2) AS avg_speed_mph
        FROM trips
        GROUP BY pickup_dow, pickup_hour
        ORDER BY pickup_dow, pickup_hour;
    """).fetchdf()
    dow_hour_df.to_csv(TABLE_DIR / "analysis_dow_hour.csv", index=False)
    plot_fig3_dow_hour_heatmap(dow_hour_df)
    print("[已生成] fig3_dow_hour_heatmap.png")

    # ------------------------------------------------------------
    # 4. 图 4：Top 15 热门上车区域 + Top 12 热门 OD 路线
    # ------------------------------------------------------------
    top_pu = con.execute("""
        SELECT
            PULocationID,
            pu_borough,
            pu_zone,
            pu_zone || ' (' || pu_borough || ')' AS zone_label,
            COUNT(*) AS trips,
            ROUND(COUNT(*) * 100.0 / (SELECT COUNT(*) FROM trips), 2) AS pct,
            ROUND(AVG(total_amount), 2) AS avg_total,
            ROUND(AVG(trip_distance), 2) AS avg_dist
        FROM trips
        GROUP BY PULocationID, pu_borough, pu_zone
        ORDER BY trips DESC
        LIMIT 15;
    """).fetchdf()
    top_pu.to_csv(TABLE_DIR / "analysis_top15_pickup_zones.csv", index=False)

    top_od = con.execute("""
        SELECT
            pu_zone,
            do_zone,
            pu_zone || ' → ' || do_zone AS od_label,
            COUNT(*) AS trips,
            ROUND(AVG(trip_distance), 2) AS avg_dist,
            ROUND(AVG(duration_min), 1) AS avg_dur,
            ROUND(AVG(total_amount), 2) AS avg_total
        FROM trips
        GROUP BY pu_zone, do_zone
        ORDER BY trips DESC
        LIMIT 12;
    """).fetchdf()
    top_od.to_csv(TABLE_DIR / "analysis_top12_od_routes.csv", index=False)
    plot_fig4_top_zones_od(top_pu, top_od)
    print("[已生成] fig4_top_zones_od.png")

    # ------------------------------------------------------------
    # 5. 图 5：不同距离段的订单分布与单位效率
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
    plot_fig5_distance_economics(dist_df)
    print("[已生成] fig5_distance_economics.png")

    # ------------------------------------------------------------
    # 6. 图 6：刷卡单小费率分布与多维对比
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
    plot_fig6_tip_analysis(tip_hist, tip_dim)
    print("[已生成] fig6_tip_analysis.png")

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
    print(f"\n[全部完成] 6 张图与 7 张 CSV 汇总表已输出，总耗时: {elapsed:.2f} 秒")


if __name__ == "__main__":
    main()
