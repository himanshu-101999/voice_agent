
import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    PROJECT_NAME = "Company-Customer FastAPI"
    
 
    DATABASE_URL = os.getenv("DATABASE_URL")
    if not DATABASE_URL:
        raise RuntimeError(" DATABASE_URL is not set")
    

    SECRET_KEY = os.getenv("SECRET_KEY", "change-me-now")
    ALGORITHM = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 900))

    # SMTP configuration
    SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER = os.getenv("SMTP_USER", "your@gmail.com")
    SMTP_PASS = os.getenv("SMTP_PASS", "yourpassword")
    FROM_EMAIL = os.getenv("FROM_EMAIL", SMTP_USER)
    PINECONE_API_KEY = os.getenv("PINECONE_API_KEY")
    PINECONE_INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "customers")

    # ================= OPENAI =================
    OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o")

    CLAUDE_API_KEY = os.getenv("CLAUDE_API_KEY")
    CLAUDE_MODEL = "claude-3-5-sonnet-20240620"

    # Gemini (Google)
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    GEMINI_MODEL = "gemini-2.5-flash"



settings = Settings()
