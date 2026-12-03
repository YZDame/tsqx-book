#!/usr/bin/env python3
"""Batch-compile .tsqx files to .asy and .pdf with CSS-like ldgeo themes.

Examples:
  python3 scripts/build_tsqx.py examples/figures/ --theme classic
  python3 scripts/build_tsqx.py examples/figures/theme_demo.tsqx --theme print
  python3 scripts/build_tsqx.py fig.tsqx --theme colormath --standalone --check-png
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LDGEO = REPO_ROOT / "templates" / "tsqx" / "ldgeo.asy"

VALID_THEMES = ("none", "classic", "print", "flexoki", "colormath", "slides")
SCALE_SIZES = {
    "compact": "5.5cm",
    "standard": "7.5cm",
    "wide": "11.5cm",
}

PROJECT_YAML_THEME_RE = re.compile(
    r"""^\s*tsqx_theme\s*:\s*(?:"([A-Za-z0-9_-]+)"|'([A-Za-z0-9_-]+)'|([A-Za-z0-9_-]+))\s*(?:#.*)?$"""
)
PDFINFO_PAGE_SIZE_RE = re.compile(r"Page size:\s*([0-9.]+)\s*x\s*([0-9.]+)\s*pts")


@dataclass
class BuildResult:
    source: Path
    asy_path: Path
    pdf_path: Path | None
    png_path: Path | None
    ok: bool
    theme: str
    message: str = ""
    warnings: tuple[str, ...] = ()


def discover_project_theme(source_path: Path) -> str | None:
    """Walk upward from source_path for .tsqxrc.json or project.yaml theme config."""
    current = source_path.parent if source_path.is_file() else source_path
    current = current.resolve()
    while True:
        rc_path = current / ".tsqxrc.json"
        if rc_path.is_file():
            try:
                data = json.loads(rc_path.read_text(encoding="utf-8"))
                theme = data.get("theme")
                if isinstance(theme, str) and theme in VALID_THEMES:
                    return theme
            except (OSError, ValueError):
                pass
        card_path = current / "project.yaml"
        if card_path.is_file():
            try:
                for line in card_path.read_text(encoding="utf-8").splitlines():
                    match = PROJECT_YAML_THEME_RE.match(line)
                    if match:
                        theme = next((g for g in match.groups() if g is not None), "")
                        if theme in VALID_THEMES:
                            return theme
            except OSError:
                pass
        if current == REPO_ROOT or current.parent == current:
            break
        current = current.parent
    return None


def inline_ldgeo_into_asy(asy_source: str, ldgeo_path: Path, theme: str) -> str:
    """Embed ldgeo.asy definitions into a standalone .asy file so it compiles anywhere."""
    ldgeo_code = ldgeo_path.read_text(encoding="utf-8").strip()
    # Replace the auto-init call so standalone files always activate the chosen theme.
    ldgeo_code = re.sub(
        r"applytheme\(_ldgeo_init_theme\(\)\);",
        f'applytheme("{theme}");',
        ldgeo_code,
    )
    marker = "// --- Begin inlined ldgeo.asy (theme: " + theme + ") ---"
    end_marker = "// --- End inlined ldgeo.asy ---"
    # Insert right after `size(...);` if present, otherwise prepend after settings lines.
    size_match = re.search(r"^size\([^)]*\);\s*$", asy_source, flags=re.MULTILINE)
    block = f"\n{marker}\n{ldgeo_code}\n{end_marker}\n"
    if size_match:
        insert_at = size_match.end()
        return asy_source[:insert_at] + block + asy_source[insert_at:]
    return block + "\n" + asy_source


def inspect_pdf_geometry(pdf_path: Path) -> list[str]:
    """Check rendered PDF bounding box aspect ratio and dimensions via pdfinfo."""
    warnings: list[str] = []
    if shutil.which("pdfinfo") is None:
        return warnings
    proc = subprocess.run(
        ["pdfinfo", str(pdf_path)],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return warnings
    match = PDFINFO_PAGE_SIZE_RE.search(proc.stdout)
    if not match:
        return warnings
    width_pt = float(match.group(1))
    height_pt = float(match.group(2))
    if width_pt <= 0 or height_pt <= 0:
        warnings.append(f"异常 PDF 尺寸: {width_pt:.1f}x{height_pt:.1f} pt")
        return warnings
    ratio = max(width_pt, height_pt) / min(width_pt, height_pt)
    if ratio > 4.0:
        warnings.append(
            f"画面纵横比异常 ({ratio:.2f}:1, {width_pt:.0f}x{height_pt:.0f} pt)，"
            "请检查是否有交点跑飞或过长延长线。"
        )
    if min(width_pt, height_pt) < 25:
        warnings.append(
            f"图像短边过窄 ({min(width_pt, height_pt):.1f} pt)，可能发生退化共线。"
        )
    return warnings


def resolve_tsqx_command(explicit: str | None) -> list[str]:
    if explicit:
        return shlex.split(explicit)
    if shutil.which("tsqx"):
        return ["tsqx"]
    return [sys.executable, "-m", "tsqx"]


def compile_one(
    source_path: Path,
    *,
    theme: str | None,
    size: str | None,
    ldgeo_path: Path,
    output_dir: Path | None,
    standalone: bool,
    no_pdf: bool,
    terse: bool,
    check_png: bool,
    png_dir: Path | None,
    tsqx_cmd: list[str],
    asy_cmd: list[str],
) -> BuildResult:
    source_path = source_path.resolve()
    effective_theme = theme or discover_project_theme(source_path) or "classic"
    if effective_theme not in VALID_THEMES:
        return BuildResult(
            source=source_path,
            asy_path=source_path.with_suffix(".asy"),
            pdf_path=None,
            png_path=None,
            ok=False,
            theme=effective_theme,
            message=f"未知主题: {effective_theme}",
        )

    out_dir = output_dir.resolve() if output_dir else source_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    out_asy = out_dir / f"{source_path.stem}.asy"
    out_pdf = out_dir / f"{source_path.stem}.pdf"
    out_png: Path | None = None
    warnings: list[str] = []

    use_theme = effective_theme != "none"
    if use_theme and not ldgeo_path.is_file():
        return BuildResult(
            source=source_path,
            asy_path=out_asy,
            pdf_path=None,
            png_path=None,
            ok=False,
            theme=effective_theme,
            message=f"未找到 ldgeo.asy: {ldgeo_path}",
        )

    tsqx_args = [*tsqx_cmd, "-p"]
    if size:
        tsqx_args.extend(["-s", size])
    if terse:
        tsqx_args.append("-t")

    with TemporaryDirectory(prefix=f".{source_path.stem}-tsqx-", dir=out_dir) as tmp:
        staging = Path(tmp)
        staged_asy = staging / f"{source_path.stem}.asy"
        staged_pdf = staging / f"{source_path.stem}.pdf"

        with source_path.open("r", encoding="utf-8") as fh:
            tsqx_proc = subprocess.run(
                tsqx_args,
                stdin=fh,
                text=True,
                capture_output=True,
                check=False,
            )
        if tsqx_proc.returncode != 0:
            return BuildResult(
                source=source_path,
                asy_path=out_asy,
                pdf_path=None,
                png_path=None,
                ok=False,
                theme=effective_theme,
                message=f"tsqx 转换失败: {tsqx_proc.stderr.strip()}",
            )

        asy_text = tsqx_proc.stdout
        if not asy_text.strip():
            return BuildResult(
                source=source_path,
                asy_path=out_asy,
                pdf_path=None,
                png_path=None,
                ok=False,
                theme=effective_theme,
                message="tsqx 输出为空。",
            )

        if use_theme and standalone:
            asy_text = inline_ldgeo_into_asy(asy_text, ldgeo_path, effective_theme)

        staged_asy.write_text(asy_text, encoding="utf-8")

        if not no_pdf:
            env = os.environ.copy()
            asy_args = [*asy_cmd]
            if use_theme and not standalone:
                existing_asy_dir = env.get("ASYMPTOTE_DIR", "")
                ldgeo_dir = str(ldgeo_path.parent)
                env["ASYMPTOTE_DIR"] = (
                    f"{ldgeo_dir}{os.pathsep}{existing_asy_dir}"
                    if existing_asy_dir
                    else ldgeo_dir
                )
                asy_args.extend(["-autoimport", ldgeo_path.stem, "-u", effective_theme])

            asy_args.extend(
                ["-f", "pdf", "-o", str(staged_pdf.with_suffix("")), str(staged_asy)]
            )
            asy_proc = subprocess.run(
                asy_args,
                cwd=source_path.parent,
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            if asy_proc.returncode != 0:
                detail = (asy_proc.stderr or asy_proc.stdout).strip()
                return BuildResult(
                    source=source_path,
                    asy_path=out_asy,
                    pdf_path=None,
                    png_path=None,
                    ok=False,
                    theme=effective_theme,
                    message=f"asy 编译失败:\n{detail}",
                )
            if not staged_pdf.is_file() or staged_pdf.stat().st_size == 0:
                return BuildResult(
                    source=source_path,
                    asy_path=out_asy,
                    pdf_path=None,
                    png_path=None,
                    ok=False,
                    theme=effective_theme,
                    message="asy 返回成功但未产生非空 PDF。",
                )
            with staged_pdf.open("rb") as pf:
                if pf.read(5) != b"%PDF-":
                    return BuildResult(
                        source=source_path,
                        asy_path=out_asy,
                        pdf_path=None,
                        png_path=None,
                        ok=False,
                        theme=effective_theme,
                        message="生成文件缺少 %PDF- 文件头。",
                    )
            warnings.extend(inspect_pdf_geometry(staged_pdf))
            staged_pdf.replace(out_pdf)

        staged_asy.replace(out_asy)

    if check_png and not no_pdf:
        if shutil.which("pdftoppm") is None:
            warnings.append("未找到 pdftoppm，跳过 PNG 渲染检查。")
        else:
            target_png_dir = png_dir.resolve() if png_dir else out_dir
            target_png_dir.mkdir(parents=True, exist_ok=True)
            png_base = target_png_dir / source_path.stem
            png_proc = subprocess.run(
                [
                    "pdftoppm",
                    "-png",
                    "-r",
                    "180",
                    "-singlefile",
                    str(out_pdf),
                    str(png_base),
                ],
                text=True,
                capture_output=True,
                check=False,
            )
            if png_proc.returncode != 0:
                warnings.append(f"pdftoppm 渲染失败: {png_proc.stderr.strip()}")
            else:
                out_png = png_base.with_suffix(".png")

    return BuildResult(
        source=source_path,
        asy_path=out_asy,
        pdf_path=None if no_pdf else out_pdf,
        png_path=out_png,
        ok=True,
        theme=effective_theme,
        warnings=tuple(warnings),
    )


def collect_tsqx_inputs(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if p.is_file():
            found.append(p)
        elif p.is_dir():
            found.extend(sorted(p.rglob("*.tsqx")))
        else:
            raise FileNotFoundError(f"输入路径不存在: {raw}")
    return list(dict.fromkeys(found))


def detect_output_collisions(
    files: list[Path],
    *,
    output_dir: Path | None,
    no_pdf: bool,
    check_png: bool,
    png_dir: Path | None,
) -> list[str]:
    """Return human-readable errors if distinct sources map to the same output artifact."""
    seen: dict[Path, Path] = {}
    collisions: list[str] = []
    resolved_out = output_dir.resolve() if output_dir else None
    resolved_png = png_dir.resolve() if png_dir else None

    for src in files:
        src_resolved = src.resolve()
        target_dir = resolved_out if resolved_out else src_resolved.parent
        candidates = [target_dir / f"{src_resolved.stem}.asy"]
        if not no_pdf:
            candidates.append(target_dir / f"{src_resolved.stem}.pdf")
        if check_png and not no_pdf:
            png_target_dir = resolved_png if resolved_png else target_dir
            candidates.append(png_target_dir / f"{src_resolved.stem}.png")
        for target in candidates:
            prev = seen.get(target)
            if prev is None:
                seen[target] = src_resolved
            elif prev != src_resolved:
                collisions.append(f"{target}: {prev} 与 {src_resolved}")
    return collisions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="使用统一 ldgeo 样式主题编译一个或多个 TSQX 文件。"
    )
    parser.add_argument("inputs", nargs="+", help=".tsqx 文件或包含 .tsqx 的目录")
    parser.add_argument(
        "--theme",
        choices=VALID_THEMES,
        default=None,
        help="覆盖样式主题；省略时自动读取 .tsqxrc.json / project.yaml，否则默认 classic",
    )
    parser.add_argument(
        "--scale",
        choices=tuple(SCALE_SIZES.keys()),
        default=None,
        help="预设物理画幅（compact=5.5cm, standard=7.5cm, wide=11.5cm）",
    )
    parser.add_argument(
        "--size", default=None, help="直接传给 tsqx -s 的尺寸（如 8cm）"
    )
    parser.add_argument(
        "--ldgeo",
        default=str(DEFAULT_LDGEO),
        help="ldgeo.asy 路径（默认 templates/tsqx/ldgeo.asy）",
    )
    parser.add_argument(
        "--output-dir", default=None, help="输出目录（默认与源码同目录）"
    )
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="将 ldgeo.asy 与所选主题内联到 .asy 文件，便于独立分享与无外部依赖编译",
    )
    parser.add_argument(
        "--no-pdf", action="store_true", help="仅生成 .asy，不调用 asy 渲染 PDF"
    )
    parser.add_argument(
        "--terse", action="store_true", help="传 -t 给 tsqx，隐藏尾部注释"
    )
    parser.add_argument(
        "--check-png",
        action="store_true",
        help="调用 pdftoppm 输出 180 DPI PNG 以便人工/AI 视觉检查",
    )
    parser.add_argument("--png-dir", default=None, help="--check-png 的输出目录")
    parser.add_argument("--tsqx-cmd", default=None, help="自定义 tsqx 命令")
    parser.add_argument("--asy-cmd", default="asy", help="自定义 asy 命令")
    args = parser.parse_args(argv)

    try:
        files = collect_tsqx_inputs(args.inputs)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if not files:
        print("[WARN] 未发现任何 .tsqx 文件。", file=sys.stderr)
        return 0

    size = args.size or (SCALE_SIZES[args.scale] if args.scale else None)
    tsqx_cmd = resolve_tsqx_command(args.tsqx_cmd)
    asy_cmd = shlex.split(args.asy_cmd)
    ldgeo_path = Path(args.ldgeo).expanduser().resolve()
    out_dir = Path(args.output_dir) if args.output_dir else None
    png_dir = Path(args.png_dir) if args.png_dir else None

    collisions = detect_output_collisions(
        files,
        output_dir=out_dir,
        no_pdf=args.no_pdf,
        check_png=args.check_png,
        png_dir=png_dir,
    )
    if collisions:
        print("[ERROR] 检测到共享输出路径冲突，已中止构建：", file=sys.stderr)
        for item in collisions:
            print(f"  - {item}", file=sys.stderr)
        return 1

    failed = 0
    for f in files:
        res = compile_one(
            f,
            theme=args.theme,
            size=size,
            ldgeo_path=ldgeo_path,
            output_dir=out_dir,
            standalone=args.standalone,
            no_pdf=args.no_pdf,
            terse=args.terse,
            check_png=args.check_png,
            png_dir=png_dir,
            tsqx_cmd=tsqx_cmd,
            asy_cmd=asy_cmd,
        )
        if res.ok:
            target = res.pdf_path or res.asy_path
            print(f"[OK] ({res.theme}) {f.name} -> {target}")
            for w in res.warnings:
                print(f"  [WARN] {w}", file=sys.stderr)
        else:
            failed += 1
            print(f"[FAIL] ({res.theme}) {f}: {res.message}", file=sys.stderr)

    print(f"完成：{len(files) - failed}/{len(files)} 成功。")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
