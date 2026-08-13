from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey,Boolean, UniqueConstraint
from datetime import datetime
from app.database.connection import Base
from sqlalchemy.orm import relationship
from app.models.customer_model import Lead,CustomerForm
from sqlalchemy.dialects.postgresql import ARRAY


class Bot(Base):
    __tablename__ = "bots"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)

    org_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False
    )

    name = Column(String(150), nullable=False)
    type = Column(String(50), default="customer_service")
    status = Column(String(50), default="draft")
    model_name = Column(String, nullable=True)
    visibility = Column(ARRAY(String), default=list)
    system_prompt = Column(Text, nullable=True)
    is_chatbot_link_enabled = Column(Boolean, default=False)
    public_link = Column(String, nullable=True)
    admin_id = Column(Integer, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow)

    organization = relationship("Organization", back_populates="bots")
    access_list = relationship("BotAccess", back_populates="bot", cascade="all, delete")
    # customer_forms = relationship("CustomerForm", back_populates="bot", cascade="all, delete")    
    # leads = relationship("Lead", back_populates="bot", cascade="all, delete")

class BotAccess(Base):
    __tablename__ = "bot_access"

    id = Column(Integer, primary_key=True, index=True)

    bot_id = Column(Integer, ForeignKey("bots.id", ondelete="CASCADE"), nullable=False)

    user_id = Column(Integer, nullable=False)  
    role = Column(Integer, nullable=False)  
    assigned_by = Column(Integer, nullable=False)

    bot = relationship("Bot", back_populates="access_list")

    __table_args__ = (
        UniqueConstraint("bot_id", "user_id", "role", name="unique_bot_user"),
    )