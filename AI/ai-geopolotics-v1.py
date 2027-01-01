
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

import worldv1 as world
import manager as playground


# ============================================================
# CONFIGURATION
# ============================================================

WORLD_TILES = 5000
COUNTRY_TILES = 40

TURNS = 100
TURN_DELAY = 1.0

AUTO_GOVERNMENT = False
MAX_TOOL_ROUNDS = 3

# Enable concise, human-readable output with: python3 ai-geopolotics-v1.py --simple
SIMPLE_MODE = "--simple" in sys.argv

COUNTRIES = [
    {
        "name": "Qianwenia",
        "government": "stratocracy",
        "warmen": 0.25,
        "model": "llama3.2:3b",
    },
    {
        "name": "Gemmara",
        "government": "democratic",
        "warmen": 0.10,
        "model": "gemma3:1b",
    },
    {
        "name": "Vespera",
        "government": "technocracy",
        "warmen": 0.15,
        "model": "llama3.2:3b",
    },
    {
        "name": "Solis",
        "government": "communism",
        "warmen": 0.30,
        "model": "gemma3:4b",
    },
]


# ============================================================
# LOGGING
# ============================================================

LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)

root_logger = logging.getLogger()
root_logger.setLevel(logging.DEBUG)

console_handler = logging.StreamHandler(sys.stdout)
console_handler.setLevel(logging.ERROR if SIMPLE_MODE else logging.INFO)
console_handler.setFormatter(logging.Formatter("%(message)s" if SIMPLE_MODE else "%(asctime)s [%(levelname)s] %(message)s"))

file_handler = logging.FileHandler(LOG_DIR / "world.log", encoding="utf-8")
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))

root_logger.handlers.clear()
root_logger.addHandler(console_handler)
root_logger.addHandler(file_handler)

logger = logging.getLogger("world")


chat_logger = logging.getLogger("chat")
chat_logger.setLevel(logging.INFO)

chat_handler = logging.FileHandler(
    LOG_DIR / "chat.log",
    encoding="utf-8",
)

chat_handler.setFormatter(
    logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s"
    )
)

chat_logger.addHandler(chat_handler)
chat_logger.propagate = False


# ============================================================
# PLAYGROUND CALLBACKS
# ============================================================

def on_log(message):
    # Keep playground internals out of the simple console, but preserve them in the log.
    logger.info("[PLAYGROUND] %s", message)


def on_chat(entry):
    name = entry.get("name") or "Unknown"
    model = entry.get("model") or "Unknown"
    content = entry.get("content", "")
    role = entry.get("role", "")

    if role == "tool":
        chat_logger.info("[TOOL:%s] %s", name, content)
        return

    chat_logger.info("[%s | %s]\n%s", name, model, content)

    if SIMPLE_MODE:
        if role == "assistant" and content:
            print(f"\n{name}:")
            print(content)
        return

    print()
    print("=" * 65)
    print(f"{name} ({model})")
    print("=" * 65)
    print(content)


# ============================================================
# CREATE WORLD
# ============================================================

def create_world():

    logger.info("Creating world...")

    planet = world.World(
        tiles=WORLD_TILES
    )

    agents = []

    for config in COUNTRIES:

        agent = world.Agent(
            name=config["name"],
            government=config["government"],
            warmen=config["warmen"],
        )

        claimed = planet.claim_tiles(
            COUNTRY_TILES,
            agent,
        )

        agents.append(agent)

        logger.info(
            "Created country %s | Government: %s | Tiles: %s",
            agent.country_name,
            agent.current_government,
            claimed,
        )

    simulation = world.Simulation(
        planet,
        agents,
        auto_government=AUTO_GOVERNMENT,
    )

    return simulation


# ============================================================
# CREATE AI PARTICIPANTS
# ============================================================

def create_playground():

    playground_instance = playground.ChatPlayground(
        onchat=on_chat,
        onlog=on_log,
    )

    participants = {}

    for config in COUNTRIES:

        ai = playground.AI(
            model=config["model"],
            name=config["name"],
            description=(
                f"You are the government of {config['name']}. "
                "You must make decisions in a shared simulated world. "
                "Act in the interests of your country."
            ),
        )

        playground_instance.attach(ai)

        participants[config["name"]] = ai

    return playground_instance, participants


# ============================================================
# COUNTRY ACTION TOOL
# ============================================================


ACTION_SCHEMA = {
    "type": "function",
    "function": {
        "name": "country_action",
        "description": (
            "Execute one action for your country. "
            "Use set_warmen to change warmen. "
            "Use enact_law only for an actual law from the law enum."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "inspect_trades",
                        "propose_trade",
                        "accept_trade",
                        "reject_trade",
                        "enact_law",
                        "repeal_law",
                        "set_warmen",
                        "change_government",
                        "declare_war",
                        "sue_for_peace",
                        "set_embargo",
                        "annex",
                        "colonize"
                    ]
                },
                "law": {
                    "type": "string",
                    "enum": [
                        "worker_law",
                        "fertility_right",
                        "fertility_limit",
                        "warworker_law",
                        "suppression_law"
                    ]
                },
                "warmen": {
                    "type": "number",
                    "description": "Warmen value between 0.0 and 0.9."
                },
                "target": {
                    "type": "string",
                    "description": "Target country name."
                },
                "from": {
                    "type": "string",
                    "description": "Country that sent the trade offer."
                },
                "agreement_id": {
                    "type": "string"
                },
                "offer": {
                    "type": "object",
                    "description": "Resources offered in a trade."
                },
                "request": {
                    "type": "object",
                    "description": "Resources requested in a trade."
                },
                "duration": {
                    "type": "integer"
                },
                "government": {
                    "type": "string"
                },
                "intensity": {
                    "type": "number"
                },
                "enabled": {
                    "type": "boolean"
                },
                "reason": {
                    "type": "string"
                }
            },
            "required": ["action"]
        }
    }
}


# ============================================================
# AI TURN
# ============================================================

def run_ai_turn(
    simulation,
    playground_instance,
    ai,
    agent,
):

    peers = simulation.agents_by_name

    status = simulation.get_country_status(
        agent.country_name
    ) # this one already gives out the country status

    other_countries = {
        name: simulation.get_country_status(name)
        for name in peers
        if name != agent.country_name
    }

    alerts = agent.world_alerts[-10:]

    prompt = f"""
WORLD TURN: {simulation.turn + 1}

You are governing {agent.country_name}.

YOUR COUNTRY:
{status}

OTHER COUNTRIES:
{other_countries}

RECENT WORLD ALERTS:
{alerts}

YOUR OBJECTIVES:
- Maintain your country's economy.
- Manage your population and technology.
- Consider diplomatic relations.
- Make trade agreements when beneficial.
- React to world events.
- Consider laws and government changes.
- Make decisions based on your current resources.

TRADE RULES:
- Never offer more resources than your country currently owns.
- Check your resource inventory before proposing a trade.
- Keep enough resources for your country's own needs.
- If you cannot afford a trade, propose a smaller offer.
- Never invent resource quantities.

You have access to the country_action tool.

You may perform one or more actions during this turn.

Use the actual country names when targeting other countries.

Do not invent the results of actions.
Wait for tool results before claiming an action succeeded.

If no action is necessary, explain your reasoning.

Make your decision for this world turn.
"""

    logger.info(
        "Country %s is making its decision...",
        agent.country_name,
    )

    response = ai.respond(
        prompt=prompt,
        shared_history=playground_instance.chat_data,
        tools=playground_instance.tools,
    )

    # Resolve tool calls.
    response = playground_instance._resolve_response(
        ai,
        response,
        max_tool_rounds=MAX_TOOL_ROUNDS,
    )

    # Publish the final response.
    playground_instance.publish({
        "role": "assistant",
        "name": ai.name,
        "model": ai.model,
        "content": response.text,
        "tool_calls": [
            {
                "name": call.name,
                "arguments": call.arguments,
            }
            for call in response.tool_calls
        ],
    })


# ============================================================
# HUMAN-READABLE ACTION DESCRIPTIONS
# ============================================================

def describe_action(country, args):
    action = args.get("action", "unknown")
    target = args.get("target", "another country")
    reason = args.get("reason")

    descriptions = {
        "inspect_trades": f"{country} is checking its trade offers.",
        "propose_trade": f"{country} is proposing a trade to {target}.",
        "accept_trade": f"{country} is accepting a trade offer from {args.get('from', 'another country')}.",
        "reject_trade": f"{country} is rejecting a trade offer from {args.get('from', 'another country')}.",
        "enact_law": f"{country} is enacting the {args.get('law', 'unspecified')} law.",
        "repeal_law": f"{country} is repealing the {args.get('law', 'unspecified')} law.",
        "set_warmen": f"{country} is changing its warmen level to {args.get('warmen', 'an unspecified value')}.",
        "change_government": f"{country} is changing its government to {args.get('government', 'an unspecified system')}.",
        "declare_war": f"{country} is declaring war on {target}.",
        "sue_for_peace": f"{country} is requesting peace with {target}.",
        "set_embargo": f"{country} is changing its trade embargo against {target}.",
        "annex": f"{country} is attempting to annex {target}.",
        "colonize": f"{country} is attempting to colonize available territory.",
    }

    description = descriptions.get(action, f"{country} is performing the action '{action}'.")
    if reason:
        description += f" Reason: {reason}"
    return description


# ============================================================
# MAIN SIMULATION
# ============================================================

def run():

    if SIMPLE_MODE:
        print("Starting AI world simulation")
        print("Simple output enabled. Full logs: logs/world.log; conversations: logs/chat.log")
    else:
        logger.info("=" * 65)
        logger.info("AI WORLD SIMULATION STARTING")
        logger.info("=" * 65)

    simulation = create_world()

    playground_instance, participants = create_playground()

    # The currently acting country is updated before each AI turn.
    active_agent = {"agent": None}

    def country_action(arguments):

        agent = active_agent["agent"]

        if agent is None:
            return {
                "ok": False,
                "error": "No active country.",
            }

        if SIMPLE_MODE:
            print(f"\n[ACTION] {describe_action(agent.country_name, arguments)}")
        else:
            logger.info("[ACTION] %s: %s", agent.country_name, arguments)

        result = agent.execute_action(
            arguments,
            simulation.agents_by_name,
            simulation,
        )

        ok = bool(result.get("ok", result.get("success", False)))
        if SIMPLE_MODE:
            detail = result.get("message") or result.get("error") or result.get("status")
            if detail is None:
                detail = str(result)
            print(f"          {'SUCCESS' if ok else 'FAILED'}: {detail}")
        elif ok:
            logger.info("[ACTION SUCCESS] %s: %s", agent.country_name, result)
        else:
            logger.warning("[ACTION FAILED] %s: %s", agent.country_name, result)

        return result

    playground_instance.register_tool(
        ACTION_SCHEMA,
        country_action,
    )

    # --------------------------------------------------------
    # Initial world report
    # --------------------------------------------------------

    if SIMPLE_MODE:
        print("\n=== Initial world state ===")
    else:
        logger.info("Initial world state:")

    for agent in simulation.agents:
        if SIMPLE_MODE:
            print(f"{agent.country_name}: {agent.current_government} government, population {agent.pop:.3f}, {agent.total_tiles():.1f} tiles")
        else:
            logger.info(
                "%s | Government: %s | Population: %.3f | Tiles: %.1f",
                agent.country_name,
                agent.current_government,
                agent.pop,
                agent.total_tiles(),
            )

    # --------------------------------------------------------
    # World loop
    # --------------------------------------------------------

    try:

        for turn in range(TURNS):

            if SIMPLE_MODE:
                print(f"\n\n{'=' * 18} WORLD TURN {turn + 1} {'=' * 18}")
            else:
                logger.info("")
                logger.info("=" * 65)
                logger.info("WORLD TURN %d", turn + 1)
                logger.info("=" * 65)

            # Every country gets one decision.
            for agent in simulation.agents:

                active_agent["agent"] = agent

                ai = participants[agent.country_name]

                try:

                    run_ai_turn(
                        simulation,
                        playground_instance,
                        ai,
                        agent,
                    )

                except Exception:

                    logger.exception(
                        "AI turn failed for %s",
                        agent.country_name,
                    )

            active_agent["agent"] = None

            # Advance the actual world simulation.
            previous_event_count = len(
                simulation.event_log
            )

            result = simulation.step_turn()

            if SIMPLE_MODE:
                print(f"\nWorld turn {result['turn']} completed.")
            else:
                logger.info("Completed world turn %d", result["turn"])

            # Log newly generated simulation events.
            new_events = simulation.event_log[
                previous_event_count:
            ]

            for event in new_events:

                if SIMPLE_MODE:
                    print(f"WORLD EVENT: {event}")
                else:
                    logger.info("[WORLD EVENT] %s", event)

            # ------------------------------------------------
            # Country summaries
            # ------------------------------------------------

            for agent in simulation.agents:

                status = simulation.get_country_status(
                    agent.country_name
                )

                if SIMPLE_MODE:
                    resources = status.get("resources", {})
                    print(
                        f"- {status['name']}: {status['government']} | "
                        f"Population {status['population']:.3f} | "
                        f"Technology {status['tech']:.3f} | "
                        f"Unrest {status['unrest']:.3f} | "
                        f"Bread {resources.get('bread', 0):.2f} | "
                        f"Water {resources.get('water', 0):.2f}"
                    )
                else:
                    logger.info(
                        "[COUNTRY] %s | GOV=%s | POP=%.4f "
                        "| TECH=%.3f | UNREST=%.3f "
                        "| BREAD=%.2f | WATER=%.2f",
                        status["name"],
                        status["government"],
                        status["population"],
                        status["tech"],
                        status["unrest"],
                        status["resources"]["bread"],
                        status["resources"]["water"],
                    )

            time.sleep(TURN_DELAY)

    except KeyboardInterrupt:
        if SIMPLE_MODE:
            print("\nSimulation interrupted by user.")
        else:
            logger.warning("Simulation interrupted by user.")

    except Exception:

        logger.exception(
            "Fatal simulation error."
        )

        raise

    finally:

        active_agent["agent"] = None

        if SIMPLE_MODE:
            print("\n=== Simulation stopped ===")
            print(f"Final turn: {simulation.turn}")
            print(f"Total events: {len(simulation.event_log)}")
        else:
            logger.info("=" * 65)
            logger.info("SIMULATION STOPPED")
            logger.info("Final turn: %d", simulation.turn)
            logger.info("Total events: %d", len(simulation.event_log))
            logger.info("=" * 65)


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    run()

