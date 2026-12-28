from langchain_core.tools import tool


@tool
def add(a: float, b: float) -> float:
    """Add two numbers and return their sum."""
    return a + b


@tool
def subtract(a: float, b: float) -> float:
    """Subtract b from a and return the difference."""
    return a - b


@tool
def multiply(a: float, b: float) -> float:
    """Multiply two numbers and return the product."""
    return a * b


@tool
def divide(a: float, b: float) -> str | float:
    """Divide a by b and return the quotient. Returns an error message if b is zero."""
    if b == 0:
        return "Error: division by zero"
    return a / b


TOOLS = [add, subtract, multiply, divide]
