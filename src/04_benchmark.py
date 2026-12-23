"""性能对比实验脚本：DuckDB vs Pandas（验证技术选型）。

在同一份清洗后的 2024 Q1 Parquet 数据（837 万行）上，
使用独立子进程分别测算两种引擎完成“读取 + 按小时聚合统计”任务的：
  - 端到端墙钟耗时（秒）
  - 峰值常驻内存 RSS（MB，通过 resource.getrusage 测量）

说明：采用独立子进程测试，避免两个引擎共享内存池影响公平性。
"""

from pathlib import Path
import json
import subprocess
import sys
import time
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLEANED_PARQUET = PROJECT_ROOT / "data" / "processed" / "yellow_tripdata_2024q1_cleaned.parquet"
TABLE_DIR = PROJECT_ROOT / "outputs" / "tables"

DUCKDB_SNIPPET = """
import json, resource, time, duckdb
p = {path!r}
t0 = time.perf_counter()
con = duckdb.connect()
df = con.execute(f'''
    SELECT pickup_hour, is_weekend, COUNT(*) AS trips,
           AVG(avg_speed_mph) AS avg_speed,
           AVG(total_amount) AS avg_total
    FROM '{{p}}'
    GROUP BY pickup_hour, is_weekend
    ORDER BY is_weekend, pickup_hour
''').fetchdf()
elapsed = time.perf_counter() - t0
# macOS 的 ru_maxrss 单位是字节，Linux 是 KB
rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
rss_mb = rss_bytes / (1024 * 1024) if __import__('sys').platform == 'darwin' else rss_bytes / 1024
print(json.dumps({{"engine": "DuckDB (全量 SQL)", "rows": 8370103, "seconds": round(elapsed, 3), "peak_rss_mb": round(rss_mb, 1), "out_rows": len(df)}}))
"""

PANDAS_FULL_SNIPPET = """
import json, resource, time, pandas as pd
p = {path!r}
t0 = time.perf_counter()
df = pd.read_parquet(p, columns=["pickup_hour", "is_weekend", "avg_speed_mph", "total_amount"])
res = (
    df.groupby(["pickup_hour", "is_weekend"], as_index=False)
    .agg(trips=("total_amount", "count"), avg_speed=("avg_speed_mph", "mean"), avg_total=("total_amount", "mean"))
    .sort_values(["is_weekend", "pickup_hour"])
)
elapsed = time.perf_counter() - t0
rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
rss_mb = rss_bytes / (1024 * 1024) if __import__('sys').platform == 'darwin' else rss_bytes / 1024
print(json.dumps({{"engine": "Pandas (仅读 4 列)", "rows": len(df), "seconds": round(elapsed, 3), "peak_rss_mb": round(rss_mb, 1), "out_rows": len(res)}}))
"""

PANDAS_ALL_COLS_SNIPPET = """
import json, resource, time, pandas as pd
p = {path!r}
t0 = time.perf_counter()
df = pd.read_parquet(p)
res = (
    df.groupby(["pickup_hour", "is_weekend"], as_index=False)
    .agg(trips=("total_amount", "count"), avg_speed=("avg_speed_mph", "mean"), avg_total=("total_amount", "mean"))
    .sort_values(["is_weekend", "pickup_hour"])
)
elapsed = time.perf_counter() - t0
rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
rss_mb = rss_bytes / (1024 * 1024) if __import__('sys').platform == 'darwin' else rss_bytes / 1024
print(json.dumps({{"engine": "Pandas (全表 34 列读入)", "rows": len(df), "seconds": round(elapsed, 3), "peak_rss_mb": round(rss_mb, 1), "out_rows": len(res)}}))
"""


def run_child(code: str) -> dict:
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main() -> None:
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    path_str = str(CLEANED_PARQUET)

    results = []
    for name, snippet in [
        ("DuckDB", DUCKDB_SNIPPET),
        ("Pandas 4-col", PANDAS_FULL_SNIPPET),
        ("Pandas 34-col", PANDAS_ALL_COLS_SNIPPET),
    ]:
        print(f"[运行基准] {name} ...")
        row = run_child(snippet.format(path=path_str))
        results.append(row)
        print(f"  -> {row['seconds']:.3f}s | 峰值内存 {row['peak_rss_mb']:.1f} MB")

    bench_df = pd.DataFrame(results)
    base_sec = bench_df.loc[0, "seconds"]
    base_mem = bench_df.loc[0, "peak_rss_mb"]
    bench_df["speedup_vs_duckdb"] = (bench_df["seconds"] / base_sec).round(2)
    bench_df["mem_ratio_vs_duckdb"] = (bench_df["peak_rss_mb"] / base_mem).round(2)

    print("\n" + "=" * 75)
    print("DuckDB vs Pandas 性能对比（837 万行 Parquet 读取 + 分组聚合）")
    print("=" * 75)
    print(bench_df.to_string(index=False))

    out_path = TABLE_DIR / "benchmark_duckdb_vs_pandas.csv"
    bench_df.to_csv(out_path, index=False)
    print(f"\n[已保存] {out_path}")


if __name__ == "__main__":
    main()
