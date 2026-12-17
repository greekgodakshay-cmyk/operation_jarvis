"""Clean sample application for Operation JARVIS demo workspace."""


def add_numbers(a: int, b: int) -> int:
    """Return the sum of two integers."""
    return a + b


def greet_user(name: str) -> str:
    """Return a friendly greeting for the given user name."""
    clean_name = name.strip() or "World"
    return f"Hello, {clean_name}!"


if __name__ == "__main__":
    print(greet_user("Jarvis"))
    print("2 + 3 =", add_numbers(2, 3))

# Approved change v1
