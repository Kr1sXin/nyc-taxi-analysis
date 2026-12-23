"""原始数据只读探查脚本（Profiling / 体检报告）。

使用 DuckDB 直接扫描 data/raw/yellow_tripdata_*.parquet，统计：
1. 各月文件行数与总行数
2. 各字段空值数量与占比
3. 关键数值字段的最小值、分位数（P1/P50/P99/P99.9）与最大值
4. 典型潜在脏数据规则的命中行数（仅统计，不修改任何原始数据）
5. 枚举字段分布（payment_type, RatecodeID, VendorID, passenger_count）
6. 区域 ID 与 taxi_zone_lookup.csv 的匹配情况
7. 完全重复行统计
"""

from pathlib import Path
import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
TABLE_DIR = PROJECT_ROOT / "outputs" / "tables"

TRIPS_GLOB = str(RAW_DIR / "yellow_tripdata_*.parquet")
ZONE_CSV = str(RAW_DIR / "taxi_zone_lookup.csv")


def main() -> None:
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()

    # 注册视图，后续所有探查 SQL 都基于这两个只读视图
    con.execute(f"""
        CREATE VIEW raw_trips AS
        SELECT * FROM read_parquet('{TRIPS_GLOB}', filename = true);
    """)
    con.execute(f"""
        CREATE VIEW zones AS
        SELECT * FROM read_csv_auto('{ZONE_CSV}');
    """)

    # 1. 各文件行数与总行数
    print("=" * 70)
    print("1. 文件与行数概览")
    print("=" * 70)
    file_counts = con.execute("""
        SELECT
            regexp_extract(filename, '([^/\\\\]+)$', 1) AS file_name,
            COUNT(*) AS row_count,
            MIN(tpep_pickup_datetime) AS min_pickup,
            MAX(tpep_pickup_datetime) AS max_pickup
        FROM raw_trips
        GROUP BY filename
        ORDER BY file_name;
    """).fetchdf()
    total_rows = int(file_counts["row_count"].sum())
    print(file_counts.to_string(index=False))
    print(f"\n总行数: {total_rows:,}")

    # 2. 各字段空值统计
    print("\n" + "=" * 70)
    print("2. 字段空值统计")
    print("=" * 70)
    cols_df = con.execute("DESCRIBE SELECT * EXCLUDE (filename) FROM raw_trips").fetchdf()
    null_exprs = [
        f"SUM(CASE WHEN \"{c}\" IS NULL THEN 1 ELSE 0 END) AS \"{c}\""
        for c in cols_df["column_name"]
    ]
    null_counts = con.execute(f"SELECT {', '.join(null_exprs)} FROM raw_trips").fetchdf().T
    null_counts.columns = ["null_count"]
    null_counts["null_pct"] = (null_counts["null_count"] / total_rows * 100).round(3)
    print(null_counts[null_counts["null_count"] > 0].to_string())
    if (null_counts["null_count"] == 0).all():
        print("无任何空值。")
    else:
        zero_null_cols = list(null_counts[null_counts["null_count"] == 0].index)
        print(f"\n无空值字段 ({len(zero_null_cols)} 个): {', '.join(zero_null_cols)}")

    # 3. 关键数值字段分布（最小值、分位数、最大值）
    print("\n" + "=" * 70)
    print("3. 关键数值字段分布（包含派生字段：时长分钟、平均时速英里/小时）")
    print("=" * 70)
    numeric_queries = [
        ("passenger_count", "passenger_count"),
        ("trip_distance (mi)", "trip_distance"),
        ("duration_min", "date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) / 60.0"),
        ("fare_amount ($)", "fare_amount"),
        ("tip_amount ($)", "tip_amount"),
        ("tolls_amount ($)", "tolls_amount"),
        ("total_amount ($)", "total_amount"),
        (
            "avg_speed (mph)",
            "CASE WHEN date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) > 0 "
            "THEN trip_distance / (date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) / 3600.0) END",
        ),
    ]
    dist_rows = []
    for label, expr in numeric_queries:
        row = con.execute(f"""
            SELECT
                '{label}' AS metric,
                MIN({expr}) AS min_val,
                quantile_cont({expr}, 0.001) AS p0_1,
                quantile_cont({expr}, 0.01) AS p1,
                quantile_cont({expr}, 0.50) AS p50,
                quantile_cont({expr}, 0.99) AS p99,
                quantile_cont({expr}, 0.999) AS p99_9,
                MAX({expr}) AS max_val
            FROM raw_trips
            WHERE {expr} IS NOT NULL;
        """).fetchdf()
        dist_rows.append(row)
    dist_df = pd.concat(dist_rows, ignore_index=True)
    pd.set_option("display.max_columns", 20)
    pd.set_option("display.width", 140)
    print(dist_df.round(2).to_string(index=False))

    # 4. 潜在脏数据命中统计（每条独立统计，允许交叉重叠）
    print("\n" + "=" * 70)
    print("4. 潜在异常 / 脏数据规则命中统计（单条独立统计，行间可重叠）")
    print("=" * 70)
    anomaly_df = con.execute(f"""
        WITH base AS (
            SELECT
                *,
                date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) / 60.0 AS dur_min,
                CASE
                    WHEN date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) > 0
                    THEN trip_distance / (date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) / 3600.0)
                END AS speed_mph
            FROM raw_trips
        ),
        checks AS (
            SELECT '时间越界 (不在 2024-01-01 ~ 2024-04-01)' AS rule_name,
                   SUM(CASE WHEN tpep_pickup_datetime < TIMESTAMP '2024-01-01'
                              OR tpep_pickup_datetime >= TIMESTAMP '2024-04-01' THEN 1 ELSE 0 END) AS hit_rows
            FROM base
            UNION ALL
            SELECT '时长 <= 0 分钟 (起止倒挂或相等)',
                   SUM(CASE WHEN dur_min <= 0 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '时长 > 180 分钟 (超 3 小时)',
                   SUM(CASE WHEN dur_min > 180 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '时长 < 1 分钟 (超短行程)',
                   SUM(CASE WHEN dur_min > 0 AND dur_min < 1 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '乘客数为空 (NULL)',
                   SUM(CASE WHEN passenger_count IS NULL THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '乘客数 = 0',
                   SUM(CASE WHEN passenger_count = 0 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '乘客数 > 6',
                   SUM(CASE WHEN passenger_count > 6 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '距离 <= 0 英里',
                   SUM(CASE WHEN trip_distance <= 0 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '距离 > 100 英里',
                   SUM(CASE WHEN trip_distance > 100 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '平均时速 > 80 mph (~129 km/h)',
                   SUM(CASE WHEN speed_mph > 80 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '基础车费 fare_amount <= 0',
                   SUM(CASE WHEN fare_amount <= 0 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '基础车费 fare_amount > 500',
                   SUM(CASE WHEN fare_amount > 500 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '总金额 total_amount <= 0',
                   SUM(CASE WHEN total_amount <= 0 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '小费 tip_amount < 0',
                   SUM(CASE WHEN tip_amount < 0 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '上车区 ID 为 Unknown(264/265) 或不在字典中',
                   SUM(CASE WHEN PULocationID IS NULL OR PULocationID IN (264, 265)
                              OR PULocationID NOT IN (SELECT LocationID FROM zones) THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '下车区 ID 为 Unknown(264/265) 或不在字典中',
                   SUM(CASE WHEN DOLocationID IS NULL OR DOLocationID IN (264, 265)
                              OR DOLocationID NOT IN (SELECT LocationID FROM zones) THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '现金单 (payment_type=2) 但小费 > 0',
                   SUM(CASE WHEN payment_type = 2 AND tip_amount > 0 THEN 1 ELSE 0 END) FROM base
            UNION ALL
            SELECT '刷卡单 (payment_type=1) 但小费 = 0',
                   SUM(CASE WHEN payment_type = 1 AND tip_amount = 0 THEN 1 ELSE 0 END) FROM base
        )
        SELECT rule_name, hit_rows, ROUND(hit_rows * 100.0 / {total_rows}, 3) AS pct
        FROM checks;
    """).fetchdf()
    print(anomaly_df.to_string(index=False))

    # 5. 枚举字段分布
    for col in ["payment_type", "RatecodeID", "VendorID", "passenger_count"]:
        print("\n" + "=" * 70)
        print(f"5. 枚举分布: {col}")
        print("=" * 70)
        df = con.execute(f"""
            SELECT
                {col},
                COUNT(*) AS cnt,
                ROUND(COUNT(*) * 100.0 / {total_rows}, 3) AS pct
            FROM raw_trips
            GROUP BY {col}
            ORDER BY cnt DESC;
        """).fetchdf()
        print(df.to_string(index=False))

    # 6. NULL 行与 payment_type 的关系核查（为什么恰好 5 个字段都是 751,962 个 NULL？）
    print("\n" + "=" * 70)
    print("6. 空值行特征核查（passenger_count IS NULL 对应的 payment_type 分布）")
    print("=" * 70)
    null_pt_df = con.execute("""
        SELECT payment_type, COUNT(*) AS cnt
        FROM raw_trips
        WHERE passenger_count IS NULL
        GROUP BY payment_type
        ORDER BY cnt DESC;
    """).fetchdf()
    print(null_pt_df.to_string(index=False))

    # 7. 完全重复行检查
    print("\n" + "=" * 70)
    print("7. 完全重复行检查（排除 filename 后全部 19 列一致）")
    print("=" * 70)
    distinct_rows = con.execute("""
        SELECT COUNT(*) FROM (SELECT DISTINCT * EXCLUDE (filename) FROM raw_trips);
    """).fetchone()[0]
    dup_rows = total_rows - distinct_rows
    print(f"唯一行数: {distinct_rows:,} | 完全重复多余行数: {dup_rows:,} ({dup_rows / total_rows * 100:.4f}%)")

    # 保存汇总 CSV 方便报告引用
    anomaly_df.to_csv(TABLE_DIR / "raw_profile_anomalies.csv", index=False)
    dist_df.round(4).to_csv(TABLE_DIR / "raw_profile_distributions.csv", index=False)
    print(f"\n[已保存] {TABLE_DIR / 'raw_profile_anomalies.csv'}")
    print(f"[已保存] {TABLE_DIR / 'raw_profile_distributions.csv'}")


if __name__ == "__main__":
    main()
