from langgraph.graph import START, StateGraph

from agents.coder import coder_agent
from agents.orchestrator import orchestrator_agent
from agents.planner import planner_agent
from agents.reviewer import reviewer_agent
from agents.verifier import verifier_agent
from graph.agent_state import AgentState


def build_graph(checkpointer=None):
    builder = StateGraph(AgentState)

    builder.add_node("orchestrator", orchestrator_agent())
    builder.add_node("planner", planner_agent())
    builder.add_node("coder", coder_agent())
    builder.add_node("verifier", verifier_agent())
    builder.add_node("reviewer", reviewer_agent())

    # Hub-and-spoke: every worker reports back to the orchestrator,
    # which routes onward via Command(goto=...).
    builder.add_edge(START, "orchestrator")
    for worker in ("planner", "coder", "verifier", "reviewer"):
        builder.add_edge(worker, "orchestrator")

    return builder.compile(checkpointer=checkpointer)
