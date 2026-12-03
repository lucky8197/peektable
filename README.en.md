# peektable

English | [中文](README.md)

**An 800 MB CSV opens in 0.35 s, from double-click to readable.**

Excel and WPS choke at a million rows, and refuse to open anything past the sheet limit. pandas can read the file, but then you still have to write code to page through it.

Drop the file in and it shows up. Scroll to move. Tens of millions of rows stay smooth. Chinese CSVs exported from Excel are GBK — it detects that too.

![peektable](docs/screenshot.png)

## Performance

Measured on Windows 10, 16 GB RAM, DuckDB 2.0.1.

| File | Size | Open | First screen |
|---|---|---|---|
| CSV | 800 MB / 12.8M rows | 0.35 s | 0.14 s |
| xlsx | 225 MB / 4M rows | 0.30 s | 0.05 s |
| xls | 57 MB / 520k rows | 1.5 s | 0.01 s |
| GBK CSV | 814 MB / 10.4M rows | 8.5 s | 0.22 s |

Paging takes 60 ms, search 140 ms. Opening the 800 MB CSV peaks at 171 MB of memory.

.xls is the slowest format here: an extreme 958 MB file takes 16 s. The legacy binary format has no index, so the whole thing has to be parsed. [Details in the technical notes](docs/技术说明.md).

## Install

Requires Python 3.10 or newer.

```bash
pip install -r requirements.txt
python -m peektable your-file.csv
```

On Windows you can skip Python entirely: download `peektable-win64.zip` from
[Releases](https://github.com/lucky8197/peektable/releases), unzip, run `peektable.exe`.

## Supported formats

- `.csv` `.tsv`
- `.xlsx` `.xlsm` (multiple sheets, switchable)
- `.xls`
- `.json` `.jsonl` `.ndjson`
- `.parquet`

Dragging a file onto the window works too — no need to click "Open".

## Controls

| Action | How |
|---|---|
| Page | Wheel, PgUp / PgDn |
| Go to a row | "Jump to row" in the toolbar |
| Sort by column | Click the header |
| Search all columns | Ctrl+F |
| Filter | Toolbar "Filter" — stack multiple conditions |
| Copy | Select and Ctrl+C; plain Ctrl+C copies the whole page |
| Select the page | Ctrl+A |
| Reload | F5 (prompts if the file changed on disk) |
| Rows per page | View → Rows per page |
| Fit column width | Double-click the column divider |

Active filters show up as a row of chips, each removable on its own.

## Command line

When you don't want a window:

```bash
python -m peektable info file.csv    # encoding, row count, columns
python -m peektable head file.csv    # first rows
python -m peektable tail file.csv    # last rows
python -m peektable find file.csv keyword
```

## Development

```bash
python run_tests.py        # run the suite
python run_tests.py -k filter  # only matching tests
```

Tests redirect settings to a temp directory, so your local config is left alone.

Implementation notes and the full benchmark data are in
[docs/技术说明.md](docs/技术说明.md) (Chinese).

## License

MIT
