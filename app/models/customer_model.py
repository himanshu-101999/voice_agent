from sqlalchemy import Boolean, Column, Float, Integer, String,  ForeignKey, DateTime, func,Text
from datetime import datetime
from sqlalchemy.orm import relationship
from app.database.connection import Base
from sqlalchemy.dialects.postgresql import JSONB


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)

    name = Column(String(100), nullable=False)
    email = Column(String(150), nullable=False)
    phone = Column(String(30), nullable=True)

    address = Column(String(255), nullable=True)
    city = Column(String(100), nullable=True)
    country = Column(String(100), nullable=True)

    services = Column(JSONB, nullable=True)
    restrictions = Column(JSONB, nullable=True)
    service_interruptions = Column(JSONB, nullable=True)
    transactions = Column(JSONB, nullable=True)
    history = Column(JSONB,nullable=False,default=lambda: {"chats": []})
    account_status = Column(String(50), default="active")  

    organization_id = Column(Integer,ForeignKey("organizations.id", ondelete="CASCADE"),nullable=False)
    org_name = Column(String(150), nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime,default=datetime.utcnow,onupdate=datetime.utcnow)
    role = Column(Integer, default=4)
    forms = relationship("CustomerForm", back_populates="customer", cascade="all, delete")

    organization = relationship("Organization", back_populates="customers")
    ai_summaries = relationship("CustomerAiSummary", back_populates="form")
    ai_summaries = relationship("CustomerAiSummary", back_populates="customer")
    services_rel = relationship(
        "CustomerService",
        back_populates="customer",
        cascade="all, delete-orphan",
        passive_deletes=True
    )


class CustomerForm(Base):
    __tablename__ = "customer_forms"

    id = Column(Integer, primary_key=True, index=True)

    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    organization_name = Column(String(150), nullable=False)
    # bot_id = Column(Integer, ForeignKey("bots.id"))

    form_title = Column(String(200), nullable=False)
    form_description = Column(JSONB, nullable=False)
    ai_detected_type = Column(String(50), nullable=True)
    form_ai_agent_assistant_notes = Column(Text, nullable=True)
    form_status = Column(String(50), default="new")
    form_assigned_admin_id = Column(Integer, ForeignKey("admins.id"), nullable=True)
    form_assigned_admin = Column(String(150), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    customer = relationship("Customer", back_populates="forms")
    ai_summaries = relationship("CustomerAiSummary", back_populates="form",cascade="all, delete-orphan",
    passive_deletes=True)
    # bot = relationship("Bot", back_populates="customer_forms")


class CustomerAiSummary(Base):
    __tablename__ = "customer_ai_summary"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)


    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)
    customer_name = Column(String(150), nullable=False)
    form_id = Column(Integer, ForeignKey("customer_forms.id", ondelete="CASCADE"), nullable=False)

    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    organization_name = Column(String(150), nullable=False)

    assigned_by_admin_id = Column(Integer, ForeignKey("admins.id", ondelete="SET NULL"), nullable=True)
    assigned_by_admin_name = Column(String(150), nullable=True)

    summary_text  = Column(JSONB, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


    organization = relationship("Organization", back_populates="ai_summaries")
    customer = relationship("Customer", back_populates="ai_summaries")
    form = relationship("CustomerForm", back_populates="ai_summaries")


class Lead(Base):
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)

    organization_id = Column(Integer,ForeignKey("organizations.id", ondelete="CASCADE"),nullable=False)

    name = Column(String(100), nullable=False)
    phone = Column(String(20), nullable=False)
    email = Column(String(100), nullable=False)

    query = Column(Text, nullable=False)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False)
    ai_detected_type = Column(String(50), nullable=True)
    issue = Column(String(100), nullable=True)
    # bot_id = Column(Integer, ForeignKey("bots.id", ondelete="CASCADE"), nullable=False)

    priority = Column(String(20), nullable=False)  # low, medium, high
    service_name = Column(String(100), nullable=True)

    ai_reply = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    form_status = Column(String(50), default="new")
    form_assigned_admin_id = Column(Integer,ForeignKey("admins.id"),nullable=True)
    form_assigned_admin = Column(String(150), nullable=True)
    # bot = relationship("Bot", back_populates="leads")



class FormScenario(Base):
    __tablename__ = "form_scenarios"

    id = Column(Integer, primary_key=True, index=True)

    organization_id = Column(Integer, nullable=False)

    form_type = Column(String(50), nullable=False)

    name = Column(String(150), nullable=False)

    condition_field = Column(String(100), nullable=False)
    condition_value = Column(String(100), nullable=False)

    assign_admin_id = Column(Integer, ForeignKey("admins.id"), nullable=True)

    priority = Column(Integer, default=1)

    is_active = Column(Boolean, default=True)

    created_at = Column(DateTime, default=datetime.utcnow)