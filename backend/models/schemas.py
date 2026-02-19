# backend/models/schemas.py
from pydantic import BaseModel
from typing import Optional, List, Dict, Any

class OnboardRequest(BaseModel):
    subject: str
    topic: str
    user_id: str

class AssessmentAnswers(BaseModel):
    session_id: str
    user_id: str
    answers: List[Dict[str, Any]]  # [{question, answer, correct}]

class SubmitAnswerRequest(BaseModel):
    session_id: str
    user_id: str
    node_id: str
    question: str
    user_answer: str
    attempt_type: str

class NextNodeRequest(BaseModel):
    session_id: str
    user_id: str

class ChapterTestRequest(BaseModel):
    session_id: str
    user_id: str
    chapter_index: int