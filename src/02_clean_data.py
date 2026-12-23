"""数据清洗与特征衍生脚本（方案 A：严格口径，剔除 Flex Fare 结构性缺失渠道）。

输入：
    - data/raw/yellow_tripdata_*.parquet
    - data/raw/taxi_zone_lookup.csv

输出：
    - data/processed/yellow_tripdata_2024q1_cleaned.parquet
    - outputs/tables/cleaning_funnel.csv        （逐条清洗漏斗统计）
    - outputs/tables/cleaned_sanity_check.csv   （清洗后边界与完整性校验）

说明：
    基于 01_profile_raw.py 的实测体检结果，执行 9 步有序清洗规则，
    每一步记录剔除行数与占比，最后关联区域字典表并衍生常用分析字段。
"""

from pathlib import Path
import time
import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
TABLE_DIR = PROJECT_ROOT / "outputs" / "tables"

TRIPS_GLOB = str(RAW_DIR / "yellow_tripdata_*.parquet")
ZONE_CSV = str(RAW_DIR / "taxi_zone_lookup.csv")
OUTPUT_PARQUET = PROCESSED_DIR / "yellow_tripdata_2024q1_cleaned.parquet"


def main() -> None:
    t0 = time.perf_counter()
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    TABLE_DIR.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect()

    # 注册字典表视图（排除 Unknown 占位行 264/265，用于后续合法区域校验与关联）
    con.execute(f"""
        CREATE TEMP VIEW valid_zones AS
        SELECT LocationID, Borough, Zone, service_zone
        FROM read_csv_auto('{ZONE_CSV}')
        WHERE LocationID NOT IN (264, 265);
    """)

    # 记录原始总行数
    raw_count = con.execute(f"SELECT COUNT(*) FROM read_parquet('{TRIPS_GLOB}');").fetchone()[0]
    funnel_records = [
        {
            "step": 0,
            "rule_name": "原始数据（2024-01 ~ 2024-03）",
            "rows_before": raw_count,
            "rows_dropped": 0,
            "rows_after": raw_count,
            "step_drop_pct": 0.0,
            "cum_retain_pct": 100.0,
        }
    ]

    # 步骤 1：完全去重（19 列全一致），并预计算时长和平均时速
    con.execute(f"""
        CREATE TEMP TABLE step_0 AS
        SELECT DISTINCT *
        FROM read_parquet('{TRIPS_GLOB}');
    """)
    prev_count = raw_count
    cur_count = con.execute("SELECT COUNT(*) FROM step_0;").fetchone()[0]
    dropped = prev_count - cur_count
    funnel_records.append(
        {
            "step": 1,
            "rule_name": "完全去重（19 列全一致）",
            "rows_before": prev_count,
            "rows_dropped": dropped,
            "rows_after": cur_count,
            "step_drop_pct": round(dropped / raw_count * 100, 4),
            "cum_retain_pct": round(cur_count / raw_count * 100, 4),
        }
    )
    prev_count = cur_count

    # 给表补充派生指标，方便后续规则过滤
    con.execute("""
        CREATE TEMP TABLE working AS
        SELECT
            *,
            date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) / 60.0 AS duration_min,
            CASE
                WHEN date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) > 0
                THEN trip_distance / (date_diff('second', tpep_pickup_datetime, tpep_dropoff_datetime) / 3600.0)
                ELSE NULL
            END AS avg_speed_mph
        FROM step_0;
        DROP TABLE step_0;
    """)

    # 步骤 2 ~ 9：依次执行业务与数据质量过滤规则
    # 注意：顺序会影响每一步“边际剔除数”（若某行同时违反多条，归入最早命中的规则）
    rules = [
        (
            2,
            "剔除灵活计价渠道（payment_type = 0，5 列全空且 13.5% 零距离）",
            "payment_type <> 0",
        ),
        (
            3,
            "时间窗过滤（2024-01-01 <= pickup < 2024-04-01）",
            "tpep_pickup_datetime >= TIMESTAMP '2024-01-01' AND tpep_pickup_datetime < TIMESTAMP '2024-04-01'",
        ),
        (
            4,
            "乘客数合法（1 <= passenger_count <= 6）",
            "passenger_count IS NOT NULL AND passenger_count BETWEEN 1 AND 6",
        ),
        (
            5,
            "行程时长合法（1 <= duration_min <= 180 分钟）",
            "duration_min BETWEEN 1 AND 180",
        ),
        (
            6,
            "行驶距离合法（0 < trip_distance <= 100 英里）",
            "trip_distance > 0 AND trip_distance <= 100",
        ),
        (
            7,
            "平均时速合理（avg_speed_mph <= 80 mph）",
            "avg_speed_mph IS NOT NULL AND avg_speed_mph <= 80",
        ),
        (
            8,
            "金额合法（0 < fare <= 500, total > 0, tip >= 0）",
            "fare_amount > 0 AND fare_amount <= 500 AND total_amount > 0 AND tip_amount >= 0",
        ),
        (
            9,
            "上下车区域 ID 有效（非 Unknown 264/265 且存在于字典表）",
            "PULocationID IN (SELECT LocationID FROM valid_zones) "
            "AND DOLocationID IN (SELECT LocationID FROM valid_zones)",
        ),
    ]

    for step_no, rule_name, condition in rules:
        con.execute(f"DELETE FROM working WHERE NOT ({condition});")
        cur_count = con.execute("SELECT COUNT(*) FROM working;").fetchone()[0]
        dropped = prev_count - cur_count
        funnel_records.append(
            {
                "step": step_no,
                "rule_name": rule_name,
                "rows_before": prev_count,
                "rows_dropped": dropped,
                "rows_after": cur_count,
                "step_drop_pct": round(dropped / raw_count * 100, 4),
                "cum_retain_pct": round(cur_count / raw_count * 100, 4),
            }
        )
        prev_count = cur_count

    funnel_df = pd.DataFrame(funnel_records)
    print("=" * 95)
    print("清洗漏斗统计表（step_drop_pct 与 cum_retain_pct 均以原始总行数为分母）")
    print("=" * 95)
    print(funnel_df.to_string(index=False))

    # 关联区域字典表 + 衍生分析字段，并写出为 ZSTD 压缩的 Parquet
    con.execute(f"""
        COPY (
            SELECT
                w.VendorID,
                w.tpep_pickup_datetime,
                w.tpep_dropoff_datetime,
                CAST(w.tpep_pickup_datetime AS DATE) AS pickup_date,
                CAST(EXTRACT(HOUR FROM w.tpep_pickup_datetime) AS INTEGER) AS pickup_hour,
                CAST(EXTRACT(ISODOW FROM w.tpep_pickup_datetime) AS INTEGER) AS pickup_dow,
                EXTRACT(ISODOW FROM w.tpep_pickup_datetime) IN (6, 7) AS is_weekend,
                w.passenger_count,
                w.trip_distance,
                w.duration_min,
                w.avg_speed_mph,
                w.RatecodeID,
                w.store_and_fwd_flag,
                w.PULocationID,
                pu.Borough AS pu_borough,
                pu.Zone AS pu_zone,
                pu.service_zone AS pu_service_zone,
                w.DOLocationID,
                dz.Borough AS do_borough,
                dz.Zone AS do_zone,
                dz.service_zone AS do_service_zone,
                w.payment_type,
                w.fare_amount,
                w.extra,
                w.mta_tax,
                w.tip_amount,
                w.tolls_amount,
                w.improvement_surcharge,
                w.congestion_surcharge,
                w.Airport_fee,
                w.total_amount,
                w.fare_amount / w.trip_distance AS fare_per_mile,
                w.total_amount / w.duration_min AS revenue_per_min,
                -- 仅对刷卡订单计算小费率，避免现金未入账小费(0)拉低均值
                CASE
                    WHEN w.payment_type = 1 THEN w.tip_amount / w.fare_amount
                    ELSE NULL
                END AS tip_rate
            FROM working w
            INNER JOIN valid_zones pu ON w.PULocationID = pu.LocationID
            INNER JOIN valid_zones dz ON w.DOLocationID = dz.LocationID
        ) TO '{OUTPUT_PARQUET}' (FORMAT PARQUET, COMPRESSION ZSTD);
    """)

    # 清洗后完整性校验
    sanity_df = con.execute(f"""
        SELECT
            COUNT(*) AS total_rows,
            MIN(tpep_pickup_datetime) AS min_pickup,
            MAX(tpep_pickup_datetime) AS max_pickup,
            MIN(passenger_count) AS min_passenger,
            MAX(passenger_count) AS max_passenger,
            ROUND(MIN(trip_distance), 2) AS min_dist,
            ROUND(MAX(trip_distance), 2) AS max_dist,
            ROUND(MIN(duration_min), 2) AS min_dur,
            ROUND(MAX(duration_min), 2) AS max_dur,
            ROUND(MIN(avg_speed_mph), 2) AS min_speed,
            ROUND(MAX(avg_speed_mph), 2) AS max_speed,
            ROUND(MIN(fare_amount), 2) AS min_fare,
            ROUND(MAX(fare_amount), 2) AS max_fare,
            ROUND(MIN(total_amount), 2) AS min_total,
            ROUND(MIN(tip_amount), 2) AS min_tip,
            SUM(CASE WHEN pu_borough IS NULL OR do_borough IS NULL THEN 1 ELSE 0 END) AS null_zone_rows,
            SUM(CASE WHEN passenger_count IS NULL OR fare_amount IS NULL THEN 1 ELSE 0 END) AS null_core_rows
        FROM '{OUTPUT_PARQUET}';
    """).fetchdf()

    print("\n" + "=" * 95)
    print("清洗后 Parquet 完整性与边界校验")
    print("=" * 95)
    print(sanity_df.T.to_string(header=False))

    # 清洗后支付方式分布
    pt_df = con.execute(f"""
        SELECT
            payment_type,
            COUNT(*) AS cnt,
            ROUND(COUNT(*) * 100.0 / (SELECT COUNT(*) FROM '{OUTPUT_PARQUET}'), 3) AS pct
        FROM '{OUTPUT_PARQUET}'
        GROUP BY payment_type
        ORDER BY cnt DESC;
    """).fetchdf()
    print("\n" + "=" * 95)
    print("清洗后 payment_type 分布")
    print("=" * 95)
    print(pt_df.to_string(index=False))

    # 保存输出表
    funnel_df.to_csv(TABLE_DIR / "cleaning_funnel.csv", index=False)
    sanity_df.to_csv(TABLE_DIR / "cleaned_sanity_check.csv", index=False)

    size_mb = OUTPUT_PARQUET.stat().st_size / (1024 * 1024)
    elapsed = time.perf_counter() - t0
    print(f"\n[完成] 清洗后文件: {OUTPUT_PARQUET} ({size_mb:.2f} MB)")
    print(f"[完成] 清洗漏斗表: {TABLE_DIR / 'cleaning_funnel.csv'}")
    print(f"[耗时] {elapsed:.2f} 秒")


if __name__ == "__main__":
    main()
