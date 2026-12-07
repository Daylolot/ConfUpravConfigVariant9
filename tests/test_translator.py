"""Проверки синтаксиса, вычислений, YAML и командной строки."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from translator import ConfigError, parse, to_yaml, tokenize


ROOT = Path(__file__).resolve().parents[1]


class LanguageTests(unittest.TestCase):
    """Все конструкции языка, включая их вложенность."""

    def test_positive_integers(self):
        """Литералы соответствуют регулярному выражению задания."""
        for source in ("1", "25", "10000", "9" * 100):
            with self.subTest(source=source):
                self.assertEqual(parse(source), int(source))

    def test_comments(self):
        """Оба комментария работают между значимыми лексемами."""
        source = """// Начало
        a {{!-- определение --}} := 2
        table([ // ключ
          x = #{+ a {{!-- // текст\n еще текст --}} 1}
        ]) // конец без переноса"""
        self.assertEqual(parse(source), {"x": 3})

    def test_multiline_comment_hides_syntax(self):
        """Внутри комментария синтаксис языка не разбирается."""
        self.assertEqual(parse("{{!-- @ table([ #{ --}} 5"), 5)

    def test_line_comment_hides_multiline_opener(self):
        """Маркеры внутри однострочного комментария игнорируются."""
        self.assertEqual(parse("// {{!--\n7"), 7)

    def test_tables(self):
        """Пустые, непустые и вложенные словари."""
        cases = [
            ("table([])", {}),
            ("table([a=1])", {"a": 1}),
            ("table([a=1, b=2,])", {"a": 1, "b": 2}),
            ("table([a=table([b=table([c=3])]),d=table([])])",
             {"a": {"b": {"c": 3}}, "d": {}}),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(parse(source), expected)

    def test_names_case_and_reserved_key(self):
        """Имена регистрозависимы, table разрешено как ключ словаря."""
        self.assertEqual(
            parse("table([a=1,A=2,table=3])"),
            {"a": 1, "A": 2, "table": 3},
        )

    def test_operations(self):
        """Пять операций с точным порядком аргументов."""
        cases = [
            ("#{+ 8 3}", 11), ("#{- 8 3}", 5),
            ("#{* 8 3}", 24), ("#{/ 8 2}", 4),
            ("#{/ 5 2}", 2.5), ("#{pow 2 3}", 8),
            ("#{- 1 2}", -1), ("#{- 1 1}", 0),
            ("#{pow 2 #{- 1 2}}", 0.5),
            ("#{pow 9 #{/ 1 2}}", 3.0),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(parse(source), expected)

    def test_nested_operations(self):
        """Вложенность охватывает все операции."""
        self.assertEqual(parse("#{/ #{* #{+ 2 3} #{pow 2 3}} "
                               "#{- 10 6}}"), 10)

    def test_constant_dependencies(self):
        """Значения констант вычисляются в порядке объявления."""
        source = "a:=5 b:=#{+ a 2} table([x=#{* b a}])"
        self.assertEqual(parse(source), {"x": 35})

    def test_dictionary_constants(self):
        """Константа может содержать вложенный словарь и выражения."""
        source = ("n:=3 a:=table([x=#{+ n 1}, b=table([])]) "
                  "b:=#{a} table([first=#{a},second=#{b}])")
        item = {"x": 4, "b": {}}
        self.assertEqual(parse(source), {"first": item, "second": item})

    def test_pow_constant(self):
        """Имя pow различается с операцией по контексту."""
        self.assertEqual(parse("pow:=2 #{pow pow 3}"), 8)
        self.assertEqual(parse("pow:=2 #{pow}"), 2)

    def test_invalid_language(self):
        """Неверные числа, имена, разделители, выражения и объявления."""
        cases = [
            "", "// только комментарий", "0", "01", "-1", "1.5",
            "a1:=2 3", "a_b:=2 3", "я:=2 3", "1a", "@",
            "table([a=0])", "table([a=1 b=2])", "table([a:1])",
            "table([a=1,a=2])", "table([a=1)", "table([a=1]",
            "table([,])", "table([a=1,,])", "table([a=])",
            "table([a=table([b=1,b=2])])", "table([a=table([b=1])",
            "table([a=1]) 2", "1 2", "a:=1", "a:=1 a:=2 3",
            "table:=1 2", "a:=#{a} 1", "a:=#{b} b:=1 2",
            "#{missing}", "a:=2 a", "#{+ 1}", "#{+ 1 2 3}",
            "#{+ 1 2", "#{% 1 2}", "#{pow 2}", "#{pow(2,3)}",
            "#{1}", "#{}", "#{+ table([]) 1}",
            "a:=table([]) #{* a 2}", "{{!-- не закрыт",
            "table([a=1, {{!-- не закрыт])",
            "#{/ 1 #{- 2 2}}", "#{pow #{- 1 2} #{/ 1 2}}",
            "#{pow #{- 1 1} #{- 1 2}}",
        ]
        for source in cases:
            with self.subTest(source=source):
                with self.assertRaises(ConfigError):
                    parse(source)

    def test_nonfinite_result(self):
        """Переполнение вещественного результата выявляется."""
        with self.assertRaises(ConfigError):
            parse("#{pow #{/ 10 3} 10000}")

    def test_error_coordinates(self):
        """Координаты учитывают многострочный комментарий."""
        with self.assertRaisesRegex(ConfigError, "Строка 4, столбец 3"):
            parse("{{!--\nтекст\n--}}\n  @")

    def test_unterminated_comment_coordinates(self):
        """Ошибка указывает начало незакрытого комментария."""
        with self.assertRaisesRegex(ConfigError, "Строка 2, столбец 1"):
            tokenize("// начало\n{{!--")

    def test_excessive_depth(self):
        """Чрезмерная вложенность дает управляемую ошибку."""
        source = "table([a=" * 1500 + "1" + "])" * 1500
        with self.assertRaises(ConfigError):
            parse(source)

    def test_yaml(self):
        """YAML сохраняет структуру и экранирует специальные ключи."""
        value = {"yes": 1, "null": {"x": -2}, "empty": {}, "n": 2.5}
        self.assertEqual(to_yaml(value),
                         '"yes": 1\n"null":\n  "x": -2\n'
                         '"empty": {}\n"n": 2.5\n')
        self.assertEqual(to_yaml({}), "{}\n")
        self.assertEqual(to_yaml(25), "25\n")

    def test_examples(self):
        """Оба примера дают заранее рассчитанный результат."""
        expected = {
            "server": {
                "http": {"port": 8080, "workers": 4, "memory": 2048,
                         "timeout": 30},
                "database": {"port": 5432, "connections": 16,
                             "replicas": 3},
            },
            "greenhouse": {
                "lighting": {"hours": 16, "power": 240},
                "watering": {"cycles": 4.0, "liters": 2.5, "reserve": 10},
                "sensor": {"interval": 15, "attempts": 3},
            },
        }
        for name, value in expected.items():
            with self.subTest(example=name):
                source = ROOT / "examples" / (name + ".conf")
                self.assertEqual(parse(source.read_text()), value)
                output = source.with_suffix(".yaml").read_text()
                self.assertEqual(to_yaml(value), output)

    def test_yaml_scientific_notation(self):
        """В экспоненциальной записи сохраняется вещественный тип YAML."""
        self.assertEqual(to_yaml(1e20), "1.0e+20\n")
        self.assertEqual(to_yaml({"x": 1e-20}), '"x": 1.0e-20\n')


class CLITests(unittest.TestCase):
    """Интеграционные проверки реального запуска программы."""

    def setUp(self):
        """Подготовить отдельный временный каталог."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / "input.conf"
        self.output = Path(self.directory.name) / "output.yaml"

    def run_cli(self, *args):
        """Запустить CLI как отдельный процесс."""
        return subprocess.run(
            [sys.executable, str(ROOT / "translator.py"), *map(str, args)],
            capture_output=True, text=True, check=False,
        )

    def test_success_with_bom(self):
        """CLI читает UTF-8 BOM и создает ожидаемый файл."""
        self.source.write_text("table([a=2])", encoding="utf-8-sig")
        result = self.run_cli("--input", self.source,
                              "--output", self.output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_text(), '"a": 2\n')
        self.assertEqual(result.stdout, "")

    def test_syntax_error_preserves_output(self):
        """Синтаксическая ошибка не затирает существующий результат."""
        self.source.write_text("table([a=])")
        self.output.write_text("saved\n")
        result = self.run_cli("-i", self.source, "-o", self.output)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Строка", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.output.read_text(), "saved\n")

    def test_missing_input(self):
        """Отсутствующий входной файл обрабатывается без traceback."""
        result = self.run_cli("-i", self.source, "-o", self.output)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.output.exists())

    def test_missing_output_directory(self):
        """Ошибка записи возвращает ненулевой код."""
        self.source.write_text("1")
        result = self.run_cli("-i", self.source, "-o",
                              self.output / "missing.yaml")
        self.assertEqual(result.returncode, 1)

    def test_same_file(self):
        """CLI защищает исходный текст от перезаписи собой."""
        self.source.write_text("25")
        result = self.run_cli("-i", self.source, "-o", self.source)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.source.read_text(), "25")

    def test_invalid_encoding(self):
        """Некорректная кодировка диагностируется."""
        self.source.write_bytes(b"\xff")
        result = self.run_cli("-i", self.source, "-o", self.output)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)

    def test_required_flags(self):
        """Пути задаются обязательными ключами."""
        for args in ((), ("-i", self.source), ("-o", self.output)):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*args).returncode, 2)

    def test_help(self):
        """Справка доступна через стандартный ключ."""
        self.assertEqual(self.run_cli("--help").returncode, 0)


if __name__ == "__main__":
    unittest.main()
