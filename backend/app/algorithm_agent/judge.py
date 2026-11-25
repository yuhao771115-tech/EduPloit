"""Interpret bounded algorithm submissions without executing native code."""

import ast
from copy import deepcopy
import operator
from typing import Literal

from pydantic import BaseModel

from app.algorithm_agent.catalog import Problem


MAX_CODE = 6000
MAX_STEPS = 40_000
MAX_ITEMS = 512
MAX_INTEGER = 2**53 - 1

BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor,
    ast.LShift: operator.lshift, ast.RShift: operator.rshift,
}
COMPARISONS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
    ast.In: lambda item, collection: item in collection,
    ast.NotIn: lambda item, collection: item not in collection,
}
BUILTINS = {
    "abs": abs, "len": len, "range": range, "enumerate": enumerate,
    "min": min, "max": max, "sum": sum, "sorted": sorted, "set": set, "list": list,
}
METHODS = {list: {"append", "pop", "sort", "index", "count"}, dict: {"get"}, set: {"add"}}
NODES = {
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Load, ast.Store,
    ast.Assign, ast.AugAssign, ast.If, ast.For, ast.While, ast.Return, ast.Expr,
    ast.Pass, ast.Break, ast.Continue, ast.Name, ast.Constant, ast.List, ast.Tuple,
    ast.Set, ast.Dict, ast.Subscript, ast.Slice, ast.Call, ast.Attribute, ast.BinOp,
    ast.UnaryOp, ast.UAdd, ast.USub, ast.Not, ast.Invert, ast.BoolOp, ast.And, ast.Or,
    ast.Compare, ast.IfExp, ast.ListComp, ast.GeneratorExp, ast.comprehension,
    *BINARY, *COMPARISONS,
}


class JudgeError(Exception):
    pass


class StepLimit(JudgeError):
    pass


class ReturnValue(Exception):
    def __init__(self, value):
        self.value = value


class BreakLoop(Exception):
    pass


class ContinueLoop(Exception):
    pass


class Result(BaseModel):
    passed: int
    total: int
    status: Literal["accepted", "wrong_answer", "invalid_code", "runtime_error", "limit"]
    message: str
    example_actual: int | None = None


def prepare(code: str, starter: str) -> ast.FunctionDef:
    if len(code) > MAX_CODE:
        raise JudgeError("代码长度超出练习环境的限制。")
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        raise JudgeError(f"第 {error.lineno or 1} 行有 Python 语法或缩进错误。") from error
    except (ValueError, RecursionError) as error:
        raise JudgeError("代码结构超出练习环境的限制。") from error
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise JudgeError("请在模板中的 solve 函数内编写解答。")
    function = tree.body[0]
    parameters = function.args
    template = ast.parse(starter).body[0]
    if (function.name != "solve" or len(parameters.args) != len(template.args.args)
            or len({arg.arg for arg in parameters.args}) != len(parameters.args)
            or parameters.posonlyargs or parameters.kwonlyargs or parameters.defaults
            or parameters.vararg or parameters.kwarg or function.decorator_list or function.type_params):
        raise JudgeError("请保留题目给出的 solve 函数和参数数量。")
    for index, node in enumerate(ast.walk(tree)):
        if index >= 1000:
            raise JudgeError("代码结构超出练习环境的限制。")
        if type(node) not in NODES or isinstance(node, ast.FunctionDef) and node is not function:
            raise JudgeError(f"第 {getattr(node, 'lineno', 1)} 行使用了练习环境暂不支持的 Python 语法。")
        if isinstance(node, ast.Constant) and node.value is not None and type(node.value) not in (int, bool):
            raise JudgeError(f"第 {node.lineno} 行只支持整数、布尔值和 None 常量。")
        if isinstance(node, (ast.For, ast.While)) and node.orelse:
            raise JudgeError(f"第 {node.lineno} 行的循环不支持 else 分支。")
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)) and (
            len(node.generators) != 1 or node.generators[0].is_async
        ):
            raise JudgeError(f"第 {node.lineno} 行的推导式只支持一层 for。")
    return function


def scalar(value):
    if type(value) not in (int, bool, type(None)):
        raise TypeError
    if type(value) is int and abs(value) > MAX_INTEGER:
        raise StepLimit
    return value


class Interpreter:
    def __init__(self, function: ast.FunctionDef, args: tuple, *, c_mode=False):
        self.variables = dict(zip((arg.arg for arg in function.args.args), args, strict=True))
        self.steps = MAX_STEPS
        self.c_mode = c_mode

    def tick(self, count=1):
        self.steps -= count
        if self.steps < 0:
            raise StepLimit

    def run(self, statements):
        for node in statements:
            self.tick()
            if isinstance(node, ast.Assign):
                value = self.value(node.value)
                for target in node.targets:
                    self.assign(target, value)
            elif isinstance(node, ast.AugAssign):
                if isinstance(node.target, ast.Subscript):
                    collection = self.value(node.target.value)
                    key = self.index(self.value(node.target.slice))
                    self.store_item(collection, key, self.binary(node.op, collection[key], self.value(node.value)))
                else:
                    self.assign(node.target, self.binary(node.op, self.value(node.target), self.value(node.value)))
            elif isinstance(node, ast.If):
                self.run(node.body if self.value(node.test) else node.orelse)
            elif isinstance(node, (ast.For, ast.While)):
                self.loop(node)
            elif isinstance(node, ast.Return):
                raise ReturnValue(self.value(node.value) if node.value else None)
            elif isinstance(node, ast.Break):
                raise BreakLoop
            elif isinstance(node, ast.Continue):
                raise ContinueLoop
            elif isinstance(node, ast.Expr):
                self.value(node.value)
            elif not isinstance(node, ast.Pass):
                raise JudgeError(f"第 {node.lineno} 行不是支持的语句。")

    def loop(self, node):
        values = iter(self.value(node.iter)) if isinstance(node, ast.For) else None
        while True:
            self.tick()
            if values is not None:
                try:
                    self.assign(node.target, next(values))
                except StopIteration:
                    break
            elif not self.value(node.test):
                break
            try:
                self.run(node.body)
            except ContinueLoop:
                continue
            except BreakLoop:
                break

    def assign(self, target, value):
        if isinstance(target, ast.Name):
            self.variables[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            for item, part in zip(target.elts, value, strict=True):
                self.assign(item, part)
        elif isinstance(target, ast.Subscript):
            self.store_item(self.value(target.value), self.index(self.value(target.slice)), value)
        else:
            raise JudgeError(f"第 {target.lineno} 行的赋值目标暂不支持。")

    def store_item(self, collection, key, value):
        if type(collection) is dict and len(collection) >= MAX_ITEMS and key not in collection:
            raise StepLimit
        collection[key] = scalar(value)

    def index(self, key):
        if self.c_mode and (type(key) not in (int, bool) or key < 0):
            raise IndexError
        return scalar(key)

    def binary(self, op, left, right):
        if isinstance(op, ast.Mult) and type(left) is list and type(right) is int:
            self.allocate(len(left) * max(0, right))
            return left * right if left and right > 0 else []
        if isinstance(op, ast.Add) and type(left) is type(right) is list:
            self.allocate(len(left) + len(right))
            return left + right
        left, right = scalar(left), scalar(right)
        if isinstance(op, (ast.LShift, ast.RShift)) and not 0 <= right <= 53:
            raise StepLimit
        if self.c_mode and isinstance(op, (ast.FloorDiv, ast.Mod)):
            quotient = (abs(left) // abs(right)) * (-1 if (left < 0) != (right < 0) else 1)
            return scalar(quotient if isinstance(op, ast.FloorDiv) else left - quotient * right)
        return scalar(BINARY[type(op)](left, right))

    def allocate(self, length):
        if length > MAX_ITEMS:
            raise StepLimit
        self.tick(length)

    def value(self, node):
        self.tick()
        if isinstance(node, ast.Constant):
            return scalar(node.value)
        if isinstance(node, ast.Name):
            return self.variables[node.id]
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            self.allocate(len(node.elts))
            values = [scalar(self.value(item)) for item in node.elts]
            return {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)](values)
        if isinstance(node, ast.Dict):
            self.allocate(len(node.keys))
            return {scalar(self.value(key)): scalar(self.value(value)) for key, value in zip(node.keys, node.values)}
        if isinstance(node, ast.Subscript):
            collection = self.value(node.value)
            if isinstance(node.slice, ast.Slice):
                self.tick(len(collection))
                return collection[self.value(node.slice)]
            return collection[self.index(self.value(node.slice))]
        if isinstance(node, ast.Slice):
            return slice(*(scalar(self.value(part)) if part is not None else None
                           for part in (node.lower, node.upper, node.step)))
        if isinstance(node, ast.BinOp):
            return self.binary(node.op, self.value(node.left), self.value(node.right))
        if isinstance(node, ast.UnaryOp):
            value = self.value(node.operand)
            if isinstance(node.op, ast.Not):
                return not value
            if isinstance(node.op, ast.Invert):
                return scalar(~scalar(value))
            return scalar(-scalar(value) if isinstance(node.op, ast.USub) else +scalar(value))
        if isinstance(node, ast.BoolOp):
            for child in node.values:
                value = self.value(child)
                if bool(value) == isinstance(node.op, ast.Or):
                    break
            return value
        if isinstance(node, ast.Compare):
            left = self.value(node.left)
            for op, child in zip(node.ops, node.comparators):
                right = self.value(child)
                if isinstance(op, (ast.In, ast.NotIn)):
                    scalar(left)
                    self.tick(len(right))
                elif isinstance(op, (ast.Eq, ast.NotEq)) and type(left) is type(right) and type(left) in (list, tuple, set, dict):
                    self.tick(len(left) + len(right))
                else:
                    scalar(left)
                    scalar(right)
                if not COMPARISONS[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self.value(node.body if self.value(node.test) else node.orelse)
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            return self.comprehension(node)
        raise JudgeError(f"第 {getattr(node, 'lineno', 1)} 行使用了暂不支持的表达式。")

    def comprehension(self, node):
        generator = node.generators[0]
        sequence = self.value(generator.iter)
        previous = self.variables
        self.variables = previous.copy()
        values = []
        try:
            for item in sequence:
                self.tick()
                self.assign(generator.target, item)
                if all(self.value(condition) for condition in generator.ifs):
                    values.append(scalar(self.value(node.elt)))
                    if len(values) > MAX_ITEMS:
                        raise StepLimit
        finally:
            self.variables = previous
        return values if isinstance(node, ast.ListComp) else iter(values)

    def call(self, node):
        args = [self.value(arg) for arg in node.args]
        if self.c_mode and isinstance(node.func, ast.Name):
            if node.func.id == "c_array":
                length, *initial = args
                if type(length) is not int or length < len(initial) or length < 0:
                    raise ValueError
                self.allocate(length)
                return [*map(scalar, initial), *([0] * (length - len(initial)))]
            if node.func.id == "sort_ints":
                values, length = args
                if type(values) is not list or not 0 <= length <= len(values):
                    raise ValueError
                self.tick(length)
                values[:length] = sorted(values[:length])
                return None
        if isinstance(node.func, ast.Name) and node.func.id in BUILTINS and node.func.id not in self.variables:
            name = node.func.id
            if name == "enumerate" and (not args or type(args[0]) not in (list, tuple, range, dict, set)):
                raise TypeError
            if name in ("min", "max", "sum", "list", "set", "sorted") and args:
                if len(args) == 1 or name == "sum":
                    source, *rest = args
                    values = []
                    for value in source:
                        self.allocate(1)
                        values.append(scalar(value))
                        if len(values) > MAX_ITEMS:
                            raise StepLimit
                    args = [values, *map(scalar, rest)]
                else:
                    args = list(map(scalar, args))
            result = BUILTINS[name](*args)
            if type(result) is range:
                self.allocate(len(result))
            return scalar(result) if type(result) is int else result
        if isinstance(node.func, ast.Attribute):
            collection = self.value(node.func.value)
            name = node.func.attr
            if name in METHODS.get(type(collection), ()):
                args = list(map(scalar, args))
                if name in ("append", "add"):
                    if len(collection) >= MAX_ITEMS and (name == "append" or (args and args[0] not in collection)):
                        raise StepLimit
                elif name in ("sort", "index", "count", "pop"):
                    self.tick(len(collection))
                return getattr(collection, name)(*args)
        raise JudgeError(f"第 {node.lineno} 行调用了练习环境暂不支持的函数或方法。")


def grade(problem: Problem, code: str) -> Result:
    total = len(problem.cases)
    c_mode = problem.language == "cpp"
    try:
        if c_mode:
            from app.algorithm_agent.c_subset import c_arguments, prepare_c

            function = prepare_c(code, problem.parameters)
        else:
            function = prepare(code, problem.starter)
    except JudgeError as error:
        return Result(passed=0, total=total, status="invalid_code", message=str(error))
    except (ValueError, RecursionError):
        return Result(passed=0, total=total, status="invalid_code", message="代码结构超出练习环境的限制。")
    passed = 0
    actual = None
    errors = []
    for index, case in enumerate(problem.cases):
        try:
            try:
                arguments = c_arguments(case.inputs) if c_mode else deepcopy(case.inputs)
                Interpreter(function, arguments, c_mode=c_mode).run(function.body)
            except ReturnValue as returned:
                value = returned.value
            else:
                value = None
            if type(value) is bool:
                value = int(value)
            if type(value) is int and value == case.expected:
                passed += 1
            if index == 0 and type(value) is int:
                actual = value
        except (StepLimit, OverflowError):
            errors.append(("limit", "部分用例超出执行限制。检查循环是否推进、整数或数组是否过大。"))
        except JudgeError as error:
            errors.append(("invalid_code", str(error) if index == 0 else "部分用例执行了暂不支持的 Python 语法。"))
        except (TypeError, ValueError, LookupError, ArithmeticError, RecursionError, BreakLoop, ContinueLoop):
            errors.append(("runtime_error", "部分用例运行出错。检查索引、变量、返回值和运算边界。"))
    if passed == total:
        status, message = "accepted", "全部测试用例通过。"
    elif errors:
        status, message = errors[0]
    else:
        status = "wrong_answer"
        message = "检查返回值是否符合题目要求，并试着覆盖边界情况。"
    return Result(passed=passed, total=total, status=status, message=message, example_actual=actual)
