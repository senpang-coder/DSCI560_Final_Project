# AdmitAssist

AdmitAssist is an AI-powered study abroad application workspace built for group-based collaboration.

It combines:
- a realtime group chat interface,
- shared application document upload,
- document processing with embeddings + FAISS,
- and `@ai` document-grounded question answering.

The current prototype supports a single active application workspace where users can upload a PDF (such as a program requirement document, SOP, or resume) and ask the AI questions based on that document inside the same group chat.

## Current Features

- User signup and login
- Realtime group chat with WebSocket updates
- PDF upload for application-related documents
- Document processing with chunking, embeddings, and FAISS vector storage
- `@ai` trigger for document-grounded answers
- Upload status display and document removal
- Local/OpenAI-compatible LLM endpoint support via llama.cpp server

## Tech Stack

- FastAPI
- MySQL
- Vanilla HTML / CSS / JavaScript
- FAISS
- HuggingFace embeddings
- llama.cpp-compatible chat completion endpoint

## Quick Start (Dev)

```bash
# 1) MySQL
# Create the database and user, or configure DATABASE_URL in .env

# 2) Backend
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3) Environment
cp ../.env.example ../.env
# Edit .env with your database and LLM endpoint settings

# 4) Run app
uvicorn app:app --host 0.0.0.0 --port 8000