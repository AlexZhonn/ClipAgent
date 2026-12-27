"""A checkpointed local workflow. Provider calls run only at the analysis node."""
from pathlib import Path
from typing import Any, Callable, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import RetryPolicy


STAGES = ['ingestion', 'transcription', 'highlight_detection', 'content_evaluation',
          'caption_generation', 'pov_generation', 'video_rendering', 'quality_validation']


class WorkflowState(TypedDict, total=False):
    video_id: str
    highlights: list[dict[str, Any]]
    clip_ids: list[str]


def run_workflow(path: Path, thread_id: str, video_id: str,
                 callbacks: dict[str, Callable[[WorkflowState], dict]], progress: Callable[[str], None]) -> dict:
    builder = StateGraph(WorkflowState)
    for name in STAGES:
        def node(state, name=name):
            progress(name)
            return callbacks[name](state)
        builder.add_node(name, node, retry_policy=RetryPolicy(max_attempts=2, retry_on=(TimeoutError, OSError)))
    for left, right in zip([START] + STAGES, STAGES + [END]):
        builder.add_edge(left, right)
    with SqliteSaver.from_conn_string(str(path)) as saver:
        graph = builder.compile(checkpointer=saver)
        config = {'configurable': {'thread_id': thread_id}}
        snapshot = graph.get_state(config)
        # A failed node remains in next; all earlier nodes are restored from SQLite.
        return graph.invoke(None if snapshot.values else {'video_id': video_id}, config)
