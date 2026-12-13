"""Recursive descent parser for Cairn (SPEC.md Section 3)."""

from __future__ import annotations

import os

from . import ast
from .diag import Diagnostics, Source, Span
from .lexer import lex
from .tokens import EOF, FLOAT, IDENT, INT, KEYWORD, PUNCT, STR, BYTE, UIDENT, Token

ITEM_STARTERS = frozenset({"use", "const", "struct", "enum", "fn"})
STMT_STARTERS = frozenset(
    {"let", "set", "if", "while", "for", "match", "ret", "break", "cont", "call", "region"}
)
CMP_OPS = frozenset({"==", "!=", "<", "<=", ">", ">="})
NAME_KINDS = frozenset({IDENT, UIDENT})


def _stem(path: str) -> str:
    base = os.path.basename(path)
    if base.endswith(".crn"):
        return base[:-4]
    return os.path.splitext(base)[0]


class _Parser:
    def __init__(
        self,
        source: Source,
        diags: Diagnostics,
        tokens: list[Token],
        module: ast.Module,
    ) -> None:
        self.source = source
        self.diags = diags
        self.tokens = tokens
        self.module = module
        self.pos = 0
        self.last = tokens[0]

    # ------------------------------------------------------------------ helpers

    def peek(self, offset: int = 0) -> Token:
        index = self.pos + offset
        if index >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[index]

    def advance(self) -> Token:
        token = self.tokens[self.pos]
        self.last = token
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return token

    def at_eof(self) -> bool:
        return self.peek().kind == EOF

    def at_punct(self, text: str, offset: int = 0) -> bool:
        token = self.peek(offset)
        return token.kind == PUNCT and token.text == text

    def at_kw(self, word: str, offset: int = 0) -> bool:
        token = self.peek(offset)
        return token.kind == KEYWORD and token.text == word

    def eat_punct(self, text: str) -> bool:
        if self.at_punct(text):
            self.advance()
            return True
        return False

    def eat_kw(self, word: str) -> bool:
        if self.at_kw(word):
            self.advance()
            return True
        return False

    def error(self, code: str, span: Span, message: str) -> None:
        self.diags.error(code, span, message)

    def expect_punct(self, text: str) -> Token:
        if self.at_punct(text):
            return self.advance()
        token = self.peek()
        self.error("E0001", token.span, f"expected `{text}`")
        return token

    def expect_kw(self, word: str) -> Token:
        if self.at_kw(word):
            return self.advance()
        token = self.peek()
        self.error("E0001", token.span, f"expected `{word}`")
        return token

    def expect_name(self, what: str = "name") -> Token:
        token = self.peek()
        if token.kind in NAME_KINDS:
            return self.advance()
        self.error("E0001", token.span, f"expected {what}")
        return token

    def expect_member(self) -> Token:
        """A name after `.`. Keywords are legal members, as in `map.set`."""
        token = self.peek()
        if token.kind in NAME_KINDS or token.kind == KEYWORD:
            return self.advance()
        self.error("E0001", token.span, "expected a member name")
        return token

    def span_to_last(self, start: int) -> Span:
        return Span(self.source.path, start, self.last.span.end)

    def expect_semi(self) -> None:
        if self.eat_punct(";"):
            return
        token = self.peek()
        self.error("E0002", token.span, "missing `;`")
        if token.kind == EOF:
            return
        if token.kind == PUNCT and token.text == "}":
            return
        if token.kind == KEYWORD and (
            token.text in STMT_STARTERS or token.text in ITEM_STARTERS
        ):
            return
        while not self.at_eof() and not self.at_punct(";") and not self.at_punct("}"):
            self.advance()
        self.eat_punct(";")

    def recover_stmt(self) -> None:
        while not self.at_eof():
            token = self.peek()
            if token.kind == PUNCT and token.text in (";", "}"):
                if token.text == ";":
                    self.advance()
                return
            if token.kind == KEYWORD and token.text in STMT_STARTERS:
                return
            self.advance()

    def recover_item(self) -> None:
        while not self.at_eof():
            token = self.peek()
            if token.kind == PUNCT and token.text == ";":
                self.advance()
                return
            if token.kind == KEYWORD and token.text in ITEM_STARTERS:
                return
            self.advance()

    # -------------------------------------------------------------------- items

    def parse(self) -> ast.Module:
        while not self.at_eof():
            before = self.pos
            token = self.peek()
            if token.bad:
                self.advance()
                continue
            if token.kind == KEYWORD and token.text == "use":
                self.module.uses.append(self.parse_use())
            elif token.kind == KEYWORD and token.text == "const":
                self.module.consts.append(self.parse_const())
            elif token.kind == KEYWORD and token.text == "struct":
                self.module.structs.append(self.parse_struct())
            elif token.kind == KEYWORD and token.text == "enum":
                self.module.enums.append(self.parse_enum())
            elif token.kind == KEYWORD and token.text == "fn":
                self.module.fns.append(self.parse_fn())
            else:
                self.error("E0001", token.span, f"unexpected token `{token.text}`")
                self.recover_item()
            if self.pos == before:
                self.advance()
        return self.module

    def parse_use(self) -> ast.Use:
        start = self.advance().span.start
        path = [self.expect_name("module name").text]
        while self.eat_punct("."):
            path.append(self.expect_name("module name").text)
        self.expect_semi()
        return ast.Use(path, self.span_to_last(start))

    def parse_const(self) -> ast.Const:
        start = self.advance().span.start
        name = self.expect_name("constant name").text
        self.expect_punct(":")
        type_node = self.parse_type()
        self.expect_punct("=")
        value = self.parse_expr()
        self.expect_semi()
        return ast.Const(name, type_node, value, self.span_to_last(start))

    def parse_struct(self) -> ast.Struct:
        start = self.advance().span.start
        name = self.expect_name("struct name").text
        self.expect_punct("{")
        fields: list[ast.FieldDecl] = []
        while not self.at_punct("}") and not self.at_eof():
            before = self.pos
            field_start = self.peek().span.start
            field_name = self.expect_name("field name").text
            self.expect_punct(":")
            field_type = self.parse_type()
            fields.append(
                ast.FieldDecl(field_name, field_type, self.span_to_last(field_start))
            )
            if not self.eat_punct(","):
                break
            if self.pos == before:
                self.advance()
        self.expect_punct("}")
        return ast.Struct(name, fields, self.span_to_last(start))

    def parse_enum(self) -> ast.Enum:
        start = self.advance().span.start
        name = self.expect_name("enum name").text
        self.expect_punct("{")
        variants: list[ast.Variant] = []
        while not self.at_punct("}") and not self.at_eof():
            variant_start = self.peek().span.start
            variant_name = self.expect_name("variant name").text
            params: list[ast.TypeNode] = []
            if self.eat_punct("("):
                params = self.parse_type_list(")")
                self.expect_punct(")")
            variants.append(
                ast.Variant(
                    variant_name, params, self.span_to_last(variant_start)
                )
            )
            if not self.eat_punct(","):
                break
        self.expect_punct("}")
        return ast.Enum(name, variants, self.span_to_last(start))

    def parse_fn(self) -> ast.Fn:
        start = self.advance().span.start
        name = self.expect_name("function name").text
        self.expect_punct("(")
        params: list[ast.Param] = []
        while not self.at_punct(")") and not self.at_eof():
            param_start = self.peek().span.start
            param_name = self.expect_name("parameter name").text
            self.expect_punct(":")
            mode = None
            if self.at_kw("view") or self.at_kw("mut"):
                mode = self.advance().text
            param_type = self.parse_type()
            params.append(
                ast.Param(
                    param_name, mode, param_type, self.span_to_last(param_start)
                )
            )
            if not self.eat_punct(","):
                break
        self.expect_punct(")")
        self.expect_punct("->")
        ret = self.parse_type()
        body = self.parse_block()
        return ast.Fn(name, params, ret, body, self.span_to_last(start))

    # -------------------------------------------------------------------- types

    def parse_type(self) -> ast.TypeNode:
        token = self.peek()
        if token.bad:
            self.advance()
            return ast.TypeName(token.span, "unit")
        start = token.span.start
        if self.eat_punct("["):
            if self.eat_punct("]"):
                elem = self.parse_type()
                return ast.SliceType(self.span_to_last(start), elem)
            elem = self.parse_type()
            if self.eat_punct(";"):
                length_token = self.peek()
                if length_token.kind == INT:
                    self.advance()
                    length: int | str = int(length_token.value)
                elif length_token.kind in NAME_KINDS:
                    self.advance()
                    length = length_token.text
                else:
                    self.error(
                        "E0001", length_token.span, "expected array length"
                    )
                    length = 0
                self.expect_punct("]")
                return ast.ArrayType(self.span_to_last(start), elem, length)
            self.error(
                "E0001",
                self.peek().span,
                "expected `;` in array type; slice types are written `[]T`",
            )
            self.expect_punct("]")
            return ast.SliceType(self.span_to_last(start), elem)
        if self.eat_kw("fn"):
            self.expect_punct("(")
            params = self.parse_type_list(")")
            self.expect_punct(")")
            self.expect_punct("->")
            ret = self.parse_type()
            return ast.FnTypeNode(self.span_to_last(start), params, ret)
        name_token = self.expect_name("type name")
        if self.eat_punct("["):
            args = self.parse_type_list("]")
            self.expect_punct("]")
            return ast.GenericType(
                self.span_to_last(start), name_token.text, args
            )
        return ast.TypeName(name_token.span, name_token.text)

    def parse_type_list(self, closer: str) -> list[ast.TypeNode]:
        items: list[ast.TypeNode] = []
        while not self.at_punct(closer) and not self.at_eof():
            items.append(self.parse_type())
            if self.eat_punct(","):
                continue
            break
        return items

    # --------------------------------------------------------------- statements

    def parse_block(self) -> ast.Block:
        start = self.expect_punct("{").span.start
        stmts: list[ast.Stmt] = []
        while not self.at_punct("}") and not self.at_eof():
            before = self.pos
            stmt = self.parse_stmt()
            if stmt is not None:
                stmts.append(stmt)
            if self.pos == before:
                self.advance()
        if self.at_punct("}"):
            self.advance()
        else:
            self.error("E0001", self.peek().span, "unterminated block")
        return ast.Block(self.span_to_last(start), stmts)

    def parse_stmt(self) -> ast.Stmt | None:
        token = self.peek()
        if token.bad:
            self.advance()
            return None
        if token.kind != KEYWORD:
            self.error("E0001", token.span, f"expected a statement, got `{token.text}`")
            self.recover_stmt()
            return None
        word = token.text
        if word == "let":
            return self.parse_let()
        if word == "set":
            return self.parse_set()
        if word == "if":
            return self.parse_if()
        if word == "while":
            return self.parse_while()
        if word == "for":
            return self.parse_for()
        if word == "match":
            return self.parse_match()
        if word == "ret":
            return self.parse_ret()
        if word == "break":
            start = self.advance().span.start
            self.expect_semi()
            return ast.Break(self.span_to_last(start))
        if word == "cont":
            start = self.advance().span.start
            self.expect_semi()
            return ast.Cont(self.span_to_last(start))
        if word == "call":
            start = self.advance().span.start
            call = self.parse_call()
            self.expect_semi()
            return ast.CallStmt(self.span_to_last(start), call)
        if word == "region":
            start = self.advance().span.start
            body = self.parse_block()
            return ast.Region(self.span_to_last(start), body)
        self.error("E0001", token.span, f"unexpected token `{word}`")
        self.recover_stmt()
        return None

    def parse_let(self) -> ast.Let:
        start = self.advance().span.start
        name_token = self.expect_name("binding name")
        if self.eat_punct(":"):
            type_node = self.parse_type()
        else:
            self.error(
                "E0105", name_token.span, "let requires a type annotation"
            )
            type_node = ast.TypeName(name_token.span, "unit")
        self.expect_punct("=")
        init = self.parse_expr()
        self.expect_semi()
        return ast.Let(self.span_to_last(start), name_token.text, type_node, init)

    def parse_set(self) -> ast.Set:
        start = self.advance().span.start
        place = self.parse_place()
        self.expect_punct("=")
        value = self.parse_expr()
        self.expect_semi()
        return ast.Set(self.span_to_last(start), place, value)

    def parse_place(self) -> ast.Expr:
        token = self.expect_name("place")
        place: ast.Expr = ast.Name(token.span, token.text)
        while True:
            if self.eat_punct("."):
                name_token = self.expect_member()
                place = ast.Field(
                    place.span.merge(name_token.span), place, name_token.text
                )
            elif self.eat_punct("["):
                index = self.parse_expr()
                self.expect_punct("]")
                place = ast.Index(self.span_to_last(token.span.start), place, index)
            else:
                break
        return place

    def parse_if(self) -> ast.If:
        start = self.advance().span.start
        cond = self.parse_expr()
        if isinstance(cond, ast.StructLit):
            self.error(
                "E0006",
                cond.span,
                "struct literal in a condition must be parenthesised",
            )
        then = self.parse_block()
        els: ast.Block | ast.If | None = None
        if self.eat_kw("else"):
            if self.at_kw("if"):
                els = self.parse_if()
            else:
                els = self.parse_block()
        return ast.If(self.span_to_last(start), cond, then, els)

    def parse_while(self) -> ast.While:
        start = self.advance().span.start
        cond = self.parse_expr()
        if isinstance(cond, ast.StructLit):
            self.error(
                "E0006",
                cond.span,
                "struct literal in a condition must be parenthesised",
            )
        body = self.parse_block()
        return ast.While(self.span_to_last(start), cond, body)

    def parse_for(self) -> ast.For:
        start = self.advance().span.start
        name = self.expect_name("loop variable").text
        self.expect_kw("in")
        first = self.parse_expr()
        if self.eat_punct(".."):
            end = self.parse_expr()
            src: ast.Expr = ast.ForRange(first.span.merge(end.span), first, end)
        else:
            place = ast.as_place(first)
            if place is None:
                self.error("E0001", first.span, "for source is not a place")
                place = first
            src = ast.ForIter(place.span, place)
        body = self.parse_block()
        return ast.For(self.span_to_last(start), name, src, body)

    def parse_match(self) -> ast.Match:
        start = self.advance().span.start
        subject = self.parse_expr()
        self.expect_punct("{")
        arms: list[ast.Arm] = []
        while not self.at_punct("}") and not self.at_eof():
            before = self.pos
            arm_start = self.peek().span.start
            pattern = self.parse_pattern()
            self.expect_punct("=>")
            body = self.parse_block()
            arms.append(
                ast.Arm(pattern, body, self.span_to_last(arm_start))
            )
            if not self.eat_punct(","):
                break
            if self.pos == before:
                self.advance()
        self.expect_punct("}")
        return ast.Match(self.span_to_last(start), subject, arms)

    def parse_ret(self) -> ast.Ret:
        start = self.advance().span.start
        value = self.parse_expr()
        self.expect_semi()
        return ast.Ret(self.span_to_last(start), value)

    # ---------------------------------------------------------------- patterns

    def parse_pattern(self) -> ast.Pattern:
        token = self.peek()
        if token.bad:
            self.advance()
            return ast.PWild(token.span)
        if token.kind == INT:
            self.advance()
            return ast.PInt(token.span, int(token.value))
        if token.kind == STR:
            self.advance()
            return ast.PStr(token.span, token.value)
        if token.kind == KEYWORD and token.text in ("true", "false"):
            self.advance()
            return ast.PBool(token.span, token.text == "true")
        if token.kind == IDENT:
            self.advance()
            if token.text == "_":
                return ast.PWild(token.span)
            return ast.PBind(token.span, token.text)
        if token.kind == UIDENT:
            self.advance()
            args: list[ast.Pattern] = []
            if self.eat_punct("("):
                while not self.at_punct(")") and not self.at_eof():
                    args.append(self.parse_pattern())
                    if self.eat_punct(","):
                        continue
                    break
                self.expect_punct(")")
            return ast.PVariant(self.span_to_last(token.span.start), token.text, args)
        self.error("E0001", token.span, "expected a pattern")
        if not self.at_eof() and not self.at_punct("}") and not self.at_punct("=>"):
            self.advance()
        return ast.PWild(token.span)

    # ------------------------------------------------------------- expressions

    def parse_expr(self) -> ast.Expr:
        return self.parse_or()

    def parse_or(self) -> ast.Expr:
        left = self.parse_and()
        while self.at_kw("or"):
            self.advance()
            right = self.parse_and()
            left = ast.Binary(left.span.merge(right.span), "or", left, right)
        return left

    def parse_and(self) -> ast.Expr:
        left = self.parse_not()
        while self.at_kw("and"):
            self.advance()
            right = self.parse_not()
            left = ast.Binary(left.span.merge(right.span), "and", left, right)
        return left

    def parse_not(self) -> ast.Expr:
        if self.at_kw("not"):
            token = self.advance()
            operand = self.parse_not()
            return ast.Unary(token.span.merge(operand.span), "not", operand)
        return self.parse_cmp()

    def parse_cmp(self) -> ast.Expr:
        left = self.parse_bitor()
        token = self.peek()
        if token.kind == PUNCT and token.text in CMP_OPS:
            self.advance()
            right = self.parse_bitor()
            left = ast.Binary(left.span.merge(right.span), token.text, left, right)
            if self.peek().kind == PUNCT and self.peek().text in CMP_OPS:
                self.error(
                    "E0001",
                    self.peek().span,
                    "comparison is non-associative",
                )
                while self.peek().kind == PUNCT and self.peek().text in CMP_OPS:
                    self.advance()
                    self.parse_bitor()
        return left

    def parse_bitor(self) -> ast.Expr:
        left = self.parse_bitxor()
        while self.at_punct("|"):
            self.advance()
            right = self.parse_bitxor()
            left = ast.Binary(left.span.merge(right.span), "|", left, right)
        return left

    def parse_bitxor(self) -> ast.Expr:
        left = self.parse_bitand()
        while self.at_punct("^"):
            self.advance()
            right = self.parse_bitand()
            left = ast.Binary(left.span.merge(right.span), "^", left, right)
        return left

    def parse_bitand(self) -> ast.Expr:
        left = self.parse_shift()
        while self.at_punct("&"):
            self.advance()
            right = self.parse_shift()
            left = ast.Binary(left.span.merge(right.span), "&", left, right)
        return left

    def parse_shift(self) -> ast.Expr:
        left = self.parse_add()
        while self.at_punct("<<") or self.at_punct(">>"):
            token = self.advance()
            right = self.parse_add()
            left = ast.Binary(left.span.merge(right.span), token.text, left, right)
        return left

    def parse_add(self) -> ast.Expr:
        left = self.parse_mul()
        while True:
            token = self.peek()
            if token.kind == PUNCT and token.text in ("+", "-", "+%", "-%"):
                self.advance()
                right = self.parse_mul()
                left = ast.Binary(left.span.merge(right.span), token.text, left, right)
            else:
                return left

    def parse_mul(self) -> ast.Expr:
        left = self.parse_cast()
        while True:
            token = self.peek()
            if token.kind == PUNCT and token.text in ("*", "/", "%", "*%"):
                self.advance()
                right = self.parse_cast()
                left = ast.Binary(left.span.merge(right.span), token.text, left, right)
            else:
                return left

    def parse_cast(self) -> ast.Expr:
        value = self.parse_unary()
        while self.at_kw("as"):
            self.advance()
            type_node = self.parse_type()
            value = ast.Cast(value.span.merge(type_node.span), value, type_node)
        return value

    def parse_unary(self) -> ast.Expr:
        ops: list[Token] = []
        while self.at_punct("-") or self.at_punct("~"):
            ops.append(self.advance())
        operand = self.parse_postfix()
        for token in reversed(ops):
            operand = ast.Unary(token.span.merge(operand.span), token.text, operand)
        return operand

    def parse_postfix(self) -> ast.Expr:
        base = self.parse_primary()
        while True:
            if self.eat_punct("."):
                name_token = self.expect_member()
                base = ast.Field(base.span.merge(name_token.span), base, name_token.text)
            elif self.eat_punct("["):
                index = self.parse_expr()
                self.expect_punct("]")
                base = ast.Index(base.span.merge(self.last.span), base, index)
            else:
                return base

    def parse_primary(self) -> ast.Expr:
        token = self.peek()
        if token.bad:
            self.advance()
            if token.kind == STR:
                return ast.StrLit(token.span, token.text, token.value)
            if token.kind == BYTE:
                return ast.ByteLit(token.span, int(token.value))
            if token.kind == INT:
                return ast.IntLit(token.span, token.text, int(token.value))
            return ast.Name(token.span, "<error>")
        if token.kind == INT:
            self.advance()
            return ast.IntLit(token.span, token.text, int(token.value))
        if token.kind == FLOAT:
            self.advance()
            return ast.FloatLit(token.span, token.text, float(token.value))
        if token.kind == STR:
            self.advance()
            return ast.StrLit(token.span, token.text, token.value)
        if token.kind == BYTE:
            self.advance()
            return ast.ByteLit(token.span, int(token.value))
        if token.kind == KEYWORD and token.text in ("true", "false"):
            self.advance()
            return ast.BoolLit(token.span, token.text == "true")
        if self.at_punct("("):
            start = self.advance().span.start
            if self.eat_punct(")"):
                return ast.UnitLit(self.span_to_last(start))
            inner = self.parse_expr()
            self.expect_punct(")")
            return ast.Paren(self.span_to_last(start), inner)
        if self.at_punct("["):
            return self.parse_array_lit()
        if token.kind == IDENT:
            if self.peek(1).kind == PUNCT and self.peek(1).text == "(":
                return self.parse_call()
            if (
                self.peek(1).kind == PUNCT
                and self.peek(1).text == "."
                and (self.peek(2).kind in NAME_KINDS or self.peek(2).kind == KEYWORD)
                and self.peek(3).kind == PUNCT
                and self.peek(3).text == "("
            ):
                return self.parse_call()
            self.advance()
            return ast.Name(token.span, token.text)
        if token.kind == UIDENT:
            if self.at_punct("{", 1):
                return self.parse_struct_lit()
            if self.at_punct("(", 1):
                return self.parse_variant_lit()
            self.advance()
            return ast.VariantLit(token.span, token.text, [])
        self.error("E0001", token.span, f"expected an expression, got `{token.text}`")
        if (
            token.kind != EOF
            and not (token.kind == PUNCT and token.text in ("}", "]", ")", ";", ",", "=>"))
        ):
            self.advance()
        return ast.Name(token.span, "<error>")

    def parse_call(self) -> ast.Call:
        first = self.expect_name("function name")
        module: str | None = None
        start = first.span.start
        if self.eat_punct("."):
            module = first.text
            first = self.expect_member()
        self.expect_punct("(")
        args = self.parse_args()
        self.expect_punct(")")
        return ast.Call(self.span_to_last(start), module, first.text, args)

    def parse_args(self) -> list[ast.Expr]:
        args: list[ast.Expr] = []
        while not self.at_punct(")") and not self.at_eof():
            if self.at_kw("mut") or self.at_kw("view"):
                token = self.advance()
                operand = self.parse_unary()
                # The marker is not part of the expression tree. The checker
                # reads the parameter mode; the formatter reads this attribute.
                operand.arg_mode = token.text
                args.append(operand)
            else:
                args.append(self.parse_expr())
            if self.eat_punct(","):
                continue
            break
        return args

    def parse_array_lit(self) -> ast.ArrayLit:
        start = self.advance().span.start
        if self.eat_punct("]"):
            return ast.ArrayLit(self.span_to_last(start), [], None)
        first = self.parse_expr()
        if self.eat_punct(";"):
            count = self.parse_expr()
            self.eat_punct(",")
            self.expect_punct("]")
            return ast.ArrayLit(self.span_to_last(start), [], (first, count))
        elems = [first]
        while self.eat_punct(","):
            if self.at_punct("]"):
                break
            elems.append(self.parse_expr())
        self.expect_punct("]")
        return ast.ArrayLit(self.span_to_last(start), elems, None)

    def parse_struct_lit(self) -> ast.StructLit:
        name_token = self.advance()
        start = name_token.span.start
        self.expect_punct("{")
        fields: list[ast.FieldInit] = []
        while not self.at_punct("}") and not self.at_eof():
            if self.peek().kind in NAME_KINDS and self.at_punct(":", 1):
                field_name = self.advance().text
                self.advance()
                value = self.parse_expr()
                fields.append(
                    ast.FieldInit(field_name, value, value.span)
                )
            else:
                value = self.parse_expr()
                fields.append(ast.FieldInit(None, value, value.span))
            if not self.eat_punct(","):
                break
        self.expect_punct("}")
        return ast.StructLit(self.span_to_last(start), name_token.text, fields)

    def parse_variant_lit(self) -> ast.VariantLit:
        name_token = self.advance()
        start = name_token.span.start
        self.expect_punct("(")
        args = self.parse_args()
        self.expect_punct(")")
        return ast.VariantLit(self.span_to_last(start), name_token.text, args)


def parse_module(source: Source, diags: Diagnostics) -> ast.Module | None:
    tokens = lex(source, diags)
    module = ast.Module(
        path=source.path,
        name=_stem(source.path),
        span=Span(source.path, 0, len(source.data)),
    )
    for token in tokens:
        if token.leading:
            module.comments.extend(token.leading)
    parser = _Parser(source, diags, tokens, module)
    return parser.parse()


def parse_file(path: str, data: bytes, diags: Diagnostics) -> ast.Module | None:
    source = diags.add_source(path, data)
    module = parse_module(source, diags)
    if module is not None:
        module.path = source.path
        module.name = _stem(source.path)
    return module
