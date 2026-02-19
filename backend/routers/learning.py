# backend/routers/learning.py
from fastapi import APIRouter, HTTPException
from models.schemas import SubmitAnswerRequest, NextNodeRequest, ChapterTestRequest
from services.gemini_service import (
    generate_node_content, generate_question, analyze_answer,
    generate_contextual_explanation, update_learning_pattern
)
from services.graph_service import (
    build_dag, reverse_traversal, get_node_by_id, 
    get_all_nodes_flat, get_chapter_nodes
)
from supabase import create_client
import os
import json

router = APIRouter(prefix="/learn", tags=["learning"])
supabase = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_KEY"))

COINS_PER_NODE = 10
COINS_PER_CHAPTER_TEST = 30


@router.get("/node/{session_id}/{node_id}")
async def get_node(session_id: str, node_id: str):
    try:
        session_resp = supabase.table("sessions").select("*").eq("id", session_id).execute()
        session = session_resp.data[0]
        dag_json = session["dag_json"]
        level = session["level"]
        
        node = get_node_by_id(dag_json, node_id)
        if not node:
            raise HTTPException(status_code=404, detail="Node not found")
        
        content = await generate_node_content(node, level)
        question = await generate_question(node, level, "node_question")
        
        return {
            "node": node,
            "content": content,
            "question": question
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/submit-answer")
async def submit_answer(req: SubmitAnswerRequest):
    try:
        session_resp = supabase.table("sessions").select("*").eq("id", req.session_id).execute()
        session = session_resp.data[0]
        dag_json = session["dag_json"]
        level = session["level"]
        
        node = get_node_by_id(dag_json, req.node_id)
        all_nodes = get_all_nodes_flat(dag_json)
        
        # Chain-of-Thought analysis via Gemini
        analysis = await analyze_answer(req.question, req.user_answer, node, all_nodes)
        
        coins_earned = 0
        response_data = {"analysis": analysis, "is_correct": analysis["is_correct"]}
        
        if analysis["is_correct"]:
            coins_earned = COINS_PER_NODE
            # Mark node as passed
            supabase.table("node_progress").update({
                "status": "passed",
                "attempts": supabase.table("node_progress").select("attempts").eq(
                    "session_id", req.session_id
                ).eq("node_id", req.node_id).execute().data[0]["attempts"] + 1,
                "passed_at": "now()"
            }).eq("session_id", req.session_id).eq("node_id", req.node_id).execute()
            
            response_data["next_action"] = "proceed_to_next_node"
            
        else:
            # Reverse graph traversal to find remediation node
            G = build_dag(dag_json)
            traceback_node_id = analysis.get("traceback_node_id")
            traceback_node = get_node_by_id(dag_json, traceback_node_id) if traceback_node_id else node
            
            if traceback_node:
                remediation_path = reverse_traversal(G, req.node_id, traceback_node["id"])
                
                # Generate contextual explanation using their failed question
                explanation = await generate_contextual_explanation(
                    req.question, req.user_answer, traceback_node,
                    analysis["error_description"], level
                )
                
                response_data["traceback_node"] = traceback_node
                response_data["remediation_path"] = remediation_path
                response_data["contextual_explanation"] = explanation
                response_data["next_action"] = "show_remediation"
                
                # Mark node as revisited
                supabase.table("node_progress").update({
                    "status": "revisited",
                    "error_nodes": [traceback_node_id]
                }).eq("session_id", req.session_id).eq("node_id", req.node_id).execute()
        
        # Save attempt
        attempt_data = {
            "session_id": req.session_id,
            "user_id": req.user_id,
            "node_id": req.node_id,
            "question": req.question,
            "user_answer": req.user_answer,
            "is_correct": analysis["is_correct"],
            "ai_analysis": analysis,
            "traceback_node_id": analysis.get("traceback_node_id"),
            "attempt_type": req.attempt_type,
            "coins_earned": coins_earned
        }
        supabase.table("attempts").insert(attempt_data).execute()
        
        # Update coins
        if coins_earned > 0:
            profile = supabase.table("profiles").select("coins").eq("id", req.user_id).execute().data[0]
            supabase.table("profiles").update({
                "coins": profile["coins"] + coins_earned
            }).eq("id", req.user_id).execute()
        
        # Update learning pattern asynchronously
        pattern_resp = supabase.table("learning_patterns").select("*").eq(
            "session_id", req.session_id
        ).execute()
        if pattern_resp.data:
            updated_pattern = await update_learning_pattern(
                pattern_resp.data[0]["pattern_data"],
                {"node_id": req.node_id, "is_correct": analysis["is_correct"], "analysis": analysis}
            )
            supabase.table("learning_patterns").update({
                "pattern_data": updated_pattern,
                "preferred_explanation_style": updated_pattern.get("preferred_explanation_style"),
                "weak_concept_areas": updated_pattern.get("weak_concept_areas", [])
            }).eq("session_id", req.session_id).execute()
        
        response_data["coins_earned"] = coins_earned
        return response_data
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/next-node")
async def get_next_node(req: NextNodeRequest):
    try:
        session_resp = supabase.table("sessions").select("*").eq("id", req.session_id).execute()
        session = session_resp.data[0]
        dag_json = session["dag_json"]
        current_chapter_index = session["current_chapter_index"]
        
        chapter_nodes = get_chapter_nodes(dag_json, current_chapter_index)
        current_node_id = session["current_node_id"]
        
        # Find position of current node in chapter
        node_ids = [n["id"] for n in chapter_nodes]
        try:
            current_pos = node_ids.index(current_node_id)
        except ValueError:
            current_pos = -1
        
        if current_pos < len(node_ids) - 1:
            # More nodes in this chapter
            next_node_id = node_ids[current_pos + 1]
            supabase.table("sessions").update({"current_node_id": next_node_id}).eq("id", req.session_id).execute()
            supabase.table("node_progress").update({"status": "active"}).eq(
                "session_id", req.session_id
            ).eq("node_id", next_node_id).execute()
            
            return {"action": "next_node", "node_id": next_node_id}
        else:
            # Chapter complete — trigger chapter test
            return {
                "action": "chapter_test",
                "chapter_index": current_chapter_index,
                "chapter_title": dag_json["chapters"][current_chapter_index]["title"]
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/chapter-test")
async def get_chapter_test(req: ChapterTestRequest):
    try:
        session_resp = supabase.table("sessions").select("*").eq("id", req.session_id).execute()
        session = session_resp.data[0]
        dag_json = session["dag_json"]
        level = session["level"]
        chapter = dag_json["chapters"][req.chapter_index]
        
        # Generate 3 questions — one per level
        questions = []
        for attempt_type in ["chapter_test_l1", "chapter_test_l2", "chapter_test_l3"]:
            # Use the last node of the chapter as representative
            last_node = chapter["nodes"][-1]
            q = await generate_question(last_node, level, attempt_type)
            q["level"] = attempt_type
            questions.append(q)
        
        return {
            "chapter_title": chapter["title"],
            "chapter_index": req.chapter_index,
            "questions": questions
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))