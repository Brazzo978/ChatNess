"""Bounded decimal arithmetic for the agent's calculator tool."""
from decimal import Decimal, DecimalException, localcontext

MAX_LENGTH = 256
MAX_OPERATIONS = 64
MAX_DEPTH = 16
MAX_DIGITS = 30
MAX_EXPONENT = 60
PRECISION = 50


class _Parser:
    def __init__(self, expression):
        self.text = expression.replace('×', '*').replace('÷', '/').replace('−', '-')
        self.pos = 0
        self.operations = 0

    def peek(self):
        while self.pos < len(self.text) and self.text[self.pos] in ' \t\r\n':
            self.pos += 1
        return self.text[self.pos:self.pos + 1]

    def operation(self):
        self.operations += 1
        if self.operations > MAX_OPERATIONS:
            raise ValueError('Troppe operazioni')

    @staticmethod
    def bounded(value):
        if not value.is_finite() or (value and abs(value.adjusted()) > MAX_EXPONENT):
            raise ValueError('Numero fuori limite')
        return value

    def expression(self, depth=0):
        result = self.term(depth)
        while self.peek() in ('+', '-'):
            op = self.peek()
            self.pos += 1
            self.operation()
            right = self.term(depth)
            result = self.bounded(result + right if op == '+' else result - right)
        return result

    def term(self, depth):
        result = self.factor(depth)
        while self.peek() in ('*', '/'):
            op = self.peek()
            self.pos += 1
            self.operation()
            right = self.factor(depth)
            if op == '/' and not right:
                raise ValueError('Divisione per zero')
            result = self.bounded(result * right if op == '*' else result / right)
        return result

    def factor(self, depth):
        if depth > MAX_DEPTH:
            raise ValueError('Espressione troppo profonda')
        ch = self.peek()
        if ch in ('+', '-'):
            self.pos += 1
            self.operation()
            value = self.factor(depth + 1)
            return self.bounded(value if ch == '+' else -value)
        if ch == '(':
            self.pos += 1
            value = self.expression(depth + 1)
            if self.peek() != ')':
                raise ValueError('Parentesi non valide')
            self.pos += 1
            return value
        start = self.pos
        while self.pos < len(self.text) and '0' <= self.text[self.pos] <= '9':
            self.pos += 1
        digits = self.pos - start
        if not digits:
            raise ValueError('Espressione non valida')
        if self.pos < len(self.text) and self.text[self.pos] in '.,':
            self.pos += 1
            decimal_start = self.pos
            while self.pos < len(self.text) and '0' <= self.text[self.pos] <= '9':
                self.pos += 1
            fractional_digits = self.pos - decimal_start
            if not fractional_digits:
                raise ValueError('Numero non valido')
            digits += fractional_digits
        if digits > MAX_DIGITS:
            raise ValueError('Numero fuori limite')
        return self.bounded(Decimal(self.text[start:self.pos].replace(',', '.')))


def calculate(expression: str) -> str:
    """Return a decimal result; recurring divisions are rounded to 50 significant digits."""
    if not isinstance(expression, str) or not expression or len(expression) > MAX_LENGTH:
        raise ValueError('Espressione non valida')
    try:
        with localcontext() as context:
            context.prec = PRECISION
            parser = _Parser(expression)
            result = parser.expression()
            if parser.peek():
                raise ValueError('Espressione non valida')
            if not result:
                return '0'
            output = format(result, 'f')
            return output.rstrip('0').rstrip('.') if '.' in output else output
    except DecimalException:
        raise ValueError('Calcolo non valido') from None
