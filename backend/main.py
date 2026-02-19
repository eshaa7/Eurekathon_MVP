# backend/main.py
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from routers import onboarding, learning, dashboard
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="AdaptIQ Learning API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(onboarding.router)
app.include_router(learning.router)

@app.get("/health")
def health():
    return {"status": "AdaptIQ is live"}