"""下载 NYC TLC Yellow Taxi 公开数据（Parquet）及区域字典表（CSV）。

默认下载 2024 年 1 月至 6 月的黄色出租车行程数据，以及 taxi_zone_lookup.csv。
支持断点续传（保留 .part 文件）、失败自动重试与实时进度显示。

用法示例：
    python3 src/00_download_data.py
    python3 src/00_download_data.py --months 2024-01 2024-02 2024-03
"""

import argparse
from pathlib import Path
import time
import urllib.error
import urllib.request

BASE_TRIP_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_{month}.parquet"
ZONE_LOOKUP_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv"

DEFAULT_MONTHS = [
    "2024-01",
    "2024-02",
    "2024-03",
    "2024-04",
    "2024-05",
    "2024-06",
]

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
CHUNK_SIZE = 128 * 1024  # 128 KB
MAX_ZERO_PROGRESS_RETRIES = 8
MAX_TOTAL_ATTEMPTS = 40


def download_file(url: str, dest: Path) -> None:
    """支持断点续传和重试的文件下载；若目标文件已存在且非空则跳过。"""
    if dest.exists() and dest.stat().st_size > 0:
        size_mb = dest.stat().st_size / (1024 * 1024)
        print(f"[跳过] {dest.name} 已存在 ({size_mb:.2f} MB)")
        return

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")

    zero_progress_count = 0
    for attempt in range(1, MAX_TOTAL_ATTEMPTS + 1):
        start_bytes = tmp_path.stat().st_size if tmp_path.exists() else 0
        downloaded = start_bytes
        headers = {"User-Agent": "Mozilla/5.0"}
        if downloaded > 0:
            headers["Range"] = f"bytes={downloaded}-"
            print(f"[续传 #{attempt}] {dest.name}（已有 {downloaded / (1024 * 1024):.2f} MB）", flush=True)
        else:
            print(f"[下载 #{attempt}] {url} -> {dest.name}", flush=True)

        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                status = getattr(resp, "status", 200)
                if downloaded > 0 and status == 200:
                    # 服务端不支持 Range 时重新覆盖下载
                    downloaded = 0
                    start_bytes = 0
                    mode = "wb"
                else:
                    mode = "ab" if downloaded > 0 else "wb"

                content_length = resp.headers.get("Content-Length")
                total_size = (
                    downloaded + int(content_length) if content_length and content_length.isdigit() else None
                )

                last_log = time.time()
                with open(tmp_path, mode) as f:
                    while True:
                        chunk = resp.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        now = time.time()
                        if now - last_log >= 5:
                            dl_mb = downloaded / (1024 * 1024)
                            if total_size:
                                total_mb = total_size / (1024 * 1024)
                                pct = downloaded / total_size * 100
                                print(f"  进度: {dl_mb:.2f} / {total_mb:.2f} MB ({pct:.1f}%)", flush=True)
                            else:
                                print(f"  已下载: {dl_mb:.2f} MB", flush=True)
                            last_log = now

                if total_size is not None and downloaded < total_size:
                    raise IOError(f"下载不完整: {downloaded} / {total_size} bytes")

            tmp_path.replace(dest)
            size_mb = dest.stat().st_size / (1024 * 1024)
            print(f"[完成] {dest.name} ({size_mb:.2f} MB)", flush=True)
            return

        except (urllib.error.URLError, TimeoutError, IOError, OSError) as exc:
            gained_mb = (downloaded - start_bytes) / (1024 * 1024)
            if gained_mb > 0.2:
                zero_progress_count = 0
            else:
                zero_progress_count += 1
            print(
                f"[警告] {dest.name} 第 {attempt} 次中断（本次 +{gained_mb:.2f} MB，"
                f"连续无进展 {zero_progress_count}/{MAX_ZERO_PROGRESS_RETRIES}）: {exc}",
                flush=True,
            )
            if zero_progress_count >= MAX_ZERO_PROGRESS_RETRIES or attempt == MAX_TOTAL_ATTEMPTS:
                raise RuntimeError(f"{dest.name} 多次重试后仍下载失败") from exc
            time.sleep(min(2 * zero_progress_count + 1, 10))


def main() -> None:
    parser = argparse.ArgumentParser(description="下载 NYC TLC Yellow Taxi 公开数据")
    parser.add_argument(
        "--months",
        nargs="+",
        default=DEFAULT_MONTHS,
        help="要下载的月份列表（格式 YYYY-MM），默认 2024-01 到 2024-06",
    )
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    download_file(ZONE_LOOKUP_URL, RAW_DIR / "taxi_zone_lookup.csv")

    for month in args.months:
        url = BASE_TRIP_URL.format(month=month)
        download_file(url, RAW_DIR / f"yellow_tripdata_{month}.parquet")

    print("\n全部下载任务已完成。")


if __name__ == "__main__":
    main()
