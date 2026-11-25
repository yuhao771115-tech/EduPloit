"""Translate the supported C/C++ integer subset to nodes interpreted by the judge."""

import ast
from copy import deepcopy
import re

from pycparser import CParser, c_ast
from pycparser.plyparser import ParseError

from app.algorithm_agent.judge import JudgeError, MAX_CODE


ARITHMETIC = {
    "+": ast.Add, "-": ast.Sub, "*": ast.Mult, "/": ast.FloorDiv, "%": ast.Mod,
    "&": ast.BitAnd, "|": ast.BitOr, "^": ast.BitXor, "<<": ast.LShift, ">>": ast.RShift,
}
COMPARISONS = {"==": ast.Eq, "!=": ast.NotEq, "<": ast.Lt, "<=": ast.LtE, ">": ast.Gt, ">=": ast.GtE}
TYPES = {"int", "long", "short", "signed", "_Bool"}
COMMENTS = re.compile(r"//[^\n]*|/\*[\s\S]*?\*/")


def unsupported(node):
    line = getattr(getattr(node, "coord", None), "line", 1)
    return JudgeError(f"第 {line} 行使用了练习环境暂不支持的 C/C++ 语法。")


def scalar_type(node) -> bool:
    return (isinstance(node, c_ast.TypeDecl) and isinstance(node.type, c_ast.IdentifierType)
            and set(node.type.names) <= TYPES)


def constant(value=None):
    return ast.Constant(value=value)


def truth(node):
    return ast.UnaryOp(ast.Not(), ast.UnaryOp(ast.Not(), node))


class Translator:
    def __init__(self):
        self.locals = 0
        self.remaining = 1200

    def tick(self):
        self.remaining -= 1
        if self.remaining < 0:
            raise JudgeError("代码结构超出练习环境的限制。")

    def expression(self, node, names):
        self.tick()
        if isinstance(node, c_ast.ID) and node.name in names:
            return ast.Name(names[node.name], ast.Load())
        if isinstance(node, c_ast.Constant) and "int" in node.type:
            value = node.value.rstrip("uUlL")
            if not re.fullmatch(r"0[xX][\da-fA-F]+|0[bB][01]+|0[0-7]*|[1-9]\d*", value):
                raise unsupported(node)
            base = 16 if value.lower().startswith("0x") else 2 if value.lower().startswith("0b") else 8 if value.startswith("0") else 10
            return constant(int(value, base))
        if isinstance(node, c_ast.ArrayRef):
            return ast.Subscript(self.expression(node.name, names), self.expression(node.subscript, names), ast.Load())
        if isinstance(node, c_ast.BinaryOp):
            left, right = self.expression(node.left, names), self.expression(node.right, names)
            if node.op in ARITHMETIC:
                return ast.BinOp(left, ARITHMETIC[node.op](), right)
            if node.op in COMPARISONS:
                return ast.Compare(left, [COMPARISONS[node.op]()], [right])
            if node.op in ("&&", "||"):
                return ast.BoolOp(ast.And() if node.op == "&&" else ast.Or(), [truth(left), truth(right)])
        if isinstance(node, c_ast.UnaryOp) and node.op in ("+", "-", "!", "~"):
            return ast.UnaryOp({"+": ast.UAdd, "-": ast.USub, "!": ast.Not, "~": ast.Invert}[node.op](),
                               self.expression(node.expr, names))
        if isinstance(node, c_ast.TernaryOp):
            return ast.IfExp(self.expression(node.cond, names), self.expression(node.iftrue, names), self.expression(node.iffalse, names))
        if isinstance(node, c_ast.FuncCall) and isinstance(node.name, c_ast.ID) and node.name.name in {"abs", "min", "max", "sort_ints"}:
            arguments = node.args.exprs if node.args else []
            size = 1 if node.name.name == "abs" else 2
            if len(arguments) != size:
                raise unsupported(node)
            return ast.Call(ast.Name(node.name.name, ast.Load()), [self.expression(arg, names) for arg in arguments], [])
        raise unsupported(node)

    def assignment_target(self, node, names):
        if not isinstance(node, (c_ast.ID, c_ast.ArrayRef)):
            raise unsupported(node)
        return self.expression(node, names)

    def declare(self, node, names):
        declared_type = node.type
        if scalar_type(declared_type):
            if isinstance(node.init, c_ast.InitList):
                raise unsupported(node)
            value = constant(0) if node.init is None else self.expression(node.init, names)
        elif isinstance(declared_type, c_ast.ArrayDecl) and scalar_type(declared_type.type) and declared_type.dim is not None:
            initial = []
            if node.init is not None:
                if not isinstance(node.init, c_ast.InitList):
                    raise unsupported(node)
                initial = [self.expression(item, names) for item in node.init.exprs]
            value = ast.Call(ast.Name("c_array", ast.Load()), [self.expression(declared_type.dim, names), *initial], [])
        else:
            raise unsupported(node)
        if node.storage or node.funcspec or node.bitsize:
            raise unsupported(node)
        self.locals += 1
        names[node.name] = f"c_local_{self.locals}"
        return ast.Assign([ast.Name(names[node.name], ast.Store())], value)

    def statement(self, node, names, loop_update):
        self.tick()
        if node is None or isinstance(node, c_ast.EmptyStatement):
            return []
        if isinstance(node, c_ast.Compound):
            local = names.copy()
            return [item for stmt in node.block_items or [] for item in self.statement(stmt, local, loop_update)]
        if isinstance(node, c_ast.Decl):
            return [self.declare(node, names)]
        if isinstance(node, c_ast.DeclList):
            return [self.declare(item, names) for item in node.decls]
        if isinstance(node, c_ast.ExprList):
            return [item for expr in node.exprs for item in self.statement(expr, names, loop_update)]
        if isinstance(node, c_ast.Assignment):
            target = self.assignment_target(node.lvalue, names)
            value = self.expression(node.rvalue, names)
            if node.op == "=":
                return [ast.Assign([target], value)]
            op = ARITHMETIC.get(node.op.removesuffix("="))
            if op:
                return [ast.AugAssign(target, op(), value)]
        if isinstance(node, c_ast.UnaryOp) and node.op in ("p++", "p--", "++", "--"):
            return [ast.AugAssign(self.assignment_target(node.expr, names), ast.Add() if "+" in node.op else ast.Sub(), constant(1))]
        if isinstance(node, c_ast.If):
            return [ast.If(self.expression(node.cond, names), self.statement(node.iftrue, names.copy(), loop_update),
                           self.statement(node.iffalse, names.copy(), loop_update))]
        if isinstance(node, c_ast.For):
            scoped = names.copy()
            initial = self.statement(node.init, scoped, None)
            condition = constant(True) if node.cond is None else self.expression(node.cond, scoped)
            update = self.statement(node.next, scoped, None)
            body = self.statement(node.stmt, scoped.copy(), update)
            return [*initial, ast.While(condition, [*body, *update], [])]
        if isinstance(node, c_ast.While):
            return [ast.While(self.expression(node.cond, names), self.statement(node.stmt, names.copy(), []), [])]
        if isinstance(node, c_ast.Break) and loop_update is not None:
            return [ast.Break()]
        if isinstance(node, c_ast.Continue) and loop_update is not None:
            return [*loop_update, ast.Continue()]
        if isinstance(node, c_ast.Return) and node.expr is not None:
            return [ast.Return(self.expression(node.expr, names))]
        if isinstance(node, c_ast.FuncCall):
            return [ast.Expr(self.expression(node, names))]
        raise unsupported(node)


def prepare_c(code: str, parameters: tuple[str, ...]) -> ast.FunctionDef:
    if len(code) > MAX_CODE:
        raise JudgeError("代码长度超出练习环境的限制。")
    cleaned = COMMENTS.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), code)
    cleaned = re.sub(r"\bstd::(min|max|abs)\b", r"\1", cleaned)
    cleaned = re.sub(r"\b(bool|true|false)\b", lambda match: {"bool": "_Bool", "true": "1", "false": "0"}[match[0]], cleaned)
    try:
        tree = CParser().parse(cleaned)
    except (ParseError, RecursionError) as error:
        location = re.search(r":(\d+):", str(error))
        line = f"第 {location[1]} 行" if location else "代码"
        raise JudgeError(f"{line}有 C/C++ 语法错误，或使用了不支持的声明。") from error
    if len(tree.ext) != 1 or not isinstance(tree.ext[0], c_ast.FuncDef):
        raise JudgeError("只支持在模板中的 solve 函数里编写解答。")
    function = tree.ext[0]
    declaration = function.decl.type
    if not isinstance(declaration, c_ast.FuncDecl) or function.decl.name != "solve" or not scalar_type(declaration.type):
        raise JudgeError("请保留模板中的 solve 函数，返回整数。")
    expected_arrays = [array for parameter in parameters for array in ((True, False) if parameter.endswith("[]") else (False,))]
    arguments = declaration.args.params if declaration.args else []
    names = {}
    if len(arguments) != len(expected_arrays):
        raise JudgeError("请保留题目模板的参数及数组长度参数。")
    for arg, expected_array in zip(arguments, expected_arrays, strict=True):
        if not isinstance(arg, c_ast.Decl) or not arg.name or arg.name in names:
            raise unsupported(arg)
        if expected_array:
            valid = isinstance(arg.type, (c_ast.ArrayDecl, c_ast.PtrDecl)) and scalar_type(arg.type.type)
        else:
            valid = scalar_type(arg.type)
        if not valid:
            raise unsupported(arg)
        names[arg.name] = f"c_arg_{len(names)}"
    body = Translator().statement(function.body, names, None)
    args = ast.arguments(posonlyargs=[], args=[ast.arg(name) for name in names.values()], kwonlyargs=[], kw_defaults=[], defaults=[])
    return ast.FunctionDef(name="solve", args=args, body=body, decorator_list=[])


def c_arguments(inputs: tuple) -> tuple:
    values = []
    for value in inputs:
        values.append(deepcopy(value))
        if isinstance(value, list):
            values.append(len(value))
    return tuple(values)
