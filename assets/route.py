"""route.py — CLI 入口（源码丢失后的加载器）。

route.py 源码于 2026-12-11 丢失，只剩同目录 route.pyc（CPython 3.13 字节码）。
本文件只做一件事：把 route.pyc 加载执行，恢复命令行入口。行为与原件一致。
必须用 3.13 解释器；没有 route.pyc 就什么也跑不了。

用法：python3 assets/route.py plan|rules|apply|rollback|verify|sign
"""
import marshal
import os

_PYC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "route.pyc")

with open(_PYC, "rb") as _f:
    _f.read(16)  # 跳过 pyc 头
    _code = marshal.load(_f)

exec(_code, {"__name__": "__main__", "__file__": _PYC, "__builtins__": __builtins__})
