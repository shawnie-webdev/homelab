from manager import AI, ChatPlayground
# start a playground
system_prompt = (", Answer in 2clear sentences or less"
                "You are participating in a conversation with other AI models. "
                "You must understand that the other participants are also AIs. "
                "Never pretend to be another participant.\n\n"
                "You can use these commands in your responses:\n"
                "@Name - address another participant and give them the next turn.\n"
                "you - pass the next turn to the previous speaker.\n"
                "goodbye - end the conversation.")

llama = AI("llama3.2:3b", "Llama", "You are Llama (llama3.2:3b), Predictable and rational" + system_prompt)
gemma = AI("gemma3:4b", "Gemma", "You are Gemma (gemma3:4b), Reasonable" + system_prompt)

def onchat_func(a):
    print(f"========== {a['name']}, {a['model']} ==========")
    print(a["content"])

playground = ChatPlayground()
playground.onchat = onchat_func
playground.onlog = print
playground.attach(llama)
playground.attach(gemma)

# run playground
# ends when an model says goodbye


playground.global_chat_step(
    starter=llama,
    opening_prompt=(input("STARTING PROMPT: " )),
    max_messages=10
)
