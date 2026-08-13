

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.database.connection import init_db
from app.models import *   
from app.router import  issue_router,superadmin_router,organization_router
from app.router.organization_router import org_admin_router, customer_router
from app.router.org_customer_upload_router import router as upload_customer_json
from app.router.admin_router import admin_router, admin_customer_router
from app.router.chatbot_customer_router import router as chatbot_customer_router
from app.router.issue_router import router as issue_router
from app.router.customer_services_router import router as add_customer_service
from app.router.bot_router import bot_router





app = FastAPI(
    title="Company-Customer Management API",
    description="Admin + Company + Customer Management System",
    version="1.0.0",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(superadmin_router.router)
app.include_router(org_admin_router)
app.include_router(customer_router)
app.include_router(organization_router.router)
app.include_router(upload_customer_json)
app.include_router(admin_router)
app.include_router(admin_customer_router)
app.include_router(chatbot_customer_router)
app.include_router(issue_router)
app.include_router(add_customer_service)
app.include_router(bot_router)



@app.on_event("startup")
async def on_startup():
    await init_db()

@app.get("/")
async def root():
    return {
        "status": "running",
        "message": " FastAPI backend is up and running!"
    }
