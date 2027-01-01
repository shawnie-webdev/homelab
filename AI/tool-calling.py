from manager import AI, ChatPlayground, Response, ToolCall
import ollama

def calculator(arguments: dict):

    operation = arguments.get("operation")

    a = float(arguments.get("a", 0))
    b = float(arguments.get("b", 0))

    if operation == "add":
        return a + b

    if operation == "subtract":
        return a - b

    if operation == "multiply":
        return a * b

    if operation == "divide":

        if b == 0:
            return "Cannot divide by zero."

        return a / b

    return "Unknown operation."


# ============================================================
# EXAMPLE USAGE
# ============================================================

if __name__ == "__main__":

    def display(entry):

        if entry["role"] == "tool":

            print(
                f"\n[TOOL {entry['name']}] "
                f"{entry['content']}"
            )

        else:

            print(
                f"\n========== "
                f"{entry['name']}, {entry['model']} "
                f"=========="
            )

            print(entry["content"])

    def logger(message):
        print(message)

    llama = AI(
        model="llama3.2:3b",
        name="Llama"
    )

    gemma = AI(
        model="gemma3:4b",
        name="Gemma"
    )

    playground = ChatPlayground(
        onchat=display,
        onlog=logger
    )

    playground.attach(llama)
    playground.attach(gemma)

    # Define the calculator tool.
    calculator_schema = {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "Perform basic arithmetic.",
            "parameters": {
                "type": "object",
                "properties": {
                    "operation": {
                        "type": "string",
                        "enum": [
                            "add",
                            "subtract",
                            "multiply",
                            "divide"
                        ]
                    },
                    "a": {"type": "number"},
                    "b": {"type": "number"}
                },
                "required": [
                    "operation",
                    "a",
                    "b"
                ]
            }
        }
    }

    playground.register_tool(
        calculator_schema,
        calculator
    )

    playground.global_chat_step(
        starter=llama,
        opening_prompt=(
            "Let's debate coffee versus tea. "
            "Use the calculator if it helps your argument."
        ),
        max_messages=20,
        max_tool_rounds=5
    )
