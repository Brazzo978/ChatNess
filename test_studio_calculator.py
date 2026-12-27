import unittest

from studio_calculator import calculate


class CalculatorTests(unittest.TestCase):
    def test_arithmetic(self):
        cases = {
            '0.1+0.2': '0.3', '1,5 × (2 + 3)': '7.5', '12 ÷ 4 − 5': '-2',
            '-(-3)+ +2': '5', '2 + 3 * 4': '14', '(2 + 3) * 4': '20',
            '00012.3400': '12.34', '-0.000': '0', '10/4': '2.5',
            '1/3': '0.' + '3' * 50, '  7 \n / 2 ': '3.5',
        }
        for expression, expected in cases.items():
            with self.subTest(expression=expression):
                self.assertEqual(calculate(expression), expected)

    def test_invalid_syntax(self):
        cases = ['', ' ', '1e3', '2**3', '2^3', 'abs(1)', 'x+1', '1//2',
                 '1,234.56', '1.234,56', '1,2,3', '1.', '.5', ',5',
                 '1 2', '2(3)', '()', '(1', '1)', '１２', '1\u00a02', '1\x00+2']
        for expression in cases:
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    calculate(expression)
        with self.assertRaises(ValueError) as error:
            calculate('nome_segreto+1')
        self.assertNotIn('nome_segreto', str(error.exception))

    def test_division_by_zero(self):
        for expression in ('1/0', '1/(3-3)', '0 ÷ -0'):
            with self.subTest(expression=expression):
                with self.assertRaisesRegex(ValueError, 'Divisione per zero'):
                    calculate(expression)

    def test_limits(self):
        self.assertEqual(calculate('9' * 30), '9' * 30)
        self.assertEqual(calculate('(' * 16 + '1' + ')' * 16), '1')
        self.assertEqual(calculate('+'.join(['1'] * 65)), '65')
        for expression in ('9' * 31, '(' * 17 + '1' + ')' * 17,
                           '+'.join(['1'] * 66), '1' + ' ' * 256,
                           '9' * 30 + '*' + '9' * 30 + '*100'):
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    calculate(expression)

    def test_non_string(self):
        for value in (None, 42, b'1+1'):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    calculate(value)


if __name__ == '__main__':
    unittest.main()
