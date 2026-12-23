"""Small example module for CodeLens Python AST analysis."""

from pathlib import Path

from .helpers import format_name as display_name

GREETING = "Hello"


def greet(name: str = "CodeLens") -> str:
    """Create a greeting using a nested helper."""

    def format_greeting(value: str) -> str:
        return f"{GREETING}, {value}"

    return format_greeting(display_name(name))


class Greeter:
    """A simple object-oriented greeting example."""

    def __init__(self, name: str):
        self.name = name

    async def greet_async(self) -> str:
        return greet(self.name)


def main() -> None:
    greeter = Greeter(Path(".").name)
    print(greet(greeter.name))


if __name__ == "__main__":
    main()
