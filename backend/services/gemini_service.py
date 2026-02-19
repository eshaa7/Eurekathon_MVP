# backend/services/gemini_service.py
import google.generativeai as genai
import json
import os
from dotenv import load_dotenv

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel("gemini-1.5-flash")

def clean_json(text: str) -> str:
    """Strip markdown code fences from Gemini response"""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
    if text.endswith("```"):
        text = text.rsplit("```", 1)[0]
    return text.strip()

async def generate_dag(subject: str, topic: str) -> dict:
    prompt = f"""
You are a curriculum architect. Generate a complete learning DAG for the topic "{topic}" in the subject "{subject}".

Return ONLY valid JSON in this exact format:
{{
  "topic": "{topic}",
  "subject": "{subject}",
  "prerequisites": [
    {{"id": "prereq_1", "title": "Prerequisite Name", "description": "Why this is needed", "estimated_hours": 2}}
  ],
  "chapters": [
    {{
      "id": "ch_1",
      "title": "Chapter Title",
      "description": "What this chapter covers",
      "nodes": [
        {{
          "id": "node_1_1",
          "title": "Node Title",
          "description": "Exact concept taught in this node",
          "depends_on": [],
          "estimated_minutes": 20,
          "key_concepts": ["concept1", "concept2"]
        }},
        {{
          "id": "node_1_2", 
          "title": "Second Node",
          "description": "Builds on first node",
          "depends_on": ["node_1_1"],
          "estimated_minutes": 25,
          "key_concepts": ["concept3"]
        }}
      ]
    }}
  ]
}}

Rules:
- Minimum 3 chapters, each with minimum 3 nodes
- depends_on must reference valid node IDs within or before that chapter
- Make it comprehensive but achievable
- No markdown, no explanation, just the JSON
"""
    response = model.generate_content(prompt)
    return json.loads(clean_json(response.text))


async def generate_assessment_questions(topic: str, subject: str) -> list:
    prompt = f"""
Generate exactly 6 assessment questions to determine if a learner is beginner, intermediate, or advanced in "{topic}" ({subject}).

Return ONLY valid JSON array:
[
  {{
    "id": "q1",
    "question": "Question text here",
    "type": "multiple_choice",
    "options": ["A) option", "B) option", "C) option", "D) option"],
    "correct_answer": "A",
    "difficulty": "beginner",
    "concept_tested": "specific concept name"
  }}
]

Rules:
- Questions 1-2: beginner level
- Questions 3-4: intermediate level  
- Questions 5-6: advanced level
- Mix of conceptual and practical questions
- No markdown, just JSON array
"""
    response = model.generate_content(prompt)
    return json.loads(clean_json(response.text))


async def generate_node_content(node: dict, level: str) -> dict:
    prompt = f"""
Create teaching content for this learning node, adapted for a {level} learner.

Node: {node['title']}
Description: {node['description']}
Key Concepts: {', '.join(node.get('key_concepts', []))}

Return ONLY valid JSON:
{{
  "explanation": "Clear explanation of the concept (3-4 paragraphs)",
  "analogy": "A real-world analogy to make it click",
  "example": {{
    "problem": "A concrete example problem",
    "solution": "Step by step solution",
    "steps": ["Step 1: ...", "Step 2: ...", "Step 3: ..."]
  }},
  "key_takeaway": "One sentence summary of what to remember"
}}
"""
    response = model.generate_content(prompt)
    return json.loads(clean_json(response.text))


async def generate_question(node: dict, level: str, attempt_type: str = "node_question") -> dict:
    difficulty_map = {
        "node_question": "medium",
        "retry": "medium - slightly different angle",
        "chapter_test_l1": "cognitive recall and basic reasoning",
        "chapter_test_l2": "pattern recognition across multiple concepts",
        "chapter_test_l3": "application in unfamiliar twisted context"
    }
    prompt = f"""
Generate a {difficulty_map.get(attempt_type, 'medium')} question for this node.

Node: {node['title']}
Concept: {node['description']}
Learner Level: {level}
Question Type: {attempt_type}

Return ONLY valid JSON:
{{
  "question": "The full question text",
  "question_type": "open_ended",
  "hints": ["Hint 1 if needed", "Hint 2 if needed"],
  "expected_concepts": ["concept that answer should demonstrate"],
  "sample_answer": "What a correct answer looks like"
}}
"""
    response = model.generate_content(prompt)
    return json.loads(clean_json(response.text))


async def analyze_answer(question: str, user_answer: str, node: dict, dag_nodes: list) -> dict:
    node_list = [{"id": n["id"], "title": n["title"], "description": n["description"]} 
                 for n in dag_nodes]
    prompt = f"""
You are an expert learning analyst. Analyze this student's answer using Chain-of-Thought reasoning.

Question: {question}
Student Answer: {user_answer}
Node Being Tested: {node['title']} - {node['description']}

Available nodes in curriculum: {json.dumps(node_list)}

Return ONLY valid JSON:
{{
  "is_correct": false,
  "confidence_score": 0.3,
  "cot_analysis": [
    {{"step": 1, "student_did": "What the student did here", "correct_approach": "What should have been done", "is_this_step_correct": false}}
  ],
  "first_error_step": 2,
  "error_description": "Precise description of where understanding broke down",
  "root_cause_concept": "The specific concept gap causing this error",
  "traceback_node_id": "node_id from the provided list that covers the missing concept",
  "traceback_node_title": "Title of that node",
  "encouragement": "One warm, specific encouraging sentence for the student"
}}

If is_correct is true, set traceback_node_id to null.
"""
    response = model.generate_content(prompt)
    return json.loads(clean_json(response.text))


async def generate_contextual_explanation(
    failed_question: str, 
    user_answer: str,
    traceback_node: dict,
    error_description: str,
    level: str
) -> dict:
    prompt = f"""
A student got a question wrong. Re-explain the foundational concept using their exact question as context.

Their Question: {failed_question}
Their Wrong Answer: {user_answer}  
What went wrong: {error_description}
Foundational Node to Explain: {traceback_node['title']} - {traceback_node['description']}
Student Level: {level}

Return ONLY valid JSON:
{{
  "contextual_explanation": "Explain {traceback_node['title']} using the exact numbers/variables/scenario from their question (3 paragraphs)",
  "why_this_node_matters_here": "One sentence: exactly why understanding this node would have solved their question",
  "corrected_walkthrough": "Walk through THEIR question correctly now, step by step, using this concept",
  "mini_summary": "3-bullet summary of what to remember from this node"
}}
"""
    response = model.generate_content(prompt)
    return json.loads(clean_json(response.text))


async def update_learning_pattern(existing_pattern: dict, attempt_data: dict) -> dict:
    prompt = f"""
Update this learner's pattern profile based on their latest learning interaction.

Existing Pattern: {json.dumps(existing_pattern)}
Latest Attempt: {json.dumps(attempt_data)}

Return ONLY valid JSON:
{{
  "preferred_explanation_style": "step-by-step | example-first | analogy-based | visual-description",
  "error_recovery_speed": "fast | medium | slow",
  "strong_concept_areas": ["list of concepts they grasp quickly"],
  "weak_concept_areas": ["list of concepts they struggle with"],
  "recommended_next_chapter_adjustments": {{
    "increase_examples": true,
    "more_practice_questions": false,
    "simplify_analogies": true,
    "focus_areas": ["specific areas to reinforce"]
  }},
  "pattern_summary": "2 sentence description of this learner's style"
}}
"""
    response = model.generate_content(prompt)
    return json.loads(clean_json(response.text))