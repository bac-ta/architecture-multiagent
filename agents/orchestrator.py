from typing import Literal

from langgraph.graph import END
from langgraph.types import Command

from graph.agent_state import AgentState

Worker = Literal["planner", "coder", "verifier", "reviewer", "__end__"]


def orchestrator_agent():
    """Supervisor node: inspects the shared state and routes to the next worker.

    Deterministic routing (predictable with small local models):
      no plan                              -> planner
      coder hasn't run yet                 -> coder
      latest change not verified           -> verifier
      tests failed                         -> coder (fix)       | END if out of iterations
      latest change not reviewed           -> reviewer
      approved                             -> END
      changes requested                    -> coder (revise)    | END if out of iterations
    """

    def run(state: AgentState) -> Command[Worker]:
        iteration = state.get("iteration", 0)
        max_iterations = state.get("max_iterations", 3)
        out_of_budget = iteration >= max_iterations

        if not state.get("plan"):
            goto, reason = "planner", "no plan yet"
        elif iteration == 0:
            goto, reason = "coder", "start implementation"
        elif state.get("verified_iteration", 0) < iteration:
            goto, reason = "verifier", f"verify iteration {iteration}"
        elif not state.get("test_passed"):
            if out_of_budget:
                goto, reason = END, f"tests still failing after {iteration} iteration(s)"
            else:
                goto, reason = "coder", "tests failed"
        elif state.get("reviewed_iteration", 0) < iteration:
            goto, reason = "reviewer", f"review iteration {iteration}"
        elif state.get("verdict") == "approved":
            goto, reason = END, "tests pass and review approved"
        elif out_of_budget:
            goto, reason = END, f"hit max_iterations={max_iterations}"
        else:
            goto, reason = "coder", "reviewer requested changes"

        return Command(
            goto=goto,
            update={"history": [f"orchestrator -> {goto} ({reason})"]},
        )

    return run
