"""校验 app/data 源码与发布包里的字节码是否同一份。

背景：`.gitignore` 曾把 `app/data/` 一起忽略，导致数据层源码没进仓库。
恢复时不能只靠“看起来像”，要能证明补回来的就是发布版原件——做法是拿
`GuanLanQuant-Windows-x64.zip` 里编译好的模块反查：

    # 1. 解包发布包，取出 PYZ 里的 app/data/*.pyc
    python pyinstxtractor.py GuanLanQuant.exe          # 需要与构建版本相同的 Python
    # 产物在 GuanLanQuant.exe_extracted/PYZ.pyz_extracted/app/data/

    # 2. 逐函数比对源码与字节码
    python tools/verify_data_layer.py \
        --pyc-dir GuanLanQuant.exe_extracted/PYZ.pyz_extracted/app/data

比对的是 `co_code`（指令流）、`co_names`、`co_varnames` 与嵌套函数名——也就是
“逻辑有没有变”，而不是 docstring、注释这类不影响执行的差异。

注意：必须用**构建该 EXE 的同一个小版本**解释器跑本脚本（当前发布包是 3.13），
否则 marshal 格式与字节码都对不上，会误报不一致。
"""

import argparse
import marshal
import sys
from pathlib import Path

MODULES = ('__init__', 'models', 'http', 'sources', 'store')
HEADER = 16  # PEP 552 pyc 头：magic(4) + flags(4) + mtime/hash(8)


def load_pyc(path: Path):
    data = path.read_bytes()
    if len(data) <= HEADER:
        raise ValueError('%s 不是有效的 pyc（长度不足）' % path)
    return marshal.loads(data[HEADER:])


def flatten(code, prefix=''):
    """把模块里的每个 code 对象摊平成一个 dict，便于逐项比对。"""
    item = {
        prefix + code.co_name: (
            code.co_code,
            tuple(c for c in code.co_consts if isinstance(c, (str, int, float, bytes, type(None)))),
            code.co_names,
            code.co_varnames,
        )
    }
    for inner in code.co_consts:
        if hasattr(inner, 'co_name'):
            item.update(flatten(inner, prefix + code.co_name + '.'))
    return item


def verify(src_dir: Path, pyc_dir: Path) -> bool:
    ok = True
    total = 0
    for name in MODULES:
        src = src_dir / ('%s.py' % name)
        pyc = pyc_dir / ('%s.pyc' % name)
        if not src.exists():
            print('%-10s 源码缺失：%s' % (name, src))
            ok = False
            continue
        if not pyc.exists():
            print('%-10s 字节码缺失：%s' % (name, pyc))
            ok = False
            continue
        compiled = compile(src.read_text(encoding='utf-8'), str(src), 'exec')
        shipped = load_pyc(pyc)
        a, b = flatten(shipped), flatten(compiled)
        shared = set(a) & set(b)
        diff = sorted(k for k in shared if a[k] != b[k])
        only_src = sorted(set(b) - set(a))
        only_pyc = sorted(set(a) - set(b))
        total += len(shared)
        status = '一致' if not (diff or only_src or only_pyc) else '不一致'
        print('%-10s 函数 %3d  %s' % (name, len(shared), status))
        for key in diff[:5]:
            print('    逻辑差异：%s' % key)
        for key in only_src[:5]:
            print('    仅源码有：%s' % key)
        for key in only_pyc[:5]:
            print('    仅发布包有：%s' % key)
        ok = ok and not diff and not only_src and not only_pyc
    print('\n合计 %d 个函数，结论：%s' % (total, '通过' if ok else '不一致'))
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description='校验 app/data 源码与发布包字节码是否一致')
    ap.add_argument('--pyc-dir', required=True,
                    help='解包后 PYZ.pyz_extracted/app/data 目录')
    ap.add_argument('--src-dir', default='app/data')
    args = ap.parse_args(argv)
    src = Path(args.src_dir)
    pyc = Path(args.pyc_dir)
    if sys.version_info[:2] != (3, 13):
        print('提示：当前解释器 %d.%d，发布包由 3.13 构建，字节码可能对不上'
              % sys.version_info[:2])
    return 0 if verify(src, pyc) else 1


if __name__ == '__main__':
    raise SystemExit(main())
