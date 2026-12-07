"""Транслятор учебного конфигурационного языка, вариант 9."""

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
import sys


class ConfigError(ValueError):
    """Ошибка исходной конфигурации с координатами."""


@dataclass(frozen=True)
class Token:
    """Лексема и ее положение в исходном тексте."""

    kind: str
    text: str
    line: int
    column: int


def fail(token, message):
    """Сообщить об ошибке в месте указанной лексемы."""
    raise ConfigError(
        f"Строка {token.line}, столбец {token.column}: {message}"
    )


def tokenize(source):
    """Разбить текст на лексемы, пропуская пробелы и комментарии."""
    tokens = []
    pos, line, column = 0, 1, 1

    def advance(text):
        nonlocal pos, line, column
        pos += len(text)
        if "\n" in text:
            line += text.count("\n")
            column = len(text.rsplit("\n", 1)[1]) + 1
        else:
            column += len(text)

    while pos < len(source):
        char = source[pos]
        start = Token("", char, line, column)
        if char.isspace():
            advance(char)
            continue
        if source.startswith("//", pos):
            end = source.find("\n", pos)
            advance(source[pos:end if end >= 0 else len(source)])
            continue
        if source.startswith("{{!--", pos):
            end = source.find("--}}", pos + 5)
            if end < 0:
                fail(start, "не закрыт многострочный комментарий")
            advance(source[pos:end + 4])
            continue
        pair = source[pos:pos + 2]
        if pair in (":=", "#{"):
            tokens.append(Token(pair, pair, line, column))
            advance(pair)
            continue
        if char in "()[]=,+-*/}":
            tokens.append(Token(char, char, line, column))
            advance(char)
            continue
        if char.isascii() and (char.isalpha() or char.isdigit()):
            end = pos
            while end < len(source):
                current = source[end]
                if not (current.isascii() and current.isalnum()):
                    break
                end += 1
            word = source[pos:end]
            if word.isalpha():
                kind = "NAME"
            elif word.isdigit() and not word.startswith("0"):
                kind = "NUMBER"
            else:
                fail(start, f"недопустимое число или имя: {word!r}")
            tokens.append(Token(kind, word, line, column))
            advance(word)
            continue
        fail(start, f"недопустимый символ {char!r}")
    tokens.append(Token("EOF", "", line, column))
    return tokens


class Parser:
    """Рекурсивный спуск и вычисление констант при трансляции."""

    def __init__(self, source):
        self.tokens = tokenize(source)
        self.index = 0
        self.constants = {}

    @property
    def current(self):
        """Текущая лексема."""
        return self.tokens[self.index]

    def take(self, kind):
        """Проверить и прочитать ожидаемую лексему."""
        token = self.current
        if token.kind != kind:
            fail(token, f"ожидалось {kind!r}, получено {token.text!r}")
        self.index += 1
        return token

    def parse(self):
        """Прочитать объявления и единственное итоговое значение."""
        while (self.current.kind == "NAME"
               and self.tokens[self.index + 1].kind == ":="):
            name = self.take("NAME")
            if name.text == "table":
                fail(name, "имя table зарезервировано")
            if name.text in self.constants:
                fail(name, f"константа {name.text!r} уже объявлена")
            self.take(":=")
            self.constants[name.text] = self.value()
        result = self.value()
        self.take("EOF")
        return result

    def value(self):
        """Прочитать число, словарь или константное выражение."""
        token = self.current
        if token.kind == "NUMBER":
            self.take("NUMBER")
            return int(token.text)
        if token.kind == "NAME" and token.text == "table":
            return self.table()
        if token.kind == "#{":
            return self.expression()
        fail(token, "ожидалось число, table([...]) или #{...}")

    def table(self):
        """Прочитать словарь, включая вложенные значения."""
        self.take("NAME")
        self.take("(")
        self.take("[")
        result = {}
        if self.current.kind != "]":
            while True:
                name = self.take("NAME")
                if name.text in result:
                    fail(name, f"повтор ключа {name.text!r}")
                self.take("=")
                result[name.text] = self.value()
                if self.current.kind != ",":
                    break
                self.take(",")
                if self.current.kind == "]":
                    break
        self.take("]")
        self.take(")")
        return result

    def operand(self):
        """Прочитать значение либо имя ранее объявленной константы."""
        token = self.current
        if token.kind == "NAME" and token.text != "table":
            self.take("NAME")
            if token.text not in self.constants:
                fail(token, f"неизвестная константа {token.text!r}")
            return self.constants[token.text]
        return self.value()

    def expression(self):
        """Вычислить бинарную префиксную операцию или ссылку #{имя}."""
        self.take("#{")
        operation = self.current
        if (operation.kind in ("+", "-", "*", "/")
                or (operation.text == "pow"
                    and self.tokens[self.index + 1].kind != "}")):
            self.index += 1
            left = self.operand()
            right = self.operand()
            self.take("}")
            if not all(isinstance(x, (int, float)) for x in (left, right)):
                fail(operation, "операция требует два числа")
            try:
                if operation.text == "+":
                    result = left + right
                elif operation.text == "-":
                    result = left - right
                elif operation.text == "*":
                    result = left * right
                elif operation.text == "/":
                    result = left / right
                else:
                    result = left ** right
            except (ArithmeticError, ValueError) as error:
                fail(operation, f"ошибка вычисления: {error}")
            if isinstance(result, complex):
                fail(operation, "комплексный результат не поддерживается")
            if isinstance(result, float) and not math.isfinite(result):
                fail(operation, "результат не является конечным числом")
            return result
        if operation.kind != "NAME":
            fail(operation, "ожидалась операция или имя константы")
        result = self.operand()
        self.take("}")
        return result


def parse(source):
    """Преобразовать исходный текст в числовое значение или словарь."""
    try:
        return Parser(source).parse()
    except RecursionError as error:
        raise ConfigError("Превышена допустимая глубина вложенности") from error
    except ValueError as error:
        if isinstance(error, ConfigError):
            raise
        raise ConfigError(f"Ошибка числового значения: {error}") from error


def to_yaml(value, indent=0):
    """Сериализовать поддерживаемые типы в YAML без внешних библиотек."""
    if not isinstance(value, dict):
        try:
            rendered = str(value)
        except ValueError as error:
            raise ConfigError("Результат слишком велик для записи") from error
        if isinstance(value, float) and "e" in rendered:
            mantissa, exponent = rendered.split("e")
            if "." not in mantissa:
                mantissa += ".0"
            rendered = mantissa + "e" + exponent
        return rendered + "\n"
    if not value:
        return " " * indent + "{}\n"
    lines = []
    for name, item in value.items():
        # Кавычки защищают имена yes, no, null и другие YAML-слова.
        key = json.dumps(name)
        prefix = " " * indent + key + ":"
        if isinstance(item, dict) and item:
            lines.append(prefix + "\n" + to_yaml(item, indent + 2))
        else:
            rendered = "{}" if isinstance(item, dict) else to_yaml(item).strip()
            lines.append(prefix + " " + rendered + "\n")
    return "".join(lines)


def main(argv=None):
    """Прочитать входной файл и записать YAML по ключам CLI."""
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("-i", "--input", required=True, type=Path)
    cli.add_argument("-o", "--output", required=True, type=Path)
    args = cli.parse_args(argv)
    try:
        if args.input.resolve() == args.output.resolve():
            raise ConfigError("Входной и выходной файлы должны отличаться")
        source = args.input.read_text(encoding="utf-8-sig")
        output = to_yaml(parse(source))
        args.output.write_text(output, encoding="utf-8")
    except (ConfigError, OSError, UnicodeError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
