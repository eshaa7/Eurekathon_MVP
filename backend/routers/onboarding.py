# backend/routers/onboarding.py
from fastapi import APIRouter, HTTPException
from models.schemas import OnboardRequest, AssessmentAnswers
from services.gemini_service import generate_dag, generate_assessment_questions, update_learning_pattern
from services.graph_service import build_dag, topological_sort_nodes, prune_graph_for_level
from supabase import create_client
import os
import json

router = APIRouter(prefix="/onboard", tags=["onboarding"])
supabase = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_KEY"))


@router.post("/generate-roadmap")
async def generate_roadmap(req: OnboardRequest):
    try:
        dag_json = await generate_dag(req.subject, req.topic)
        questions = await generate_assessment_questions(req.topic, req.subject)
        
        # Store initial session with DAG
        session_data = {
            "user_id": req.user_id,
            "subject": req.subject,
            "topic": req.topic,
            "dag_json": dag_json,
            "status": "assessing"
        }
        session = supabase.table("sessions").insert(session_data).execute()
        session_id = session.data[0]["id"]
        
        # Build graph for visualization data
        G = build_dag(dag_json)
        sorted_nodes = topological_sort_nodes(G)
        
        return {
            "session_id": session_id,
            "dag": dag_json,
            "sorted_node_order": sorted_nodes,
            "assessment_questions": questions,
            "graph_edges": [{"source": u, "target": v} for u, v in G.edges()],
            "graph_nodes": [
                {"id": n, **G.nodes[n]} for n in G.nodes()
            ]
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/complete-assessment")
async def complete_assessment(req: AssessmentAnswers):
    try:
        # Calculate level from answers
        correct_beginner = sum(1 for a in req.answers[:2] if a.get("correct"))
        correct_intermediate = sum(1 for a in req.answers[2:4] if a.get("correct"))
        correct_advanced = sum(1 for a in req.answers[4:] if a.get("correct"))
        
        if correct_advanced >= 1 and correct_intermediate >= 2:
            level = "advanced"
        elif correct_intermediate >= 1 and correct_beginner >= 1:
            level = "intermediate"
        else:
            level = "beginner"
        
        # Get session DAG
        session_resp = supabase.table("sessions").select("*").eq("id", req.session_id).execute()
        session = session_resp.data[0]
        dag_json = session["dag_json"]
        
        # Build and prune graph
        G = build_dag(dag_json)
        pruned_G = prune_graph_for_level(G, dag_json, level, req.answers)
        
        # Get first active node (chapter 0, node 0 after pruning)
        first_chapter = dag_json["chapters"][0]
        active_nodes = [n for n in first_chapter["nodes"] if n["id"] in pruned_G.nodes()]
        first_node_id = active_nodes[0]["id"] if active_nodes else first_chapter["nodes"][0]["id"]
        
        # Update session
        supabase.table("sessions").update({
            "level": level,
            "current_node_id": first_node_id,
            "current_chapter_index": 0,
            "status": "active"
        }).eq("id", req.session_id).execute()
        
        # Initialize node progress for all nodes
        all_nodes = []
        for chapter in dag_json["chapters"]:
            for node in chapter["nodes"]:
                all_nodes.append({
                    "session_id": req.session_id,
                    "user_id": req.user_id,
                    "node_id": node["id"],
                    "node_title": node["title"],
                    "status": "locked"
                })
        
        if all_nodes:
            supabase.table("node_progress").insert(all_nodes).execute()
        
        # Set first node as active
        supabase.table("node_progress").update({"status": "active"}).eq(
            "session_id", req.session_id
        ).eq("node_id", first_node_id).execute()
        
        # Initialize learning pattern
        supabase.table("learning_patterns").insert({
            "session_id": req.session_id,
            "user_id": req.user_id,
            "pattern_data": {"preferred_explanation_style": "unknown", "weak_concept_areas": []},
            "preferred_explanation_style": "unknown",
            "weak_concept_areas": []
        }).execute()
        
        return {
            "level": level,
            "first_node_id": first_node_id,
            "pruned_node_ids": list(pruned_G.nodes()),
            "score": {
                "beginner": correct_beginner,
                "intermediate": correct_intermediate,
                "advanced": correct_advanced
            }
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))