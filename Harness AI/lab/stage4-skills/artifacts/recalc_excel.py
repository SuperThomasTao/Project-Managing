#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Excel COM 公式重算器：重算工作簿并抽样检查公式错误。"""

import argparse
import sys
from pathlib import Path

import pythoncom
import win32com.client

ERROR_TEXTS = {
    "#DIV/0!",
    "#N/A",
    "#VALUE!",
    "#REF!",
    "#NAME?",
    "#NULL!",
    "#NUM!",
}


def is_error_text(text):
    if text in ERROR_TEXTS:
        return True
    return text.startswith("#") and (text.endswith("!") or text.endswith("?"))


def scan_workbook(workbook, sample_size):
    samples = []
    scanned = 0
    skipped = 0

    for ws in workbook.Worksheets:
        try:
            used = ws.UsedRange
            rows = int(used.Rows.Count)
            cols = int(used.Columns.Count)
        except Exception:
            skipped += 1
            continue

        total = rows * cols
        if total <= 0:
            continue

        if total <= sample_size:
            indices = range(total)
        elif sample_size <= 1:
            indices = [0]
        else:
            step = (total - 1) / (sample_size - 1)
            indices = sorted({int(round(i * step)) for i in range(sample_size)})

        sheet_name = str(ws.Name)
        for idx in indices:
            row = idx // cols + 1
            col = idx % cols + 1
            try:
                cell = used.Cells(row, col)
                text = str(cell.Text)
                address = str(cell.Address)
            except Exception:
                skipped += 1
                continue

            scanned += 1
            if is_error_text(text):
                samples.append((sheet_name, address, text))

    return samples, skipped, scanned


def print_report(file_path, dry_run, samples, skipped, scanned, quiet):
    if not quiet:
        print(f"[recalc] 文件: {file_path}")
        print(f"[recalc] 模式: {'dry-run，不保存' if dry_run else '重算后保存'}")
        print(f"[recalc] 抽样: 成功读取 {scanned} 格，单格失败跳过 {skipped} 格")

    if samples:
        print(f"[recalc] 错误样本 ({len(samples)}):")
        for sheet, address, text in samples:
            print(f"  {sheet}!{address} -> {text}")
    elif not quiet:
        print("[recalc] 抽样未发现公式错误")


def main():
    parser = argparse.ArgumentParser(description="Excel COM 公式重算与抽样校验")
    parser.add_argument("--file", required=True, help="要重算的 xlsx/xlsm 文件路径")
    parser.add_argument("--dry-run", action="store_true", help="只重算和校验，不保存")
    parser.add_argument("--quiet", action="store_true", help="只输出错误样本")
    parser.add_argument("--sample", type=int, default=200, help="抽样格数，默认 200")
    args = parser.parse_args()

    if args.sample < 1:
        parser.error("--sample 必须 >= 1")

    file_path = Path(args.file).expanduser().resolve()
    if not file_path.exists():
        print(f"[recalc] 文件不存在: {file_path}", file=sys.stderr)
        return 2
    if not file_path.is_file():
        print(f"[recalc] 不是文件: {file_path}", file=sys.stderr)
        return 2

    pythoncom.CoInitialize()
    excel = None
    workbook = None
    exit_code = 2
    samples = []
    skipped = 0
    scanned = 0

    try:
        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False

        workbook = excel.Workbooks.Open(str(file_path))

        try:
            excel.CalculateFullRebuild()
        except Exception:
            excel.CalculateFull()

        samples, skipped, scanned = scan_workbook(workbook, args.sample)
        exit_code = 1 if samples else 0

        if not args.dry_run:
            workbook.Save()
    except Exception as exc:
        print(f"[recalc] 致命错误: {exc}", file=sys.stderr)
        exit_code = 2
    finally:
        if workbook is not None:
            try:
                workbook.Close(SaveChanges=False)
            except Exception:
                pass
        if excel is not None:
            try:
                excel.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()

    print_report(file_path, args.dry_run, samples, skipped, scanned, args.quiet)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
