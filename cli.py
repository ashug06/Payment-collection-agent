"""Interactive loop. Ctrl-C or an empty line after close is enough."""
from agent import Agent


def main() -> None:
    agent = Agent()
    print("payment agent  (empty line to exit)\n")
    while True:
        try:
            user = input("you: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if user == "":
            return
        out = agent.next(user)
        print("agent:", out["message"])
        print()


if __name__ == "__main__":
    main()
