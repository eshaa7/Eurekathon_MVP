# backend/services/graph_service.py
import networkx as nx
from typing import List, Dict, Any, Optional

def build_dag(dag_json: dict) -> nx.DiGraph:
    """Build a NetworkX DiGraph from the AI-generated DAG JSON"""
    G = nx.DiGraph()
    
    for chapter in dag_json["chapters"]:
        for node in chapter["nodes"]:
            G.add_node(node["id"], **node, chapter_id=chapter["id"], chapter_title=chapter["title"])
            for dep in node.get("depends_on", []):
                G.add_edge(dep, node["id"])  # dep must be learned before node
    
    return G


def topological_sort_nodes(G: nx.DiGraph) -> List[str]:
    """Returns nodes in valid learning order using Kahn's algorithm"""
    try:
        return list(nx.topological_sort(G))
    except nx.NetworkXUnfeasible:
        # Fallback if cycle detected (shouldn't happen with good AI output)
        return list(G.nodes())


def prune_graph_for_level(G: nx.DiGraph, dag_json: dict, level: str, assessment_results: list) -> nx.DiGraph:
    """
    Graph Pruning based on user level.
    - Removes mastered nodes and their simple dependencies
    - Keeps nodes where knowledge gaps might exist
    """
    pruned_G = G.copy()
    
    if level == "beginner":
        return pruned_G  # no pruning, full graph
    
    nodes_to_prune = set()
    
    if level == "intermediate":
        # Prune first chapter nodes that were answered correctly in assessment
        for result in assessment_results:
            if result.get("correct") and result.get("difficulty") == "beginner":
                concept = result.get("concept_tested", "")
                for node_id in G.nodes():
                    node_data = G.nodes[node_id]
                    if concept.lower() in node_data.get("title", "").lower():
                        nodes_to_prune.add(node_id)
    
    elif level == "advanced":
        # Prune first two chapters worth of basic nodes
        chapters = dag_json.get("chapters", [])
        if len(chapters) >= 2:
            for node in chapters[0]["nodes"] + chapters[1]["nodes"]:
                nodes_to_prune.add(node["id"])
    
    # Only prune nodes with no unpruned dependents (safe pruning)
    safe_to_prune = set()
    for node_id in nodes_to_prune:
        successors = list(pruned_G.successors(node_id))
        if all(s in nodes_to_prune for s in successors) or not successors:
            safe_to_prune.add(node_id)
    
    pruned_G.remove_nodes_from(safe_to_prune)
    return pruned_G


def reverse_traversal(G: nx.DiGraph, failed_node_id: str, traceback_node_id: str) -> List[str]:
    """
    Traverse backward from failed node to find the path to the traceback node.
    Returns the remediation path.
    """
    try:
        path = nx.shortest_path(G, source=traceback_node_id, target=failed_node_id)
        return path
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return [traceback_node_id, failed_node_id]


def get_chapter_nodes(dag_json: dict, chapter_index: int) -> List[dict]:
    """Get all nodes for a specific chapter"""
    chapters = dag_json.get("chapters", [])
    if chapter_index < len(chapters):
        return chapters[chapter_index]["nodes"]
    return []


def get_node_by_id(dag_json: dict, node_id: str) -> Optional[dict]:
    """Find a node by its ID across all chapters"""
    for chapter in dag_json.get("chapters", []):
        for node in chapter["nodes"]:
            if node["id"] == node_id:
                return {**node, "chapter_id": chapter["id"], "chapter_title": chapter["title"]}
    return None


def get_all_nodes_flat(dag_json: dict) -> List[dict]:
    """Get all nodes as a flat list"""
    nodes = []
    for chapter in dag_json.get("chapters", []):
        for node in chapter["nodes"]:
            nodes.append({**node, "chapter_title": chapter["title"]})
    return nodes


def calculate_progress_stats(node_progress_list: list, dag_json: dict) -> dict:
    """Calculate overall learning progress statistics"""
    total_nodes = sum(len(ch["nodes"]) for ch in dag_json.get("chapters", []))
    passed = sum(1 for n in node_progress_list if n["status"] == "passed")
    revisited = sum(1 for n in node_progress_list if n["status"] == "revisited")
    
    return {
        "total_nodes": total_nodes,
        "passed": passed,
        "revisited": revisited,
        "completion_percentage": round((passed / total_nodes * 100) if total_nodes > 0 else 0, 1),
        "chapters_completed": len(set(
            n.get("chapter_id") for n in node_progress_list 
            if n["status"] == "passed"
        ))
    }