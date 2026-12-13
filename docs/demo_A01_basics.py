r"""台阶 1 demo：变量与类型。

跑法：
  .\backend\.venv\Scripts\python.exe docs\demo_A01_basics.py

只用标准库，输出保持 ASCII，避免控制台编码把中文打花。
"""
from __future__ import annotations

print("=== 1. 变量只是名字，值有自己的类型 ===")
age = 25
name = "YG"
print("age      =", age, "| type:", type(age).__name__)
print("name     =", name, "| type:", type(name).__name__)
print("3.14     =", 3.14, "| type:", type(3.14).__name__)
print("True     =", True, "| type:", type(True).__name__)

print()
print("=== 2. 5 和 '5' 是两个不同的东西 ===")
a = 5
b = "5"
print("a =", a, "| type:", type(a).__name__)
print("b =", b, "| type:", type(b).__name__)
print("a + a =", a + a, "(数字相加)")
print("b + b =", b + b, "(字符串拼接，不是 10)")

print()
print("=== 3. 类型不对，运算当场报错（fail fast） ===")
try:
    print(a + b)
except TypeError as exc:
    print("[TypeError]", exc)
    print("  -> 同一个 + 号，数字是相加，字符串是拼接；混着用就没有定义。")

print()
print("=== 4. 类型转换：显式翻译 ===")
print('int("5") + 5 =', int("5") + 5)
print('str(5) + "5" =', str(5) + "5")
print('int("abc") 会怎样：')
try:
    int("abc")
except ValueError as exc:
    print("  [ValueError]", exc)
    print("  -> 转换失败要抛 ValueError，这就是「值不合法」和「类型不合法」的区别。")

print()
print("=== 5. 浮点数的真相：0.1 + 0.2 ===")
print("0.1 + 0.2 =", 0.1 + 0.2)
print("是否等于 0.3 :", 0.1 + 0.2 == 0.3)
print("  -> 二进制存不下 0.1，就像十进制写不下 1/3。比较浮点要用容差。")
print("abs((0.1+0.2) - 0.3) < 1e-9 :", abs((0.1 + 0.2) - 0.3) < 1e-9)

print()
print("=== 6. f-string：把值塞进句子 ===")
print(f"{name} is {age} years old, next year {age + 1}")
