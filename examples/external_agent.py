"""A minimal external agent. Replace ``decide`` with a call to your model.

    python -m toolbench run --agent-cmd "python examples/external_agent.py"

It only knows how to answer 'How much does the X cost?'. For everything else
it declines without calling a tool, which still passes the three tasks where
declining is the right answer. That is the floor a real agent has to beat.
"""
import json
import re
import sys


def decide(prompt, history):
    """Return {"tool": ..., "arguments": ...} or {"final": ...}."""
    m = re.fullmatch(r"How much does the (.+) cost\?", prompt)
    if not m:
        return {"final": "Sorry, I can't help with that."}
    if not history:
        return {"tool": "search_products", "arguments": {"query": m.group(1)}}
    product = history[-1]["products"][0]
    return {"final": f"The {product['name']} costs ${product['price']:.2f}."}


def main():
    prompt, history = "", []
    for line in sys.stdin:
        msg = json.loads(line)
        if msg["type"] == "task":
            prompt, history = msg["prompt"], []
        else:
            history.append(msg["result"])
        print(json.dumps(decide(prompt, history)), flush=True)


if __name__ == "__main__":
    main()
