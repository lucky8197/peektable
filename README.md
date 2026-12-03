# peektable

[English](README.en.md) | 中文

**800 MB 的 CSV，双击到能看，0.35 秒。**

Excel 和 WPS 一百万行就卡，超过单表上限直接打不开。pandas 读得动，但你还得自己写代码翻页。

拖进去就能看，滚轮翻页，几千万行不卡。中文 CSV 是 GBK 的也认得出。

![peektable](docs/screenshot.png)

## 性能

测试环境 Windows 10 / 16 GB 内存 / DuckDB 2.0.1。

| 文件 | 大小 | 打开 | 首屏 |
|---|---|---|---|
| CSV | 800 MB / 1280 万行 | 0.35 s | 0.14 s |
| xlsx | 225 MB / 400 万行 | 0.30 s | 0.05 s |
| xls | 57 MB / 52 万行 | 1.5 s | 0.01 s |
| GBK 编码 CSV | 814 MB / 1040 万行 | 8.5 s | 0.22 s |

翻页 60 ms，搜索 140 ms。打开 800 MB 的 CSV 内存占用峰值 171 MB。

.xls 是这里最慢的格式：958 MB 那种极端文件要 16 秒。旧版二进制格式没有索引，
必须整份解析，[实测数据见技术说明](docs/技术说明.md)。

## 安装

需要 Python 3.10 以上。

```bash
pip install -r requirements.txt
python -m peektable 你的文件.csv
```

Windows 也可以直接用打包好的 exe，不用装 Python：

从 [Releases](https://github.com/lucky8197/peektable/releases) 下载
`peektable-win64.zip`，解压后运行 `peektable.exe`。

## 支持的文件格式

- `.csv` `.tsv`
- `.xlsx` `.xlsm`（多个工作表可切换）
- `.xls`
- `.json` `.jsonl` `.ndjson`
- `.parquet`

文件拖进窗口也行，不用点「打开文件」。

## 操作

| 想做什么 | 怎么做 |
|---|---|
| 翻页 | 滚轮、PgUp / PgDn |
| 跳到某一行 | 右上角「跳到行」 |
| 按列排序 | 点表头 |
| 搜索所有列 | Ctrl+F |
| 筛选 | 工具栏「筛选」，可叠加多个条件 |
| 复制 | 选中后 Ctrl+C，只按 Ctrl+C 复制整页 |
| 全选本页 | Ctrl+A |
| 重新载入 | F5（文件被外部改过时会提示） |
| 调每页行数 | 查看 → 每页行数 |
| 列宽自适应 | 双击列分隔线 |

筛选条件会显示成一排标签，每个都能单独删掉。

## 命令行

不想开窗口的时候：

```bash
python -m peektable info 文件.csv    # 编码、行数、列名
python -m peektable head 文件.csv    # 前几行
python -m peektable tail 文件.csv    # 末尾几行
python -m peektable find 文件.csv 关键字
```

## 开发

```bash
python run_tests.py        # 跑测试
python run_tests.py -k 筛选  # 只跑匹配的
```

测试会把配置重定向到临时目录，不会动你本机的设置。

实现细节和全部性能数据在 [docs/技术说明.md](docs/技术说明.md)。

## 许可

MIT
