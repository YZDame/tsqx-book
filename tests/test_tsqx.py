import importlib.util
import io
import sys
from pathlib import Path
from subprocess import CompletedProcess

import pytest

import tsqx.__main__ as compiler
from tsqx.__main__ import Emitter

TEST_INPUT = r"""~triangle A B C

P = (1, 2)
P = foot A B C
P = foot(A, B, C)
P = dir(180)

# comment
P := dir(1, 2) # comment

P_1 ;= foot A B C
P_2 := foot A B C
P_3 dl= foot A B C
P_4 d= foot A B C
P_5 l= foot A B C

P_6 S = (1, 2)
P_7 NE = (1, 2)
P_8 4E2N = (1, 2)
P_9 1N1SE1N = (1, 2)

P := midpoint A--B
P := midpoint (foot A B C)--B
P := midpoint B--(foot A B C)
P := midpoint (foot A B C)--(foot B C A)

P := (rotate -30 E)(D)
P := (rotate -30 E)(foot A B C)
P := (shift (0, 1))(rotate -30 E)(foot A B C)
P := (rotate -30 E)(extension A (foot A B C) C E)

A--B--C--cycle
(foot A B C)--D
D--(foot A B C)
(foot A B C)--(foot B C A)
circumcircle A B C
circumcircle A (extension A B C D) E

A--B / blue
A--B / dashed
A--B / dashed blue
A--B--C--cycle / lightgray / blue
A--B--C--cycle / 0.2 lightgray / dashed blue
A--B--C--cycle / 0.2 lightgray /"""

TEST_OUTPUT = r"""pair A = dir(110); // via ~triangle
pair B = dir(210); // via ~triangle
pair C = dir(330); // via ~triangle

pair P = (1 , 2);
pair P = foot(A, B, C);
pair P = foot(A, B, C);
pair P = dir(180);

//  comment
pair P = dir(1, 2); //  comment

pair P_1 = foot(A, B, C);
pair P_2 = foot(A, B, C);
pair P_3 = foot(A, B, C);
pair P_4 = foot(A, B, C);
pair P_5 = foot(A, B, C);

pair P_6 = (1 , 2);
pair P_7 = (1 , 2);
pair P_8 = (1 , 2);
pair P_9 = (1 , 2);

pair P = midpoint(A--B);
pair P = midpoint(foot(A, B, C)--B);
pair P = midpoint(B--foot(A, B, C));
pair P = midpoint(foot(A, B, C)--foot(B, C, A));

pair P = rotate(-30, E)*D;
pair P = rotate(-30, E)*foot(A, B, C);
pair P = shift((0 , 1))*rotate(-30, E)*foot(A, B, C);
pair P = rotate(-30, E)*extension(A, foot(A, B, C), C, E);

draw(A--B--C--cycle);
draw(foot(A, B, C)--D);
draw(D--foot(A, B, C));
draw(foot(A, B, C)*-(-)*foot(B, C, A));
draw(circumcircle(A, B, C));
draw(circumcircle(A, extension(A, B, C, D), E));

draw(A--B, blue);
draw(A--B, dashed);
draw(A--B, dashed+blue);
filldraw(A--B--C--cycle, lightgray, blue);
filldraw(A--B--C--cycle, opacity(0.2)+lightgray, dashed+blue);
filldraw(A--B--C--cycle, opacity(0.2)+lightgray, defaultpen);

dot("$A$", A, dir(A));
dot("$B$", B, dir(B));
dot("$C$", C, dir(C));
dot("$P$", P, dir(P));
dot("$P$", P, dir(P));
dot("$P$", P, dir(P));
dot("$P$", P, dir(P));
label("$P_1$", P_1, dir(P_1));
dot("$P_3$", P_3, dir(P_3));
dot(P_4);
label("$P_5$", P_5, dir(P_5));
dot("$P_6$", P_6, plain.S);
dot("$P_7$", P_7, plain.NE);
dot("$P_8$", P_8, 4*plain.E+2*plain.N);
dot("$P_9$", P_9, 1*plain.N+1*plain.SE+1*plain.N);

/* --------------------------------+
| TSQX: by Evan Chen and CJ Quines |
| https://github.com/vEnhance/tsqx |
+----------------------------------+
~triangle A B C

P = (1, 2)
P = foot A B C
P = foot(A, B, C)
P = dir(180)

# comment
P := dir(1, 2) # comment

P_1 ;= foot A B C
P_2 := foot A B C
P_3 dl= foot A B C
P_4 d= foot A B C
P_5 l= foot A B C

P_6 S = (1, 2)
P_7 NE = (1, 2)
P_8 4E2N = (1, 2)
P_9 1N1SE1N = (1, 2)

P := midpoint A--B
P := midpoint (foot A B C)--B
P := midpoint B--(foot A B C)
P := midpoint (foot A B C)--(foot B C A)

P := (rotate -30 E)(D)
P := (rotate -30 E)(foot A B C)
P := (shift (0, 1))(rotate -30 E)(foot A B C)
P := (rotate -30 E)(extension A (foot A B C) C E)

A--B--C--cycle
(foot A B C)--D
D--(foot A B C)
(foot A B C)--(foot B C A)
circumcircle A B C
circumcircle A (extension A B C D) E

A--B / blue
A--B / dashed
A--B / dashed blue
A--B--C--cycle / lightgray / blue
A--B--C--cycle / 0.2 lightgray / dashed blue
A--B--C--cycle / 0.2 lightgray /
*/"""


def test_default_conversion(capsys):
    input_stream = io.StringIO(TEST_INPUT)
    emitter = Emitter(input_stream)
    emitter.emit()
    captured = capsys.readouterr()
    assert captured.out.strip() == TEST_OUTPUT


def test_transpile_matches_emitter_and_avoids_stdout(capsys):
    from tsqx import transpile

    rendered = transpile(TEST_INPUT)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert rendered.strip() == TEST_OUTPUT


@pytest.fixture
def build_script(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "scripts" / "build_tsqx.py"
    spec = importlib.util.spec_from_file_location("tsqx_book_build_tsqx", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return mod


def test_build_tsqx_inprocess_parallel_and_cache(tmp_path, build_script):
    mod = build_script
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()
    (src_dir / "a.tsqx").write_text(
        "~triangle A B C\nA--B--C--cycle / given\n", encoding="utf-8"
    )
    (src_dir / "b.tsqx").write_text(
        "~regular P Q R S\nP--Q--R--S--cycle / key\n", encoding="utf-8"
    )

    # First run: cold build (no-pdf) via in-process tsqx
    rc1 = mod.main([str(src_dir), "--no-pdf", "--output-dir", str(out_dir), "-j", "2"])
    assert rc1 == 0
    assert (out_dir / "a.asy").is_file()
    assert (out_dir / "b.asy").is_file()

    # Second run: must hit content cache and leave mtime untouched
    mtime_a = (out_dir / "a.asy").stat().st_mtime_ns
    mtime_b = (out_dir / "b.asy").stat().st_mtime_ns
    rc2 = mod.main([str(src_dir), "--no-pdf", "--output-dir", str(out_dir), "-j", "2"])
    assert rc2 == 0
    assert (out_dir / "a.asy").stat().st_mtime_ns == mtime_a
    assert (out_dir / "b.asy").stat().st_mtime_ns == mtime_b

    # Mutate one source file: only mutated file rebuilds
    (src_dir / "a.tsqx").write_text("~triangle A B C\nA--B / key\n", encoding="utf-8")
    rc3 = mod.main([str(src_dir), "--no-pdf", "--output-dir", str(out_dir), "-j", "2"])
    assert rc3 == 0
    assert "key" in (out_dir / "a.asy").read_text(encoding="utf-8")
    assert (out_dir / "a.asy").stat().st_mtime_ns != mtime_a
    assert (out_dir / "b.asy").stat().st_mtime_ns == mtime_b


def test_build_tsqx_invalidates_cache_when_compiler_changes(
    tmp_path, monkeypatch, capsys, build_script
):
    compiler_file = tmp_path / "__main__.py"
    assert compiler.__file__ is not None
    compiler_file.write_bytes(Path(compiler.__file__).read_bytes())
    monkeypatch.setattr(compiler, "__file__", str(compiler_file))
    source = tmp_path / "triangle.tsqx"
    source.write_text("~triangle A B C\n", encoding="utf-8")
    args = [str(source), "--no-pdf"]

    assert build_script.main(args) == 0
    assert "[OK]" in capsys.readouterr().out
    assert build_script.main(args) == 0
    assert "[CACHED]" in capsys.readouterr().out

    with compiler_file.open("ab") as file:
        file.write(b"\n# compiler update\n")
    assert build_script.main(args) == 0
    assert "[OK]" in capsys.readouterr().out


@pytest.fixture
def mock_renderers(monkeypatch, build_script):
    renderer_calls = []
    png_results = iter([1, 0])

    def run(args, **kwargs):
        renderer_calls.append(args)
        if args[0] == "pdftoppm":
            result = next(png_results)
            if result == 0:
                Path(f"{args[-1]}.png").write_bytes(b"mock PNG")
            return CompletedProcess(args, result, stderr="mock error" if result else "")
        assert args[0] in {"fake-asy", "other-asy"}
        Path(f"{args[args.index('-o') + 1]}.pdf").write_bytes(b"%PDF-mock")
        return CompletedProcess(args, 0)

    monkeypatch.setattr(build_script.subprocess, "run", run)
    monkeypatch.setattr(build_script.shutil, "which", lambda command: None)
    return renderer_calls


def test_build_tsqx_invalidates_cache_when_renderer_changes(
    tmp_path, build_script, mock_renderers
):
    source = tmp_path / "triangle.tsqx"
    source.write_text("~triangle A B C\n", encoding="utf-8")

    for command in ["fake-asy", "fake-asy", "other-asy", "other-asy --flag"]:
        assert build_script.main([str(source), "--asy-cmd", command]) == 0

    assert [args[: args.index("-autoimport")] for args in mock_renderers] == [
        ["fake-asy"],
        ["other-asy"],
        ["other-asy", "--flag"],
    ]


def test_build_tsqx_retries_uncached_png(
    tmp_path, monkeypatch, capsys, build_script, mock_renderers
):
    source = tmp_path / "triangle.v2.tsqx"
    source.write_text("~triangle A B C\n", encoding="utf-8")
    args = [str(source), "--asy-cmd", "fake-asy", "--check-png"]
    png_path = source.with_suffix(".png")

    assert build_script.main(args) == 0
    assert not png_path.exists()
    assert [call[0] for call in mock_renderers] == ["fake-asy"]

    monkeypatch.setattr(
        build_script.shutil, "which", lambda cmd: cmd if cmd == "pdftoppm" else None
    )
    assert build_script.main(args) == 0
    assert not png_path.exists()
    assert build_script.main(args) == 0
    assert png_path.is_file()
    assert sum(call[0] == "pdftoppm" for call in mock_renderers) == 2

    capsys.readouterr()
    assert build_script.main(args) == 0
    assert "[CACHED]" in capsys.readouterr().out
    assert sum(call[0] == "pdftoppm" for call in mock_renderers) == 2
