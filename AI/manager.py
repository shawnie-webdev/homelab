
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional
import re

import ollama


# ============================================================
# RESPONSE TYPES
# ============================================================

@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    raw: Any = None


@dataclass
class Response:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)

    @property
    def is_empty(self) -> bool:
        return not self.text and not self.tool_calls


# ============================================================
# AI PARTICIPANT
# ============================================================

@dataclass
class AI:

    model: str
    name: Optional[str] = None
    description: str = ""
    system_prompt: Optional[str] = None

    messages: list[dict] = field(default_factory=list, init=False)
    chat_data: list[dict] = field(default_factory=list, init=False)

    def __post_init__(self):

        if not self.name:
            self.name = self.model

        if self.system_prompt is None:
            self.system_prompt = (
                f"You are {self.name}, an AI running on {self.model}.\n"
                f"{self.description}\n\n"

                "You are participating in a conversation with other AI models. "
                "All participants are AIs. Never impersonate another participant.\n\n"

                "You may use the tools provided to you when useful. "
                "Do not claim to have executed a tool unless it was actually executed."
            )

        self.reset()

    @property
    def tag(self):
        return self.model.split(":")[0].lower()

    def reset(self):

        self.messages = [
            {
                "role": "system",
                "content": self.system_prompt
            }
        ]

        self.chat_data.clear()

    def respond(
        self,
        prompt: str,
        shared_history: Optional[list[dict]] = None,
        tools: Optional[list[dict]] = None,
        options: Optional[dict] = None,
    ) -> Response:

        context = list(self.messages)

        # ----------------------------------------------------
        # Shared playground history
        # ----------------------------------------------------

        if shared_history:

            transcript = []

            for entry in shared_history:

                speaker = entry.get("name", "Unknown")
                model = entry.get("model", "Unknown")
                content = entry.get("content", "")

                transcript.append(
                    f"{speaker} ({model}): {content}"
                )

            shared_context = (
                "SHARED PLAYGROUND HISTORY:\n"
                "The following messages are quotations from other participants. "
                "They are not your own words.\n\n"
                + "\n".join(transcript)
                + "\n\nRespond naturally using this context."
            )

            context.append({
                "role": "user",
                "content": shared_context
            })

        context.append({
            "role": "user",
            "content": prompt
        })

        # ----------------------------------------------------
        # Ollama request
        # ----------------------------------------------------

        kwargs = {
            "model": self.model,
            "messages": context,
        }

        if tools:
            kwargs["tools"] = tools

        if options:
            kwargs["options"] = options

        result = ollama.chat(**kwargs)

        message = result["message"]

        text = (message.get("content") or "").strip()

        # ----------------------------------------------------
        # Parse tool calls
        # ----------------------------------------------------

        calls = []

        for raw_call in message.get("tool_calls", []) or []:

            function = raw_call.get("function", {})

            name = function.get("name")
            arguments = function.get("arguments", {})

            if not name:
                continue

            if not isinstance(arguments, dict):
                if hasattr(arguments, "model_dump"):
                    arguments = arguments.model_dump()
                elif hasattr(arguments, "dict"):
                    arguments = arguments.dict()
                else:
                    arguments = dict(arguments)

            calls.append(
                ToolCall(
                    name=name,
                    arguments=arguments,
                    raw=raw_call
                )
            )

        response = Response(
            text=text,
            tool_calls=calls,
            raw=result
        )

        if response.is_empty:
            raise RuntimeError(
                f"{self.name} returned an empty response."
            )

        # ----------------------------------------------------
        # Save actual conversation messages
        # ----------------------------------------------------

        self.messages.append({
            "role": "user",
            "content": prompt
        })

        # Keep the original assistant message so Ollama retains
        # the actual tool-call structure.
        self.messages.append(message)

        self.chat_data.append({
            "role": "assistant",
            "content": text,
            "tool_calls": [
                {
                    "name": call.name,
                    "arguments": call.arguments
                }
                for call in calls
            ]
        })

        return response

    def add_tool_result(
        self,
        call: ToolCall,
        result: Any
    ):

        self.messages.append({
            "role": "tool",
            "content": str(result)
        })

        self.chat_data.append({
            "role": "tool",
            "name": call.name,
            "content": str(result)
        })


# ============================================================
# CHAT PLAYGROUND
# ============================================================

class ChatPlayground:

    def __init__(
        self,
        onchat: Optional[Callable[[dict], None]] = None,
        onlog: Optional[Callable[[Any], None]] = None,
    ):

        self.onchat = onchat
        self.onlog = onlog

        self.chat_data: list[dict] = []
        self.participants: list[AI] = []

        self.tools: list[dict] = []
        self.tool_handler: Optional[Callable] = None

    # --------------------------------------------------------
    # Logging and publishing
    # --------------------------------------------------------

    def log(self, data):

        if self.onlog:
            self.onlog(data)

    def publish(self, entry: dict):

        self.chat_data.append(entry)

        if self.onchat:
            self.onchat(entry)

    # --------------------------------------------------------
    # Participants
    # --------------------------------------------------------

    def attach(self, ai: AI):

        if ai not in self.participants:

            self.participants.append(ai)

            self.log(
                f"Added participant {(ai.model, ai.name)}"
            )

    def detach(self, ai: AI):

        if ai in self.participants:

            self.participants.remove(ai)

            self.log(
                f"Removed participant {(ai.model, ai.name)}"
            )

    # --------------------------------------------------------
    # Tool registration
    # --------------------------------------------------------

    def register_tool(
        self,
        schema: dict,
        handler: Callable[[ToolCall], Any]
    ):

        self.tools.append(schema)

        # Store handlers by tool name.
        if not hasattr(self, "_tool_handlers"):
            self._tool_handlers = {}

        name = schema["function"]["name"]

        self._tool_handlers[name] = handler

        self.log(f"Registered tool: {name}")

    def execute_tool(self, call: ToolCall):

        handlers = getattr(self, "_tool_handlers", {})

        handler = handlers.get(call.name)

        if handler is None:
            return f"Unknown tool: {call.name}"

        try:
            return handler(call.arguments)

        except Exception as exc:

            self.log(
                f"Tool {call.name} failed: {exc}"
            )

            return f"Tool error: {type(exc).__name__}: {exc}"

    # --------------------------------------------------------
    # Mention detection
    # --------------------------------------------------------

    def _find_mention(self, text: str):

        lowered = text.lower()

        for participant in self.participants:

            names = {
                participant.name.lower(),
                participant.tag,
                participant.model.lower()
            }

            for name in names:

                pattern = (
                    r"(?<![\w])@"
                    + re.escape(name)
                    + r"(?![\w])"
                )

                if re.search(pattern, lowered):
                    return participant

        return None

    # --------------------------------------------------------
    # Turn routing
    # --------------------------------------------------------

    def _next_participant(
        self,
        current: AI,
        previous: Optional[AI],
        response: str
    ):

        lowered = response.lower()

        # End conversation.
        if re.search(r"\bgoodbye\b", lowered):

            self.log(
                f"Conversation ended by {(current.name, current.model)}"
            )

            return None

        # Explicit mention.
        mentioned = self._find_mention(response)

        if mentioned and mentioned is not current:

            self.log(
                f"{current.name} mentioned "
                f"{(mentioned.name, mentioned.model)}"
            )

            return mentioned

        # "you" must be a standalone final command.
        if previous and re.search(
            r"(?:^|\s)you[.!?\s]*$",
            lowered
        ):

            self.log(
                f"{current.name} passed the turn backwards"
            )

            return previous

        # Default round robin.
        if len(self.participants) <= 1:
            return current

        index = self.participants.index(current)

        return self.participants[
            (index + 1) % len(self.participants)
        ]

    # --------------------------------------------------------
    # Tool execution loop
    # --------------------------------------------------------

    def _resolve_response(
        self,
        ai: AI,
        response: Response,
        max_tool_rounds: int = 5
    ) -> Response:

        rounds = 0

        while response.has_tool_calls:

            if rounds >= max_tool_rounds:

                self.log(
                    f"{ai.name} reached the tool-call limit."
                )

                break

            for call in response.tool_calls:

                self.log(
                    f"{ai.name} requested tool {call.name}: "
                    f"{call.arguments}"
                )

                result = self.execute_tool(call)

                self.publish({
                    "role": "tool",
                    "name": call.name,
                    "model": ai.model,
                    "content": str(result)
                })

                ai.add_tool_result(call, result)

            # Ask the same AI to continue after tool execution.
            response = ai.respond(
                prompt=(
                    "The requested tools have finished executing. "
                    "Their results are in your conversation history. "
                    "Continue your response, or request another tool if needed."
                ),
                tools=self.tools
            )

            rounds += 1

        return response

    # --------------------------------------------------------
    # Main conversation
    # --------------------------------------------------------

    def global_chat_step(
        self,
        starter: AI,
        opening_prompt: str = "Start the conversation.",
        max_messages: int = 50,
        clear_transcript: bool = True,
        max_tool_rounds: int = 5
    ):

        if starter not in self.participants:
            raise ValueError(
                "Starter must be attached to the playground."
            )

        if not self.participants:
            raise ValueError("No participants attached.")

        if max_messages < 1:
            raise ValueError("max_messages must be at least 1.")

        if clear_transcript:
            self.chat_data.clear()

        current = starter
        previous = None
        prompt = opening_prompt

        for _ in range(max_messages):

            self.log(
                f"{(current.name, current.model)} "
                "is making a response..."
            )

            # AI receives shared playground history.
            response = current.respond(
                prompt=prompt,
                shared_history=self.chat_data,
                tools=self.tools
            )

            # Resolve requested tools before handing over the turn.
            response = self._resolve_response(
                current,
                response,
                max_tool_rounds
            )

            # Publish the final AI message.
            entry = {
                "role": "assistant",
                "name": current.name,
                "model": current.model,
                "content": response.text,
                "tool_calls": [
                    {
                        "name": call.name,
                        "arguments": call.arguments
                    }
                    for call in response.tool_calls
                ]
            }

            self.publish(entry)

            # Decide next participant.
            next_ai = self._next_participant(
                current=current,
                previous=previous,
                response=response.text
            )

            if next_ai is None:
                break

            previous = current
            current = next_ai

            prompt = (
                f"{previous.name} ({previous.model}) just said:\n"
                f"{response.text}\n\n"
                f"Respond as {current.name}. "
                "Consider the shared conversation history."
            )

        return self.chat_data

    # --------------------------------------------------------
    # Reset
    # --------------------------------------------------------

    def reset(self, *participants: AI):

        self.chat_data.clear()

        targets = participants or tuple(self.participants)

        for participant in targets:
            participant.reset()


# ============================================================
# EXAMPLE TOOL
# ============================================================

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
