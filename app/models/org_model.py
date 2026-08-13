from sqlalchemy import Column, Integer, String, DateTime, Text,Boolean,BigInteger,ForeignKey
from datetime import datetime
from sqlalchemy.orm import relationship
from app.database.connection import Base

class Organization(Base):
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True, index=True)
    super_admin_id = Column(Integer,ForeignKey("super_admins.id", ondelete="CASCADE"),nullable=False)

    oname = Column(String(150), nullable=False)
    email = Column(String(150), unique=True, nullable=False)
    phone_no = Column(BigInteger, nullable=True)


    location = Column(String(150), nullable=True)

    website = Column(String(200), nullable=True)
    description = Column(Text, nullable=True)

    chatbot_link = Column(String(255), nullable=True)

    hashed_password = Column(String, nullable=True)
    role = Column(Integer, default=2)
    created_at = Column(DateTime, default=datetime.utcnow)
    is_verified = Column(Boolean, default=False)

    admins = relationship("Admin",back_populates="organization",cascade="all, delete-orphan",passive_deletes=True)
    is_active = Column(Boolean, default=True)


    customers = relationship("Customer", back_populates="organization",cascade="all, delete-orphan",passive_deletes=True)
    ai_summaries = relationship("CustomerAiSummary", back_populates="organization",passive_deletes=True)
    steps = relationship("Step", back_populates="organization", cascade="all, delete-orphan",passive_deletes=True)

    categories = relationship("Category", back_populates="organization",passive_deletes=True)
    issues = relationship("Issue", back_populates="organization",passive_deletes=True)
    super_admin = relationship("SuperAdmin", back_populates="organizations",passive_deletes=True)
    dataset_type_options = relationship("DatasetTypeOption",back_populates="organization",cascade="all, delete-orphan")
    bots = relationship("Bot",back_populates="organization",cascade="all, delete-orphan",passive_deletes=True)